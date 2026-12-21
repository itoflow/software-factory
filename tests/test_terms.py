from factory import terms

CFG = {"ui_paths": [r"^web/"], "terms": [
    {"pattern": r"(?:\d|\})\s*(?:points?|pts)\b", "say": "use % or bps"},
    {"pattern": r"\bmoney at work\b", "say": "active weight"},
]}


def f(name, *lines, status="modified"):
    return {"filename": name, "status": status, "patch": "\n".join("+" + ln for ln in lines)}


def test_added_lines_with_a_listed_word_are_noted_and_never_block():
    out = terms.check([f("web/ribbon.tsx", "label: `Money at work, ${d} points against the benchmark`", "title: 'Tracking error 3.2%'"),
                       f("web/table.tsx", "`${x} pts behind`")], CFG)
    assert out[0].startswith("NOTE: 2 added line(s)")
    assert out[1] == "  ribbon.tsx: label: `Money at work, ${d} points against the benchmark`  (use % or bps)"
    assert not any(x.startswith("BLOCK") for x in out)


def test_other_paths_tests_removed_files_and_no_terms_are_quiet():
    files = [f("api/x.ts", "3 points"), f("web/ribbon.test.tsx", "3 points"), f("web/old.tsx", "3 points", status="removed"),
             f("web/ok.tsx", "points.limit + 1", "Active weight 2.1% (holding weight - benchmark weight)")]
    assert terms.check(files, CFG) == []
    assert terms.check([f("web/ribbon.tsx", "3 points")], {"ui_paths": [r"^web/"]}) == []

def test_code_comments_are_skipped_but_prose_headings_are_not():
    files = [f("web/ribbon.tsx", "// 3 points of room for the layout", "  * 3 points wide", "/* 3 points */"),
             f("web/view.py", "# 3 points of padding"),
             f("web/help.md", "## 3 points ahead", "* 3 points ahead")]
    out = terms.check(files, CFG)
    assert out[0].startswith("NOTE: 2 added line(s)")
    assert out[1].startswith("  help.md: ## 3 points ahead")
