import subprocess

from factory import leakcheck


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
                        "HOME": str(repo), "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"})


def test_finds_words_regexes_paths_and_history(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "ok.md").write_text("nothing here\n")
    (repo / "bad.md").write_text("line one\nmeet Zorblax today\n")
    (repo / "acme-notes.md").write_text("fine\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "mention PROJ-123 in history")
    deny = tmp_path / "deny.txt"
    deny.write_text("# comment\nzorblax\nacme\nre:\\bPROJ-\\d+\n")
    pats = leakcheck.load_denylist(str(deny))
    hits = leakcheck.scan(str(repo), pats)
    assert "bad.md:2: matches deny-list entry on line 2" in hits
    assert any(h.startswith("path ***-notes.md") for h in hits)
    assert any(h.startswith("git-log") and "line 4" in h for h in hits)
    assert not any("Zorblax" in h or "acme" in h.split(":")[-1] for h in hits)  # never echo the term


def test_whole_words_only(tmp_path):
    deny = tmp_path / "d.txt"
    deny.write_text("cat\n")
    pats = leakcheck.load_denylist(str(deny))
    assert leakcheck.scan_text("f", "concatenate", pats) == []
    assert leakcheck.scan_text("f", "the Cat sat", pats)


def test_main_needs_a_denylist(monkeypatch):
    monkeypatch.delenv("FACTORY_DENYLIST", raising=False)
    assert leakcheck.main([]) == 2


def test_history_finds_removed_files_and_masks_paths(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "old.md").write_text("call Zorblax\n")
    (repo / "zorblax-plan.md").write_text("plain\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "first")
    git(repo, "rm", "-q", "old.md", "zorblax-plan.md")
    (repo / "new.md").write_text("clean\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "second")
    deny = tmp_path / "deny.txt"
    deny.write_text("zorblax\n")
    pats = leakcheck.load_denylist(str(deny))
    hits = leakcheck.scan(str(repo), pats)
    assert any(h.startswith("history ") and "old.md:1:" in h for h in hits)
    assert any("***-plan.md" in h for h in hits)
    assert not any("zorblax" in h.lower() for h in hits)
    assert leakcheck.scan(str(repo), pats, history=False) == []
