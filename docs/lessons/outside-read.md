# Lesson: an outside read before a merge

### Self-cleared changes slipped past review

**What happened.** A large pull request passed its checks on a body line written by its author citing an earlier review of an older version, while changing behaviour that past pull requests had put there for a reason. Adding a fresh read of the exact diff by a model from another lab caught real problems immediately: in three days it read 60 pull requests and held 25, and 14 of those were repaired and passed.

**Rule.** Before a pull request that changes behaviour goes to the owner for merging, a model from a different family than the builder's reads the exact diff and answers three questions ([outside-read.md](../../skills/factory-ships/templates/outside-read.md)):

1. **Why was it so?** For every altered or removed behaviour, which earlier commit put it there and can that fault return?
2. **Is it the smallest that does the job?** What could be deleted or made smaller?
3. **Does the real run show what the title promises?**

No line in the pull request body or bus can waive this check, and the builder's own family is never picked as the reader. A reader that cannot start, exits without writing `last.md`, or writes an unclear verdict reports `not read`, never `pass`. A `PASS` survives a base-branch merge, plain documentation edits, or purely additive tests, and falls on any change to judged files (code, migrations, snapshots, prompts, skills, templates) or any edit that deletes, alters, skips or short-circuits a test. Only non-passing attempts count towards the limit of three.

**Check.** `factory ship ready` with `ships.outside_read = true` (`factory/outsideread.py`) launches the read via `factory run` once nothing else blocks, prints `OUTSIDE READ PASS` or `OUTSIDE READ HOLD` with the three answers, and blocks merge asks (including in `factory ship gate` and `factory ship unasked`) until a valid `PASS` exists for the current code and intact tests.

## How to switch it on

It needs an authenticated GitHub CLI (`gh`), `ships.repo` pointed at your product checkout (default `.`), a configured reader in `[runs.kinds]` from a family other than the builder's (mapped in `[spec_review.families]`), and either a `Built by: <family>` line in the pull request description or the owning thread listed in `threads.tsv`.

In `~/.factory/factory.toml`:

```toml
[ships]
repo = "."
outside_read = true
# optional: roles from [roles] or kinds from [runs.kinds], tried in order (default: all [runs.kinds])
# outside_read_readers = ["cross-reviewer", "cross-reviewer-codex"]
```

Then run `factory ship ready <PR>` before every merge ask. The first run starts the outside read in its own tmux window and exits 1; run `factory ship ready <PR>` again once its `last.md` lands (use `--reread` to retry after a failed read).
