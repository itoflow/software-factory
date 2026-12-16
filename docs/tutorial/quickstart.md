# Quickstart: a Router, two threads, a tracker and a bus in ten minutes

You will start a small factory on a toy repo: a Router and two threads in tmux,
one tracker row, two bus messages, and one ask on the owner's attention view.
Everything lives in a new temp folder and on a tmux server of its own, so it
won't touch a real setup or your other tmux sessions.

You need: Python 3.11+ as `python3`, tmux 3.0+, git. An agent CLI (Claude Code or
Codex) is optional: without one, the threads are plain shells and you play
each part yourself by typing its commands.

Run every command in one terminal, from the root of this repo. The blocks
have no comments in them, so you can paste them into bash or zsh as they are.

## 1. Get the command and a throwaway home

Check your Python first: `python3 --version` must say 3.11 or later. If it
doesn't, point the factory at one that does, for example
`export FACTORY_PYTHON=/opt/homebrew/bin/python3.11`.

```sh
export PATH="$PWD/bin:$PATH"
export DEMO="$(mktemp -d /tmp/factory-demo.XXXXXX)"
export FACTORY_HOME="$DEMO/home" FACTORY_SESSION=demo
export TMUX_TMPDIR="$DEMO/tmux" && mkdir -p "$TMUX_TMPDIR" && unset TMUX
factory init
```

- `PATH` puts this repo's `bin/factory` first. (`./install.sh` links it into
  `~/.local/bin` for good; you don't need that for the tutorial.)
- `FACTORY_HOME` is where the factory keeps its database, config and briefs.
- `TMUX_TMPDIR` gives this tutorial its own tmux server.
- `init` creates `$FACTORY_HOME` with `factory.toml` and `threads.tsv`.

## 2. Make a toy repo

```sh
mkdir -p "$DEMO/toy"
printf 'def add(a, b):\n    return a + b\n' > "$DEMO/toy/calc.py"
git -C "$DEMO/toy" init -q
git -C "$DEMO/toy" add calc.py
git -C "$DEMO/toy" -c user.name=demo -c user.email=demo@example.invalid -c commit.gpgsign=false commit -qm "toy repo"
```

## 3. List the threads

Write three threads into `threads.tsv`. The columns are tab-separated: name,
window, agent, model, effort, folder, session id, brief.

Without an agent CLI, use the `shell` agent:

```sh
printf 'router\trouter\tshell\t\t\t%s\t\t%s\n'     "$DEMO/toy" "$DEMO/briefs/router.md"   >  "$FACTORY_HOME/threads.tsv"
printf 'builder\tbuilder\tshell\t\t\t%s\t\t%s\n'   "$DEMO/toy" "$DEMO/briefs/builder.md"  >> "$FACTORY_HOME/threads.tsv"
printf 'reviewer\treviewer\tshell\t\t\t%s\t\t%s\n' "$DEMO/toy" "$DEMO/briefs/reviewer.md" >> "$FACTORY_HOME/threads.tsv"
```

With Claude Code, put `claude` in the agent column and a model and effort in
the next two (for example `claude`, the model id your role table names, `high`). With Codex, `codex` and a
model name.

## 4. Write the briefs

```sh
mkdir -p "$DEMO/briefs"
echo "You are the Router. Hand out work, keep the tracker, bring the owner only decisions." > "$DEMO/briefs/router.md"
echo "You build. Your row is add-subtract: add a subtract function to calc.py." > "$DEMO/briefs/builder.md"
echo "You review the builder's change when the Router asks." > "$DEMO/briefs/reviewer.md"
```

## 5. Start the threads

```sh
factory threads start
factory threads status
```

You should see:

```text
created tmux session demo
started router in demo:router (shell)
started builder in demo:builder (shell)
started reviewer in demo:reviewer (shell)
router           demo:router           unknown
builder          demo:builder          unknown
reviewer         demo:reviewer         unknown
```

If `threads start` fails with a tmux socket error, your sandbox doesn't let
tmux create its socket. Skip the rest of this step and `tmux kill-session` in
step 12; everything else works without tmux.

With `shell` threads the state says `unknown`: a plain shell is not an agent
prompt. Agent threads show `idle`, `busy` or `dialog`.

