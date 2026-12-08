import subprocess
import sys
import time

from factory import ps


def test_lists_a_process_with_its_folder_and_never_its_arguments(capsys, tmp_path):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "--token=ps-test-value"], cwd=tmp_path)
    time.sleep(0.3)
    try:
        assert ps.main([]) == 0
        out = capsys.readouterr().out
        rows = [line.split(None, 3) for line in out.splitlines()[1:]]
        mine = [r for r in rows if r[0] == str(p.pid)]
        assert mine, "the process is listed"
        assert "ps-test-value" not in out and "time.sleep" not in out  # the arguments never reach the output
        assert out.splitlines()[0].split() == ["PID", "AGE", "COMMAND", "CWD"]
    finally:
        p.kill()


def test_a_name_keeps_only_matching_commands(capsys):
    assert ps.main(["no-such-command-name"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 1  # the header only
    assert ps.main(["a", "b"]) == 2
