# Lesson: real-data proof on every product change

### Local testing was waived too lightly

**What happened.** A pull request added a new data source to a calculation, and its walk ran on a fallback instead because "the local setup has no live data". A regex check that looked for weak-proof excuses missed it, along with earlier pull requests that blamed the local setup in different words. Fetching the missing data from its public source and running the real path took a short script.

**Rule.** Every pull request that changes production code names, in one line, where the thing its title promises ran on real data:

```text
Real run: <where, on which real data>, <what was run>, <what came out>
```

Data that the local setup lacks is a gap to load, fetch from its public source, or run on staging — never a reason to skip proof. No author or agent can waive this automatically; any exception is a person's decision in the review.

**Check.** `factory ship ready` with `ships.real_run = true` (`factory/realrun.py`) prints the pull request's title beside its `Real run:` line, and `factory ship unasked --notify` puts the claim beside the title on automatic merge asks, so whoever decides on the merge judges whether the run supports the title. It blocks a pull request touching production code (using `size.kind`, excluding `ships.local_paths`, tests, docs, generated files and migrations alone) when the line is missing, still the empty template, or a self-exemption such as `none`, `n/a`, `skipped` or `cleared by`.

## How to switch it on

It needs an authenticated GitHub CLI (`gh`) and `ships.repo` pointed at your product checkout (default `.`).

In `~/.factory/factory.toml`:

```toml
[ships]
real_run = true
```

Then run `factory ship ready <PR>` before every merge ask. If you also use `ships.description`, the `Real run:` line can sit inside `<details><summary>For the checks</summary>`.
