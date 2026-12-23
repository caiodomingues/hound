"""Writes made-up logs of a small shop, for trying hound and for benchmarks.

    python scripts/make_logs.py OUT [--shape SHAPE] [--scale SCALE | --requests N] [--rotated DAYS]

The same arguments always give the same bytes. Everything is invented: addresses come from the
documentation ranges (RFC 5737) and domains from example.com. One checkout fails; its request id is
req_7f3a9c21, and nothing after the API log mentions that id again.

Shapes:
    shop          four services, one file each
    many-files    the same traffic over 400 files in nested directories
    long-lines    API log lines carry several KB of payload
    dense         most ids share a prefix with the followed ones, and some contain one whole
    stack-traces  many events of tens of lines; one id is only at the bottom of a trace
    deep          nine services, and a trail seven hops long
"""

import argparse
import base64
import gzip
import json
import os
import pathlib
import random
import struct
import uuid
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

DAY = datetime(2026, 12, 23, tzinfo=timezone.utc)
PATHS = ["/", "/products", "/products/42", "/cart", "/search?q=shoes", "/account"]
REQ, ORDER, PAYMENT, JOB = "req_7f3a9c21", "ord_58213377", "pay_4c1e77ab02", "99127640"

# Requests per day of the shop shape: about 1 MB, 30 MB, 300 MB and 1 GB of plain logs. The other
# shapes make fewer or more requests, so that a scale means the same volume in all of them.
SCALES = {"small": 2_600, "medium": 80_000, "large": 800_000, "huge": 2_600_000}

compact = json.JSONEncoder(separators=(",", ":")).encode


@dataclass(frozen=True)
class Trail:
    """What `hound track req_7f3a9c21` must find."""

    # (as hound names it, as grep would search for it, hops away from the request)
    ids: tuple
    # events[h]: how many events `--hops h` shows. The last entry is the whole trail.
    events: tuple

    @property
    def hops(self):
        return len(self.events) - 1


SHOP_IDS = ((REQ, REQ, 0), (ORDER, ORDER, 1), (PAYMENT, PAYMENT, 2), (f"job={JOB}", JOB, 2))


def iso(t):
    return f"{t:%Y-%m-%dT%H:%M:%S}.{t.microsecond // 1000:03d}Z"


class LogFile:
    """Appends in batches and is closed in between: a day can have more files than a process may open."""

    BATCH = 512

    def __init__(self, path, packed):
        self.path = path
        self.lines = []
        self.empty = True
        self.packer = zlib.compressobj(6, zlib.DEFLATED, -zlib.MAX_WBITS) if packed else None
        self.crc = self.size = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        # No date in the header, so that the bytes do not change from run to run.
        path.write_bytes(gzip.compress(b"", 6, mtime=0)[:10] if packed else b"")

    def write(self, lines):
        self.lines += lines
        if len(self.lines) >= self.BATCH:
            self.flush()

    def flush(self, last=False):
        # A log without lines is one line break: examples/shop and old benchmarks were made that way.
        data = ("\n".join(self.lines) + "\n").encode() if self.lines or (last and self.empty) else b""
        self.lines.clear()
        self.empty = False
        if self.packer:
            self.crc = zlib.crc32(data, self.crc)
            self.size += len(data)
            data = self.packer.compress(data)
            if last:
                data += self.packer.flush() + struct.pack("<LL", self.crc, self.size & 0xFFFFFFFF)
        if data:
            with open(self.path, "ab") as file:
                file.write(data)


