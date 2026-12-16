"""Review rounds: every round a full review; round 2+ needs the builder's triage; repeated areas need a smell diagnosis."""
import datetime as dt
import json

import pytest

from factory import review_rounds as rr

NOW = dt.datetime(2027, 1, 14, 12, 0, tzinfo=dt.UTC)
TRIAGE = "- REPRODUCED FIX: lease revived after lapse (test added)\n- REJECTED LIMIT: comma ids, none exist"
SMELL = "SMELL: factory/board.py: ownership - leases have two writers; one owner for the lease state"


def run(root, name, started="2027-01-14T10:00:00Z", prompt="Review pull request #812 against main.", key=None,
        report="no blocker", reported=True, triage=None, smell=None):
    d = root / name
    d.mkdir(parents=True)
    (d / "started").write_text(started)
    (d / "prompt.md").write_text(prompt)
    if reported:
        (d / "last.md").write_text(report)
    if key:
        (d / "review_key").write_text(key)
    if triage:
        (d / "review_triage.md").write_text(triage)
    if smell:
        (d / "review_smell").write_text(smell)
    return d


def test_the_first_review_of_a_pull_request_is_a_plain_full_review(tmp_path):
    out = rr.plan([str(tmp_path)], "x-review", "Review https://github.com/o/r/pull/812", now=NOW)
    assert (out["key"], out["round"], out["text"]) == ("pr-812", 1, "")


def test_round_two_needs_the_builders_triage_and_stays_a_full_review(tmp_path):
    run(tmp_path, "x-review")
    with pytest.raises(rr.Refused, match="triage"):
        rr.plan([str(tmp_path)], "x-review2", "Re-review PR 812", now=NOW)
    out = rr.plan([str(tmp_path)], "x-review2", "Re-review PR 812", triage=TRIAGE, now=NOW)
    assert out["round"] == 2 and "REJECTED LIMIT: comma ids" in out["text"]
    assert "report any real defect you find, whether or not an earlier round raised it" in out["text"]
    assert str(tmp_path / "x-review" / "last.md") in out["text"]


def test_a_file_flagged_in_two_rounds_needs_a_smell_diagnosis_first(tmp_path):
    finding = "## 1. Lease revived\n**Verdict - FIX.** Seen in factory/board.py:120 and tests/test_board.py:40.\n"
    run(tmp_path, "x-review", report=finding)
    run(tmp_path, "x-review2", started="2027-01-14T11:00:00Z", key="pr-812", triage=TRIAGE,
        report="- **BLOCKER · FIX · factory/board.py:131** - stale release undoes a takeover\n\nMentioned only: docs/x.md")
    with pytest.raises(rr.Refused, match=r"factory/board\.py \(2 rounds\)"):
        rr.plan([str(tmp_path)], "x-review3", "PR #812", triage=TRIAGE, now=NOW)
    out = rr.plan([str(tmp_path)], "x-review3", "PR #812", triage=TRIAGE, smell=SMELL, now=NOW)
    assert out["round"] == 3 and out["repeated"] == [("factory/board.py", 2)]
    assert "one owner for the lease state" in out["text"] and "Say whether the diagnosis holds" in out["text"]


def test_a_third_round_needs_a_diagnosis_even_without_a_repeated_file(tmp_path):
    run(tmp_path, "x-review")
    run(tmp_path, "x-review2", started="2027-01-14T11:00:00Z", key="pr-812", triage=TRIAGE)
    with pytest.raises(rr.Refused, match="round 3"):
        rr.plan([str(tmp_path)], "x-review3", "PR #812", triage=TRIAGE, smell="looks fine", now=NOW)
    assert rr.plan([str(tmp_path)], "x-review3", "PR #812", triage=TRIAGE,
                   smell="SMELL: the whole diff: local - each round found a different small thing", now=NOW)["round"] == 3


def test_audit_names_untriaged_loops_and_repeated_areas_not_thorough_review(tmp_path):
    f = "- **SHOULD · FIX · app/model.ts:9** - drift\n"
    run(tmp_path, "a-review", report=f)
    run(tmp_path, "a-review2", started="2027-01-14T11:00:00Z", key="pr-812", report=f)   # ran with no triage
    run(tmp_path, "b-review", prompt="Review PR #900.")
    run(tmp_path, "b-review2", started="2027-01-14T11:00:00Z", key="pr-900", triage=TRIAGE)   # triaged, nothing repeated
    lines = rr.audit([str(tmp_path)], now=NOW)
    assert len(lines) == 1 and lines[0].startswith("pr-812: 2 rounds")
    assert "1 without a triage" in lines[0] and "app/model.ts (2 rounds)" in lines[0] and "NOT DIAGNOSED" in lines[0]


