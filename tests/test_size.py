"""size.py: every pull request shows its line split; a large one needs a subtraction pass."""
from factory import ships, size

CFG = {"subtraction": {"prod": 500, "new_file": 350, "test": 800, "test_ratio": 2, "prod_and_test": 1500},
       "clearance": {"prod": 1000, "prod_and_test": 2500}}
WHY = "Subtraction pass: one writer owns the new table; dropped the backfill job and a second cache."


def f(name, add, rm=0, status="modified"):
    return {"filename": name, "additions": add, "deletions": rm, "status": status}


def test_each_path_lands_in_its_part():
    for p, k in (("src/a.py", "prod"), ("tests/test_a.py", "test"), ("src/a.test.ts", "test"),
                 ("src/db.test.fixture.ts", "test"), ("src/View.test-fixture.tsx", "test"),
                 ("web/src/test-fixtures/chat.ts", "test"), ("src/__fixtures__/turn.json", "test"),
                 ("runtime/launch_spec.py", "prod"), ("scripts/generate-api-spec.ts", "prod"), ("public/llms-full.txt", "generated"), ("src/test-support/env.ts", "test"), ("db/migrations/1.sql", "migration"),
                 ("uv.lock", "generated"), ("src/models.generated.ts", "generated"), ("data/cases.csv", "generated"),
                 ("frontend/package.json", "prod"), ("app/alembic/versions/1a2b_add.py", "migration"),
                 ("samples/guestbook/wire_gen.go", "generated"), ("poetry.lock", "generated"),
                 ("cypress/e2e/login.cy.ts", "test"), ("src/__tests__/__snapshots__/a.test.js.snap", "generated"),
                 ("docs/a.md", "docs")):
        assert size.kind(p) == k, p
    assert size.kind("src/a.py", {"test_paths": r"^src/"}) == "test"


def test_off_by_default_and_a_small_change_only_prints_its_split():
    assert size.check([f("src/a.py", 900)], "", {}) == []
    out = size.check([f("src/a.py", 120, 4), f("tests/test_a.py", 80)], "", CFG)
    assert out == ["LOC: production +120 -4 (largest: a.py +120); test +80 -0 (0.7x production); generated +0 -0; "
                   "migrations +0 -0; docs +0 -0"]


def test_a_large_change_needs_a_subtraction_pass_and_generated_lines_never_count():
    files = [f("src/writer.py", 740, 30), f("tests/test_writer.py", 1240, 190), f("db/migrations/9.sql", 64, 0, "added")]
    out = size.check(files, "Adds a writer.", CFG)
    assert len(out) == 2 and out[1].startswith("BLOCK: 740 production lines") and "1980 production and test" in out[1]
    assert len(size.check(files, WHY, CFG)) == 1
    assert len(size.check(files, "Subtraction pass: none", CFG)) == 2
    assert len(size.check(files, "Subtraction pass:\none writer owns the new table and the backfill job is gone.", CFG)) == 2
    assert len(size.check([f("src/a.py", 100), f("uv.lock", 9000), f("data/big.csv", 20000)], "", CFG)) == 1
    assert size.check([f("src/new.py", 360, status="added")], "", CFG)[1].startswith("BLOCK: new production file")
    assert len(size.check([f("src/a.py", 200), f("src/a.test.ts", 900)], "", CFG)) == 2


def test_a_very_large_change_also_needs_a_clearance_line():
    files = [f("src/netting.py", 1200), f("tests/test_netting.py", 1500)]
    out = size.check(files, WHY, CFG)
    assert len(out) == 2 and "Size cleared by" in out[1]
    assert len(size.check(files, WHY + "\nSize cleared by: architect #412", CFG)) == 1
    assert len(size.check(files, WHY + "\nSee architect #412", CFG)) == 2
    assert len(size.check(files, WHY + "\nSize cleared by:\nFixes #42", CFG)) == 2


def test_ship_ready_carries_the_size_lines():
    d = {"head": "abc", "draft": False, "merge": "CLEAN", "open_threads": 0, "checks": ["pass"], "files": ["src/a.py"],
         "body": "", "patches": [f("src/a.py", 700)]}
    lines, ok = ships.ready_report("4", d, proof_cfg={"size": CFG})
    assert not ok and any(x.startswith("LOC: production +700") for x in lines)
    assert ships.ready_report("4", {**d, "body": WHY}, proof_cfg={"size": CFG})[1]
