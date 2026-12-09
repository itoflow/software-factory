"""A failing check passes only when the base branch fails it the same way and the pull request did not cause it."""
from factory import inherited

LOG = "FAIL test-file-too-large tests/test_a.py\nFAIL skip-on-missing-store tests/test_b.py\n##[error]exit 1\n"
SCAN = ("Ignore file:\n  - id: CVE-2026-00001\nTotal: 2 (HIGH: 2, CRITICAL: 0)\n┌─┐\n│ tar │ CVE-2026-11111 │ HIGH │\n"
        "│ │ CVE-2026-22222 │ │\n└─┘\n##[error]Process completed with exit code 1.\n")
KNOWN = {"Image scan": ["CVE-2026-11111", "CVE-2026-22222"]}


def test_the_same_failure_on_the_base_passes_and_names_what_it_matched():
    ok, line = inherited.decide("Junk gate", LOG, ("failure", LOG), {"README.md"}, {})
    assert ok and line == "failed, not required by the queue, failing on the base too: Junk gate (tests/test_a.py, tests/test_b.py)"


def test_a_failure_naming_more_than_the_base_blocks():
    mine = LOG.replace("test_b.py", "test_b.py\nFAIL retry tests/test_c.py")
    ok, line = inherited.decide("Junk gate", mine, ("failure", LOG), set(), {})
    assert not ok and line.endswith("names what the base's failure does not: tests/test_c.py")


def test_a_failure_naming_a_changed_file_blocks():
    ok, line = inherited.decide("Junk gate", LOG, ("failure", LOG), {"tests/test_a.py"}, {})
    assert not ok and "tests/test_a.py" in line


def test_passing_on_the_base_or_an_unreadable_log_blocks():
    assert not inherited.decide("Junk gate", LOG, ("success", ""), set(), {})[0]
    assert not inherited.decide("Junk gate", None, ("failure", LOG), set(), {})[0]
    assert not inherited.decide("Junk gate", "##[error]exit 1\n", ("failure", LOG), set(), {})[0]


def test_a_check_the_base_never_runs_needs_its_findings_listed():
    ok, line = inherited.decide("Image scan", SCAN, None, set(), KNOWN)
    assert ok and line == "failed, not required by the queue, known on the base: Image scan (CVE-2026-11111, CVE-2026-22222)"
    assert not inherited.decide("Image scan", SCAN.replace("22222", "33333"), None, set(), KNOWN)[0]
    assert not inherited.decide("Other", SCAN, None, set(), KNOWN)[0]


def test_a_scan_log_that_failed_elsewhere_or_disagrees_with_its_total_is_unread():
    assert inherited.scan_findings(SCAN + "##[error]another step\n")[0] is None
    assert inherited.scan_findings(SCAN.replace("Total: 2", "Total: 3"))[0] is None
    assert inherited.scan_findings(SCAN)[0] == ["CVE-2026-11111", "CVE-2026-22222"]


def test_verdicts_block_required_checks_and_a_lone_rollup():
    found = inherited.verdicts([{"name": "Tests", "link": ""}], {"Tests"}, set(), {}, lambda link: LOG, lambda n: ("failure", LOG))
    assert found == [(False, "BLOCK: Tests failed and the merge queue requires it")]
    found = inherited.verdicts([{"name": "CI Summary"}], set(), set(), {}, lambda link: LOG, lambda n: None)
    assert not found[0][0]
    found = inherited.verdicts([{"name": "Junk gate", "link": "x"}, {"name": "CI Summary"}], set(), set(), {},
                               lambda link: LOG, lambda n: ("failure", LOG))
    assert all(ok for ok, _ in found) and found[-1][1].endswith("CI Summary (rolls up the checks above)")
    assert inherited.verdicts([{"name": "x"}], None, set(), {}, None, None)[0][0] is False


def test_one_id_on_two_packages_counts_as_two_findings():
    # A scan merged the id cell across two packages of one library; its total said 2, a per-id count said 1.
    log = ("Total: 2 (HIGH: 2, CRITICAL: 0)\n┌─┐\n│ Library │ Vulnerability │\n│ libc-bin │ CVE-2026-33333 │\n"
           "│          │                │\n│ libc6    │                │\n└─┘\n##[error]Process completed with exit code 1.\n")
    assert inherited.scan_findings(log) == (["CVE-2026-33333"], "")
