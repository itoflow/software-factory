"""Review rounds: a full review, one scoped re-review with the builder's triage, then a stated reason."""
import datetime as dt
import json

import pytest

from factory import review_rounds as rr

NOW = dt.datetime(2027, 1, 14, 12, 0, tzinfo=dt.UTC)


def run(root, name, started="2027-01-14T10:00:00Z", prompt="Review pull request #812 against main.", key=None, reason=None,
        reported=True):
    d = root / name
    d.mkdir(parents=True)
    (d / "started").write_text(started)
    if reported:
        (d / "last.md").write_text("report")
    (d / "prompt.md").write_text(prompt)
    if key:
        (d / "review_key").write_text(key)
    if reason:
        (d / "review_reason").write_text(reason)
    return d


def test_the_first_review_of_a_pull_request_is_a_plain_full_review(tmp_path):
    assert rr.plan([str(tmp_path)], "x-review", "Review https://github.com/o/r/pull/812", now=NOW) == \
        {"key": "pr-812", "round": 1, "text": ""}


def test_round_two_needs_the_builders_triage_and_is_scoped_to_it(tmp_path):
    run(tmp_path, "x-review")
    with pytest.raises(rr.Refused):
        rr.plan([str(tmp_path)], "x-review2", "Re-review PR 812", now=NOW)
    triage = "- REPRODUCED FIX: lease revived after lapse (test added)\n- REJECTED LIMIT: comma ids, none exist"
    out = rr.plan([str(tmp_path)], "x-review2", "Re-review PR 812", triage=triage, now=NOW)
    assert out["round"] == 2 and "Check only" in out["text"] and "REJECTED LIMIT: comma ids" in out["text"]
    assert str(tmp_path / "x-review" / "last.md") in out["text"]


def test_round_three_is_refused_without_a_reason_and_audit_lists_it(tmp_path):
    run(tmp_path, "x-review")
    run(tmp_path, "x-review2", started="2027-01-14T11:00:00Z", key="pr-812")
    triage = "REPRODUCED FIX: one"
    with pytest.raises(rr.Refused):
        rr.plan([str(tmp_path)], "x-review3", "PR #812", triage=triage, now=NOW)
    out = rr.plan([str(tmp_path)], "x-review3", "PR #812", triage=triage, reason="merge blocker: CI found a new crash", now=NOW)
    assert out["round"] == 3 and "merge blocker" in out["text"]
    run(tmp_path, "x-review3", started="2027-01-14T11:30:00Z", key="pr-812", reason="merge blocker: CI found a new crash")
    lines = rr.audit([str(tmp_path)], now=NOW)
    assert len(lines) == 1 and lines[0].startswith("pr-812: 3 review rounds") and "merge blocker" in lines[0]


def test_runs_on_other_pull_requests_or_not_named_as_reviews_do_not_count(tmp_path):
    run(tmp_path, "y-review", prompt="Review pull request #900.")
    run(tmp_path, "x-build", prompt="Build the fix for #812.")
    run(tmp_path, "old-review", started="2026-12-01T10:00:00Z")
    assert rr.plan([str(tmp_path)], "x-review", "Review #812", now=NOW)["round"] == 1


def test_message_numbers_and_the_appended_bar_are_not_read_as_pull_requests():
    assert rr.pr_key("Router #45017 asked for this. Review the spec.") is None
    assert rr.pr_key("Review the spec.\n\n## The bar for this review\nadded 12-09, Router #45017, see #424") is None
    assert rr.pr_key("Fix from bus #55021; review #812 now") == "pr-812"


def test_the_brief_names_the_pull_request_in_words_and_not_its_stack_base():
    assert rr.pr_key("Read the body (gh pr view 812) of pull request 812 in the repo.") == "pr-812"
    assert rr.pr_key("Ready to push as one pull request stacked on #424.") is None
    assert rr.pr_key("Row: x (issue X-1, GitHub #813). Review PR #812, on top of PR #424.") == "pr-812"
    assert rr.pr_key("Merged #790 first. Re-review pull request 812.") == "pr-812"
    assert rr.pr_key("Interrogate the spec; it cites PR #812.", pr="none") is None


def test_an_attempt_that_never_reported_is_not_a_round_and_an_old_review_counts_by_its_bar(tmp_path):
    run(tmp_path, "x-review", reported=False)
    (run(tmp_path, "x-review-b") / "last.md").write_text("# NO REPORT: fallback written by the watcher\n")
    assert rr.plan([str(tmp_path)], "x-review", "Review #812", now=NOW)["round"] == 1
    run(tmp_path, "x-check", prompt="Check PR #812.\n\n## The bar for this review\n...")
    assert rr.plan([str(tmp_path)], "x-review", "Review #812", triage="REJECTED LIMIT: x", now=NOW)["round"] == 2


def test_a_brief_with_no_pull_request_is_not_counted(tmp_path):
    assert rr.plan([str(tmp_path)], "spec-review", "Review the spec draft.", now=NOW) == {"key": "", "round": 1, "text": ""}


def test_cli_exit_code_2_on_a_refused_round(tmp_path, capsys):
    run(tmp_path, "x-review")
    prompt = tmp_path / "p.md"
    prompt.write_text("Re-review #812")
    assert rr.main(["plan", "--runs", str(tmp_path), "--name", "x-review2", "--prompt", str(prompt)]) == 2
    tri = tmp_path / "t.md"
    tri.write_text("REJECTED LIMIT: theoretical")
    assert rr.main(["plan", "--runs", str(tmp_path), "--name", "x-review2", "--prompt", str(prompt), "--triage", str(tri)]) == 0
    assert json.loads(capsys.readouterr().out)["round"] == 2
