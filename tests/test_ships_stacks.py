"""Code-host stacks: a real stack based on ci_bases is checked layer by layer; a loose branch stays blocked."""
import json
import os
import stat
import subprocess
import sys

import pytest

from factory import __main__ as cli
from factory import ships

FAKE_GH = r'''import json, os, sys
from pathlib import Path

state = json.loads(Path(os.environ["FAKE_GH_STATE"]).read_text())
log_path = os.environ.get("FAKE_GH_LOG")
args = sys.argv[1:]
if log_path:
    with open(log_path, "a") as fh:
        fh.write(json.dumps(args) + "\n")

if args[:2] == ["repo", "view"]:
    if state.get("slug_fail"):
        sys.exit(1)
    print("acme/widgets")
elif args[:3] == ["api", "--paginate", "repos/acme/widgets/stacks"]:
    if state.get("stacks_rc", 0):
        sys.exit(state["stacks_rc"])
    if "stacks_raw" in state:
        sys.stdout.write(state["stacks_raw"])
    else:
        print(json.dumps(state.get("stacks", [])))
elif args[:2] == ["api", "graphql"]:
    num = next(a.split("=", 1)[1] for a in args if a.startswith("p="))
    pr = state.get("prs", {}).get(num)
    if pr is None:
        sys.exit(1)
    print(json.dumps({"data": {"repository": {"pullRequest": {
        "state": pr.get("state", "OPEN"),
        "title": pr.get("title", f"PR {num}"),
        "body": pr.get("body", ""),
        "bodyHTML": pr.get("body_html", ""),
        "mergeable": pr.get("mergeable", "MERGEABLE"),
        "headRefOid": pr.get("head", "a" * 40),
        "baseRefName": pr.get("base", "main"),
        "isDraft": pr.get("draft", False),
        "mergeStateStatus": pr.get("merge", "CLEAN"),
        "reviewThreads": {"nodes": [{"isResolved": False}] * pr.get("open_threads", 0)},
    }}}}))
elif args[:2] == ["pr", "checks"]:
    num = args[2]
    pr = state.get("prs", {}).get(num, {})
    print(json.dumps(pr.get("checks", [{"name": "test", "bucket": "pass", "link": ""}])))
elif args[0] == "api" and "--paginate" in args and any(a.endswith("/files") for a in args):
    num = next(a for a in args if a.endswith("/files")).split("/")[-2]
    print("\n".join(state.get("prs", {}).get(num, {}).get("files", ["src/a.py"])))
elif args[0] == "api" and "/rules/branches/" in args[1]:
    branch = args[1].rsplit("/", 1)[1]
    print("\n".join(state.get("required", {}).get(branch, [])))
elif args[0] == "api" and args[1].startswith("repos/acme/widgets/commits?sha="):
    branch = args[1].split("sha=", 1)[1].split("&", 1)[0]
    for sha in state.get("base_commits", {}).get(branch, []):
        print(sha)
elif args[0] == "api" and "/check-runs" in args[1]:
    sha = args[1].split("/commits/", 1)[1].split("/", 1)[0]
    print(json.dumps({"check_runs": state.get("check_runs", {}).get(sha, [])}))
elif args[0] == "api" and "/actions/jobs/" in args[1]:
    jid = args[1].split("/jobs/", 1)[1].split("/", 1)[0]
    if jid in state.get("logs", {}):
        print(state["logs"][jid])
    else:
        sys.exit(1)
else:
    sys.stderr.write(f"unexpected gh call: {args}\n")
    sys.exit(9)
'''


def stack_obj(number, *prs, base="main", is_open=True):
    return {"number": number, "open": is_open, "base": {"ref": base},
            "pull_requests": [{"number": n, "state": s} for n, s in prs]}


def run_cli(tmp_path, monkeypatch, state, argv, stacks_on=True, extra_ships=""):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    if not gh.exists():
        gh.write_text(f"#!{sys.executable}\n" + FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps(state))
    log_file = tmp_path / "gh.log"
    if log_file.exists():
        log_file.unlink()
    repo = state.get("repo", str(tmp_path))
    cfg_file = home / "factory.toml"
    cfg_file.write_text(f"[ships]\nrepo = {repo!r}\nci_bases = [\"main\"]\nstacks = {'true' if stacks_on else 'false'}\n{extra_ships}\n")
    monkeypatch.setenv("FACTORY_HOME", str(home))
    monkeypatch.delenv("FACTORY_CONFIG", raising=False)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH_STATE", str(state_file))
    monkeypatch.setenv("FAKE_GH_LOG", str(log_file))
    rc = cli.main(argv)
    calls = [json.loads(ln) for ln in log_file.read_text().splitlines()] if log_file.exists() else []
    return rc, calls


