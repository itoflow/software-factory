"""ship ready reads every changed file, past the 100 that 'gh pr view --json files' returns."""
import json
import os
import stat

from factory import ships

GH = r'''#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
if a[:2] == ["repo", "view"]:
    print("acme/widgets")
elif a[:2] == ["api", "graphql"]:
    print(json.dumps({"data": {"repository": {"pullRequest": {"headRefOid": "a" * 40, "baseRefName": "main",
          "isDraft": False, "mergeStateStatus": "CLEAN", "reviewThreads": {"nodes": []}}}}}))
elif a[:2] == ["pr", "checks"]:
    print("[]")
elif a[:2] == ["pr", "view"]:
    print(json.dumps({"body": "text", "files": [{"path": "only-first-100"}]}))
elif a[0] == "api" and "--paginate" in a:
    print("\n".join(f"src/f{i}.py" for i in range(360)))
'''


def test_ready_lists_every_changed_file(tmp_path, monkeypatch):
    gh = tmp_path / "gh"
    gh.write_text(GH)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    d = ships.Git(str(tmp_path), "origin/main").ready("7")
    assert len(d["files"]) == 360 and d["files"][-1] == "src/f359.py"
    assert json.dumps(d["body"]) == '"text"'