class Shop:
    """One day of traffic. Other shapes override parts of it; the order of the random calls here decides
    the bytes of examples/shop, so it must not change."""

    SERVICES = ["nginx", "api", "worker", "payments"]
    TRAIL = Trail(SHOP_IDS, (2, 5, 7))
    BROWSING = 0.8
    # Bytes per request, relative to this shape.
    WEIGHT = 1.0

    def __init__(self, out, back):
        self.random = random.Random(back)
        self.start = DAY - timedelta(days=back)
        self.back = back
        self.files = {name: LogFile(out / self.file_name(name), back > 0) for name in self.names()}

    def names(self):
        return self.SERVICES

    def file_name(self, name):
        return f"{name}.log.{self.back}.gz" if self.back else f"{name}.log"

    def put(self, service, *lines):
        """The lines of one event."""
        self.files[service].write(lines)

    def access(self, t, method, path, status, req):
        ip = f"203.0.113.{self.random.randrange(1, 255)}"
        self.put("nginx", f'{ip} - - [{t:%d/%b/%Y:%H:%M:%S} +0000] "{method} {path} HTTP/1.1" {status} {self.random.randrange(200, 9000)} req={req}')

    def docker(self, t, stream, *messages):
        time = iso(t)
        self.put("api", *[compact({"log": m + "\n", "stream": stream, "time": time}) for m in messages])

    def request(self, t, level, method, path, status, req, user, **more):
        fields = {"level": level, "msg": "request", "requestId": req, "method": method, "path": path, "statusCode": status}
        fields |= {"durationMs": self.random.randrange(1, 400), "userId": user, **more}
        self.docker(t, "stdout", compact(fields))

    def job(self, t, level, text, *trace):
        self.put("worker", f"{t:%Y-%m-%d %H:%M:%S},{t.microsecond // 1000:03d} {level:5} {text}", *trace)

    def logfmt(self, service, t, text):
        self.put(service, f"ts={iso(t)} {text}")

    def new_req(self):
        return f"req_{self.random.getrandbits(32):08x}"

    def new_checkout(self):
        r = self.random
        return f"ord_{r.randrange(10**7, 10**8)}", r.randrange(10**7, 10**8), f"pay_{r.getrandbits(40):010x}"

    def visit(self, t):
        r = self.random
        req = self.new_req()
        user = r.randrange(1000, 1040)
        if r.random() < self.BROWSING:
            path = r.choice(PATHS)
            self.access(t, "GET", path, 200, req)
            self.request(t, "info", "GET", path, 200, req, user)
            return
        order, job, payment = self.new_checkout()
        self.access(t, "POST", "/checkout", 202, req)
        self.request(t, "info", "POST", "/checkout", 202, req, user, orderId=order)
        self.job(t + timedelta(milliseconds=40), "INFO", f"job={job} started for order={order}")
        self.logfmt("payments", t + timedelta(milliseconds=90), f"level=info payment={payment} order={order} amount=59.90 status=captured")
        self.job(t + timedelta(milliseconds=700), "INFO", f"job={job} done in 660ms")
        self.fulfil(t + timedelta(milliseconds=700), job)

    def fulfil(self, t, job):
        """What follows a paid order, in shapes that have it."""

    def moment(self, seconds):
        """Seconds after 12:04, when the checkout fails."""
        return self.start + timedelta(hours=12, minutes=4, seconds=seconds)

    def failure(self):
        at = self.moment
        self.access(at(1), "POST", "/checkout", 202, REQ)
        self.request(at(1.012), "info", "POST", "/checkout", 202, REQ, 1017, orderId=ORDER)
        self.job(at(1.34), "INFO", f"job={JOB} started for order={ORDER}")
        self.logfmt("payments", at(1.41), f"level=info payment={PAYMENT} order={ORDER} amount=129.00 status=pending")
        self.logfmt("payments", at(31.42), f'level=error payment={PAYMENT} msg="gateway did not answer" status=timeout')
        self.job(at(31.43), "ERROR", f"job={JOB} failed: PaymentTimeout", "    at Gateway.capture (gateway.js:88:13)", "    at Checkout.run (checkout.js:41:7)")
        self.docker(at(31.5), "stderr", f"OrderAbandoned: {ORDER} was not paid", *self.abandoned_trace())

    def abandoned_trace(self):
        return ["    at Orders.expire (orders.js:120:11)", "    at Timer.tick (timer.js:9:3)"]

    def fill(self, requests):
        step = 86_400 / max(requests, 1)
        told = self.back > 0
        for i in range(requests):
            seconds = i * step
            if not told and seconds > 12 * 3600 + 4 * 60:
                self.failure()
                told = True
            self.visit(self.start + timedelta(seconds=seconds))
        if not told:
            self.failure()
        for file in self.files.values():
            file.flush(last=True)
            if self.back:
                # hound --since goes by the modification date to leave a file closed.
                last = (DAY - timedelta(days=self.back - 1, seconds=1)).timestamp()
                os.utime(file.path, (last, last))


