"""prtext.py: a description a person can read, with the proof folded away and the issue one click off."""
import pytest

from factory import prtext, ships

CFG = {"words": 60, "names": r"\b(?:Batch|Round) \d+|\bbuilder-\w+", "link": r"https://issues\.example\.com/\S+"}
LINK = '<p><a href="https://issues.example.com/ISS-1">ISS-1</a></p>'
GOOD = LINK + "<p>The export stopped at 100 rows. It now writes them all; a 5,000-row file opened whole.</p>"
PROOF = "<p>Traces read: builder-two, Round 3. " + "word " * 200 + "</p>"
FOLD = "<details><summary>For the checks</summary>" + PROOF + "</details>"


def test_a_short_linked_description_passes_with_its_proof_folded():
    assert prtext.check("Export every row", GOOD + FOLD, CFG) == []
    assert prtext.check("x", GOOD + "<details><summary>More</summary>" + FOLD + PROOF + "</details>", CFG) == []
    assert prtext.check("x", GOOD + '<p><a href="https://example.com/builder-two">the log</a></p>', CFG) == []
    assert prtext.check("Batch 4", PROOF, {}) == []


def test_what_shows_counts_even_in_an_open_fold_or_a_code_block():
    assert "words" in prtext.check("x", GOOD + "<p>" + "word " * 60 + "</p>", CFG)[0]
    assert len(prtext.check("x", GOOD + FOLD.replace("<details>", '<details open="">'), CFG)) == 2
    assert "words" in prtext.check("x", GOOD + "<pre><code>&lt;details&gt; " + "word " * 60 + "</code></pre>", CFG)[0]
    assert "builder-two" in prtext.check("x", GOOD + "<p>builder-two read it.</p>", CFG)[0]
    assert "Batch 4" in prtext.check("Batch 4: export", GOOD, CFG)[0]


@pytest.mark.parametrize("html", ["<p>Fixes ISS-1.</p>", "<details><summary>More</summary>" + LINK + "</details>",
                                  "<pre><code>curl https://issues.example.com/ISS-1</code></pre>", "<pre><code>Issue: none, an example</code></pre>"])
def test_a_link_a_reader_cannot_click_is_no_link(html):
    assert "no link" in prtext.check("x", html, CFG)[0]
    assert prtext.check("x", html + "<p>Issue: none, typo.</p>", CFG) == []


def test_the_label_of_a_closed_fold_is_read_and_its_inside_is_not():
    fold = "<details><summary>{}</summary><p>Round 9</p></details>"
    assert prtext.check("x", GOOD + fold.format("For the checks"), CFG) == []
    assert "Round 3" in prtext.check("x", GOOD + fold.format("Round 3 results"), CFG)[0]
    assert "words" in prtext.check("x", GOOD + fold.format("word " * 60), CFG)[0]
    assert prtext.check("x", GOOD + "<details><summary>More</summary>" + fold.format("Round 3 results") + "</details>", CFG) == []


def test_no_issue_needs_its_reason_on_the_same_line():
    assert "no link" in prtext.check("x", "<p>Issue: none</p>\n<p>The export now includes every row.</p>", CFG)[0]
    assert "no link" in prtext.check("x", "<p>Issue: none<br>The export is whole.</p>", CFG)[0]


def test_a_bad_setting_blocks_and_names_itself():
    for key in ("names", "link"):
        assert f"ships.description.{key} is not a valid" in prtext.check("x", GOOD, {**CFG, key: "["})[0]


def test_ship_ready_blocks_on_it_and_still_reads_folded_proof():
    d = {"head": "abc", "draft": False, "merge": "CLEAN", "open_threads": 0, "checks": ["pass"], "files": ["src/a.py"], "title": "Export every row",
         "body": "<details>\n\nSubtraction pass: one writer owns the export; the second cache is gone.\n</details>", "body_html": GOOD + FOLD,
         "patches": [{"filename": "src/a.py", "additions": 700, "deletions": 0, "status": "modified"}]}
    cfg = {"description": CFG, "size": {"subtraction": {"prod": 500}}}
    assert ships.ready_report("4", d, proof_cfg=cfg)[1]
    lines, ok = ships.ready_report("4", {**d, "title": "Batch 4"}, proof_cfg=cfg)
    assert not ok and any("Batch 4" in x for x in lines)
