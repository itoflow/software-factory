# Lessons

Most rules in this factory exist because something broke. Each page below
lists, for one part: what happened, the rule that came out of it, and the
check that now enforces it.

A rule with "Check: prompt rule" is held only by agents reading it. Those are
the ones most likely to lapse again. When one does, turn it into a check
(a refusal in a script, a cron job, a hook, a CI rule) and update the page.

| Part | Page |
| --- | --- |
| Tracker, asks and the Router | [tracker.md](tracker.md) |
| Bus | [bus.md](bus.md) |
| Threads, tmux and panes | [threads.md](threads.md) |
| Runs on other models | [runs.md](runs.md) |
| Sweeps and watchers | [sweeps.md](sweeps.md) |
| Briefs and specs | [briefs.md](briefs.md) |
| Memory | [memory.md](memory.md) |
| The owner | [owner-mode.md](owner-mode.md) |
| Models and cost | [models-and-cost.md](models-and-cost.md) |
| Review, CI and shipping | [review-and-ship.md](review-and-ship.md) |
| Real-data proof | [real-run.md](real-run.md) |
| Outside read before a merge | [outside-read.md](outside-read.md) |
| Reading the real product | [fresh-reader.md](fresh-reader.md) |
| Safety and secrets | [safety.md](safety.md) |

These came from the corrections we recorded while running the factory
daily. Duplicates are merged; rulings about the product itself are left out.
