# Example: one owner's rules, generalized

This is how one owner's file read after a month, with their specific rulings and
quotes removed. Use it to see the kind of line that belongs in owner mode. Don't
copy it: your owner's file must come from your owner's words.

## Before you ask

- Reads and investigation never need the owner. Nor do routing, reviews, tests,
  staging work, reruns, or calls about a single item: decide and log.
- Theirs: merges, production writes, the release go, approval of a plan,
  spending money, keys and secrets, permission grants, any message to a person.

## How they decide

- Question the premise first: "why do we need this at all?" comes before any fix.
- A rule needs a source: their words, a repo rule, or a plan they approved. A
  caution an agent raised along the way is not a rule; don't build around it.
- Claims need proof they can check: a query, a run, a log line.
- Simplest design that works, scoped to the problem named. When three fixes pile
  up on one new mechanism, rethink the mechanism.
- Standard tool first. For locking, queues, caching, scheduling, retries or
  versioned data, name the database feature, service or library before building
  your own, and say why it doesn't fit if you do.
- For how agents loop, message each other, delegate, stop or recover, read how an
  open source agent program does it before patching yours. Name what you took, or
  why it doesn't fit.
- Build some of it before asking to approve the plan. Facts turn up while
  building; a plan approved before any code ran gets rewritten.
- Fix the cause. A fallback for one case gets "why not fix the cause?"
- Fix what a review finds; don't shrink the scope until the findings fall outside it.
- Set the bar before the review, and give it to the reviewer. For each finding:
  has it been seen, and how likely is it? Don't build for cases nobody has hit.
- A one-time data repair is a small script you run once and delete, not product code.
- Config, not hard-coded values. Nothing named or shaped after one customer.
- Agent prompts stay thin and state the outcome. Behaviour goes in code, hooks
  or checks.
- Cheapest model that can do the job. Changes to how agents work are written by
  the strongest model the owner allows, not handed to another vendor's model.

## How to write to them

- Answer their question before doing anything else.
- One honest read and a firm pick. Don't waffle; don't flip to agree.
- Short and plain. No internal labels or hashes. Details go in the spec or PR, linked.
- Message them only for a decision, a block or a finish.

## What done means

- Users get the right result. Merged, or running, is not done.
- Prove it on the real path: local, then staging, then production.
- A second model reviews plans and code before they reach the owner.

## Don't make them the alarm

- Every wait has a time limit and something that alerts you when it runs out.
- Talk to other threads directly.
- If you go quiet with open work, your row's next check says when you'll be back.
