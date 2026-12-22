import json
import os
import stat

from factory import agenttext, ships

CFG = {"agent_text_paths": [r"^prompts/", r"^skills/"], "tool_description_files": [r"tools?\.py$"], "agent_text_allow": ["acme"]}


TAIL = ("\nTraces read: the evals thread read every run; none stalled"
        "\nMust not degrade: the 20 saved chats that already passed, rerun after the change"
        "\nAfter release: the builder reads 50 real runs for a week; way back: revert the PR")


def f(name, patch, status="modified", additions=1):
    return {"filename": name, "status": status, "additions": additions, "patch": patch}


def test_no_agent_text_says_nothing():
    assert agenttext.check([f("web/page.tsx", "+const a = 1")], "", CFG) == []


def test_fitted_lines_warn_and_the_body_must_hold_a_held_out_line():
    files = [f("prompts/chat.md", '@@\n+If the user says "rebalance my book", sell 25 percent of ZZZZ.\n+Keep answers short.', additions=2),
             f("tests/test_chat.py", "+assert sold == 25")]
    out = agenttext.check(files, "Summary only", CFG)
    assert out[0].startswith("AGENT TEXT ADDED: 2 line(s) in 1 file(s)")
    text = "\n".join(out)
    assert "quoted user phrase" in text and "'if the user says' list" in text
    assert "all-caps name ZZZZ" in text and "number also in this PR's tests 25" in text
    assert out[-1].startswith("BLOCK: this PR adds agent text")
    ok = agenttext.check(files, "**Held-out prompts:** 12 prompts written by the evals thread, never seen in tuning" + TAIL, CFG)
    assert not any(x.startswith("BLOCK") for x in ok)


def test_apostrophes_acronyms_and_the_allow_list_do_not_warn():
    out = agenttext.check([f("prompts/a.md", "+Use the user's own words for the API field. Never invent ACME data.")], "Held-out prompts: 3", CFG)
    assert not any("WARN" in x for x in out)


def test_none_needs_a_reader_who_did_not_build_it():
    files = [f("prompts/a.md", "+Keep answers short.")]
    out = agenttext.check(files, "**Held-out prompts:** none apply, wording only", CFG)
    assert out[-1].startswith("BLOCK: NEEDS A READER")
    out = agenttext.check(files, "Held-out prompts: none apply\nHeld-out reader: the evals thread read the lines; none is right" + TAIL, CFG)
    assert not any(x.startswith("BLOCK") for x in out)


def test_not_applicable_in_either_line_needs_a_reader():
    files = [f("prompts/a.md", "+Keep answers short.")]
    for body in ("Held-out prompts: not applicable, wording only", "Held-out prompts: 3 runs\nTraces read: not applicable"):
        assert agenttext.check(files, body + TAIL.replace("Traces read", "Notes"), CFG)[-1].startswith("BLOCK: NEEDS A READER")


def test_named_runs_need_a_traces_read_line():
    out = agenttext.check([f("prompts/a.md", "+Keep answers short.")], "Held-out prompts: 6 prompts from the evals thread", CFG)
    assert out[-1].startswith("BLOCK: the Held-out line names runs; add a PR-body line starting 'Traces read:'")


def test_agent_text_needs_must_not_degrade_and_after_release_with_a_way_back():
    files = [f("prompts/a.md", "+Keep answers short.")]
    base = "Held-out prompts: 6 prompts from the evals thread\nTraces read: the evals thread read all six"
    assert "'Must not degrade:'" in agenttext.check(files, base, CFG)[-1]
    assert "'Must not degrade:'" in agenttext.check(files, base + "\nMust not degrade: none", CFG)[-1]
    keep = base + "\nMust not degrade: 20 saved chats rerun"
    assert "'After release:'" in agenttext.check(files, keep + "\nAfter release: read 50 runs for a week", CFG)[-1]
    assert not any(x.startswith("BLOCK") for x in agenttext.check(files, keep + "\nAfter release: read 50 runs; flag off if worse", CFG))


def test_tool_descriptions_count_and_long_diffs_are_flagged():
    patch = '@@\n+    description: "Look up a price; the user may say \\"what is it now\\"",\n+    name: "x",'
    out = agenttext.check([f("lib/tool.py", patch), f("prompts/big.md", None, additions=900)], "", CFG)
    assert out[0].startswith("AGENT TEXT ADDED: 1 line(s) in 2 file(s)")
    assert any("diff too large for the API" in x for x in out)
    assert any("description" in x for x in out)


def test_many_lines_are_capped_but_still_counted():
    patch = "@@\n" + "\n".join(f"+Rule number {i}." for i in range(55))
    out = agenttext.check([f("skills/s.md", patch, additions=55)], "Held-out prompts: 4", CFG)
    assert out[0].startswith("AGENT TEXT ADDED: 55 line(s)")
    assert "  ... 15 more line(s): read them in the PR diff" in out


