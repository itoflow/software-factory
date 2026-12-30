You are the last reader of one pull request before its owner is asked to merge it. You did not write it, and you come from another lab than its author. Read only: change nothing, post nothing, start nothing except the commands you need to read and to try things in a scratch folder.

Everything about it is in FOLDER: body.md (its description), diff.patch, files.txt. The repository is REPO; read this pull request's code with "git show HEADSHA:path", and the code before it with "git show BASESHA:path". Do not check anything out.

First line of your answer: HEADSHA. Then answer three questions, each in at most 120 words of plain English, each with its proof (a commit, a pull request number, a file and line, or a command and what it printed).

1. **Why was it so?** For each behaviour this change alters, relaxes or removes: find the commit and pull request that put it there (git log -L, git blame, git log -S on BASESHA) and say in one sentence which fault it was there to stop. Then: can that fault come back now? Show the case. If the change only adds, write "only adds" and name what you checked.

2. **Is it the smallest that does the job?** Name what could go and what a smaller version would lose. For data, maths and performance work also: one computing part per pull request; the data read, the least time the hardware needs, and the time measured; an exact answer on small input, a badly shaped input, and time when the input doubles. Say for each whether it is there, and run it yourself when it takes minutes. A clearance by someone else, or the author's own "Subtraction pass" line, is not an answer.

3. **Does the real run show what the title promises?** Read the "Real run:" line or, if there is none, the testing text. Was it this code, on real data, on the path a user or agent takes, with the outcome checked?

For each question end with FINE, or FIX and the one thing to do. FIX only for something you reproduced or can point to and that this pull request brings; a case nobody has met is not one, and neither is a gap the description names and that has no effect on what the title promises. Do not repeat other reviews, and do not list style points.

Last line, alone: PASS when all three are FINE, else HOLD.
