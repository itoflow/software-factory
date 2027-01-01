# Lesson: an outside read before a merge

### Self-cleared changes slipped past review

**What happened.** A large pull request passed its checks on a body line written by its author citing an earlier review of an older version, while changing behaviour that past pull requests had put there for a reason. Adding a fresh read of the exact diff by a model from another lab caught real problems immediately: in three days it read 60 pull requests and held 25, and 14 of those were repaired and passed.

**Rule.** Before a pull request that changes behaviour goes to the owner for merging, a model from a different family than the builder's reads the exact diff and answers three questions ([outside-read.md](../../factory/templates/outside-read.md)):

1. **Why was it so?** For every altered or removed behaviour, which earlier commit put it there and can that fault return?
2. **Is it the smallest that does the job?** What could be deleted or made smaller?
3. **Does the real run show what the title promises?**

No line in the pull request body or bus can waive this check or pick the builder's lab. The builder's family comes only from the owner-controlled `ships.builders` map in `factory.toml` (tracker rows, ship rows, bus messages and branch names are never used, and a `Built by:` line in the description is informational only). The builder's own family is never picked as the reader. A `PASS` requires answer text before each of the three `FINE` dispositions and a standalone `PASS` on the last line; a reader that cannot start, exits without writing `last.md`, or writes an incomplete or contradictory verdict reports `not read`, never `pass`. A verdict is good for exactly what was read: one head commit, its merge base, the title and the description. Any push, a merge of the base branch included, and any edit of the description need a fresh read. Only the newest read counts, so nobody gets back to a `PASS` behind a later `HOLD`. Rules for when an older `PASS` may stay look cheap, but each one we tried let a change through. One gap stays on purpose: when the base branch moves on and the pull request does not, the verdict stays, although the base may have changed what the proof shows; binding to the newest base would end every open read at each merge. Whether a pull request needs a read comes from the no-renames git diff, not the code host's file list. Only non-passing attempts count towards the limit of three.

**Check.** `factory ship ready` with `ships.outside_read = true` (`factory/outsideread.py`) launches the read via `factory run` once nothing else blocks, prints `OUTSIDE READ PASS` or `OUTSIDE READ HOLD` with the three answers, and blocks merge asks (including in `factory ship gate` and `factory ship unasked`) until a valid `PASS` exists for the current change.

## How to switch it on

It needs an authenticated GitHub CLI (`gh`), `ships.repo` pointed at your product checkout (default `.`), a configured reader in `[runs.kinds]` from a family other than the builder's (mapped in `[spec_review.families]`), and the builder's family recorded for each pull request in `builders = { "<PR>" = "<family>" }` under `[ships]` in `factory.toml`.

In `~/.factory/factory.toml`:

```toml
[ships]
repo = "."
outside_read = true
# optional: roles from [roles] or kinds from [runs.kinds], tried in order (default: all [runs.kinds])
# outside_read_readers = ["cross-reviewer", "cross-reviewer-codex"]
# per-PR builder family, mapped via [spec_review.families]
# builders = { "42" = "claude" }
```

Then run `factory ship ready <PR>` before every merge ask. The first run starts the outside read in its own tmux window and exits 1; run `factory ship ready <PR>` again once its `last.md` lands (use `--reread` to retry after a failed read).