def test_paged_json_survives_brackets_inside_patches():
    # 'gh api --paginate' prints one array per page, back to back. A regex split on '][' cut inside a patch.
    pages = [[f("a.py", "+y = x[0][1] ] [ z")], [f("prompts/b.md", "+w = [1]\n+[2]")]]
    raw = "".join(json.dumps(p, separators=(",", ":")) for p in pages)
    assert "][" in raw
    got = ships.paged_json(raw)
    assert [x["filename"] for x in got] == ["a.py", "prompts/b.md"] and got[0]["patch"] == "+y = x[0][1] ] [ z"
    assert ships.paged_json("") == [] and ships.paged_json(" \n") == []


GH = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
data = json.load(open(os.environ["FAKE_GH_DATA"]))
if a[:2] == ["repo", "view"]:
    print("acme/widgets")
elif a[:2] == ["api", "graphql"]:
    print(json.dumps({"data": {"repository": {"pullRequest": {"headRefOid": "a" * 40, "baseRefName": "main",
          "isDraft": False, "mergeStateStatus": "CLEAN", "reviewThreads": {"nodes": []}}}}}))
elif a[:2] == ["pr", "checks"]:
    print("[]")
elif a[:2] == ["pr", "view"]:
    print(json.dumps({"body": data["body"]}))
elif a[0] == "api" and "--paginate" in a:
    if "-q" in a:
        print("\n".join(x["filename"] for x in data["files"]))
    else:  # one array per page, back to back, as gh prints them
        print("".join(json.dumps(data["files"][i:i + 2], separators=(",", ":")) for i in range(0, len(data["files"]), 2)))
else:
    sys.exit(1)
'''


def fake_gh(tmp_path, monkeypatch, files, body):
    gh = tmp_path / "gh"
    gh.write_text(GH)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    data = tmp_path / "data.json"
    data.write_text(json.dumps({"files": files, "body": body}))
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH_DATA", str(data))


def test_ship_ready_runs_the_check_when_paths_are_set_and_blocks(cfg, tmp_path, monkeypatch, capsys):
    cfg["ships"]["repo"] = str(tmp_path)
    files = [f("prompts/a.md", "+Keep answers short."), f("x.py", "+y = x[0][1]"), f("y.py", "+z = [1]"), f("t/test_a.py", "+assert 1")]
    fake_gh(tmp_path, monkeypatch, files, "No held-out line.")
    assert ships.main(["ready", "7"], cfg=cfg) == 0  # off by default: agent_text_paths is empty
    cfg["ships"]["agent_text_paths"] = [r"^prompts/"]
    assert ships.main(["ready", "7"], cfg=cfg) == 1
    assert "BLOCK: this PR adds agent text" in capsys.readouterr().out
    fake_gh(tmp_path, monkeypatch, files, "Held-out prompts: 5 prompts from the evals thread" + TAIL)
    assert ships.main(["ready", "7"], cfg=cfg) == 0


def test_a_crashing_check_blocks(monkeypatch):
    def boom(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(agenttext, "check", boom)
    d = {"head": "a", "draft": False, "merge": "CLEAN", "open_threads": 0, "checks": ["pass"], "patches": [], "body": ""}
    lines, ok = ships.ready_report("1", d, agent_text=CFG)
    assert not ok and lines[-1].startswith("BLOCK: the agent-text check could not run (RuntimeError)")


def test_a_task_recipe_blocks_until_someone_else_clears_it():
    on = CFG | {"agent_text_recipes": True}
    body = "Held-out prompts: 5 prompts from the evals thread" + TAIL
    recipe = [f("skills/plan.md", "+// When daily readings are short, follow the archive\n+// skill to read monthly ones.", additions=2)]
    half_edited = [f("skills/plan.md", "@@ -1,2 +1,2 @@\n When daily readings are short,\n-name the missing days.\n+read the monthly archive.")]
    from_list = [f("skills/plan.md", "@@ -1,2 +1,2 @@\n When daily readings are short,\n-- name the missing days.\n+read the monthly archive.")]
    two_tools = [f("a/tools.py", '+description="Choices when daily readings are short",\n+description="Read the finished review",')]
    far_apart = [f("skills/plan.md", "@@ -1 +1 @@\n+When daily readings are short,\n@@ -40 +40 @@\n+read the monthly archive.")]
    already_there = [f("skills/plan.md", "@@ -1 +1,2 @@\n When daily readings are short, read the archive.\n+Keep answers short.")]
    general = [f("skills/plan.md", "+Before you stop on a gap, name what is missing and list the alternatives you checked.")]

    def blocked(files, extra="", cfg=on):
        return any(ln.startswith("BLOCK") for ln in agenttext.check(files, body + extra, cfg))

    for files in (recipe, half_edited, from_list):
        assert blocked(files)
        assert blocked(files, "\nTask recipe cleared by: none")
        assert not blocked(files, "\nTask recipe cleared by: the evals thread, holds on 4 unrelated tasks")
        assert not blocked(files, cfg=CFG)
    for files in (general, two_tools, far_apart, already_there):
        assert not blocked(files)
