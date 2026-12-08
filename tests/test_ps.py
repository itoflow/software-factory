import subprocess
import sys
import time
from pathlib import Path

from factory import ps

ROOT = Path(__file__).resolve().parent.parent
SLEEP = [sys.executable, "-c", "import time; time.sleep(30)"]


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


def secret_rows(args, **kw):
    """Start a sleeping process with these extra arguments."""
    p = subprocess.Popen(SLEEP + args, **kw)
    time.sleep(0.3)
    return p


def test_secrets_lists_names_on_command_lines_and_never_values(capsys, tmp_path):
    p = secret_rows(["--client_env=DEMO_API_KEY=argv-test-value-1", "--token", "argv-test-value-2",
                     "-H", "X-Demo-Api-Key: argv-test-value-3", "Authorization: Bearer argv-test-value-4"], cwd=tmp_path)
    q = secret_rows(["--plain=1", "--tokens-per-line=4", "--no-token"])
    try:
        assert ps.main(["--secrets"]) == 0
        out = capsys.readouterr().out
        lines = out.splitlines()
        assert lines[0].split() == ["PID", "AGE", "COMMAND", "CWD"]
        mine = [line for line in lines if line.split()[0] == str(p.pid)]
        assert len(mine) == 1
        names = mine[0].split("names:")[1]
        for name in ("DEMO_API_KEY", "--token", "x-demo-api-key", "authorization:", "bearer"):
            assert name in names, names
        assert tmp_path.name in mine[0]
        assert not any(line.split()[0] == str(q.pid) for line in lines)
        assert "argv-test-value" not in out  # redaction proof: values never reach the output
    finally:
        p.kill()
        q.kill()


def test_secrets_marks_unexpanded_names_and_leaves_them_out_by_default(capsys):
    p = secret_rows(["OTHER_TOKEN=$HOME", "--password", "$PW", "OWN_SECRET=\"$VALUE\"", "REAL_SECRET=argv-test-value-5"])
    try:
        assert ps.main(["--secrets"]) == 0
        out = capsys.readouterr().out
        mine = [line for line in out.splitlines() if line.split()[0] == str(p.pid)]
        assert len(mine) == 1 and "REAL_SECRET" in mine[0]
        assert "OTHER_TOKEN" not in out and "--password" not in out and "OWN_SECRET" not in out
        assert ps.main(["--secrets", "--unexpanded"]) == 0
        mine = [line for line in capsys.readouterr().out.splitlines() if line.split()[0] == str(p.pid)]
        for name in ("OTHER_TOKEN(unexpanded)", "--password(unexpanded)", "OWN_SECRET(unexpanded)", "REAL_SECRET"):
            assert name in mine[0], mine[0]
    finally:
        p.kill()


def test_secrets_never_lists_its_own_process(tmp_path):
    code = "import os, sys; sys.path.insert(0, sys.argv[1]); from factory import ps; print(os.getpid()); ps.main(['--secrets'])"
    r = subprocess.run([sys.executable, "-c", code, str(ROOT), "--token", "argv-test-value-6"], capture_output=True, text=True,
                       cwd=tmp_path, check=True)
    lines = r.stdout.splitlines()
    assert not any(line.split()[:1] == [lines[0]] for line in lines[1:])  # its own pid is not a row
    assert "argv-test-value" not in r.stdout


def test_secret_names_reads_each_kind_and_stays_fast_on_long_arguments():
    assert ps.secret_names("run --api_key=abc --password=x GH_TOKEN=y") == ["GH_TOKEN", "--api_key", "--password"]
    assert ps.secret_names("curl -H 'x-trace-token: z' -H 'Authorization: Bearer q'") == ["x-trace-token", "authorization:", "bearer"]
    assert ps.secret_names("tool --keyboard=1 --no-token --tokens=2 keys=3 max-tokens: 4") == []
    assert ps.secret_names("a" * 200000 + " --flag") == []


def test_unexpanded_needs_secrets():
    try:
        ps.main(["--unexpanded"])
    except SystemExit as e:
        assert e.code == 2
    else:
        raise AssertionError("expected a refusal")
