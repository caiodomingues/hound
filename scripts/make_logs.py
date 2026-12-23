"""Writes made-up logs of a small shop, for trying hound and for benchmarks.

    python scripts/make_logs.py OUT [--requests N] [--rotated DAYS]

The same arguments always give the same bytes. Everything is invented: addresses come from the
documentation ranges (RFC 5737) and domains from example.com. One checkout fails; its request id is
req_7f3a9c21, and nothing after the API log mentions that id again.
"""

import argparse
import gzip
import json
import os
import pathlib
import random
from datetime import datetime, timedelta, timezone

DAY = datetime(2026, 12, 23, tzinfo=timezone.utc)
PATHS = ["/", "/products", "/products/42", "/cart", "/search?q=shoes", "/account"]


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


class Day:
    def __init__(self, seed, start):
        self.random = random.Random(seed)
        self.start = start
        self.nginx, self.api, self.worker, self.payments = [], [], [], []

    def access(self, t, method, path, status, req):
        ip = f"203.0.113.{self.random.randrange(1, 255)}"
        stamp = t.strftime("%d/%b/%Y:%H:%M:%S +0000")
        self.nginx.append(f'{ip} - - [{stamp}] "{method} {path} HTTP/1.1" {status} {self.random.randrange(200, 9000)} req={req}')

    def docker(self, t, stream, message):
        self.api.append(json.dumps({"log": message + "\n", "stream": stream, "time": iso(t)}, separators=(",", ":")))

    def request(self, t, level, method, path, status, req, user, **more):
        fields = {"level": level, "msg": "request", "requestId": req, "method": method, "path": path, "statusCode": status}
        fields |= {"durationMs": self.random.randrange(1, 400), "userId": user, **more}
        self.docker(t, "stdout", json.dumps(fields, separators=(",", ":")))

    def job(self, t, level, text):
        self.worker.append(f"{t:%Y-%m-%d %H:%M:%S},{t.microsecond // 1000:03d} {level:5} {text}")

    def pay(self, t, text):
        self.payments.append(f"ts={iso(t)} {text}")

    def visit(self, t):
        r = self.random
        req = f"req_{r.getrandbits(32):08x}"
        user = r.randrange(1000, 1040)
        if r.random() < 0.8:
            path = r.choice(PATHS)
            self.access(t, "GET", path, 200, req)
            self.request(t, "info", "GET", path, 200, req, user)
            return
        order, job, payment = f"ord_{r.randrange(10**7, 10**8)}", r.randrange(10**7, 10**8), f"pay_{r.getrandbits(40):010x}"
        self.access(t, "POST", "/checkout", 202, req)
        self.request(t, "info", "POST", "/checkout", 202, req, user, orderId=order)
        self.job(t + timedelta(milliseconds=40), "INFO", f"job={job} started for order={order}")
        self.pay(t + timedelta(milliseconds=90), f"level=info payment={payment} order={order} amount=59.90 status=captured")
        self.job(t + timedelta(milliseconds=700), "INFO", f"job={job} done in 660ms")

    def failure(self):
        def at(seconds):
            return self.start + timedelta(hours=12, minutes=4, seconds=seconds)

        req, order, payment = "req_7f3a9c21", "ord_58213377", "pay_4c1e77ab02"
        self.access(at(1), "POST", "/checkout", 202, req)
        self.request(at(1.012), "info", "POST", "/checkout", 202, req, 1017, orderId=order)
        self.job(at(1.34), "INFO", f"job=99127640 started for order={order}")
        self.pay(at(1.41), f"level=info payment={payment} order={order} amount=129.00 status=pending")
        self.pay(at(31.42), f'level=error payment={payment} msg="gateway did not answer" status=timeout')
        self.job(at(31.43), "ERROR", "job=99127640 failed: PaymentTimeout")
        self.worker += ["    at Gateway.capture (gateway.js:88:13)", "    at Checkout.run (checkout.js:41:7)"]
        self.docker(at(31.5), "stderr", f"OrderAbandoned: {order} was not paid")
        self.docker(at(31.5), "stderr", "    at Orders.expire (orders.js:120:11)")
        self.docker(at(31.5), "stderr", "    at Timer.tick (timer.js:9:3)")

    def fill(self, requests, failing):
        step = 86_400 / max(requests, 1)
        told = not failing
        for i in range(requests):
            seconds = i * step
            if not told and seconds > 12 * 3600 + 4 * 60:
                self.failure()
                told = True
            self.visit(self.start + timedelta(seconds=seconds))
        if not told:
            self.failure()
        return {"nginx.log": self.nginx, "api.log": self.api, "worker.log": self.worker, "payments.log": self.payments}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=pathlib.Path)
    parser.add_argument("--requests", type=int, default=300, help="requests per day (default: 300)")
    parser.add_argument("--rotated", type=int, default=1, help="earlier days, as .gz (default: 1)")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for back in range(args.rotated + 1):
        day = Day(back, DAY - timedelta(days=back))
        for name, lines in day.fill(args.requests, failing=back == 0).items():
            data = ("\n".join(lines) + "\n").encode()
            if back == 0:
                (args.out / name).write_bytes(data)
            else:
                # No date in the header, so that the bytes do not change from run to run.
                packed = args.out / f"{name}.{back}.gz"
                packed.write_bytes(gzip.compress(data, 6, mtime=0))
                # hound --since goes by the modification date to leave a file closed.
                last = (DAY - timedelta(days=back - 1, seconds=1)).timestamp()
                os.utime(packed, (last, last))


main()
