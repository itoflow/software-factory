"""Skills, docs and templates name the job, never the model: models change, the role table ([roles]) is the one place
a model is named. Extend MODEL when a new family's names appear."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODEL = re.compile(r"\b(?:opus|sonnet|haiku|gpt-\d[\w.-]*|gemini-\d[\w.-]*|claude-[a-z]+-\d[\w.-]*|o[1-9]-(?:mini|pro)|llama-?\d|mistral-\w+)\b",
                   re.IGNORECASE)


def test_skills_and_docs_name_no_model():
    hits = []
    for sub in ("skills", "docs", "examples", "README.md"):
        base = ROOT / sub
        for p in ([base] if base.is_file() else base.rglob("*")):
            if p.is_file() and p.suffix in {".md", ".toml", ".tsv", ".txt", ".yaml", ".yml", ""}:
                for n, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
                    if MODEL.search(line):
                        hits.append(f"{p.relative_to(ROOT)}:{n}: {line.strip()[:80]}")
    assert not hits, "name the job, not the model:\n" + "\n".join(hits)
