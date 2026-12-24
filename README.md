# hound

Follows an identifier through log files and prints one timeline. When a line that carries your
identifier also carries another one, hound follows that one too.

```
$ hound track req_7f3a9c21 examples/shop
12:04:01.000  nginx.log:152    203.0.113.190 - - [23/Dec/2026:12:04:01 +0000] "POST /checkout HTTP/1.1" 202 4134 req=req_7f3a9c21
12:04:01.012  api.log:152      {"level":"info","msg":"request","requestId":"req_7f3a9c21","method":"POST","path":"/checkout","statusCode":202,"durationMs":34,"userId":1017,"orderId":"ord_58213377"}
12:04:01.340  worker.log:61    2026-12-23 12:04:01,340 INFO  job=99127640 started for order=ord_58213377  (via ord_58213377)
12:04:01.410  payments.log:31  ts=2026-12-23T12:04:01.410Z level=info payment=pay_4c1e77ab02 order=ord_58213377 amount=129.00 status=pending  (via ord_58213377)
12:04:31.420  payments.log:32  ts=2026-12-23T12:04:31.420Z level=error payment=pay_4c1e77ab02 msg="gateway did not answer" status=timeout  (via pay_4c1e77ab02)
12:04:31.430  worker.log:62    2026-12-23 12:04:31,430 ERROR job=99127640 failed: PaymentTimeout  (via job=99127640)
                  at Gateway.capture (gateway.js:88:13)
                  at Checkout.run (checkout.js:41:7)
12:04:31.500  api.log:153      OrderAbandoned: ord_58213377 was not paid  (via ord_58213377)
                  at Orders.expire (orders.js:120:11)
                  at Timer.tick (timer.js:9:3)

trail:         req_7f3a9c21 -> ord_58213377 -> pay_4c1e77ab02
               req_7f3a9c21 -> ord_58213377 -> job=99127640
not followed:  user=1017 (shared with 12 other req; 13 lines)
mentioned:     orders_js=120
ignored keys:  amount, duration_ms, ip, level, log, method, msg, status, status_code, stream
read as +00:00: worker.log
```

The request led to an order, the order to a payment and a job, and the job's failure turned up in a file
that never mentions the request. The logs in [`examples/shop`](examples/shop) are made up, so you can run
this yourself.

