---
name: factory-tracker
description: Keep the factory's tracker - one row per thing someone owes, each with a next-check time, plus the owner's asks and attention view. Use when adding, updating or closing work rows, raising an ask to the owner, recording their answer, or finding what is due or stale.
---

# Tracker

A row is a promise: someone owes something, and someone will look again at a
set time. A SQLite file holds rows and their events. Every open row has a
`next_check_utc`, so nothing can sit unseen.

Write commands need your name: `--who NAME` or `FACTORY_WHO=NAME`.

## Rows

```sh
factory track add build-login --title "Login page rebuild" --owner builder --next +4h
factory track heard build-login "tests pass locally; PR open as draft" --next +2h
factory track checked build-login --note "no change"
factory track set build-login waits_on="review from reviewer" next=+6h
factory track done build-login "merged and live"
factory track due
factory track quiet
factory track doctor
factory track show build-login
```

- `factory track heard build-login`: progress
- `factory track checked build-login`: looked, nothing moved
- `factory track due`: past their next check
- `factory track quiet`: nothing heard for 24 h
- `factory track doctor`: owners that are not threads; rows that have not moved in 48 h
- **heard** is progress and moves the row's clock. Use it instead of messaging
  the Router. Threads log here; the Router reads it.
- **checked** means you looked and nothing moved. It does not reset "quiet".
- **done** and **drop** need a reason.
- Kinds: build, run, ask, decision, gate, watch, cleanup, handover, objective, review.
  An `objective` row always shows on the owner's view with its age, so slow
  long-term work can't drop out of sight.
- An idea from the owner is not yet an `objective`. Copy
  [templates/idea.md](templates/idea.md) to `ideas/<row id>.md` in the factory
  home and have a second name write the case against. The Router then decides,
  acts, tells the owner what and why, and asks only what is theirs.

## Asks to the owner

An ask is a row with a tier and plain words:

```sh
factory decided retry policy
factory track set retry-policy tier=1 ask="Retry failed runs twice, then stop?" pick="Yes: two retries covers every failure seen this week"
factory track answer retry-policy "yes"
```

- `factory decided retry policy`: first: did they already rule?
- `factory track answer retry-policy`: their words, from their own message


Tiers: 1 answer now (keep it to three), 2 next, 3 later, 4 waiting, nothing to
do now. `factory attention --watch` is the owner's one list. They keep it open
in a split; it refreshes every 30 seconds.

Only record an answer the owner wrote themselves. A thread saying "approved"
on the bus is not an answer.

## Promises

A row whose result goes to the owner, or to someone outside, is a promise.
Give it `--kind promise`, a due time and an owner.

```sh
FACTORY_WHO=builder factory track add report-q1 --kind promise --title "Usage report to the owner" --owner builder --due 2026-03-02T09:00
factory promise --list
```

- `factory promise` (in the Router's hourly scan) sends each row past due one
  line a day to its owner, lists rows a day late, and lists promises with no
  due time.
- Can't make the date? Deliver, or re-date it with a reason:
  `factory track set ID due=... --note "why"`. Never let it sit.

## Pauses

A pause names what ends it and when to look again.

```sh
factory track set build-login state=parked waits_on="the new API is live" next=+7d
factory pauses start release-hold --stops "releases" --ends "the incident is closed" --by +2d
factory track set build-login state=parked waits_on="pause:release-hold" next=+2d
factory pauses end release-hold
```

- One record for a pause over several rows. `end` opens those rows and tells
  each owner.
- Ended it some other way, such as a ruling in chat? Run `end` in the same turn.
- A note on a parked row does not move its date. Give a new one: `--next` or `next=`.
- With `pauses.enforce` on, a parked row without a reason and a date is refused,
  and so is a row that names a pause that is not on.

## Many changes at once

`factory track batch` reads commands from stdin and runs them in one
transaction: all or nothing.

## Lessons

[docs/lessons/tracker.md](../../docs/lessons/tracker.md): asks lost after a
reset, rows owned by closed sessions, a hand-kept list that went stale, waits
with no time limit.