def _three_layer_state():
    return {
        "stacks": [stack_obj(7, (1, "closed"), (2, "open"), (3, "open"), (4, "open"))],
        "prs": {
            "2": {"base": "main"},
            "3": {"base": "feat-2"},
            "4": {"base": "feat-3"},
        },
    }


def test_find_stack_counts_only_open_layers_in_open_ci_base_stacks():
    s = [
        stack_obj(7, (1, "closed"), (2, "open"), (3, "open")),
        stack_obj(8, (9, "open"), base="feature"),
        stack_obj(9, (10, "open"), is_open=False),
        stack_obj(10, (7, "open")),
    ]
    assert ships.find_stack(s, "3", ["main"]) == {"number": "7", "base": "main", "place": 2, "of": 2, "below": "2", "prs": ["2", "3"]}
    assert ships.find_stack(s, "2", ["main"])["below"] == ""
    assert ships.find_stack(s, "7", ["main"], by_stack=True)["number"] == "7"
    assert ships.find_stack(s, "7", ["main"], by_stack=False)["number"] == "10"
    assert ships.find_stack(s, "1", ["main"]) is None
    assert ships.find_stack(s, "9", ["main"]) is None
    assert ships.find_stack(s, "10", ["main"]) is None
    assert ships.find_stack(s, "9", [])["number"] == "8"


def test_paged_json_reads_back_to_back_arrays_and_rejects_objects():
    raw = json.dumps([{"title": "a][b"}]) + "\n" + json.dumps([{"title": "c"}])
    assert [x["title"] for x in ships.paged_json(raw)] == ["a][b", "c"]
    for bad in ("{}", '{"message":"not found"}', '"text"'):
        with pytest.raises(ValueError):
            ships.paged_json(bad)


def test_off_by_default(tmp_path, monkeypatch, capsys):
    state = _three_layer_state()
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "ready", "3"], stacks_on=False)
    out = capsys.readouterr().out
    assert rc == 1 and "BLOCK: base is feat-2, not main" in out, out
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"], stacks_on=False)
    assert rc == 2 and "stacks are off" in capsys.readouterr().err


@pytest.mark.parametrize("key", ["7", "3"])
def test_whole_ready_stack_gives_one_ask_naming_the_top(tmp_path, monkeypatch, capsys, key):
    rc, _ = run_cli(tmp_path, monkeypatch, _three_layer_state(), ["ship", "stack", key])
    out = capsys.readouterr().out
    assert rc == 0
    assert "STACK 7: layer 2 of 3 (base main, bottom first: #2, #3, #4)" in out
    assert "MERGE ASK stack 7: #2, #3, #4. Merge the top one, #4; the ones below land with it, in order." in out


def test_unready_layer_cuts_the_ask_and_stops_above_it(tmp_path, monkeypatch, capsys):
    state = _three_layer_state()
    state["prs"]["3"]["draft"] = True
    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "NOT YET: #3 #4" in out
    assert "MERGE ASK stack 7: #2. Merge the top one, #2; the ones below land with it, in order." in out
    assert not any("p=4" in c for c in calls)


def test_nothing_ready_gives_no_ask(tmp_path, monkeypatch, capsys):
    state = _three_layer_state()
    state["prs"]["2"]["open_threads"] = 1
    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "MERGE ASK" not in out and "NOT YET: #2 #3 #4" in out and "STACK 7: nothing to ask for yet" in out
    assert not any("p=3" in c for c in calls)


@pytest.mark.parametrize("stacks", [
    [],
    [stack_obj(7, (3, "open"), base="feature")],
    [stack_obj(7, (3, "open"), is_open=False)],
])
def test_loose_branch_is_still_blocked(tmp_path, monkeypatch, capsys, stacks):
    state = {"stacks": stacks, "prs": {"3": {"base": "feat-2"}}}
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "ready", "3"])
    out = capsys.readouterr().out
    assert rc == 1 and "BLOCK: base is feat-2, not main" in out and "no open stack" in out, out
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    assert rc == 2 and "no open stack" in capsys.readouterr().err


@pytest.mark.parametrize("bad", [
    {"stacks_rc": 1},
    {"stacks_raw": "oops"},
    {"stacks_raw": ""},
    {"stacks_raw": '{"message":"unavailable"}'},
    {"stacks_raw": "{}"},
])
def test_unreachable_stacks_api_never_counts_as_ready(tmp_path, monkeypatch, capsys, bad):
    state = {**_three_layer_state(), **bad}
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "ready", "3"])
    out = capsys.readouterr().out
    assert rc == 1 and "BLOCK: not checked: the code host's stacks could not be read" in out
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    err = capsys.readouterr().err
    assert rc == 2 and "could not read stacks" in err


