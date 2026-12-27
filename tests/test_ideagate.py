import re
from pathlib import Path

import pytest

from factory import ideagate, tracker

TEMPLATE = Path(__file__).resolve().parents[1] / "skills" / "factory-tracker" / "templates" / "idea.md"


@pytest.fixture
def gated(cfg):
    cfg["ideas"]["enforce"] = True
    return cfg


def track(cfg, *args):
    return tracker.main(["--who", "router", *args], cfg=cfg)


def add_goal(cfg):
    return track(cfg, "add", "goal", "--title", "A goal", "--kind", "objective")


def write_page(cfg, text=None, by="planner", against="reviewer", verdict="test: one thread for a week"):
    """The template, copied and filled the way a user would, unless text is given."""
    if text is None:
        text = TEMPLATE.read_text().replace("<name>", by).replace("<another name>", against)
        above = text.split("## Verdict")[0]
        text = re.sub(r"^<.*>$", "Written.", above, flags=re.M) + f"## Verdict\n\n{verdict}\n"
    cfg.path("ideas").mkdir(exist_ok=True)
    cfg.path("ideas", "goal.md").write_text(text)


def kind(cfg, rid="goal"):
    row = tracker.find(tracker.connect(cfg.db), rid)
    return row and row["kind"]


def test_off_by_default(cfg):
    assert add_goal(cfg) == 0


def test_a_goal_with_no_page_is_refused(gated, capsys):
    assert add_goal(gated) == 2
    assert f"to {gated.path('ideas', 'goal.md')} and fill it in" in capsys.readouterr().err
    assert kind(gated) is None


def test_a_copied_template_counts_as_empty(gated, capsys):
    write_page(gated, TEMPLATE.read_text())
    assert add_goal(gated) == 2
    err = capsys.readouterr().err
    assert "has nothing under: The owner's words, The case for," in err and "Verdict" in err


@pytest.mark.parametrize("page, why", [
    ({"against": "Planner."}, "two different names"),
    ({"against": "<another name>"}, "two different names"),
    ({"verdict": "later: after the release"}, "does not begin with 'test' or 'do'"),
    ({"verdict": "**Do** not build this"}, "does not begin with 'test' or 'do'"),
])
def test_a_page_that_does_not_let_work_start_is_refused(gated, capsys, page, why):
    write_page(gated, **page)
    assert add_goal(gated) == 2
    assert why in capsys.readouterr().err


EMPTY, FILLED = 2, 0


@pytest.mark.parametrize("section, result", [
    ("## The case against\n\n- <case against>", EMPTY),
    ("## The case against\n\n1. <case against>", EMPTY),
    ("## The case against\n\n_<case against>_", EMPTY),
    ("## The case against\n\n<case against>\n\n## References\n\nA paper.", EMPTY),
    ("## The case against ##\n\nToo early.", FILLED),
    ("##\tThe case against\n\nToo early.", FILLED),
    ("## The case against\n\n### Cost\n\nToo early.", FILLED),
    ("## The case against\n\n```\n## Existing review\n```\nToo early.", FILLED),
    ("## The case against\n\n```\n## What exists already\n```\nToo early.", FILLED),
])
def test_what_counts_as_a_written_case(gated, capsys, section, result):
    write_page(gated)
    page = gated.path("ideas", "goal.md")
    page.write_text(page.read_text().replace("## The case against\n\nWritten.", section))
    assert add_goal(gated) == result
    assert ("has nothing under: The case against." in capsys.readouterr().err) == (result == EMPTY)


def test_the_template_has_the_headings_the_gate_reads():
    assert tuple(re.findall(r"^## (.+)$", TEMPLATE.read_text(), re.M)) == ideagate.HEADS


def test_a_good_page_lets_the_goal_in(gated):
    write_page(gated, verdict="**Do**, starting Monday.")
    assert add_goal(gated) == 0
    assert kind(gated) == "objective"


def test_changing_a_row_into_a_goal_needs_the_page_too(gated):
    assert track(gated, "add", "goal", "--title", "A goal") == 0
    assert track(gated, "set", "goal", "kind=objective") == 2
    assert kind(gated) == "build"
    write_page(gated)
    assert track(gated, "set", "goal", "kind=objective") == 0
    assert kind(gated) == "objective"


def test_a_row_that_is_already_a_goal_can_still_be_edited(cfg):
    assert add_goal(cfg) == 0
    cfg["ideas"]["enforce"] = True
    assert track(cfg, "set", "goal", "kind=objective", "owner=builder") == 0
