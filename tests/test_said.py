import json

from factory import decided, said
from factory.watch import nudge_line


def jl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))  # compact, as the harnesses write


def user(uid, text, **extra):
    return {"type": "user", "uuid": uid, "timestamp": "2026-01-02T03:04:05Z", "message": {"role": "user", "content": text}, **extra}


def point_at(cfg, tmp_path):
    cfg["said"]["claude"] = str(tmp_path / "claude" / "*" / "*.jsonl")
    cfg["said"]["codex"] = str(tmp_path / "codex" / "**" / "*.jsonl")


def codex_meta(**payload):
    return {"type": "session_meta", "payload": {"originator": "codex-tui", "source": "cli", "cwd": "/work", **payload}}


def codex_msg(text, at):
    return {"type": "response_item", "timestamp": at, "payload": {"type": "message", "role": "user", "id": at,
                                                                  "content": [{"type": "input_text", "text": text}]}}


def test_each_reader_keeps_only_the_owners_typed_turns(cfg, tmp_path):
    point_at(cfg, tmp_path)
    jl(tmp_path / "claude" / "proj" / "aaaaaaaa-1.jsonl", [
        user("u1", "decision: fully invested in steps, 90 and 99", origin={"kind": "human"}),
        user("u2", nudge_line("builder") + " about steps"),
        user("u3", "steps finished", origin={"kind": "task-notification"}),
        user("u4", "<command-name>/steps</command-name>"),
        user("u5", "steps in meta", isMeta=True),
        user("u6", "steps in a compaction summary", isCompactSummary=True),
        user("u7", "steps in a side chain", isSidechain=True),
        user("u8", "Caveat: steps were run by the harness"),
        user("u9", [{"type": "tool_result", "content": "steps output"}]),
        user("u10", [{"type": "text", "text": "steps in a text block"}]),
        user("u11", "STEPS from a program: custom start", origin={"kind": "human"}),
    ])
    cfg["said"]["not_owner"] = ["STEPS from a program"]
    runs = cfg.path("runs", "r1")
    codex = tmp_path / "codex" / "2026" / "01"
    uid = "sessaaaa-zzzz-zzzz-zzzz-zzzzzzzzzzzz"
    jl(codex / f"rollout-2026-01-01T10-00-00-{uid}.jsonl",
       [codex_meta(), codex_msg("# AGENTS.md instructions for /work steps", "a"), codex_msg("take over as router; steps next", "2026-01-01T10:00:00Z")])
    jl(codex / "rollout-2026-01-02T10-00-00-sessbbbb-zzzz-zzzz-zzzz-zzzzzzzzzzzz.jsonl",
       [codex_meta(writable_roots=[str(runs)]), codex_msg("steps from a run the factory started", "b")])
    jl(codex / "rollout-2026-01-03T10-00-00-sesscccc-zzzz-zzzz-zzzz-zzzzzzzzzzzz.jsonl",
       [codex_meta(originator="codex_exec"), codex_msg("steps from an exec run", "c")])
    jl(codex / "rollout-2026-01-04T10-00-00-sessdddd-zzzz-zzzz-zzzz-zzzzzzzzzzzz.jsonl",
       [codex_meta(source={"subagent": "x"}), codex_msg("steps from a subagent", "d")])

    con = said.connect(said.index_path(cfg))
    assert said.refresh(con, cfg) == 3
    texts = sorted(r[0] for r in said.search(con, "steps"))
    assert texts == ["decision: fully invested in steps, 90 and 99", "steps in a text block", "take over as router; steps next"]
    assert said.refresh(con, cfg) == 0  # nothing new in the files: nothing read, nothing added
    out = said.render(said.search(con, "fully invested"), "fully invested")
    assert out == ["  2026-01-02 03:04Z claude aaaaaaaa decision: fully invested in steps, 90 and 99"]


def test_a_refresh_reads_only_appended_bytes_and_waits_for_a_whole_line(cfg, tmp_path):
    point_at(cfg, tmp_path)
    f = tmp_path / "claude" / "proj" / "bbbbbbbb-2.jsonl"
    jl(f, [user("a", "first note about pricing")])
    con = said.connect(said.index_path(cfg))
    assert said.refresh(con, cfg) == 1
    offset = con.execute("SELECT offset FROM files WHERE path=?", (str(f),)).fetchone()[0]
    assert offset == f.stat().st_size
    half = json.dumps(user("b", "second note about pricing"), separators=(",", ":"))
    with f.open("a") as fh:
        fh.write(half[:30])  # a line the harness has not finished writing
    assert said.refresh(con, cfg) == 0
    with f.open("a") as fh:
        fh.write(half[30:] + "\n")
    assert said.refresh(con, cfg) == 1
    assert sorted(r[0] for r in said.search(con, "pricing")) == ["first note about pricing", "second note about pricing"]


def test_a_phrase_beats_the_same_words_apart_and_hits_are_capped(cfg, tmp_path):
    point_at(cfg, tmp_path)
    rows = [user("a", "retry failed runs twice"), user("b", "runs that failed: retry later")] + [user(f"c{i}", f"retry failed runs {i}") for i in range(12)]
    jl(tmp_path / "claude" / "p" / "cccccccc-3.jsonl", rows)
    con = said.connect(said.index_path(cfg))
    said.refresh(con, cfg)
    hits = said.search(con, "retry failed runs", hits=10)
    assert len(hits) == 10 and all("retry failed runs" in h[0] for h in hits)
    assert said.search(con, "retry runs failed") == []  # the words in another order are not that phrase
    assert len(said.search(con, "retry runs failed", hits=20, every_word=True)) == 14  # every word, in any order
    assert said.search(con, "!!!") == []


def test_main_prints_hits_per_phrase(cfg, tmp_path, capsys):
    point_at(cfg, tmp_path)
    jl(tmp_path / "claude" / "p" / "dddddddd-4.jsonl", [user("a", "use the weekly cadence for the report")])
    assert said.main(["weekly cadence", "monthly"], cfg=cfg) == 0
    out = capsys.readouterr().out
    assert '== "weekly cadence": 1 hit(s), newest first' in out and "use the weekly cadence" in out
    assert '== "monthly": 0 hit(s)' in out
    assert said.main([], cfg=cfg) == 2


def test_decided_adds_an_owner_said_block_and_is_silent_without_transcripts(cfg, tmp_path):
    assert decided.search(cfg, ["cadence"]) == ["(no answer on the tracker)"]
    assert not said.index_path(cfg).exists()  # no transcripts: no index made either
    point_at(cfg, tmp_path)
    jl(tmp_path / "claude" / "p" / "eeeeeeee-5.jsonl", [user("a", "the report cadence is weekly, not daily")])
    out = decided.search(cfg, ["cadence", "weekly"])
    assert "== Owner said before" in out
    assert any("the report cadence is weekly" in x for x in out)
    assert decided.search(cfg, ["cadence", "monthly"]) == ["(no answer on the tracker)"]
