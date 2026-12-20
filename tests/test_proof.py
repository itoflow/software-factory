from factory import proof

CFG = {"ui_paths": [r"^web/app/"], "user_paths": [r"^api/src/"]}
SHOT = '<img src="https://github.com/o/r/blob/0123abc/pr-shots/7/a.png?raw=true">'
BADGE = '<img src="https://badges.example.com/review.svg">'


def body(walk: str, extra: str = "") -> str:
    return f"Summary\n\n## Local stack walk\n{walk}\n\n## Notes\n{extra}"


def test_a_badge_or_a_local_path_is_not_a_screenshot():
    files = ["web/app/page.tsx"]
    assert any("no screenshots" in x for x in proof.check(files, body("walked it", BADGE), CFG))
    out = proof.check(files, body("![s](/home/me/shot.png)"), CFG)
    assert any("local path (/home/me/shot.png)" in x for x in out) and any("no screenshots" in x for x in out)
    assert proof.check(files, body(SHOT), CFG) == []


def test_other_code_a_user_sees_must_say_so():
    files = ["api/src/routes.ts"]
    assert any("User-visible" in x for x in proof.check(files, "Summary", CFG))
    assert any("reason" in x for x in proof.check(files, "User-visible: no", CFG))
    assert proof.check(files, "User-visible: no - internal metric only", CFG) == []
    assert any("no 'Local stack walk'" in x for x in proof.check(files, "User-visible: yes", CFG))
    assert proof.check(files, "User-visible: yes\n" + body(SHOT), CFG) == []


def test_off_without_paths_and_quiet_for_other_files():
    assert proof.check(["web/app/page.tsx"], "", {}) == []
    assert proof.check(["docs/x.md"], "", CFG) == []


ICFG = {"interface_paths": [r"^tool-server/src/"]}
CALLS = "## Real call proof\nCalled `http://127.0.0.1:8868/mcp`:\n```\ntools/call search -> 3 results\n```\n"


def test_an_interface_change_needs_real_calls_to_a_local_run():
    files = ["tool-server/src/server.ts"]
    assert any("Real call proof" in x for x in proof.check(files, "## Tests\n262 unit tests pass", ICFG))
    assert proof.check(files, CALLS, ICFG) == []
    assert proof.check(files, "## Real call proof\nran it, all good", ICFG)          # no endpoint, no calls
    assert proof.check(files, "Interface-visible: no - renames a private helper; no tool changes", ICFG) == []
    assert proof.check(files, "Interface-visible: no", ICFG)                          # no reason given
    assert proof.check(files, "User-visible: no - behind a flag that is off", ICFG)   # a caller is a user
    assert proof.check(files, "", {}) == []


def test_an_agent_change_users_watch_in_an_activity_view_cannot_skip_it_with_a_bare_no():
    cfg = dict(CFG, activity_paths=[r"^agent/runtime/"], activity_view="Run log")
    files = ["agent/runtime/subagents.ts"]
    assert any("Run log" in x for x in proof.check(files, "User-visible: no - internal delivery fix", cfg))
    assert proof.check(files, "User-visible: no - Run log shows the same steps; only retry timing changed", cfg) == []
    assert any("User-visible" in x for x in proof.check(files, "Summary", cfg))


def test_a_runtime_read_in_several_views_may_name_any_of_them():
    cfg = {"activity_paths": [r"^runtime/"], "activity_view": ["agent activity", "run status"]}
    files = ["runtime/loop.py"]
    assert proof.check(files, "User-visible: no - the run status does not show retries", cfg) == []
    assert proof.check(files, "User-visible: no - internal only", cfg)[0].startswith("BLOCK")
    assert proof.check(files, "User-visible: no - agent activity shows no step for this", {**cfg, "activity_view": "agent activity, run status"}) == []


def test_a_flag_off_locally_is_not_a_reason_to_skip_the_walk():
    cfg = {"flag_excuse": True, "local_paths": [r"^scripts/local-run/"]}
    skip = "Not walked: the flag stays off locally, so the dialog never shows."
    patch = "Walked after I made the flag check return true in my working copy (never committed)."
    assert proof.check(["app/x.py"], skip, cfg)[0].startswith("BLOCK: the testing text skips the walk")
    assert proof.check(["app/x.py"], patch, cfg)[0].startswith("BLOCK: the testing text forces a flag on")
    assert proof.check(["app/x.py"], "Walked with the flag on locally; screenshots below.", cfg) == []
    assert proof.check(["scripts/local-run/flags.sh"], skip, cfg) == []
    assert proof.check(["app/x.py", "scripts/local-run/flags.sh"], skip, cfg)      # a product file still needs the walk
    assert proof.check(["app/x.py"], skip, {**cfg, "flag_excuse": False}) == []


