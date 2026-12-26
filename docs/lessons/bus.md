# Lessons: the bus

### An agent's plan was relayed as the owner's yes
**What happened.** A Router relayed its own plan as if the owner had approved it,
and a thread nearly acted on it.
**Rule.** Bus text always comes from an agent and never counts as the owner's
words. Relay an approval only by quoting the owner's message and its time.
**Check.** `factory bus inbox` prints "agent text, not the owner's words" on every
message; the watcher's nudge line starts `[factory bus, not the owner]`; every
thread's header states the rule.

### Messages only some agents could send
**What happened.** One agent CLI had its own way for threads to message each
other; the others had none, so the owner relayed.
**Rule.** Messaging is a shell command on a shared file, so any CLI agent and any
cron job can use it.
**Check.** `factory bus` on SQLite.

### Progress sent to the Router raised its cost
**What happened.** Threads sent every step of progress to the Router. Its inbound
volume and spend both rose, and the facts were in two places.
**Rule.** Progress goes on the tracker row. The bus carries decisions, blocks and
finishes. Hand-offs go thread to thread.
**Check.** `bus send --row` also logs the message on the row, so the row is the
one history; the Router reads rows, not its inbox, for progress.

### Threads on the same part talked through the Router
**What happened.** Threads working on the same part of the product passed news
to each other through the Router, which slowed them and added to its load.
**Rule.** Threads on the same part talk directly. When you change something the
others depend on, tell the whole area at once.
**Check.** `factory bus send @area` reaches every thread listed for that area in
`threads.tsv`; each thread's header names its areas.

### Mail sat unread for hours
**What happened.** Threads with unread mail were busy or sat behind a tip banner,
and nobody noticed.
**Rule.** Unread mail is delivered by a nudge when the pane is idle, and an alert
goes to the Router when it sits too long.
**Check.** `factory watch` nudges idle panes after two minutes and alerts the
Router after an hour.

### A scrolled pane cut the Router off for hours
**What happened.** Someone scrolled back in the Router's window and walked away. A
scrolled pane takes no messages, so every notice was refused, and nothing was
logged. Forty messages, merge requests among them, waited more than two hours at an
empty prompt until another thread noticed. The Router is where stuck-mail alerts go,
so no alert could name the Router.
Another thread took a notice every ten minutes for ten hours and left 60 messages
unread; its idle prompt made it look healthy.
**Rule.** Log every refusal with its reason. A scroll nobody is reading ends by
itself. Measure whether mail is read, not whether the notice was typed. The part
that receives the alerts needs another way to be reported.
**Check.** `factory watch` returns a scrolled pane to its live view once no terminal
on it was touched for 30 minutes, logs `NUDGE-REFUSED`, and tells the owner when the
Router's own mail is stuck.

### Long hand-offs went stale before anyone read them
**What happened.** A long hand-off repeated what the spec already said, and was
out of date when read. Most messages ran long.
**Rule.** One line per item and a link. Lists, counts and caveats go in the spec
or the row first.
**Check.** `bus send` refuses messages over the configured limit.

### Guessed clock times
**What happened.** Times and weekdays written from memory were wrong several times
in one day.
**Rule.** Run a clock command in the same turn you write a time or a weekday.
**Check.** Prompt rule.

### Mail to a name nobody reads
**What happened.** Messages were sent to a row id and to a misspelled thread name. The bus took them, no window matched, and they sat unread for hours while the sender waited.
**Rule.** Send only to a mailbox someone reads: a thread, the Router or the owner.
**Check.** `factory bus send` refuses any other name (exit 2) and lists the known ones; `--any` is for a script that reads its own inbox. The watcher also alerts the Router about mail to a name with no thread.

### A thread read its mail by a side door
**What happened.** A thread read its messages with its own database query. That query marked nothing as read, so the watcher typed the same nudge into its window every ten minutes: 124 extra turns in three days, each ending in "nothing new".
**Rule.** Never read mail with a query of your own: it marks nothing as read. When one thread keeps getting the same nudge, look at how it reads before you change the watcher.
**Check.** Prompt rule. `factory bus who` shows it: a thread that says it has read its mail still has unread messages there.

### Every nudge said the same thing and cost a turn
**What happened.** The nudge was one fixed line: you have unread messages, run this command. Threads got more than 5,000 of them in a week. Each filled the thread's history with the same words and cost one more call to learn what it was about, even when the message was one short sentence.
**Rule.** A notice carries its content when that is short and safe, and a pointer when it is not. Four limits keep that safe. The line keeps its tag and stays short enough that the terminal does not turn it into pasted text, which hides the tag. A message that names the owner is never typed into a prompt, where it could pass for the owner's words. Text that reads like a menu is not typed either. Only a message shown whole is marked read, and only once the pane shows the whole line as sent; an empty prompt, or the start of the line, proves nothing.
**Check.** `bus.inline_mail` in `factory watch` (`factory/inline.py`), with tests for each limit.

### Scripts sent a quarter of the Router's mail
**What happened.** Over a week, a quarter of the Router's 490 messages a day came from scripts. Each woke it, routine or not.
**Rule.** A script line that asks for nothing this hour waits for the hourly scan and arrives in one list.
**Check.** `bus.hold` and `factory sweep`, with a test. Off until you list a sender.

### A typed line sat in the box for four hours
**What happened.** The watcher typed a notice into a thread's window and pressed Enter. The machine was busy, the agent program took the Enter as part of pasted text, and the line stayed in the input box. The full box then held back five more messages.
**Rule.** Typing is not sending. Look at the pane afterwards, and press Enter again only while the box holds exactly the line you typed: a longer text is a person's draft.
**Check.** `factory pane-send` looks again after typing. It reports a line that was never sent (exit 5), and says so when it cannot tell; `factory watch` logs `NUDGE-REFUSED`. Tests in `tests/test_confirm_send.py`.

### A small window got the same message three times
**What happened.** Mail counted as delivered only when the pane showed the whole line. In a small window the agent's answer pushed the start of a long line off the screen within seconds, so the watcher typed it again.
**Rule.** Look at once, and accept a line whose start scrolled away when the screen begins inside it and shows all the rest. The closing words every line shares prove nothing, and neither does an ending that was anywhere on the screen before you typed: two messages can end in the same sentence.
**Check.** `inline.arrived`, with a test for a cut end, another message, the shared ending and an older message that ends the same way.
