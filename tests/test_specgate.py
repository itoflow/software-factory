from factory import bus, ships, specgate, tracker


def finished_run(cfg, name, kind):
    d = cfg.path("runs", name)
    d.mkdir(parents=True)
    (d / "kind").write_text(kind + "\n")
    (d / "last.md").write_text("review\n")


def test_other_asks_pass_and_a_spec_ask_needs_both_lines(cfg):
    assert specgate.check("Merge #4", "", cfg) is None
    assert "no cross-family review recorded" in specgate.check("Spec approved for the export?", "", cfg)


def test_the_reviewer_must_come_from_another_family(cfg):
    finished_run(cfg, "export-spec-review", "codex")
    ask = "Spec by: codex\nCross-family review: export-spec-review"
    assert "the family that wrote the spec" in specgate.check("Spec approved?", ask, cfg)
    assert specgate.check("Spec approved?", ask.replace("codex\n", "Opus\n"), cfg) is None
    assert specgate.check("Spec approved?", "Spec by: gemini\nCross-family review: claude: a subagent read the whole spec", cfg) is None
    assert "no finished run" in specgate.check("Spec approved?", "Spec by: claude\nCross-family review: missing-run", cfg)


def test_a_retired_family_neither_writes_nor_reviews(cfg):
    cfg["spec_review"]["retired"] = ["codex"]
    finished_run(cfg, "r1", "codex")
    assert "retired" in specgate.check("Spec approved?", "Spec by: claude\nCross-family review: r1", cfg)
    assert "retired" in specgate.check("Spec approved?", "Spec by: codex\nCross-family review: claude: an agent read it all", cfg)


def test_the_sweep_pulls_an_unreviewed_spec_ask_and_tells_its_owner(cfg):
    con = ships.connect(cfg.db)
    tracker.add(con, "spec-a", "t", "Spec approved for the export?", tier=1, owner="planner")
    tracker.add(con, "spec-b", "t", "Spec approved for the import?", tier=1,
                ask="Spec by: claude\nCross-family review: gemini: the review thread read the spec and its tests")
    out = specgate.gate(con, cfg)
    assert len(out) == 1 and out[0].startswith("PULLED spec-a")
    assert tracker.get(con, "spec-a")["tier"] == 0 and tracker.get(con, "spec-b")["tier"] == 1
    assert bus.inbox(cfg.db, "planner")[0]["text"].startswith("SPEC GATE: spec-a")
    cfg["spec_review"]["ask_pattern"] = ""
    tracker.set_fields(con, "spec-a", "t", {"tier": 1})
    assert specgate.gate(con, cfg) == []
