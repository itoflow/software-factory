## The bar for this review

Report each finding with:
- **Seen:** where it already happened (a log line, a row, a run, a user report), or "not seen".
- **Repro:** the steps or command that show it on the real path, and what they printed. A test that builds the bad state by hand is not a repro unless a user or a job can reach that state.
- **Reach:** which users or jobs hit it, and how often.
- **Verdict:** FIX (reproduced, or on a path real users reach and likely) or LIMIT (not seen and unlikely, test tooling, or a case nobody has hit). A LIMIT goes into the pull request as a stated limit, not as code.

For a FIX, propose the simplest change; removing code counts. Don't propose new mechanisms, settings or layers for a LIMIT. Check whether the problem is already fixed on the base branch before reporting it.

A path real users reach is not test tooling: fix those, and don't shrink the scope to dodge a real finding.
