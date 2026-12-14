import json
import types

from factory import bus, digest, traces


def _cfg(cfg, rows):
    cfg["traces"]["sources"] = [{"name": "local", "command": "query --hours {hours}"}]
    cfg["traces"]["counters"] = {"compiles_after_ok": {"threshold": 1, "caught_by": "owner", "since": "2027-01-14"},
                                 "tokens": {"threshold": 100, "by_source": {"staging": 500}}}
    out = json.dumps(rows)
    return lambda cmd, **kw: types.SimpleNamespace(returncode=0, stdout="banner\n" + out, stderr="")


def test_flags_once_with_pointers_and_counts_the_week(cfg):
    run = _cfg(cfg, [{"run": "run-secret", "kind": "strategy", "compiles_after_ok": 2},
                     {"run": "run-secret", "tokens": 150}, {"run": "quiet", "tokens": 99}])
    lines, n = traces.section(cfg, 2, now=1_800_000_000, run_fn=run)
    text = "\n".join(lines)
    assert n == 1 and "2 runs read, 1 newly flagged)" in text and "compiles_after_ok 2, tokens 150" in text
    assert "run-secret" not in text
    assert json.loads((cfg.home / "traces" / "pointers.json").read_text()) == \
        {traces.pointer("local", "run-secret"): {"source": "local", "run": "run-secret"}}
    lines, n = traces.section(cfg, 2, now=1_800_000_000, run_fn=run)
    assert n == 0 and "1 flagged in an earlier pass" in lines[0]
    assert traces.weekly(cfg, now=1_800_000_060) == ["trace waste, 7 days: compiles_after_ok 1, tokens 1",
                                                     "counters added this week: 1 (owner caught first: 1, digest caught: 0)"]


def test_a_threshold_can_differ_by_source():
    c = {"tokens": {"threshold": 100, "by_source": {"staging": 500}}}
    rows = [{"source": "staging", "run": "a", "tokens": 400}, {"source": "local", "run": "b", "tokens": 400}]
    assert [f["source"] for f in traces.flag(rows, c)] == ["local"]


def test_an_unreadable_source_is_named_and_flags_alone_send_the_digest(cfg):
    _cfg(cfg, [])
    bad = lambda cmd, **kw: types.SimpleNamespace(returncode=1, stdout="", stderr="connection refused")
    assert "- not read: local: not read (connection refused)" in traces.section(cfg, 2, run_fn=bad)[0]
    flagged = lambda c, h: (["## Trace waste flags", "", "- local:t-0000abcd (chat): tokens 900"], 1)
    out = digest.run(cfg, prs_fn=lambda c, s: [], traces_fn=flagged)
    assert out.startswith("digest: wrote")
    [m] = bus.inbox(cfg.db, "planner")
    assert "1 trace waste flags" in m["text"]
