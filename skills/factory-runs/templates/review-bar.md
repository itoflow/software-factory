## The bar for this review

Report each finding with:
- **Seen:** where it already happened (a log line, a row, a run, a user report), or "not seen".
- **Repro:** the steps or command that show it on the real path, and what they printed. A test that builds the bad state by hand is not a repro unless a user or a job can reach that state.
- **Reach:** which users or jobs hit it, and how often.
- **Verdict:** FIX (reproduced, or on a path real users reach and likely) or LIMIT (not seen and unlikely, test tooling, or a case nobody has hit). A LIMIT goes into the pull request as a stated limit, not as code.

**Craft.** Also report, as a FIX, a real loss of craft in the change itself: code that copies a concept the repository already owns, a diff that grows where a smaller one would do, a clumsy screen or flow, filler prose. Name the smaller or reused version. Craft findings ask for less, never for new layers. Passing CI is not proof of quality.

For a FIX, propose the simplest change; removing code counts. Don't propose new mechanisms, settings or layers for a LIMIT. Check whether the problem is already fixed on the base branch before reporting it.

A path real users reach is not test tooling: fix those, and don't shrink the scope to dodge a real finding.

**Size.** Read the production line count first and name what could be deleted or collapsed to one owner. A new table, state machine or rule copied into two languages or services is a FIX. So are tests whose coverage another test already gives: the same case with new values, or the same behaviour through mocks and again through a database. Tests that prove different things stay, such as an example beside a property test, or exact-answer, edge-case and scaling tests. When the pull request carries a subtraction-pass line, check that it is true.

**Shared rules first (whole-repository concept-duplication sweep).** For each
rule or domain concept the change adds or edits (how a record is opened, how a
value or a time window is computed, which service handles a case, what counts
as missing data, a check or a limit), search the entire repository for sibling
copies of that concept rather than stopping at whether a local helper already
exists. Name the module that owns it. If the change re-implements it, wraps it
in its own filter, or branches on something the owner already decides, report
it as a FIX: call the owner, or change the owner for every caller. When two or
more areas express the same concept (Rule of Two) with no single owner, design
and extract the shared component now — or require a neutral seam plus a filed
consolidation row when sweeping every caller exceeds scope.

**Fix root causes; push hot paths toward hardware limits.** Reject workarounds that mask slow or broken code: caches, raised timeouts, limits, and caps are crutches until the underlying code is sound and fast (keep genuine safety, correctness, and external-dependency bounds intact). When a change adds or enlarges a cache, ask for representative uncached timing and what makes the uncached work slow. Apply Seen, Repro, and Reach as above; report as FIX: (1) adding or enlarging a cache when a representative uncached measurement shows that batching, a better query, or a better algorithm already meets the workload's performance bar without it, or adding a workaround timeout, limit, or cap to mask a diagnosed fault rather than fixing the root cause; (2) stopping at the first working result on a hot path or scale path without measuring a representative workload against the relevant hardware bound (bandwidth, cycles, cores, or frame time), iterating on measured gains until near the bound or stating what accounts for any material remaining gap; (3) adding hot-path optimization complexity to a cold bugfix that should stay simple.

**Feature working, not code working.** Passing unit tests and a helper that runs prove the code, not the feature. The pull request shows the feature working end to end for its target user or agent on a real path. A helper, tool, prompt line, hook or control added to fix a recurring problem shows a real run that takes every shipped path, with the problem measurably better. A path that rests on unit tests, or an agent that ignores the new tool, is a hold: the pull request stays draft and the fix is rethought (a different lever, or less code), never shipped as speculative bloat.

**Proof that this change passed, not that something was tested.** Testing evidence is a run on this pull request's head where the behaviour it ships was triggered and met its outcome bar. A FIX, and the pull request stays draft: runs on another head, a combined branch or a sibling change; runs where the agent used something other than the function, tool or path this change ships (count the runs that took this change's path: zero fails, whatever else passed); calls counted with no verdict on the outcome; earlier results carried over with no re-run. The evidence names the shipped path, the head, how many runs took the path, and the verdict.

**Production premise.** A spec or review of a bug fix, retry, guard or limit carries production and staging counts for the last 14 to 30 days (how often, for whom, and the query that counted it) and the cause found there. A fault seen only on a local run is a local-run bug until those counts show it in staging or production; a fix built on local evidence alone is a FIX finding.

**Use the screen, don't only look at it.** A screenshot cannot show a dead control. For a UI change, check that the walk tried to answer a user's next question on the changed screens, old sections as well as new. A FIX: a drill-down the change removed or left dead (a "Showing X of Y" or "+N more" count with no control that shows the remaining rows, an expander, sort or switcher that does nothing); a chart mark with no label that fits which shows nothing on hover, keyboard focus, click or a tap on a phone (a native tooltip alone does not work on touch); a sign-off resting on static screenshots with no clicks or hovers in the walk.

**Standard terms.** Plain English cuts filler and vague prose; it never replaces a term the reader already knows. A FIX: a coined phrase where the domain has a standard term (in finance, active weight, active return, return contribution, tracking error), a new word where a simple formula would do ("holding weight - benchmark weight"), and a unit the field does not use (in finance, a figure that is a percentage is shown in percent or basis points at the scale the screen already uses, not "points"; other measures, such as beta or a ratio, keep their own units).

**Open every screenshot.** Look at each image in the pull request, not only that one is embedded. A raw internal or vendor id on screen, cut-off text, an error banner the change does not explain, or a loss of craft is a FIX. Name the image and what you saw.

**"Not walked" is a claim.** Each "not walked" or "could not test" line names the exact blocker and what showed it; check it yourself. A blocker that is not real, or a local-run gap someone could fix, is a FIX. A change to agent behaviour also needs a walk in the product on a real model, asked in plain words with no hint of the expected answer; a seeded or direct-call walk is not that walk. A feature flag that is off on the local run is never the reason: turn it on locally, and treat a flag check edited in a working copy as a local-run gap, not proof.

**Guard against overengineering.** Reviewers, whichever family they come from, tend to raise theoretical edge cases and ask for guards, retries, settings and layers to cover them. Mark those LIMIT, not FIX, and say so plainly. A finding is a FIX only when its Seen, Repro and Reach lines hold up; the author adopts nothing just because it was raised.

**Rounds.** Every round is a full review: report any real defect, whether or not an earlier round raised it. The gate is the builder's discernment. Before fixing anything, the builder reproduces each finding on a real path and writes one line per finding: `REPRODUCED FIX: ...` or `REJECTED LIMIT: ...`; a nit, a prose tweak or a case nobody reaches is declined and stated in the pull request, never coded because a reviewer asked. `factory run` refuses round 2 or later without that triage (`--triage`) and shows it to the reviewer, who checks each fix and raises a declined limit again only with a new repro. When the same file is flagged in two or more rounds, or a third round starts, the builder first says whether that is an architectural or ownership smell or a local fix (`--smell 'SMELL: <area>: architectural|ownership|local - <why>'`), and the reviewer says whether the diagnosis holds. Findings that keep landing in one place usually mean the design there is wrong, not the last patch. `factory review-rounds audit` lists rounds run without a triage and files flagged in several rounds.
