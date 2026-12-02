from factory import bus, digest


def _send(cfg, n, sender="alpha"):
    for i in range(n):
        bus.send(cfg.db, "beta", f"finding {i}", sender)


def test_digest_waits_for_enough_then_sends_once(cfg):
    _send(cfg, 2)
    _send(cfg, 3, sender="watch")
    assert "waiting" in digest.run(cfg, prs_fn=lambda c, s: [])
    _send(cfg, 1)
    out = digest.run(cfg, prs_fn=lambda c, s: [])
    assert out.startswith("digest: wrote")
    [m] = bus.inbox(cfg.db, "planner")
    assert m["text"].startswith("DIGEST: 3 bus messages")
    files = list((cfg.home / "digests").glob("digest-*.md"))
    assert len(files) == 1 and "finding 0" in files[0].read_text() and "watch" not in files[0].read_text()
    assert "waiting" in digest.run(cfg, prs_fn=lambda c, s: [])
    assert bus.inbox(cfg.db, "planner") == []


def test_new_pull_requests_alone_trigger_a_digest(cfg):
    cfg["digest"]["prs"] = True
    pr = {"number": 7, "title": "Add x", "createdAt": "2026-01-01T00:00:00Z", "url": "https://example.invalid/7"}
    out = digest.run(cfg, prs_fn=lambda c, s: [pr])
    assert out.startswith("digest: wrote")
    assert "1 new pull requests" in bus.inbox(cfg.db, "planner")[0]["text"]
