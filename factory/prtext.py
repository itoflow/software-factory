"""A pull request's description is read by a person who knows nothing of the agents' work.

Checks ask for lines of proof, and agents answer each with a line, so the page grows into a log: a reviewer's fault
list, commands, names of sessions and rounds. The person who merges it cannot find what changed. With
ships.description set, 'ship ready' reads the page as the code host renders it and looks at what shows when it opens,
so of a closed fold (<details>) only its label counts:

- words: at most this many;
- names: a regular expression for your own names for work (batches, sessions, message numbers). Also read in the title;
- link: a regular expression for the address of the issue or spec. A bare issue number is no link. A pull request
  without an issue says 'Issue: none, <why>'.

Lines of proof go under <details><summary>For the checks</summary>, with an empty line after it. The other checks read
the whole text, so they still find them there.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser

WORD = re.compile(r"[A-Za-z0-9][\w.,'%/-]*")
NO_ISSUE = re.compile(r"^[^\w\n]*issue:[^\w\n]*none\b[^\w\n]*\w+", re.I | re.M)   # the reason stands on the same line
BLOCKS = {"p", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "summary", "div"}


class Shown(HTMLParser):
    """The text and links a rendered page shows when it opens: of a closed fold, only its label (<summary>)."""

    def __init__(self, html: str):
        super().__init__()
        self.parts, self.links, self.folds, self.code = [], [], [], 0
        self.feed(html)
        self.close()
        self.text = "".join(self.parts)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "details":
            self.folds.append(["open" not in attrs] * 2)   # is it closed; is what comes next in it hidden
        elif tag == "summary" and self.folds:
            self.folds[-1][1] = False
        elif tag == "pre":
            self.code += 1
        if self.shows():
            if tag == "a" and attrs.get("href"):
                self.links.append(attrs["href"])
            if tag in BLOCKS:
                self.parts.append("\n")
            if tag in ("td", "th"):
                self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag == "details" and self.folds:
            self.folds.pop()
        elif tag == "summary" and self.folds:
            self.folds[-1][1] = self.folds[-1][0]
        elif tag == "pre" and self.code:
            self.code -= 1

    def shows(self):
        return not any(hidden for _, hidden in self.folds)

    def handle_data(self, data):
        if self.shows():
            self.parts.append(re.sub(r"(?m)^(\W*issue:)", r"code \1", data, flags=re.I) if self.code else data)


def check(title: str, html: str, cfg: dict) -> list[str]:
    """html: the description as the code host renders it. cfg: ships.description; {} turns it off, and so does leaving
    out a key for that part."""
    if not cfg:
        return []
    page, out, rules = Shown(html), [], {}
    for key in ("names", "link"):
        try:
            rules[key] = re.compile(cfg[key]) if cfg.get(key) else None
        except re.error as e:
            return [f"BLOCK: ships.description.{key} is not a valid regular expression ({e}); fix the setting"]
    n = len(WORD.findall(page.text))
    if cfg.get("words") and n > cfg["words"]:
        out.append(f"BLOCK: the description shows {n} words; at most {cfg['words']}. Say what was wrong, what changes, how you know it works "
                   "and what is not proven. Fold the rest under <details><summary>For the checks</summary>")
    names = sorted({m.group(0) for m in rules["names"].finditer(title + "\n" + page.text)}) if rules["names"] else []
    if names:
        out.append(f"BLOCK: our own names for work, which a reader cannot look up: {', '.join(names[:8])}. Say what the thing is, or fold it")
    if rules["link"] and not any(rules["link"].search(x) for x in page.links) and not NO_ISSUE.search(page.text):
        out.append("BLOCK: no link to an issue or spec that a reader can click. Add it at the top, or a line 'Issue: none, <why>'")
    return out
