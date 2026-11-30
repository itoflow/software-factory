import json
import time

from factory import cost


def line(ts, model, out=10, cw=0, mid=None, **extra):
    d = {"type": "assistant", "timestamp": ts, "message": {"id": mid or ts + model, "model": model,
         "usage": {"input_tokens": 5, "output_tokens": out, "cache_read_input_tokens": 100, "cache_creation_input_tokens": cw}}}
    d.update(extra)
    return json.dumps(d)


def test_counts_turns_dedupes_and_flags(cfg, tmp_path):
    root = tmp_path / "projects" / "p"
    root.mkdir(parents=True)
    now = time.time()
    ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - 600))
    rows = [line(ts, "claude-opus-9", mid=f"m{i}") for i in range(130)]
    rows.append(line(ts, "claude-opus-9", mid="m0"))  # duplicate id: counted once
    rows.append(line(ts, "<synthetic>", mid="s"))
    rows += [json.dumps({"type": "system", "subtype": "compact_boundary", "timestamp": ts})] * 3
    (root / "sess.jsonl").write_text("\n".join(rows))
    cfg["cost"]["transcripts"] = str(tmp_path / "projects")
    rep = cost.sweep(cfg, hours=4, now_epoch=now)
    s = rep["sessions"][0]
    assert s["turns"] == 130 and s["models"] == {"opus": 130} and s["compactions"] == 3
    assert any(f.startswith("TURN-STORM") for f in rep["flags"])
    assert any(f.startswith("COMPACT-CHURN") for f in rep["flags"])
    assert rep["priced"] is False and "no prices set" in cost.summary_line(rep)


def test_prices_apply_per_family(cfg, tmp_path):
    root = tmp_path / "projects" / "p"
    root.mkdir(parents=True)
    ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 60))
    (root / "s.jsonl").write_text(line(ts, "claude-haiku-9", out=1_000_000))
    cfg["cost"]["transcripts"] = str(tmp_path / "projects")
    cfg["cost"]["prices"] = {"haiku": {"output": 2.0}}
    rep = cost.sweep(cfg, hours=1)
    assert rep["total_spend"] == 2.0


def test_family():
    assert cost.family("claude-sonnet-9-1") == "sonnet"
    assert cost.family("other-model") == "other"