def test_unreachable_layer_never_counts_as_ready(tmp_path, monkeypatch, capsys):
    state = _three_layer_state()
    del state["prs"]["3"]
    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    out = capsys.readouterr().out
    assert rc == 2 and "could not read pull request #3" in out and "NOT YET: #3 #4" in out
    assert not any("p=4" in c for c in calls)
    del state["prs"]["2"]
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    out = capsys.readouterr().out
    assert rc == 2 and "MERGE ASK" not in out and "STACK 7: nothing to ask for yet" in out


def test_mid_stack_layer_checks_required_and_inherited_against_stack_base(tmp_path, monkeypatch, capsys):
    state = {
        "stacks": [stack_obj(7, (2, "open"), (3, "open"))],
        "prs": {
            "2": {"base": "main", "checks": [{"name": "test", "bucket": "pass", "link": ""}]},
            "3": {"base": "feat-2", "files": ["src/a.py"],
                  "checks": [{"name": "test", "bucket": "pass", "link": ""},
                             {"name": "lint", "bucket": "fail", "link": "https://example.invalid/job/11"}]},
        },
        "required": {"main": ["test"], "feat-2": []},
        "base_commits": {"main": ["m1"], "feat-2": ["f1"]},
        "check_runs": {
            "m1": [{"id": 21, "name": "lint", "status": "completed", "conclusion": "success", "completed_at": "2027-01-01T00:00:00Z"}],
            "f1": [{"id": 22, "name": "lint", "status": "completed", "conclusion": "failure", "completed_at": "2027-01-01T00:00:00Z"}],
        },
        "logs": {"11": "ERROR src/other.py:1 bad", "22": "ERROR src/other.py:1 bad"},
    }
    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "ready", "3"], extra_ships="required_checks_ran = true")
    out = capsys.readouterr().out
    assert rc == 1 and "BLOCK:" in out and "lint" in out
    assert any(c[:2] == ["api", "repos/acme/widgets/rules/branches/main"] for c in calls)
    assert not any("feat-2" in " ".join(c) for c in calls)


def test_mid_stack_layer_try_merge_runs_against_stack_base(tmp_path, monkeypatch, capsys):
    def git(cwd, *args):
        subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)

    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"), ("GIT_COMMITTER_NAME", "t"),
                 ("GIT_COMMITTER_EMAIL", "t@t"), ("GIT_CONFIG_GLOBAL", "/dev/null")):
        monkeypatch.setenv(k, v)
    origin, work = tmp_path / "origin", tmp_path / "work"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "shared.txt").write_text("base\n")
    git(origin, "add", ".")
    git(origin, "commit", "-qm", "base")
    git(origin, "checkout", "-q", "-b", "feat-2")
    (origin / "two.txt").write_text("two\n")
    git(origin, "add", ".")
    git(origin, "commit", "-qm", "layer 2")
    git(origin, "checkout", "-q", "-b", "feat-3")
    (origin / "shared.txt").write_text("stack\n")
    git(origin, "add", ".")
    git(origin, "commit", "-qm", "layer 3")
    git(origin, "update-ref", "refs/pull/3/head", "HEAD")
    git(origin, "checkout", "-q", "main")
    (origin / "shared.txt").write_text("main moved\n")
    git(origin, "commit", "-qam", "main moved")
    git(tmp_path, "clone", "-q", str(origin), str(work))

    state = {
        "repo": str(work),
        "stacks": [stack_obj(7, (2, "open"), (3, "open"))],
        "prs": {"3": {"base": "feat-2"}},
    }
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "ready", "3"], extra_ships="try_merge = true")
    out = capsys.readouterr().out
    assert rc == 1 and "BLOCK: conflicts with today's main: shared.txt" in out


def test_ready_report_refuses_stack_dict_with_non_ci_base():
    d = {"head": "a", "base": "feat-2", "draft": False, "merge": "CLEAN", "open_threads": 0, "checks": ["pass"],
         "stack": {"number": "7", "base": "feature", "place": 2, "of": 2, "below": "2", "prs": ["2", "3"]}}
    lines, ok = ships.ready_report("3", d, ci_bases=["main"])
    assert not ok and any(ln.startswith("BLOCK: base is feat-2, not main") for ln in lines)
