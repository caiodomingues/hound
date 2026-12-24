# Design

## Problem

Given one scent, print every event of its trail, including events the scent never appears on. Logs may
be gigabytes in mixed formats, and many identifiers sit on every line. The hard part is deciding which
identifiers to follow, and showing the user what was not followed.

## Shape

| Module | Owns |
|---|---|
| `pivot` | what an identifier is, its boundaries, and which are worth following |
| `skip` | search for many long needles at once |
| `stamp` | timestamp formats and zones |
| `source` | how a file is stored: plain, gzip or UTF-16 |
| `remote` | logs of containers and other machines, copied to be read as files |
| `logs` | files, chunks, line numbers, and which lines form one event |
| `trail` | hops and the hub rule |
| `recall` | the text of events that were only noted, read again for printing |
| `report` | text and JSON output |
| `tail` | one growing file: rotation, line numbers and which events are complete |
| `live` | the trail over files that grow |
| `feed` | makes the copies of remote logs grow |

`trail.track(Query) -> Trail` does a whole run. `live.Live.new` takes over from there, and `Live.turn` does one
step: it never waits, so tests drive it without time.

**Frontier rescan.** Each hop is one sequential pass over the files that searches for every pivot found
by the previous hop. H hops cost at most H+1 passes. Memory follows the trail, not the logs.

**Pivot equality is the join.** `Value` identifies itself, so its key is ignored. `Keyed` needs its key,
reduced to a stem. Search engines only propose offsets; `Hunt.next` decides boundaries and keys with the
same code that extracts tokens. A property test holds the two together.

**Long ids stand alone.** `_`, `-` and `.` hold a token together, since `req_8f2a_3` is not `req_8f2a`. But
programs also glue whole ids into one key, `<instance>_<message>_4`. An id too long to repeat by chance (a UUID, or
16 letters and digits) is therefore whole unless a letter or digit touches it, and such a token gives the ids in
it instead of itself. Those touching a dot are found but not hopped to: they are mostly hashes in asset names. On
real logs this found 1,147 lines of 34 message and instance ids that were missed before.

**A wide trail skips.** A hop may search for 256 pivots. SIMD takes 64, and Aho-Corasick beyond that reads
byte by byte. Ids are long, so `skip` looks at the end of a window as long as the shortest needle and mostly
moves on by that length: 200 UUIDs in 668 MB took 0.8 s of processor time instead of 7.8. One short needle
would shrink the window for all, so short ones are searched for apart, in strides of 4 KB.

**Hub rule.** A new pivot is judged after the pass that searches for it, so the verdict does not depend
on file order. It is refused when it is on more than 200 lines, or appears beside more than 3 rivals of
the family that led to it. The second test does not depend on log size, so it works on a 30-line file.
Keys such as `trace` skip it, because joining many requests is their purpose.

**The family that led to a pivot is not enough.** A tag leads to the admin who set it, who is beside few tags but
hundreds of requests, and 4 lines became 296. So a pivot is also judged by the other families on the line it was
found on, with a limit of 50. That limit is a compromise: over three days of real logs the median user made 194
requests, the median work order got 72 and the median quote 10. Only ids that identify themselves count, because
`seq=1041` is new on every line, as are `span` and `event` ids.

A pivot past the line limit is refused whatever its exact count, so the sweep drops it from the search
at once. Without that, one `status=200` makes every line a candidate for the rest of the pass.

**Large files are cut into parts of about 4 MB.** Workers take them in file order, and each `.gz` whole.
A cut is only made at a line with a time, since an event starts there whatever came before it; both
neighbours find the cut by reading the same bytes. Where 32 KB have no such line there is no cut, and the
part before goes on. So a file without any times is read by one worker.

**Files are read, not mapped.** Most of a pass over cached files is the kernel copying them: of 50 ms for
306 MB on one thread, reading took 37, searching 7 and counting lines 5. Mapping would save part of that, but
`copytruncate` rotation may shorten a log at any time, and a mapped read past the new end kills the process.

**Slow disks get one reader.** Several workers reading one hard disk make it seek:
four got 70 MB/s where one got 125. The sweep times a read
from the middle of the largest plain file. Below 250 MB/s it leaves files whole and lets one worker read at a
time; the speed of each job after that decides for the next one. Faster files, cached ones above
all, are read by all workers.

**Plain files are asked first.** Unpacking a `.gz` costs far more than reading a plain file, and holding on to
the unpacked text costs about as much again, since every new page of memory has to be filled. So the trail is
first followed through the plain files alone. All it searched for there goes into a single pass over the packed
files, and the real trail then runs on what both passes found. The packed files are read again only for a
pivot that they alone revealed. The guess never shows in the report: a pivot it asked for in vain is unused.

**Only unpacked text is kept between passes.** And only when the scent is not in the plain files, so that more
passes are likely. Up to 256 MB, and only whole files, with room set aside from the
length in the gzip trailer. Plain files are not kept: copying them from the page cache again is cheaper than
filling new memory once.

**A flooding scent is noted, not kept.** The trail ends at a scent on more than 200 lines, so nothing but the
report needs the text of its events. Each is kept as 40 bytes (time, place, length and a hash), sorted, and read
again in batches of up to 16 MB, by file and offset within a batch. Packed and UTF-16 files can only be read from
their start, so they keep their place between batches. The hash tells when a file was replaced in between. On 3.2
million lines this took 150 MB in place of 1.4 GB (`.gz`: 197 MB in place of 1.6 GB), with the same output.