class ManyFiles(Shop):
    NODES = [f"{region}/node-{n:02d}" for region in ["us-1", "us-2", "eu-1", "sa-1"] for n in range(25)]

    def names(self):
        return [f"{node}/{service}" for node in self.NODES for service in self.SERVICES]

    def put(self, service, *lines):
        self.files[f"{self.random.choice(self.NODES)}/{service}"].write(lines)


class LongLines(Shop):
    WEIGHT = 15.46
    WORDS = "the a cart shoes size colour ships from store in two days gift wrap note please leave at door".split()

    def __init__(self, out, back):
        super().__init__(out, back)
        # Slices of one long text: making each payload from scratch would take most of the time.
        self.token = base64.urlsafe_b64encode(self.random.randbytes(750_000)).decode()
        self.prose = " ".join(self.random.choices(self.WORDS, k=200_000))

    def request(self, t, level, method, path, status, req, user, **more):
        r = self.random
        token, prose = r.randrange(900_000), r.randrange(700_000)
        payload = {"session": self.token[token:token + r.randrange(1000, 3000)], "body": self.prose[prose:prose + r.randrange(1000, 6000)]}
        super().request(t, level, method, path, status, req, user, **payload, **more)


class Dense(Shop):
    TRAIL = Trail(SHOP_IDS, (2, 5, 106))
    WEIGHT = 1.29
    BROWSING = 0.4
    # Each contains a followed id, or its number under another key. None belongs to the trail.
    DECOYS = [f"entry={REQ}f", f"entry={REQ}-retry", f"entry=old_{ORDER}", f"entry={ORDER}0", f"entry={PAYMENT}d", f"entry=1{JOB}", f"batch={JOB}"]

    def unlike(self, target, make):
        while (made := make()) == target:
            pass
        return made

    def new_req(self):
        r = self.random
        return self.unlike(REQ, lambda: f"req_7f3a9c{r.getrandbits(8):02x}" if r.random() < 0.5 else f"req_7f3a{r.getrandbits(16):04x}")

    def new_checkout(self):
        r = self.random
        return (
            self.unlike(ORDER, lambda: f"ord_5821{r.randrange(10**4):04d}"),
            self.unlike(JOB, lambda: f"9912{r.randrange(10**4):04d}"),
            self.unlike(PAYMENT, lambda: f"pay_4c1e77{r.getrandbits(16):04x}"),
        )

    def visit(self, t):
        super().visit(t)
        if self.random.random() < 0.01:
            self.job(t, "WARN", f"cache miss {self.random.choice(self.DECOYS)}")

    def failure(self):
        super().failure()
        # Half of hound's limit of 200 lines per id.
        for n in range(1, 100):
            self.logfmt("payments", self.moment(1.41 + n * 0.3), f"level=info payment={PAYMENT} attempt={n} status=pending")


class StackTraces(Shop):
    REFUND = "ref_9b20c4d1e7"
    TRAIL = Trail((*SHOP_IDS, (REFUND, REFUND, 2)), (2, 5, 8))
    WEIGHT = 2.36
    CALLS = ["Router.handle", "Orders.load", "Cart.total", "Pool.query", "Promise.then", "Retry.run", "Session.open", "Queue.drain"]

    def trace(self, frames):
        r = self.random
        calls = [r.choice(self.CALLS) for _ in range(frames)]
        return [f"    at {call} ({call.split('.')[0].lower()}.js:{r.randrange(1, 900)}:{r.randrange(1, 80)})" for call in calls]

    def visit(self, t):
        super().visit(t)
        r = self.random
        if r.random() < 0.3:
            self.job(t, "ERROR", f"job={r.randrange(10**7, 10**8)} failed: PoolExhausted", *self.trace(r.randrange(8, 40)))
        if r.random() < 0.1:
            self.docker(t, "stderr", "TypeError: price is undefined", *self.trace(r.randrange(8, 40)))

    def abandoned_trace(self):
        return [*self.trace(30), f"Caused by: RefundRefused: {self.REFUND}", *self.trace(5)]

    def failure(self):
        super().failure()
        self.logfmt("payments", self.moment(31.6), f"level=error refund={self.REFUND} status=refused")


