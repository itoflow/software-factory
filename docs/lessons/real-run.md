# Lesson: real-data proof on every product change

### Local testing was waived too lightly

**What happened.** A pull request added a new data source to a calculation, and its walk ran on a fallback instead because "the local setup has no live data". A regex check that looked for weak-proof excuses missed it: across 150 pull request descriptions, 16 blamed the local setup in different words and the check saw none. Fetching the missing data from its public source and running the real path took one script and sixteen seconds.

**Rule.** Every pull request that changes production code names, in one line, where the thing its title promises ran on real data:

```text
Real run: <where, on which real data>, <what was run>, <what came out>
```

Data that the local setup lacks is a gap to load, fetch from its public source, or run on staging — never a reason to skip proof. An author cannot waive themselves; only a configured clearer (the Router by default) can, with a bus message that names the pull request:

```text
Real run: none, cleared by router #42
```

**Check.** `factory ship ready` with `ships.real_run = true` (`factory/realrun.py`) prints the `Real run:` line beside the pull request summary so whoever takes the merge ask reads it next to the title. It blocks a pull request touching production code (using `size.kind`; tests, docs, generated files and migrations alone need none) when the line is missing, too short, or says `none` without a bus message from an allowed clearer naming `#PR`.

## How to switch it on

In `~/.factory/factory.toml`:

```toml
[ships]
real_run = true
# Optional: extra bus names that may clear 'Real run: none' (defaults to [router.name]).
# real_run_clearers = ["router", "architect"]
```

Then run `factory ship ready <PR>` before every merge ask. If you also use `ships.description`, the `Real run:` line can sit inside `<details><summary>For the checks</summary>`.
