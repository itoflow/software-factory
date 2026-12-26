"""'ship paths': a path setting that matches no file means its check looks at nothing."""
import subprocess

from factory import bus, ships


class Host:
    def __init__(self, files):
        self.files, self.asked = files, []

    def files_on(self, branch):
        self.asked.append(branch)
        return self.files


def test_a_folder_that_moved_is_named_and_the_router_hears_when_asked(cfg, capsys):
    cfg["ships"].update(ui_paths=["^web/app/", "^client/"], pairs=[{"touch": "^prompts/", "need": "^evals/new/", "line": "Evals:"}])
    host = Host(["client/web/app/page.tsx", "prompts/a.md"])
    assert ships.main(["paths"], cfg, host) == 1
    out = capsys.readouterr().out
    assert "ui_paths: ^web/app/" in out and "^client/" not in out and "pairs" not in out
    assert host.asked == ["main"] and bus.inbox(cfg.db, "router", peek=True) == []
    ships.main(["paths", "--notify"], cfg, host)
    assert "ui_paths: ^web/app/" in bus.inbox(cfg.db, "router", peek=True)[0]["text"]
    cfg["ships"]["ui_paths"] = ["^client/"]
    assert ships.main(["paths"], cfg, host) == 0


def test_no_list_of_files_is_not_a_pass(cfg, capsys):
    assert ships.main(["paths"], cfg, Host(None)) == 2
    assert "not checked" in capsys.readouterr().out


def test_the_files_are_read_from_a_fresh_copy_of_the_branch(tmp_path):
    def git(where, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], cwd=where, check=True, capture_output=True)
    up, here = tmp_path / "up", tmp_path / "here"
    up.mkdir()
    git(up, "init", "-q", "-b", "main")
    (up / "old.txt").write_text("x")
    git(up, "add", "."), git(up, "commit", "-qm", "one")
    git(tmp_path, "clone", "-q", str(up), str(here))
    git(here, "remote", "set-branches", "origin", "other")   # a clone that does not follow main
    git(tmp_path, "clone", "-q", "-o", "upstream", str(up), str(tmp_path / "there"))
    git(up, "mv", "old.txt", "néw.txt"), git(up, "commit", "-qm", "two")
    assert ships.Git(str(here), "origin/main").files_on("main") == ["néw.txt"]
    git(tmp_path / "there", "remote", "add", "origin", str(tmp_path / "fork"))   # a fork beside the repo that takes the pull requests
    assert ships.Git(str(tmp_path / "there"), "upstream/main").files_on("main") == ["néw.txt"]
    assert ships.Git(str(tmp_path / "moved"), "origin/main").files_on("main") is None
    git(here, "remote", "set-url", "origin", str(tmp_path / "gone"))
    assert ships.Git(str(here), "origin/main").files_on("main") is None
