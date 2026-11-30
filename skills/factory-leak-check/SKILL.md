---
name: factory-leak-check
description: Publish files from a private agent setup without leaking names - a private deny-list kept outside the repo, a scan of every tracked file and the whole git history, a secrets scanner in a pre-commit hook and in CI. Use before making any repo public or pushing material drawn from private notes.
---

# Leak check

A public repo built from private notes leaks through small things: a first
name in an example, an issue number in a commit message, a home path in a
config, an author email in the history.

## The deny-list

A plain file, **kept outside the repo**, never committed:

```text
# whole words, any case
Acme Corp
re:\bPROJ-\d+          # a regex
re:(?-i:\bZed\b)       # case-sensitive, for short names that are also words
```

Build it from what you read: people, customers, internal product and code
names, hostnames and domains, database names, chat channels, issue-id
patterns, account ids, home paths, machine names. Point `FACTORY_DENYLIST` at it.

## The checks

```sh
FACTORY_DENYLIST=~/private/denylist.txt factory leakcheck
FACTORY_DENYLIST=~/private/denylist.txt factory leakcheck --staged
gitleaks git .
```

- `factory leakcheck`: every tracked file, every path, the whole history
- `factory leakcheck --staged`: what you are about to commit
- `gitleaks git`: secrets, whole history


`factory leakcheck` prints `file:line` and the deny-list line number, never the
term itself, so a CI log doesn't publish what it guards.

- **Pre-commit hook**: `git config core.hooksPath hooks`. It runs gitleaks on
  staged changes and the deny-list check on staged files when `FACTORY_DENYLIST`
  is set.
- **CI**: the workflow runs gitleaks on the full history, and the deny-list
  check when the repo has a `DENYLIST` secret holding the file's contents.

## Habits

- Start the public repo with fresh history. Never copy history from a private repo.
- Set a neutral commit author in the repo (`git config user.name` and
  `user.email`): the author line is in every commit.
- Write examples with a toy project and placeholder names from the start.
- Before going public: a second model reads every file and the full log
  against the deny-list, and a person who knows the private side reads it too.
