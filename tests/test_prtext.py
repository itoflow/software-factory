"""prtext.py: a description a person can read, with the proof folded away and the issue one click off."""
from factory import prtext, ships

CFG = {"words": 60, "names": r"\b(?:Batch|Round) \d+|\bbuilder-\w+", "link": r"https://issues\.example\.com/\S+"}
GOOD = "[ISS-1](https://issues.example.com/ISS-1)\n\nThe export stopped at 100 rows. It now writes them all; a 5,000-row file opened whole."
FOLD = "\n\n<details><summary>For the checks</summary>\n\nTraces read: builder-two, Round 3. " + "word " * 200 + "\n</details>"


def test_a_short_linked_description_passes_with_its_proof_folded():
    assert prtext.check("Export every row", GOOD + FOLD, CFG) == []
    assert prtext.check("Batch 4", "word " * 900, {}) == []


def test_length_names_and_link_are_each_told_apart():
    assert "shows 7" in prtext.check("x", GOOD + " word" * 60, CFG)[0]
    assert "builder-two" in prtext.check("x", GOOD + " builder-two read it.", CFG)[0]
    assert "Batch 4" in prtext.check("Batch 4: export", GOOD, CFG)[0]
    assert "no link" in prtext.check("x", "Fixes ISS-1.", CFG)[0]
    assert prtext.check("x", "Issue: none, it corrects one comment", CFG) == []


def test_ship_ready_blocks_on_it_and_still_reads_folded_proof():
    d = {"head": "abc", "draft": False, "merge": "CLEAN", "open_threads": 0, "checks": ["pass"], "files": ["src/a.py"], "title": "Export every row",
         "body": GOOD + "\n<details>\n\nSubtraction pass: one writer owns the export; the second cache is gone.\n</details>",
         "patches": [{"filename": "src/a.py", "additions": 700, "deletions": 0, "status": "modified"}]}
    cfg = {"description": CFG, "size": {"subtraction": {"prod": 500}}}
    assert ships.ready_report("4", d, proof_cfg=cfg)[1]
    lines, ok = ships.ready_report("4", {**d, "title": "Batch 4"}, proof_cfg=cfg)
    assert not ok and any("Batch 4" in x for x in lines)
