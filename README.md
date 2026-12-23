# hound

Follows an identifier through log files and prints one timeline. When a line that carries your
identifier also carries another one, hound follows that one too.

```
$ hound track req_8f2a ./logs
12:04:01.000  nginx.log:1   10.0.0.9 - - [23/Dec/2026:12:04:01 +0000] "POST /checkout" 200 req=req_8f2a
12:04:01.340  worker.log:1  2026-12-23 12:04:01,340 job=991 created by req_8f2a
12:04:02.500  api.json:1    {"time":"2026-12-23T12:04:02.5Z","job_id":991,"msg":"retry"}  (via job=991)
12:04:03.902  worker.log:3  2026-12-23 12:04:03,902 job=991 FAILED: timeout  (via job=991)
                  at Worker.run

trail:         req_8f2a -> job=991
ignored keys:  ip, msg
read as +00:00: worker.log
```

Written in [Blood](https://blood-lang.org) 0.0.19, which is pre-alpha. Runs on Windows and Linux x86-64
(a CPU with AVX2).

## Use

```
hound track job=991 api.log worker.log          # also finds "job_id":991, jobId="991" and job 991
hound track req_8f2a ./logs --hops 0            # search only, no hops (default: 2)
hound track req_8f2a ./logs --through user=42   # follow something hound would refuse
hound track req_8f2a ./logs --since 2h           # or 90m, 3d, 2026-12-23, 2026-12-23T12:04; also --until
hound track req_8f2a ./logs --zone -03:00       # for times without a zone, and for display
hound track req_8f2a ./logs --json              # one JSON object per line, times in UTC
```

Exit status: 0 found, 1 nothing found, 2 an input could not be read or an argument is wrong.

## What it follows

- **Followed:** UUIDs, long hex, prefixed ids (`req_8f2a`), e-mails, and `key=value` pairs whose value
  has a digit.
- **Not followed, listed as `ignored keys`:** words, durations, and keys that name a place or a
  quantity (`host`, `client_ip`, `status_code`, `duration_ms`).
- **Not followed, listed as `mentioned`:** ids written as prose, such as `job 991`.
- **Refused as shared:** an identifier on more than 200 lines, or seen beside more than 3 other
  identifiers of the kind that led to it. `user=42` appearing with many `req` is the usual case.
  `trace` and `correlation` ids are exempt from the second rule.

Everything not followed is printed with its reason. Unstamped lines belong to the event above them.

`--since` and `--until` act as if the rest of the log did not exist. Files last written before `--since`
are not even opened, and an identifier too common over a month may be worth following within an hour.

## What it reads

Plain text, UTF-16 with a byte order mark (what `>` writes in Windows PowerShell 5.1) and gzip, so rotated `.gz` logs are
searched with the live one. Times: ISO 8601, access logs, JSON `time`/`ts` fields, and syslog
(`Dec 23 12:04:01`), whose missing year is taken from the file's modification date.

Docker's `json-file` logs are printed as the program wrote them, and a stack trace that Docker split into
one record per line is one event again. `--json` keeps the original text.

## Limits

- Binary files, including `.zst`, `.xz` and archives such as `.tar.gz`, are skipped with a note.
- Each hop unpacks every `.gz` again. They are unpacked in parallel; `BLOOD_THREADS` caps the workers.
- A copy that lost its modification date can give syslog lines the wrong year, or hide a file from `--since`.
- A scent that is itself a hub keeps all its lines in memory to sort them: 3.2 million matching lines
  (385 MiB) took 1.4 GB and 7 s.
- An event shows at most 16 KiB of text.
- `req=17` and `request_id=17` are different keys.

## Build

The compiler has no Windows release yet, so it runs in Linux or WSL and cross-compiles. It needs
Blood 0.0.19 and Clang 16+ with `lld-link`, plus the MSVC and Windows SDK libraries named in `LIB`.

```
sh scripts/blood.sh test
sh scripts/blood.sh check
sh scripts/blood.sh build     # dist/hound and dist/hound.exe
sh scripts/blood.sh verify    # all of the above plus lint, in parallel
```

The script reads `~/.local/blood-env` if it exists; set `PATH`, `BLOOD_CC` and `LIB` there.

Design and rejected alternatives: [docs/design.md](docs/design.md).
