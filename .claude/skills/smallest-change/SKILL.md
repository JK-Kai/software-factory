---
name: smallest-change
description: Make the smallest change that fully solves the task. Use on any implementation or fix, and when reviewing a change for scope creep or over-engineering.
---

# Smallest complete change

The best code is code you don't add. Solve the whole task with as little new code as you can,
then stop.

## Before you write

List every place the change must reach: callers, tests, fixtures, config, exports, docs that
describe the behaviour. That is the scope. Anything else is not.

## Pick the first option that fully works

1. **Does it need to exist?** Skip options, flags and flexibility nobody asked for. Name what
   you skipped in one line of the PR.
2. **Is it already here?** Reuse the repo's helper, component or pattern, the way the
   surrounding code uses it.
3. **Does the platform do it?** Use the standard library or a built-in feature.
4. **Only then write new code**, shaped like the code around it.

## Don't

- Refactor, rename or reformat code the task doesn't touch.
- Add a dependency for something a few lines can do.
- Add abstractions for one caller.
- Leave dead code, commented-out code or debug output.

## Do

- Keep a fix at its cause, not at a symptom downstream.
- Delete code the change makes unused.
- Say in the PR what you didn't do and any risk left.
