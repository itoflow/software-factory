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

### An alarm on the meter alone
**What happened.** A usage alarm fired URGENT on a normal rise of two points in ten minutes, with nothing wrong.
**Rule.** A fast rise is urgent only with a cause the alarm can name: one session taking a large share of the last ten minutes, or many live subagents under one parent. A one-time alarm, such as the one at 95%, re-arms whenever the meter falls.
**Check.** Prompt rule.

### Spend that did no work
**What happened.** A day's token use, split by kind, showed large shares going to three things that moved no work. Cache rewrites when a thread woke after an hour idle. The first call after each compaction. Turns that only read a nudge and found nothing to do.
**Rule.** Measure where the tokens go before cutting anything. Cut what does no work (idle rewrites, empty nudge turns) before cutting work.
**Check.** Prompt rule.

### Model names written into prompts went stale
**What happened.** Rules and briefs named the model for a job. Each time a better model shipped, every file that named the old one had to change, and missed copies kept routing work to it.
**Rule.** Name the job in prompts, charters and docs; name the model only in the role table. Fill the four jobs (discovery, architecture, build, adversarial review) from more than one family.
**Check.** `tests/test_no_model_names.py` fails on a model name in the repository's skills and docs.