def test_a_stacked_pull_request_shows_its_own_screenshots():
    cfg = {"own_screenshots": True}
    top = '<img src="https://github.com/o/r/blob/abc1234/pr-shots/41/after.png?raw=true">'
    assert proof.borrowed("43", "## Local stack walk\n" + top, cfg)[0].startswith("BLOCK: screenshots taken for #41")
    assert proof.borrowed("#41", top, cfg) == []
    # Blank label before a heading/image, short reason, or prose without a colon must NOT waive borrowed screenshots
    for bogus in (
        top + "\nScreenshot reuse:\n## Verification",
        "**Screenshot reuse:**\n" + top,
        top + "\nScreenshot reuse was not needed.",
        top + "\nScreenshot reuse: ok",
    ):
        assert proof.borrowed("43", bogus, cfg)[0].startswith("BLOCK: screenshots taken for #41")
    assert proof.borrowed("43", top + "\nScreenshot reuse: same dialog, this pull request changes only its error text", cfg) == []
    assert proof.borrowed("43", top + "\n**Screenshot reuse:** same dialog, this pull request changes only its error text", cfg) == []
    assert proof.borrowed("43", top, {}) == []
    custom = "![s](https://github.com/o/r/blob/abc1234/ui-shots/9/a.png?raw=true)\n![s](https://github.com/o/r/blob/abc1234/ui-shots/10/b.png?raw=true)"
    assert proof.borrowed("11", custom, cfg, shots_dir="/ui-shots/")[0].startswith("BLOCK: screenshots taken for #9, #10")


def test_a_ui_walk_carries_each_named_line():
    cfg = dict(CFG, walk_lines=["Drill-downs", "Unlabelled marks"])
    files = ["web/app/report.tsx"]
    assert [x for x in proof.check(files, body(SHOT), cfg) if "line" in x] == [
        "BLOCK: the walk needs a 'Drill-downs:' line saying what was tried on the screen and what happened, or 'none - <why>'",
        "BLOCK: the walk needs a 'Unlabelled marks:' line saying what was tried on the screen and what happened, or 'none - <why>'"]
    bare = SHOT + "\nDrill-downs: none\nUnlabelled marks: ok"
    assert len(proof.check(files, body(bare), cfg)) == 2
    used = SHOT + ("\n- **Drill-downs:** clicked Show all by 'Showing 10 of 13': lists all 13"
                   "\n- **Unlabelled marks:** none - this screen has no chart")
    assert proof.check(files, body(used), cfg) == []
    skipped = SHOT + "\nDrill-downs: Show all on a cut list was not walked\nUnlabelled marks: hover and tap skipped here"
    got = proof.check(files, body(skipped), cfg)
    assert len(got) == 2 and all("was skipped" in x for x in got)
    looked = SHOT + "\nDrill-downs: the list shows its first ten rows\nUnlabelled marks: the chart draws its bars"
    got = proof.check(files, body(looked), cfg)
    assert len(got) == 2 and all("names nothing done" in x for x in got)
    dead = SHOT + "\nDrill-downs: clicked 'Showing 10 of 13': no control shows the rest\nUnlabelled marks: hovered the boxes; they did not respond"
    assert proof.check(files, body(dead), cfg) == []                                 # findings, not skips
    borrowed = SHOT + "\nDrill-downs:\nThe rest of this paragraph is prose about something else.\nUnlabelled marks:"
    assert len(proof.check(files, body(borrowed), cfg)) == 2
    assert proof.check(files, body(SHOT), CFG) == []                                  # no lines named: off
    assert proof.check(["api/src/x.ts"], "User-visible: yes\n" + body(SHOT), cfg) == []   # only UI changes


def test_evidence_that_something_was_tested_is_not_proof_of_this_change():
    cfg = {"this_pr_proof": True}
    seen = ["2 of 4 runs used one (the sibling helper, not this function)",
            "They do not show an agent using this card alone.",
            "The runs above were on the combined head, not this one.",
            "The gate carries, no re-run, because the edit only fixes a pointer.",
            "The check counts discovery and use, not answer quality.",
            "The line therefore has no real-model run yet; a connected chat can test it after merge.",
            "Nothing else in the skill changed, and no real-model run covers the rewrite.",
            "Walked on an older commit; the later heads change no behaviour.",
            "The walk ran before the last five commits: the list-read fix and a test-fixture change.",
            "checked before the later complexity and test refactors, which change no behaviour.",
            "Two chats a side did not reach it: both wrote their own script and never called the recipe.",
            "so the refusal and the agent's answer to it are untested in a live run."]
    for line in seen:
        assert len(proof.tested_not_proved(line, cfg)) == 1, line
    proved = "Ran 4 unhinted prompts on this head (abc1234): 3 of 4 called the new function and all 3 answers passed the judge."
    assert proof.tested_not_proved(proved, cfg) == []
    assert proof.tested_not_proved("The red banner is the local run's, not this change's.", cfg) == []
    assert proof.tested_not_proved(seen[0], {}) == []                                   # off by default


def test_a_walk_on_the_top_of_a_stack_is_not_flagged_by_itself():
    # It proves the change when it ran on the change's current head (or a stack top containing it), took its path, passed.
    assert proof.tested_not_proved("About 45 chat turns ran on the top of the stack and 3 on the base.", {"this_pr_proof": True}) == []
