# Design

## Problem

Given one scent, print every event of its trail, including events the scent never appears on. Logs may
be gigabytes in mixed formats, and many identifiers sit on every line. The hard part is deciding which
identifiers to follow, and showing the user what was not followed.

## Shape

| Module | Owns |
|---|---|
| `pivot` | what an identifier is, its boundaries, and which are worth following |
| `stamp` | timestamp formats and zones |
| `logs` | files, chunks, line numbers, and which lines form one event |
| `trail` | hops and the hub rule |
| `report` | text and JSON output |

`trail.track(Query) -> Trail` is the only entry point.

**Frontier rescan.** Each hop is one sequential pass over the files that searches for every pivot found
by the previous hop. H hops cost at most H+1 passes. Memory follows the trail, not the logs.

**Pivot equality is the join.** `Value` identifies itself, so its key is ignored. `Keyed` needs its key,
reduced to a stem. Search engines only propose offsets; `Hunt.next` decides boundaries and keys with the
same code that extracts tokens. A property test holds the two together.

**Hub rule.** A new pivot is judged after the pass that searches for it, so the verdict does not depend
on file order. It is refused when it is on more than 200 lines, or appears beside more than 3 rivals of
the family that led to it. The second test does not depend on log size, so it works on a 30-line file.
Keys such as `trace` skip it, because joining many requests is their purpose.

**Nothing is dropped silently.** Reports match on `Fate` without a catch-all, so a new outcome does not
compile until both formats show it.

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
- **Running `bgrep`.** It finds matching lines. hound needs events, identity and counts per pivot. It reuses
  the `regex` and `walk` packages under it instead.

## Open

- The limits 200 and 3 are reasoned and have not been tuned on production logs.
- `--follow`: tail with the settled pivots as a fixed `Hunt`; new pivots apply forward only.
- `.gz`: `sweep_file` only reads forward, so a decompressor fits there.
