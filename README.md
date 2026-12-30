# Software factory

One person, many coding agents, one list of what needs a human.

This repo holds the parts we use to run many coding-agent threads at
once (Claude Code, Codex and others) on one machine, with one human owner. It
ships as **skills** an agent can load and **small scripts** those skills call.
Every rule in it came from something that broke; the [lessons](docs/lessons/)
say what broke and which check now stops it.

```mermaid
flowchart LR
  owner([Owner])
  router[Router thread]
  subgraph tmux["tmux session"]
    b1[Thread: builder]
    b2[Thread: reviewer]
    run[Run window: other-vendor model]
  end
  tracker[(Tracker<br/>rows, events, asks)]
  bus[(Bus<br/>messages)]
  watch{{Watcher<br/>cron, every 2 min}}
  view[[Attention view]]

  owner <-- chat: decisions only --> router
  router -- rows, asks --> tracker
  tracker --> view --> owner
  router <-- bus --> b1 & b2
  b1 & b2 -- progress --> tracker
  run -- last.md --> watch
  watch -- nudges idle panes --> b1 & b2
  watch -- rows for blocked panes and finished runs --> tracker
```

- **The owner** talks to one thread, the Router, and reads one list, the
  attention view. Nothing else needs their memory.
- **The Router** hands out work, keeps the tracker, decides what is its own
  call, and brings the owner only decisions, each with a pick.
- **Threads** each own one piece of work in their own tmux window. They log
  progress on the tracker and message the Router only for a decision, a block
  or a finish.
- **Runs** are one-shot jobs on another vendor's model, in a visible window,
  done when they write `last.md`.
- **The watcher** is a cron job with no model behind it. It nudges threads with
  unread mail, puts a pane stuck on a permission prompt on the owner's list,
  and opens a row when a run finishes.

## Start here

| You want to | Read |
| --- | --- |
| See it work in ten minutes | [Quickstart](docs/tutorial/quickstart.md) |
| Understand why it has this shape | [How the factory works](docs/explanation/how-the-factory-works.md), [Roles](docs/explanation/roles.md) |
| Run one part | the skills below |
| Look up a command or a config key | [CLI](docs/reference/cli.md), [Config and files](docs/reference/config.md) |
| Require real-data proof on pull requests | [Real-run check](docs/lessons/real-run.md) (`real_run = true` under `[ships]` in `factory.toml`) |
| Require an outside-lab read before a merge | [Outside read](docs/lessons/outside-read.md) (`outside_read = true` under `[ships]` in `factory.toml`) |
| Learn from what broke | [Lessons](docs/lessons/) |
| Keep your own factory and this repo in step | [Keeping current](docs/keeping-current.md) |

## Skills

Each skill is a folder with a `SKILL.md` in the [Agent Skills](https://agentskills.io) format,
so Claude Code and Codex can both load it. `./install.sh` links them into
`~/.claude/skills` and `~/.codex/skills`.

| Skill | What it covers |
| --- | --- |
| [factory-router](skills/factory-router/SKILL.md) | Running the Router: the scan, routing, asks, the owner's update |
| [factory-tracker](skills/factory-tracker/SKILL.md) | Rows with a next check, asks with tiers and picks, the attention view |
| [factory-bus](skills/factory-bus/SKILL.md) | Messages between threads, and why bus text is never the owner's word |
| [factory-threads](skills/factory-threads/SKILL.md) | Threads in tmux, restart after a reboot, typing into panes safely |
| [factory-runs](skills/factory-runs/SKILL.md) | Runs on another vendor's model in visible windows |
| [factory-sweeps](skills/factory-sweeps/SKILL.md) | The watcher, the Router's sweep, the cost sweep, cron |
| [factory-ships](skills/factory-ships/SKILL.md) | Following a feature from merge to users |
| [factory-briefs](skills/factory-briefs/SKILL.md) | Writing a brief for a new thread or run |
| [factory-memory](skills/factory-memory/SKILL.md) | One fact per file, an index, hubs, and when a lesson should be a script |
| [factory-owner-mode](skills/factory-owner-mode/SKILL.md) | Capturing one owner's decision rules and standing approvals |
| [factory-models](skills/factory-models/SKILL.md) | Which model for which job, caps, and cost |
| [factory-leak-check](skills/factory-leak-check/SKILL.md) | Publishing from a private setup without leaking names |

We also lean on a third party's skills for interrogating specs, sharpening
briefs and catch-up updates. See [Third-party skills](docs/explanation/third-party-skills.md).

## Install

Needs Python 3.11+, tmux 3.0+ and git. Agent threads need an agent CLI (Claude Code or Codex); the quickstart works without one.

Clone this repo, then from its root:

```sh
./install.sh
factory init
```

`install.sh` links the skills and links the `factory` command into `~/.local/bin`.
`factory init` creates `~/.factory` with an example config and threads.tsv.
No third-party Python packages. Private data (the tracker database, briefs,
logs, run folders) lives in `~/.factory`, never in this repo.

## License

MIT. See [LICENSE](LICENSE).