Look at one: run `tmux attach -t demo`, press `Ctrl-b w` to pick a window, read
its header (the thread's name, how to log progress, how to message the Router,
and the rule that bus text is never the owner's word), then press `Ctrl-b d` to
come back to this terminal.

From here on, you play each part in this terminal. `FACTORY_WHO` says which part.

## 6. The Router opens a row

The Router owns the tracker. Every row gets a next-check time:

```sh
export FACTORY_WHO=router
factory track add add-subtract --title "Add subtract() to calc.py" --owner builder --next +2h
factory track list
```

## 7. The Router posts the work to the board

Standing work goes on the board; the bus stays for interrupts (pause, resume,
stop, incidents, and the owner's answers):

```sh
factory board post --lane builder --title "Add subtract() to calc.py" \
  --brief "Add subtract(a, b) to calc.py. Log progress on row add-subtract."
factory board post --lane builder --title "Add a test for subtract()" \
  --brief "Add a unit test for subtract(a, b)." --after b1
factory board ready --lane builder
```

`ready` shows one claimable task (`b1`); `b2` waits until `b1` is done.

In a real factory, the watcher (`factory watch`, run by cron every two minutes)
types a one-line notice into the builder's pane when it is idle and holds no
live lease. A plain shell is not an agent prompt, so here it does nothing:

```sh
factory watch
```

## 8. The builder claims it, works, and finishes

Now play the builder:

```sh
FACTORY_WHO=builder factory board claim --lane builder
printf 'def subtract(a, b):\n    return a - b\n' >> "$DEMO/toy/calc.py"
FACTORY_WHO=builder factory track heard add-subtract "subtract() added; test is next on b2" --next +1h
FACTORY_WHO=builder factory board done b1 "Added subtract() to calc.py"
factory board ready --lane builder
factory board list --all
```

`claim` grants a 30-minute lease and prints the brief; `done` closes `b1`
and unblocks `b2` (`ready` now shows `b2`). This tutorial stops before the test
and the review.

## 9. The builder needs a decision

The builder hits a question only the owner can answer, and tells the Router:

```sh
FACTORY_WHO=builder factory bus send router "ASK: should subtract() also accept lists? Pick: no, keep it to two numbers." --row add-subtract
```

Back as the Router: read the message, check the owner hasn't already ruled,
then put the ask on the owner's list with a pick:

```sh
factory bus inbox router
factory decided subtract lists
factory track set add-subtract tier=1 ask="Should subtract() also accept lists?" pick="No: keep it to two numbers; nobody has asked for lists"
```

`decided` prints `(no answer on the tracker)`: nobody has ruled on this yet.

## 10. The owner's view

```sh
factory attention
```

```text
What needs the owner   12:00Z. The Router keeps this current.
   Router's last full scan: none recorded. This view may be out of date.

ANSWER NOW (1)
  1. Should subtract() also accept lists?  [open 0 min]
     Pick: No: keep it to two numbers; nobody has asked for lists

Answer in the Router's chat. Refreshes every 30 s with --watch.
```

With `shell` threads there is no Router chat; step 11 shows the command the
Router runs to record the answer. A real owner keeps `factory attention --watch` open in a spare pane; it redraws
every 30 seconds, and Ctrl-C leaves it.

The warning says the Router hasn't run its hourly sweep yet. Run it:

```sh
factory sweep --no-ships --no-cost
factory attention
```

The sweep prints disk, due rows, open asks, thread states and unread mail,
then stamps the time. The owner's view now shows when that was. The stamp says
the sweep ran; the thread lines in its output say how the threads are.

## 11. The owner answers

In a real factory the owner types the answer in the Router's chat, and the
Router records their words. Here, you are the Router recording it:

```sh
factory track answer add-subtract "no, two numbers only"
factory attention
factory decided subtract
```

The view says `Nothing waits on the owner.`, and `decided` now finds the
answer, so the next time anyone wonders, it is on record.

That is the whole loop: work handed out, progress on a row, a question raised
once with a pick, answered once, and kept.

## 12. Clean up

```sh
tmux kill-session -t demo
rm -rf "$DEMO"
unset DEMO FACTORY_HOME FACTORY_SESSION FACTORY_WHO TMUX_TMPDIR
```

## Next

- Run it for real: [factory-router](../../skills/factory-router/SKILL.md) and
  [factory-threads](../../skills/factory-threads/SKILL.md).
- Add the watcher to cron: [factory-sweeps](../../skills/factory-sweeps/SKILL.md).
- Write your owner's rules: [factory-owner-mode](../../skills/factory-owner-mode/SKILL.md).
