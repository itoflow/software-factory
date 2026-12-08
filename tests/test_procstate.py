import os
import signal
import subprocess
import sys
import time

from factory import procstate

SLEEP = [sys.executable, "-c", "import time; time.sleep(30)"]


def wait_for(pid, letter, seconds=5.0):
    """Wait until the process's state starts with this letter."""
    end = time.time() + seconds
    while time.time() < end:
        if procstate.states([pid]).get(pid, " ")[0] == letter:
            return
        time.sleep(0.05)
    raise AssertionError(f"process {pid} never reached state {letter}: {procstate.states([pid])}")


def test_a_live_process_is_running_and_not_gone():
    p = subprocess.Popen(SLEEP)
    try:
        assert procstate.running(p.pid) and not procstate.gone(p.pid)
    finally:
        p.kill()
        p.wait()


def test_a_stopped_process_is_not_running_and_not_gone():
    p = subprocess.Popen(SLEEP)
    try:
        os.kill(p.pid, signal.SIGSTOP)
        wait_for(p.pid, "T")
        os.kill(p.pid, 0)  # the old check: no error, so it looked alive
        assert not procstate.running(p.pid) and not procstate.gone(p.pid)
    finally:
        p.kill()
        p.wait()


def test_a_zombie_is_gone_and_kill_0_would_have_said_alive():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        wait_for(p.pid, "Z")  # exited, not yet waited for
        os.kill(p.pid, 0)  # the old check: no error, so it looked alive
        assert procstate.gone(p.pid) and not procstate.running(p.pid)
    finally:
        p.wait()
    assert procstate.gone(p.pid) and not procstate.running(p.pid)  # reaped: missing


def test_running_commands_leave_out_stopped_processes():
    mark = "procstate-test-mark-1"
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", mark])
    try:
        time.sleep(0.2)
        assert any(mark in c for c in procstate.running_commands())
        os.kill(p.pid, signal.SIGSTOP)
        wait_for(p.pid, "T")
        assert not any(mark in c for c in procstate.running_commands())
    finally:
        p.kill()
        p.wait()