class Deep(Shop):
    SERVICES = [*Shop.SERVICES, "warehouse", "shipping", "carrier", "billing", "mailer"]
    LATE = ("pck_61d0e8b3", "shp_30c7f2a9", "5d0c7be2-41a9-4f36-9e1b-8a27c3f0d964", "inv_20771936", "msg_e95a04bc7d")
    TRAIL = Trail((*SHOP_IDS, *((one, one, hop) for hop, one in enumerate(LATE, 3))), (2, 5, 8, 10, 12, 14, 15, 17))
    WEIGHT = 1.53

    def fulfil(self, t, job):
        r = self.random
        parcel = uuid.UUID(int=r.getrandbits(128), version=4)
        self.ship(t, job, f"pck_{r.getrandbits(32):08x}", f"shp_{r.getrandbits(32):08x}", parcel, f"inv_{r.randrange(10**7, 10**8)}", f"msg_{r.getrandbits(40):010x}", "delivered")

    def ship(self, t, job, pick, shipment, parcel, invoice, message, outcome):
        """Each line names one id and the next, so that every id costs one more hop."""
        def at(seconds):
            return t + timedelta(seconds=seconds)

        def event(service, seconds, **fields):
            self.put(service, compact({"time": iso(at(seconds)), "level": "info", **fields}))

        self.job(at(0.1), "INFO", f"job={job} queued pick={pick}")
        self.logfmt("warehouse", at(0.2), f"level=info pick={pick} status=reserved")
        self.logfmt("warehouse", at(1.2), f"level=info pick={pick} shipment={shipment} status=packed")
        event("shipping", 1.3, msg="label printed", shipmentId=shipment)
        event("shipping", 1.4, msg="handed over", shipmentId=shipment, parcelId=str(parcel))
        self.logfmt("carrier", at(2), f"level=info parcel={parcel} status=accepted")
        self.logfmt("carrier", at(3), f"level=info parcel={parcel} invoice={invoice} status=weighed")
        event("billing", 3.5, msg="invoice sent", invoiceId=invoice, messageId=message)
        self.logfmt("mailer", at(3.6), f"level=info message={message} status=queued")
        self.logfmt("mailer", at(4), f"level=info message={message} status={outcome}")

    def failure(self):
        super().failure()
        self.ship(self.moment(2), JOB, *self.LATE, "bounced")


SHAPES = {"shop": Shop, "many-files": ManyFiles, "long-lines": LongLines, "dense": Dense, "stack-traces": StackTraces, "deep": Deep}


def generate(out, shape="shop", requests=300, rotated=1):
    out.mkdir(parents=True, exist_ok=True)
    for back in range(rotated + 1):
        SHAPES[shape](out, back).fill(requests)


def requests_for(scale, shape):
    return round(SCALES[scale] / SHAPES[shape].WEIGHT)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=pathlib.Path)
    parser.add_argument("--shape", choices=SHAPES, default="shop")
    parser.add_argument("--scale", choices=SCALES, help="about 1 MB, 30 MB, 300 MB or 1 GB a day before packing")
    parser.add_argument("--requests", type=int, help="requests per day; wins over --scale (default: 300)")
    parser.add_argument("--rotated", type=int, default=1, help="earlier days, as .gz (default: 1)")
    args = parser.parse_args()
    requests = args.requests
    if requests is None:
        requests = requests_for(args.scale, args.shape) if args.scale else 300
    generate(args.out, args.shape, requests, args.rotated)


if __name__ == "__main__":
    main()
