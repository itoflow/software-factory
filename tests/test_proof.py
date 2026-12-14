from factory import proof

CFG = {"ui_paths": [r"^web/app/"], "user_paths": [r"^api/src/"]}
SHOT = '<img src="https://github.com/o/r/blob/0123abc/pr-shots/7/a.png?raw=true">'
BADGE = '<img src="https://badges.example.com/review.svg">'


def body(walk: str, extra: str = "") -> str:
    return f"Summary\n\n## Local stack walk\n{walk}\n\n## Notes\n{extra}"


def test_a_badge_or_a_local_path_is_not_a_screenshot():
    files = ["web/app/page.tsx"]
    assert any("no screenshots" in x for x in proof.check(files, body("walked it", BADGE), CFG))
    out = proof.check(files, body("![s](/home/me/shot.png)"), CFG)
    assert any("local path (/home/me/shot.png)" in x for x in out) and any("no screenshots" in x for x in out)
    assert proof.check(files, body(SHOT), CFG) == []


def test_other_code_a_user_sees_must_say_so():
    files = ["api/src/routes.ts"]
    assert any("User-visible" in x for x in proof.check(files, "Summary", CFG))
    assert proof.check(files, "User-visible: no - internal metric only", CFG) == []
    assert any("no 'Local stack walk'" in x for x in proof.check(files, "User-visible: yes", CFG))
    assert proof.check(files, "User-visible: yes\n" + body(SHOT), CFG) == []


def test_off_without_paths_and_quiet_for_other_files():
    assert proof.check(["web/app/page.tsx"], "", {}) == []
    assert proof.check(["docs/x.md"], "", CFG) == []
