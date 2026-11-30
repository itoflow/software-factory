# Lessons: models and cost

### Unnamed subagents ran on the top model
**What happened.** Subagents and new sessions with no model named inherited the parent's top model at top effort, for routine work.
**Rule.** Name model and effort on every subagent and run. Caps live in a rules file every agent loads.
**Check.** `factory run` refuses an effort outside `runs.efforts`; the [routing template](../../skills/factory-models/templates/model-routing.md) holds the caps.

### The most expensive seat did routine reads
**What happened.** The top-tier design thread did code reads, status relays and spec checks, which cost far more than they needed.
**Rule.** The top model gets judgment only: contested design rulings. Everything else goes down a tier or to a run.
**Check.** `factory cost` shows each session's turns and tokens per model family.

### Cost hides in re-read context
**What happened.** We expected messages between threads to drive cost. Long-lived threads re-reading their own context mattered more.
**Rule.** Fewer persistent threads, fresh runs for big work, no wakes for idle threads.
**Check.** `factory cost` flags compaction churn and expensive wakes.

### A thread looped
**What happened.** A thread polled in a loop and ran up turns with nothing to show.
**Rule.** Every wait has a deadline. A loop is stopped in the scan that finds it.
**Check.** `factory cost` flags turn storms.

### Cost and tier questions went to the owner
**What happened.** Spend and tier choices were put to the owner, who said they were the Router's calls within the caps.
**Rule.** Inside the caps, cost and model choices are the Router's.
**Check.** The cost line in every `factory sweep`.

### Counted twice
**What happened.** Retried runs repeated earlier model calls in the records, which inflated counts.
**Rule.** Dedupe retried records before counting cost.
**Check.** Prompt rule.

### A fix tuned to one model's habits
**What happened.** A prompt was edited to fix a gap seen only on the weakest model, which made it worse for the others.
**Rule.** A fix must hold across models. Split findings into mechanisms all models share and habits of one.
**Check.** Prompt rule.

### A runner without the tools
**What happened.** A cheaper runner couldn't reach the tracker, so its tracker edits had to be handed to someone else.
**Rule.** Match tasks to the tools a runner has.
**Check.** Prompt rule.
