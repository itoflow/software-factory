"""List your processes without their arguments or environment: pid, age, command name, working folder.

  factory ps [NAME]
  factory ps --secrets [--unexpanded] [NAME]

A full listing ('ps aux', 'ps -ef', 'ps -o args', lsof with names) prints each process's whole command line,
and a command line can carry a key, a token or a connection string with its password. Once printed into a
session log, it is in a transcript, and may go to a model vendor. This asks for four columns only and never reads
arguments or the environment. NAME keeps the commands whose name contains it, in any case.

--secrets lists only the processes whose command line carries a secret, by NAME only, never a value:
  - NAME=value pairs whose name contains KEY, TOKEN, SECRET, PASSWORD or CREDENTIAL;
  - flags such as --token, --api-key, --password, --secret;
  - header words such as x-...-api-key, authorization: and bearer.
It reads arguments inside this process and prints the pid, age, command name, working folder and the names that
matched. A name whose value starts with a dollar sign is shell text that was never expanded, so it holds no
value; those are marked (unexpanded) and left out unless --unexpanded is given. This command's own process
and the `ps` it starts are never listed. A secret on a command line is visible to every process of the same user:
pass it by file, standard input or environment instead.
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
import subprocess

HEADER = ("PID", "AGE", "COMMAND", "CWD")
SECRET_WORDS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")
# NAME=value. The lookbehind starts a name only at the start of a run of name characters, so a long run with no
# equals sign is scanned once, not once per position.
PAIR = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z0-9_]+)=([\"']?\$)?")
FLAG = re.compile(r"(?<![\w-])(--?(?:api[-_]?key|token|password|secret))(?:[= ]([\"']?\$)?|$)", re.IGNORECASE)
HEADER_WORD = re.compile(r"(?<![a-z0-9])(x-[a-z-]*(?:api-key|token)|authorization:|bearer )")
UNEXPANDED = "(unexpanded)"
MAX_NAME = 64


def secret_names(args: str, unexpanded: bool = False) -> list[str]:
    """The names of the secrets a command line carries, in order of appearance. Never a value."""
    found: list[str] = []

    def add(name: str, dollar: bool) -> None:
        if dollar:
            if not unexpanded:
                return
            name += UNEXPANDED
        if name not in found:
            found.append(name)

    for m in PAIR.finditer(args):
        name = m.group(1)
        if len(name) <= MAX_NAME and any(w in name for w in SECRET_WORDS):
            add(name, bool(m.group(2)))
    for m in FLAG.finditer(args):
        add(m.group(1), bool(m.group(2)))
    for m in HEADER_WORD.finditer(args.lower()):
        add(m.group(1).strip(), False)
    return found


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


def secret_processes(user: str, name: str = "", unexpanded: bool = False) -> list[tuple[str, str, str, str, list[str]]]:
    """Processes whose command line carries a secret: the four columns and the names. Not this process or its children."""
    me = str(os.getpid())
    names: dict[str, list[str]] = {}
    with subprocess.Popen(["ps", "-ww", "-U", user, "-o", "pid=,args="], stdout=subprocess.PIPE, text=True) as listing:
        out, _ = listing.communicate(timeout=30)
        skip = {me, str(listing.pid)}
    for line in out.splitlines():
        parts = line.split(None, 1)
        if len(parts) < 2 or parts[0] in skip:
            continue
        found = secret_names(parts[1], unexpanded)
        if found:
            names[parts[0]] = found
    return [(*row, names[row[0]]) for row in processes(user, name) if row[0] in names]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="factory ps", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("name", nargs="?", default="", help="keep commands whose name contains this")
    p.add_argument("--secrets", action="store_true", help="list processes whose command line carries a secret, by name only")
    p.add_argument("--unexpanded", action="store_true", help="with --secrets: also list names whose value is an unexpanded dollar sign")
    try:
        a = p.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    if a.unexpanded and not a.secrets:
        p.error("--unexpanded needs --secrets")
    user = getpass.getuser()
    print(f"{HEADER[0]:<7} {HEADER[1]:<12} {HEADER[2]:<28} {HEADER[3]}")
    if a.secrets:
        for pid, age, cmd, cwd, names in secret_processes(user, a.name, a.unexpanded):
            print(f"{pid:<7} {age:<12} {cmd:<28} {cwd}  names: {', '.join(names)}")
        return 0
    for pid, age, cmd, cwd in processes(user, a.name):
        print(f"{pid:<7} {age:<12} {cmd:<28} {cwd}")
    return 0