**A window is a smaller log.** Lines outside `--since`/`--until` are not counted either, so the hub rule
judges what the user asked about. Lines without a time stay in: nothing says they are outside.

**Docker is unwrapped late.** Search and tokens work on the raw bytes, because a hunt must find every token
where it was seen. Only the text report shows the decoded message.

**Nothing is dropped silently.** Reports match on `Fate` without a catch-all, so a new outcome does not
compile until both formats show it.

**Following goes on from a finished run.** Each turn treats what was added to all files as one small log: known
pivots are searched for first, then what they lead to, hop by hop, in the recent text of every file. Only the
recent text, because a pass over the whole logs for each new id would never catch up on a busy server.

- **The verdict can come late.** A finished log is judged with every line in view. Here a hub looks like an
  ordinary id until enough of it was seen, so it is dropped later, with whatever only it led to (`Fate.Cut`).
- **A shorter way counts.** Breadth first finds the shortest way to each pivot. Live, the longer one may come
  first and end at the hop limit, so a pivot met nearer to the scent is judged again. Without that, one trail
  on real logs lost 93 of its 465 lines.
- **Files are known by their number, not their name.** That tells a renamed log from a new one. One
  that rotation moved out of the given paths is looked for in the same directory, for its last lines.

It was checked by feeding logs in random pieces to a followed directory and comparing with a plain run on the
result.

**Remote logs are copied, then searched.** A trail takes several passes, and the hub rule needs counts over all
files, so searching on the other side would mean installing hound there or several rounds of `grep` that decide
boundaries differently. Copying needs `sh`, `find`, `tar` and `gzip`. `gzip -1` there took half the time of `ssh -C`.

**One connection per machine.** `ufw limit` blocks the sixth connection in 30 seconds, and four containers copied one
by one ran into it. So one script writes all parts into one stream, each after a line with a mark made up for the
run, which no log can hold. The same mark on standard error tells whose complaints follow. `docker` over an SSH
context opens a connection per command, so such a context is asked over hound's own.

**`docker logs --timestamps` is a format of its own.** Its lines look like any log with an ISO time, but Docker stamps
each line of a stack trace. Only the source tells the two apart, so the file carries the fact and nothing is guessed.

**Remote logs are followed by asking, not by listening.** `live` only sees files that grow, and `feed` makes them
grow: it asks each machine what is new, and takes an answer only when it is whole, so a lost connection costs
nothing but time. `docker logs --follow` per container would be quicker to tell, but several writers on one
connection must be kept from cutting into each other's lines, which no tool found everywhere does well. A shell
on the other side reads the questions and ends with its input, so nothing is left running there.

- **What goes back into that shell** is numbers, and container names that need no quoting. File names are only
  ever printed by it.
- **Containers are asked for by line count and time.** `--tail` makes Docker read from the end of its file. With
  `--since` alone it reads from the start, and never gets past a damaged record.
- **The last second is asked for again** and compared line by line with what is known, because Docker mixes the two
  outputs of a container slightly out of order.
- **Files are matched by inode**, so the copies are renamed as the originals are, and `tail` sees a rotation.

**What follows a damaged record is found by counting.** `docker logs` stops at the first damaged record and ends
well, but `--tail N` finds its place from the end of the file. If N reaches back over the damage, Docker prints
only the M lines before it, so `--tail N-M` starts at the damage and a little less starts after it. hound grows N
until it gets there, and does the same again for each later one.

- **A sound log costs one more question,** its last line. The search begins only if the copy does not reach it.
- **The gap is told by its times,** not as a failure: all that Docker can read was read.
- **N counts from an end that moves.** In a log that is written while it is searched, a few lines next to the
  damage may be left out. The times told include them.
- **On another machine the search runs there,** in the same shell script, so that only the lines wanted are sent.

## Synthesis decision

Two designs were sketched independently and scored by a separate reviewer: this one, and a one-pass
index from identifier hashes to events. The rescan was the base by both readings.

- **Taken from the index design:** prose pairs reported as mentions, nested `"job":{"id":991}`, naming the
  files whose zone was assumed.
- **Changed after review:** exemption for tracing keys, no minimum size for numeric ids, output written
  incrementally, events without a time listed last.
- **Changed while building:** place-like keys (`host`, `pod`) and IP addresses are never followed on their
  own, because in a small log neither limit catches them.

## Alternatives rejected

- **One-pass index.** Exact counts up front and cheap deep hops, but the index grows with the logs. By its
  own estimate a 5 GB log exceeds its 1 GiB budget and needs rereads anyway.
- **Hub limit as a share of events.** It follows a user with 40 events in a 1,000-event log, and refuses a
  real job in a 40-line one.
- **Guessing the next hops.** Following the trail first through the lines written within a minute of the scent,
  then asking for all it met in one pass, halved a seven-hop trail in made-up logs. On real ones the total got
  no better, because trails widen or go on for longer, and a wrong guess cost up to 40% more processor time.
- **Running `bgrep`.** It finds matching lines. hound needs events, identity and counts per pivot. It reuses
  the `regex` and `walk` packages under it instead.

## Open

- The limit of 50 depends on the length of the log: a busy work order is refused over a week and followed
  within an hour.
- The limits 200 and 3 held up on 730 MB of logs from two small production servers: they refused users
  and content shared by many requests. Larger systems are untested.
