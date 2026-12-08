"""List your processes without their arguments or environment: pid, age, command name, working folder.

  factory ps [NAME]

A full listing ('ps aux', 'ps -ef', 'ps -o args', lsof with names) prints each process's whole command line,
and a command line can carry a key, a token or a connection string with its password. Once printed into a
session log, it is in a transcript, and may go to a model vendor. This asks for four columns only and never reads
arguments or the environment. NAME keeps the commands whose name contains it, in any case.
"""
from __future__ import annotations

import getpass
import os
import subprocess
import sys


def cwds(user: str) -> dict[str, str]:
    """pid to working folder, from lsof's field output (p<pid> then n<path>). Empty when lsof is missing."""
    try:
        out = subprocess.run(["lsof", "-a", "-d", "cwd", "-u", user, "-Fpn"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    found, pid = {}, ""
    for line in out.splitlines():
        if line.startswith("p"):
            pid = line[1:]
        elif line.startswith("n") and pid:
            found[pid] = line[1:]
    return found


def processes(user: str, name: str = "") -> list[tuple[str, str, str, str]]:
    out = subprocess.run(["ps", "-U", user, "-o", "pid=,etime=,comm="], capture_output=True, text=True, timeout=30).stdout
    folders, rows = cwds(user), []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        pid, age, comm = parts
        cmd = os.path.basename(comm.strip())
        if name and name.lower() not in cmd.lower():
            continue
        rows.append((pid, age, cmd[:28], folders.get(pid, "-")))
    return rows


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if any(a in ("-h", "--help") for a in argv) or len(argv) > 1:
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    print(f"{'PID':<7} {'AGE':<12} {'COMMAND':<28} CWD")
    for pid, age, cmd, cwd in processes(getpass.getuser(), argv[0] if argv else ""):
        print(f"{pid:<7} {age:<12} {cmd:<28} {cwd}")
    return 0