def test_a_short_path_counts_as_the_full_one_and_a_mention_is_not_a_finding():
    assert rr.areas("## 2. Prompt\n**FIX** in checker/chat.md and app/prompts/checker/chat.md\n## Notes\nsee ops/run.sh") == \
        {"checker/chat.md", "app/prompts/checker/chat.md"}


def test_runs_on_other_pull_requests_failed_attempts_and_old_runs_do_not_count(tmp_path):
    run(tmp_path, "y-review", prompt="Review pull request #900.")
    run(tmp_path, "x-build", prompt="Build the fix for #812.")
    run(tmp_path, "old-review", started="2026-12-01T10:00:00Z")
    run(tmp_path, "x-review", reported=False)
    (run(tmp_path, "x-review-b") / "last.md").write_text("# NO REPORT: fallback written by the watcher\n")
    assert rr.plan([str(tmp_path)], "x-review", "Review #812", now=NOW)["round"] == 1
    run(tmp_path, "x-check", prompt="Check PR #812.\n\n## The bar for this review\n...")
    assert rr.plan([str(tmp_path)], "x-review", "Review #812", triage=TRIAGE, now=NOW)["round"] == 2


def test_the_brief_names_the_pull_request_not_messages_bases_or_the_appended_text():
    assert rr.pr_key("Router #45017 asked for this. Review the spec.") is None
    assert rr.pr_key("Review the spec.\n\n## The bar for this review\nadded 12-09, Router #45017, see #424") is None
    assert rr.pr_key("Fix from bus #55021; review #812 now") == "pr-812"
    assert rr.pr_key("Read the body (gh pr view 812) of pull request 812 in the repo.") == "pr-812"
    assert rr.pr_key("Ready to push as one pull request stacked on #424.") is None
    assert rr.pr_key("Row: x (issue X-1, GitHub #813). Review PR #812, on top of PR #424.") == "pr-812"
    assert rr.pr_key("Merged #790 first. Re-review pull request 812.") == "pr-812"
    assert rr.pr_key("Interrogate the spec; it cites PR #812.", pr="none") is None


def test_cli_refuses_with_exit_2_and_records_the_round(tmp_path, capsys):
    run(tmp_path, "x-review")
    prompt = tmp_path / "p.md"
    prompt.write_text("Re-review #812")
    out_dir = tmp_path / "x-review2"
    assert rr.main(["plan", "--runs", str(tmp_path), "--name", "x-review2", "--prompt", str(prompt)]) == 2
    tri = tmp_path / "t.md"
    tri.write_text("REJECTED LIMIT: theoretical, no user reaches it")
    out_dir.mkdir()
    assert rr.main(["plan", "--runs", str(tmp_path), "--name", "x-review2", "--prompt", str(prompt), "--triage", str(tri),
                    "--out", str(out_dir)]) == 0
    assert json.loads(capsys.readouterr().out)["round"] == 2
    assert (out_dir / "review_triage.md").read_text().startswith("REJECTED LIMIT") and (out_dir / "review_key").exists()


def test_a_one_digit_pull_request_is_a_key():
    assert rr.pr_key("Review pull request #4.") == "pr-4" and rr.pr_key("Check PR #7 again") == "pr-7"
    assert rr.pr_key("PR 4 of the stack is next.") is None


def test_a_bare_label_is_not_a_triage():
    assert not rr.triaged("REPRODUCED FIX") and not rr.triaged("- REJECTED LIMIT:\n- REPRODUCED FIX: lease revived")
    assert rr.triaged(TRIAGE)


def test_a_review_marked_about_no_pull_request_never_counts_as_one(tmp_path):
    d = run(tmp_path, "spec-review", prompt="Interrogate the spec; it cites PR #812.")
    rr.record(str(d), "none", 1, "", "", "")
    assert rr.plan([str(tmp_path)], "x-review", "Review #812", now=NOW)["round"] == 1


def test_a_builders_own_rereview_heading_does_not_reset_enforcement(tmp_path):
    assert rr.pr_key("## Re-review pull request #4\nCheck the patch.\n") == "pr-4"
    assert rr.pr_key("Review the spec.\n\n## Re-review (round 2 on pull request #99)\nsee #424") is None
    d = run(tmp_path, "pr4-review", prompt="Review pull request #4.\n")
    rr.record(str(d), "pr-4", 1, "", "", "")
    with pytest.raises(rr.Refused, match="round 2 on pr-4"):
        rr.plan([str(tmp_path)], "pr4-review2", "## Re-review pull request #4\nCheck the patch.\n", now=NOW)
