"""Is a process running? `kill -0` and `pgrep` also count stopped (T) and zombie (Z) processes.

running(pid): present and neither stopped nor a zombie. Use it for liveness: a watcher, a run, a session
that should be making progress.
gone(pid): missing or a zombie. Use it for "has it exited?": waiting after a TERM, or deciding that what it
owned may be deleted. A stopped process is not gone: it still holds its files and acts on a pending signal once
it continues.

Reads only the state column of `ps`, never arguments.
"""
from __future__ import annotations

import subprocess

NOT_RUNNING = "ZTt"  # zombie, stopped, stopped by a tracer


def states(pids) -> dict[int, str]:
    """pid to state letters (`ps` stat), for the pids that exist."""
    want = sorted({int(p) for p in pids})
    if not want:
        return {}
    r = subprocess.run(["ps", "-o", "pid=,stat=", "-p", ",".join(map(str, want))], capture_output=True, text=True, timeout=30)
    out = {}
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].isdigit():
            out[int(parts[0])] = parts[1]
    return out


def running(pid: int) -> bool:
    s = states([pid]).get(int(pid))
    return bool(s) and s[0] not in NOT_RUNNING


def gone(pid: int) -> bool:
    s = states([pid]).get(int(pid))
    return not s or s[0] == "Z"


def running_commands() -> list[str]:
    """The command line of every running process (not stopped, not a zombie)."""
    r = subprocess.run(["ps", "-axww", "-o", "stat=,command="], capture_output=True, text=True, timeout=30)
    rows = [line.strip().split(None, 1) for line in r.stdout.splitlines()]
    return [f[1] for f in rows if len(f) == 2 and f[0][0] not in NOT_RUNNING]
