The machine restarted. You are resumed inside tmux, in the same session as before.

What the restart wiped: temp folders (scratch files, briefs and logs kept there),
every background job you had, local servers and databases you started,
and every run window that was in progress.

What survived: your git worktree with its commits and uncommitted edits, pushed
branches, the tracker, and everything under the factory home.

Do this:
1. Compare what you lost with your last task. Recreate local state only if the task still needs it.
2. A run you started: read its worktree (git status, git log). Keep what it left.
   Start a new run on the same branch with a short note: "your earlier run stopped
   at a restart; this is what is on disk; finish from there."
3. Never re-run a production write. If one was in flight, read its log or state
   first and tell the Router before any step.
4. List your timers first: a resumed session can bring its old ones back. Set only the
   ones you own that are missing. A helper script you kept in a temp folder is gone: rebuild it
   somewhere that survives a restart before you need it.
5. If your project hands out local servers or push slots, none was held at the restart: ask
   their owner before you start a server or push.
6. Send the Router one message: what you lost and what you do next. Then carry on.