Written in [Blood](https://blood-lang.org) 0.0.22, which is pre-alpha. Runs on Windows and Linux x86-64
(a CPU with AVX2).

## Download

[Releases](https://github.com/caiodomingues/hound/releases) have a binary for each. The Linux one needs
glibc 2.34 or newer (Ubuntu 22.04, Debian 12). The Windows one is not signed, so SmartScreen may warn.

## Use

```
hound track job=991 api.log worker.log          # also finds "job_id":991, jobId="991" and job 991
hound track req_8f2a ./logs --hops 0            # search only, no hops (default: 2)
hound track req_8f2a ./logs --through user=42   # follow something hound would refuse
hound track req_8f2a ./logs --since 2h           # or 90m, 3d, 2026-12-23, 2026-12-23T12:04; also --until
hound track req_8f2a ./logs --zone -03:00       # for times without a zone, and for display
hound track req_8f2a ./logs --follow            # then keep reading what is added, until Ctrl+C
hound track req_8f2a ./logs --json              # one JSON object per line, times in UTC
hound track req_8f2a docker:api docker:worker   # containers; docker: alone is all of them
hound track req_8f2a ssh://web1/var/log ssh://web1/docker:api ./logs   # other machines, in one timeline
hound track req_8f2a ssh://web1/docker: --follow   # live
```

Exit status: 0 found, 1 nothing found, 2 an input could not be read or an argument is wrong.

## What it follows

- **Followed:** UUIDs, long hex, prefixed ids (`req_8f2a`), e-mails, and `key=value` pairs whose value
  has a digit. In syslog, `sshd[2763526]:` counts as `sshd=2763526`.
- **Glued ids:** a UUID, or 16 or more letters and digits, is also found inside `chat_<uuid>_4`, `<uuid>.jpg` or a
  `traceparent`. A shorter id is not: `req_8f2a_3` is not `req_8f2a`.
- **Not followed, listed as `ignored keys`:** words, durations, and keys that name a place or a
  quantity (`host`, `client_ip`, `status_code`, `duration_ms`).
- **Not followed, listed as `mentioned`:** ids written as prose, such as `job 991`.
- **Refused as shared:** an identifier on more than 200 lines, or seen beside more than 3 other
  identifiers of the kind that led to it. `user=42` appearing with many `req` is the usual case.
  So is one seen with more than 50 ids of another kind that was on the line it was found on: the user who set a
  tag also made hundreds of other requests. `trace` and `correlation` ids are exempt from both.

Everything not followed is printed with its reason. Unstamped lines belong to the event above them.

`--since` and `--until` act as if the rest of the log did not exist. Files last written before `--since`
are not even opened, and an identifier too common over a month may be worth following within an hour.

## Following live logs

`--follow` prints the report so far, then reads what is added to the files and goes on with the trail. New
identifiers are followed as they show up, and each one is introduced once:

```
trail:         req_7f3a9c21 -> ord_58213377 -> pay_4c1e77ab02
12:04:01.410  payments.log:31  ts=2026-12-23T12:04:01.410Z level=info payment=pay_4c1e77ab02 order=ord_58213377 ...
```

- **Delay:** the files are read four times a second. The last event of a file waits for one quiet turn, so that
  a stack trace comes out whole. A line without a line break yet is not printed.
- **Lines written out of order:** a new identifier is also searched for in the last 1 MB of every file (less with
  more than 64 files), so a worker that logs before the request that started it is not missed. Those events are
  printed late, with their own time.
- **Shared identifiers:** what a finished log would show at once takes a few lines to find out here. Until
  `user=42` has been seen with 4 requests it is followed; then hound says that it gave up on it, and on what
  only it had led to.
- **Rotation:** renamed files are read to their end, emptied ones from the start, and new files in a directory
  are picked up. Files are only open while they are read, and
  on Windows even an open one can be renamed. `app.log.1` turning up beside
  `app.log` as a new file counts as a copy and is not read, which is said once.

It does not go with `--until`, and `.gz` files are only part of the first report.

## Docker and other machines

| Source | Reads |
| --- | --- |
| `docker:api` | the log of the container `api`, whatever Docker stores it as |
| `docker:` | the logs of all containers, stopped ones too |
| `ssh://host/var/log` | a file or directory on another machine; `ssh://user@host:2222/path` works too |
| `ssh://host/docker:api`, `ssh://host/docker:` | containers there |

hound copies the logs into a private temporary folder, searches them like any other file and deletes the copy.
On the other machine it only runs commands that read, and nothing has to be installed there. Use `--since`
when the logs are large: older files are not copied, and Docker sends only the lines from then on. Two days of
logs copied in seconds; a whole `/var/log` of 324 MB took 12.

- **Login:** hound uses your `ssh` and its configuration, and never asks for a password, so the host needs a key.
- **One connection per machine:** firewalls such as `ufw limit` block an address after a few in a row. When your
  `docker` command itself talks to a machine over SSH, `docker:api` goes over that same connection.
- **Left out of directories:** systemd journals (`*.journal`) and login records (`wtmp`, `btmp`, `lastlog`).
- **What fails is said**, such as a file you may not read. The rest is still searched, and the exit status is 2.
- **Docker may stop early:** it reads its file up to the first damaged record, such as a crash leaves behind, and reports
  no error. hound compares the end with the last line the container wrote and says when the log is incomplete.
- **`--follow` works here too**, in one timeline with local files. hound asks each machine again every 2 seconds,
  or less often where answering takes longer, so that it costs a server at most about 5% of one processor. New
  files, rotation and containers that start later are picked up. A lost connection is tried again every 30
  seconds and goes on where it was.

A local file that is really called `docker:api` is `./docker:api`.

## What it reads

Plain text, UTF-16 with a byte order mark (what `>` writes in Windows PowerShell 5.1) and gzip, so rotated `.gz` logs are
searched with the live one. Times: ISO 8601, access logs, JSON `time`/`ts` fields, and syslog
(`Dec 23 12:04:01`), whose missing year is taken from the file's modification date.

Docker's `json-file` logs are printed as the program wrote them, and a stack trace that Docker split into
one record per line is one event again. `--json` keeps the original text.

## Benchmarks

306 MB of made-up logs in four files, plus the day before in 34 MB of `.gz`:

| Task | hound | ripgrep 13.0.0 | GNU grep 3.7 |
| --- | --- | --- | --- |
| Find one id, plain files | 0.03 s (`--hops 0`) | 0.04 s | 0.19 s |
| Whole trail, plain files | 0.09 s | 0.09 s | 0.70 s |
| Whole trail, plain and `.gz` | **0.38 s** | 1.85 s (`-z`) | |
| Same, `--since 2026-12-23` | 0.09 s | | |

For the whole trail, `rg` and `grep` were given all four ids and searched once. hound was given the first
one, found the others in one pass per hop, and sorted the lines by time. `--since` left the `.gz` files
closed. On plain files hound and `rg` are about even: which one leads changes between sessions.

`rg` is still faster at a whole trail in plain files when:

- hound has one thread (`BLOOD_THREADS=1`, `rg -j 1`): 0.22 s against 0.14 s, for three passes against one.
- the logs are small or the trail is long. On 30 MB the two-hop shapes took hound 8 to 13 ms and `rg` 6 to
  9 ms; the seven-hop one took 22 ms against 11 ms.

With `.gz` files hound was ahead on all six shapes below.

Best of 10 runs with the files in the page cache, on a Ryzen 7 5700X3D under WSL 2 with 4 CPUs. The
machine was in use, and on a quiet one both tools took about half as long on plain files. To repeat it on
Linux:

```
python3 scripts/make_logs.py /tmp/shop --requests 800000     # takes a few minutes
python3 scripts/bench.py dist/hound /tmp/shop
```

`make_logs.py` also makes other shapes (`many-files`, `long-lines`, `dense`, `stack-traces`, `deep`) at four
scales, from 1 MB to 1 GB. `bench.py` makes the ones it is asked for in `~/.cache/hound-bench`, checks that
hound finds the whole trail, and can time two builds of hound against each other. `--help` lists the rest:

```
python3 scripts/make_logs.py /tmp/deep --shape deep --scale medium
python3 scripts/bench.py dist/hound --shape shop dense --scale small medium --markdown
python3 scripts/bench.py dist/hound --scale large --task trail --baseline old/hound
```

[`examples/deep`](examples/deep) is a small one to try: its trail is seven hops long, so the default of two
stops at the job and names what is `past --hops`. Add `--hops 7` to follow the parcel.

## Limits

- Binary files, including `.zst`, `.xz` and archives such as `.tar.gz`, are skipped with a note.
- An id found only in `.gz` files makes hound go over them more than once. It then keeps up to 256 MB of
  unpacked text in memory, and unpacks again what does not fit.
- With `--follow`, lines written and removed between two turns are lost, as rotation by copying can do to any
  reader. The trail may differ a little from that of a run afterwards, because the limits are applied to what
  was seen until then.
- `BLOOD_THREADS` caps the workers.
- A copy that lost its modification date can give syslog lines the wrong year, or hide a file from `--since`.
- A scent that is itself a hub takes about 40 bytes of memory per line, to sort them by time: 3.2 million lines
  (326 MiB) took 150 to 250 MB and 3 to 6 s. Their text is read from the files a second time, and if a file was
  replaced meanwhile, hound says so and exits with 2. A hub let in by `--through` still keeps its text in memory.
- An event shows at most 16 KiB of text.
- Copies of remote logs need room in the temporary folder (`TMPDIR` or `TEMP`), up to twice their size while they are
  unpacked. With `--follow` they grow until it ends. If hound is killed, the copy stays there until the next run
  that reads `docker:` or `ssh://`.
- With `--follow`, a container that writes more than 100,000 lines between two rounds loses some, which is said.
- `req=17` and `request_id=17` are different keys.
- Process ids are only unique on one machine, and get used again: `sshd=812` joins two machines' logs if both are
  given.

## Build

The scripts run in Linux or WSL and cross-compile the Windows binary. They need Blood 0.0.22 and Clang 16+
with `lld-link`, plus the MSVC and Windows SDK libraries named in `LIB`. Blood's own Windows compiler is
experimental, and only `check` has been tried on hound.

```
sh scripts/blood.sh test
sh scripts/blood.sh check
sh scripts/blood.sh build     # dist/hound and dist/hound.exe
sh scripts/blood.sh verify    # all of the above plus lint, in parallel
python scripts/release.py     # packs the binaries of the last build into dist/release
```

The script reads `~/.local/blood-env` if it exists; set `PATH`, `BLOOD_CC` and `LIB` there.

Design and rejected alternatives: [docs/design.md](docs/design.md).

## License

[MIT](LICENSE). The binaries also contain parts of Blood: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
