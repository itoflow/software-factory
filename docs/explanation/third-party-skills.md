# Third-party skills we use

Much of how this factory works leans on a set of open skills by another
author, published as **pstack** in the
[cursor/plugins repository](https://github.com/cursor/plugins/tree/main/harness/pstack). We don't copy them here. This page says which we use
and when.

| Skill | What it does, in brief | When the factory uses it |
| --- | --- | --- |
| interrogate | Several adversarial reviewers attack a change or design; a finding counts only if it is proven | Before a non-trivial spec goes to the owner for approval. Run by a model from another vendor. |
| sharpen | Rewrites a task brief to go deeper: what a top practitioner would do, the rawest material, the methods, an outside check | Before any brief for a multi-hour run. Our [brief template](../../skills/factory-briefs/SKILL.md) carries its four questions. |
| ketchup | A catch-up for the owner: what changed and what waits on them, one line each | The Router's update at the end of each scan |
| reflect | Reviewers mine a session for lessons and route each to an edit of an existing skill | When the owner asks for a review of how agents worked |
| why | Finds out why code is the way it is from history, reviews and docs | "Why does this work this way?" and post-mortems |
| how | Explains a subsystem, with cheap explorers and one explainer | Onboarding a thread onto unfamiliar code |
| arena | Several candidates from one prompt, judged by another model family, best parts merged | When one attempt would lock in the wrong shape |
| swarm | Fans out workers on independent briefs and collects pass, issues or blocked | Coverage work that splits cleanly |
| principle-encode-lessons-in-structure | A repeated correction becomes a lint, check or script, not more prose | Before adding a memory note or a prompt rule |
| principle-guard-the-context-window | Push bulk work out of the main context | When a thread keeps compacting: hand its work to a fresh run |

Install it by following that repository's instructions. Some of its skills only
run when you name them; a short rules file that maps your trigger moments to
skill paths (as in the last column) makes them part of the routine.
