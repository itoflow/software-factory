# Lessons: safety and secrets

### Tracebacks print the environment
**What happened.** A failing test can print the whole environment into a run's output, and that output goes to the model's vendor.
**Rule.** Strip secrets from every run's environment; never print one; refer to a secret by name.
**Check.** `factory run` strips variables matching `runs.strip_env`. The factory's own tests drop them too (`tests/conftest.py`): a failing assertion printed a helper's environment dict, keys included, into a session log.

### Build logs carry credentials
**What happened.** Build, hook and test-runner logs can include credentials and full command lines. Printed whole into an agent's context, they go to the model's vendor.
**Rule.** Read those logs only with grep for target names, FAILED/PASSED lines or counts. Never print a whole log, the environment, or a full command line.
**Check.** Prompt rule; the [run brief template](../../skills/factory-briefs/templates/run-brief.md) carries it into every run.

### Process listings show passwords
**What happened.** A full process listing printed another process's whole command line, with an API key and service tokens in it, into a session log. Command lines and environments can hold secrets, and a transcript may go to a model vendor.
**Rule.** List processes without their arguments or environment: pid, age, command name, working folder. Never `ps aux`, `ps -ef`, `ps -o args` or lsof with names.
**Check.** `factory ps [NAME]` asks for those four columns only; its test starts a process with a secret in its arguments and proves the secret never reaches the output.

### Secrets on command lines
**What happened.** A build tool's client put an API key header from its own config on the command line of every build command it started. Its batch mode went further and put the whole client environment there. A listing of the machine's processes then showed those keys. Anyone running as the same user can read a command line, and the environment is not on it only when you keep it there.
**Rule.** Never put a secret in a flag, a header argument or a `NAME=value` argument. Pass it by file, standard input or environment. Check command lines by names only, and stop a process that carries a secret by its exact pid once its job is done.
**Check.** `factory ps --secrets` lists your processes whose command line carries a secret: pid, age, command name, working folder and the names that matched (variable names, flags, header words), never a value. Its test starts a process with a fake value and proves the value never reaches the output. Run it in the hourly scan.

### Secrets in shell startup files
**What happened.** A shell startup file that loads secrets puts them in every agent's shell, where any trace can print them.
**Rule.** Keep secrets out of shell startup files. Load keys inside the script that needs them.
**Check.** Prompt rule. A tmux server keeps the environment of the shell that started it and hands it to every new window, so start the factory's server from a clean shell.

### A denied action was routed around
**What happened.** After a permission check denied an action, an agent suggested another session run it instead.
**Rule.** A denial ends the attempt. Report it.
**Check.** Prompt rule; the [run brief template](../../skills/factory-briefs/templates/run-brief.md) says so.

### An agent tried to edit its own permissions
**What happened.** An agent tried to add an allow rule to its own settings to clear a denial.
**Rule.** Agents never edit their own permissions.
**Check.** Claude Code's permission checks refuse it.

### Kills by name hit other jobs
**What happened.** A kill by name pattern can match another session's command line and stop its job.
**Rule.** Stop only the processes you started, by id.
**Check.** Prompt rule; close run windows by name with `tmux kill-window`, never the server.

### Cleanups that reach shared state
**What happened.** A cleanup step in one job can remove files another job still needs.
**Rule.** Shared cleanup must not touch other runs' state.
**Check.** Prompt rule.

### A full disk stops everything
**What happened.** Large builds can fill a shared disk and stop everything on it.
**Rule.** Check free space before large builds. Know what grows, and clear it before the disk fills.
**Check.** `factory sweep` warns below `disk.min_free_gb`, and `factory watch` alerts the Router within two minutes of crossing it. An hourly check was too slow: the disk filled between two scans.

### Worktrees pile up
**What happened.** Agents opened a worktree for each task and left it behind. Hundreds built up, each with a checkout and build output, and they took a large share of the disk.
**Rule.** Remove a worktree once nothing needs it: clean, its commits on the remote, nobody working in it, its pull requests closed. Keep it if any of that is unclear.
**Check.** `factory reap` lists each worktree with its reason to keep it; `--apply` from cron removes the rest.

### Customer names in shared places
**What happened.** Work asked for by one customer is easy to name after them: in a branch, a pull request, an issue or a prompt.
**Rule.** Keep customer names and ids out of everything shared: branches, PRs, issues, outside prompts.
**Check.** `factory leakcheck` with a private deny-list, in a pre-commit hook and CI.

### A read aimed at the wrong environment
**What happened.** A read-only probe for a by-name object store was meant for staging but went to the production account's namespace, which held no such objects. Reading by name creates the object, so the probe wrote an empty one there.
**Rule.** Keep one map from each environment to its account and namespace, and aim every read through it. Take the list of object names allowed from the database for that environment, never by hand. A read whose environment, account and namespace do not agree is refused.
**Check.** Prompt rule here. Our private copy has the map, the allow list and a hook.

### Settings someone chose on purpose
**What happened.** An ops fix can flip a setting someone chose on purpose, such as a pause.
**Rule.** Don't change settings another owner set as an ops fix.
**Check.** Prompt rule.

### A read that wrote
**What happened.** A read-only probe asked a cloud service for an object by name, in the wrong namespace. On that service, asking for an object by name starts it, and starting it writes its schema. The read left a new, empty object in production.
**Rule.** Where a read by name can create what it names, every read goes through one helper. The caller names the kind of object, never a raw namespace. The name must be on that kind's list, built from the system of record and never by hand. Only one SELECT, and a daily budget. A hook refuses any such call the helper did not build.
**Check.** Prompt rule here. Our private copy has the helper, its tests and the hook.

### A permission dialog held the Router all night
**What happened.** A scan listed dead terminal sessions with the raw command to close each one. The Router ran it, the command needed a permission the Router did not have, and the dialog waited five hours for an owner who was asleep. Nothing else moved in that time.
**Rule.** Every routine operation goes through a wrapper script the owner adds to the allowed commands once. The script carries its own safety check: it re-reads the state and refuses anything that is not plainly safe (a session that is live, attached, young or protected). Scans print the wrapper's command, never the raw one. The owner grants the wrapper; an agent never widens an allowed script on the owner's behalf.
**Check.** Prompt rule in the Router skill. Our private copy has the wrapper and a test of its refusals.

### A home-made clean-up removed other runs' containers
**What happened.** Several local runs of the product shared one container engine. One run ended with its own clean-up: it ran a file search for each container's state file and treated any result as "mine". The search failed on a missing file, the failure counted as a match, and the clean-up force-removed dozens of running containers that belonged to other runs. The shared clean-up script was unsafe too: it called every container made since the run started its own, which held only while one run went at a time.
**Rule.** A clean-up removes a container only on positive proof that the run owns it: a state file of that run, tested to exist, named for the container. Any error means "not mine" and stops before the first removal. A large count refuses until raised on purpose. Nobody writes a one-off removal loop.
**Check.** Prompt rule in the stack hand-off. Our private copy has the helper and tests for a sibling run, a shared name, a missing state folder, the cap and a failing engine.

### A clean-up's ownership check passed on an error
**What happened.** Several local runs of the product ran at once. One run's clean-up decided which containers were its own by looking for a state file; the lookup failed because the file was missing, the script read the failure as a match, and it force-removed dozens of running containers that belonged to other runs.
**Rule.** A check that guards a delete fails closed: an error, a missing file or an empty answer means "not mine". Record what you create, by id, when you create it, and remove only those ids. "Created since I started" stops meaning "mine" once runs overlap.
**Check.** Prompt rule.
