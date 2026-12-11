---
name: pr-writing
description: How to write commit messages and pull request titles and bodies for this repo. Use when committing or opening a PR.
---

# Commits and pull requests

Follow the repo's own conventions first (a PR template, commit style in `git log`). Otherwise:

## Commits

- Subject: imperative, under 72 characters, says what changes ("Show closed parks in grey").
- Body when needed: why, not how. Wrap at 72.

## PR title

The behaviour after the change, in plain words. Not the ticket number, not "fix stuff".

## PR body

Write for a reviewer who has 2 minutes:

1. **What changes**: one or two sentences about the behaviour, before and after.
2. **Why**: the problem, if the title doesn't make it obvious.
3. **How to check**: the command or the screen to look at.
4. **Assumptions and skipped work**: anything you decided without asking, and anything left out.

Short sentences, active voice, common words. Don't paste test output or a file list: CI and
the diff show those. Don't add "Closes #n": the factory links and closes the issue itself.
