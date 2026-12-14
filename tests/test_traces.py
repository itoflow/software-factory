import json
import types

from factory import bus, digest, traces


def _cfg(cfg, rows):
    cfg["traces"]["sources"] = [{"name": "local", "command": "query --days {days}"}]
    cfg["traces"]["counters"] = {"recompiled": {"bad_at": 1, "caught_by": "owner", "since": "2027-01-14"},
                                 "tokens": {"bad_at": 100, "by_source": {"staging": 500}}}
    cfg["traces"]["shares"] = {"Reviewer share of tokens": ["review_tokens", "tokens"]}
    out = json.dumps(rows)
    return lambda cmd, **kw: types.SimpleNamespace(returncode=0, stdout="banner\n" + out, stderr="")


def _run(i, week="this", **kw):
    return dict({"run": f"run-secret-{week}-{i}", "kind": "strategy", "week": week}, **kw)


def test_prevalence_against_the_prior_week_with_the_worst_examples(cfg):
    rows = [_run(i, recompiled=i % 4, tokens=50, review_tokens=10, minutes=i) for i in range(20)]
    rows += [_run(i, "prior", recompiled=int(i == 0), tokens=50) for i in range(10)]
    rows += [{"run": "run-secret-this-0", "tokens": 150}]          # a second source row for the same run merges
    run = _cfg(cfg, rows)
    text = "\n".join(traces.section(cfg, 7, now=1_800_000_000, run_fn=run))
    assert "**local strategy**: 20 runs (10)" in text
    assert "- recompiled >= 1: 15/20 75% (1/10 10%) e.g. " in text and "- tokens >= 100: 1/20 5% (0/10 0%)" in text
    assert "- p50/p90: minutes 10/18 (-/-)" in text and "Reviewer share of tokens: 18% (-)" in text
    assert "run-secret" not in text
    pmap = json.loads((cfg.home / "traces" / "pointers.json").read_text())
    assert {v["run"] for v in pmap.values()} == {"run-secret-this-3", "run-secret-this-7", "run-secret-this-11", "run-secret-this-0"}
    assert text.endswith("counters added in 7 days: 1 (owner caught first: 1, digest caught: 0)")


def test_each_runtime_is_its_own_cohort():
    t = {"counters": {"recompiled": {"bad_at": 1}}, "spread": [], "shares": {}}
    rows = [dict(_run(0, recompiled=1, runtime="v1"), source="local"), dict(_run(1, recompiled=0, runtime="v2"), source="local"),
            dict(_run(1, tokens=5), source="local")]          # a row without runtime keeps the run's runtime
    assert sorted((c["kind"], c["lines"][0]["hit"]) for c in traces.cohorts(rows, t)) == [("strategy on v1", 1), ("strategy on v2", 0)]


def test_a_split_sets_exploration_beside_the_outcome_it_should_buy():
    t = {"counters": {}, "spread": [], "shares": {},
         "splits": {"plan passed review first time": {"outcome": "first_pass_ok", "by": "reads", "at": 15}}}
    rows = [dict(_run(i, first_pass_ok=int(i < 3), reads=20 if i < 4 else 2), source="local") for i in range(6)]
    [c] = traces.cohorts(rows, t)
    assert c["splits"]["plan passed review first time"][:3] == ((3, 6), (3, 4), (0, 2))


def test_the_cohort_line_says_how_many_runs_it_can_see_inside(cfg):
    run = _cfg(cfg, [_run(0, traced=1, recompiled=1), _run(1, tokens=5), _run(2, tokens=5)])
    text = "\n".join(traces.section(cfg, 7, run_fn=run))
    assert "**local strategy**: 3 runs (0); traced 1/3 33% (-): trace counters below cover only those" in text


def test_a_bar_can_differ_by_source():
    t = {"counters": {"tokens": {"bad_at": 100, "by_source": {"staging": 500}}}, "spread": [], "shares": {}}
    rows = [dict(_run(0, tokens=400), source="staging"), dict(_run(0, tokens=400), source="local")]
    assert {c["source"]: c["lines"][0]["hit"] for c in traces.cohorts(rows, t)} == {"staging": 0, "local": 1}


def test_the_digest_adds_cohorts_once_a_day_and_names_an_unreadable_source(cfg):
    _cfg(cfg, [])
    bad = lambda cmd, **kw: types.SimpleNamespace(returncode=1, stdout="", stderr="connection refused")
    assert "- not read: local: not read (connection refused)" in traces.section(cfg, 7, run_fn=bad)
    cohort = lambda c, days: ["## Trace cohorts", "", "**local chat**: 30 runs (25)"]
    assert digest.run(cfg, prs_fn=lambda c, s: [], traces_fn=cohort).startswith("digest: wrote")
    [m] = bus.inbox(cfg.db, "planner")
    assert "Trace cohorts are in it" in m["text"]
    assert "waiting" in digest.run(cfg, prs_fn=lambda c, s: [], traces_fn=cohort)    # not again the same day
