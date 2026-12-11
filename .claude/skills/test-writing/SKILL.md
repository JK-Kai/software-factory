---
name: test-writing
description: What tests to write for a change and how. Use when implementing a feature or fix, and when reviewing a change's tests.
---

# Tests that earn their place

- **A bug fix** gets a test that fails without the fix and passes with it.
- **A behaviour change** gets tests of what a user or caller observes: outputs, rendered text,
  stored data, errors. Not private functions, call counts or CSS classes.
- **A purely visual change** needs no new test unless it changes behaviour or accessibility.

Use the repo's existing test tools, file layout and helpers. Don't add a test framework.

Each test checks one behaviour and has a name that says which. Keep fixtures small and local.
A test that would still pass if the feature were deleted is not a test; remove it.

Run the narrowest set of tests first while you work, then the repo's full check
(`bash factory/checks.sh`) before you finish.
