# Temporary Next-Chat Prompt — Wyrd Steam Event Checks

> **Temporary handover file. Remove this file before merging this branch into `main`.**
> Do not merge this file into `main`.

Repository: https://github.com/JaspreetSingh199/Wyrd

Branch: `v1-extension-downgrader`

Current branch head at last handover update: `a022db50675398418814edd728d5feef2f54f44e` (CI trigger change was committed later as `fe95774562a86b203f6a06ac7511daaae4d34173`).

Never work on `main`.

## What we are doing

We are checking what Steam's output listener tells us when someone types a command into Steam Console.

Wyrd must not run Steam Console commands yet. We are only watching events from commands typed by the user.

## Live tests from the user's Steam session

The user shared screenshots for these tests:

| Test | Commands typed manually | Backend input | Backend info | Total backend |
|---|---:|---:|---:|---:|
| Idle | 0 | 0 | 0 | 0 |
| One command | 1 | 1 | 1 | 2 |
| Three commands | 3 | 3 | 3 | 6 |

All tests showed:
- CEF console events: 0
- Listener cleanup: confirmed
- No Steam Console command was run by Wyrd

### Visible event times

One-command test:
- Event 1: 2563.092 ms, backend, input
- Event 2: 2573.534 ms, backend, info
- Difference: 10.442 ms

Three-command test, visible bottom rows:
- Event 4: 2887.696 ms, backend, info
- Event 5: 3315.034 ms, backend, input
- Event 6: 3419.727 ms, backend, info

The three-command screenshot says samples were not truncated. Rows 1–3 were above the visible scroll area and were not included in the screenshot.

## Current understanding

The events closely match manual Steam Console submissions:
- Idle session: no events.
- One typed command: one input and one info event.
- Three typed commands: three input and three info events.

For the one-command test, input came before info, 10.442 ms apart.

This is good evidence of a relationship, but we do not know Steam's exact meaning for either category. Do not claim that input or info proves a command was accepted, started, completed, or succeeded.

## Current code

- Commit `8f81fba` added event sequence numbers and elapsed time.
- Commit `e0cf82e` added the expandable Show Details section in the listener result dialog.
- The details show sequence, time, channel, category, truncation and cleanup.
- The report only displays allowlisted metadata. It must not show raw Steam output or console arguments.
- Commit `7156759` added this temporary handover file.

## CI status

Workflow #46747148249:
https://github.com/JaspreetSingh199/Wyrd/actions/runs/46747148249

The release-bundle job passed. The test job was cancelled during the Qt main-window construction step. Python compilation and unit tests were skipped. This run was for commit `e0cf82e`, before the handover-file commit. Run CI again on the current branch head `7156759` and check its final result before saying tests passed.

## Next steps

1. Check current branch head and run CI for it.
2. Test two different harmless Steam Console queries, one at a time. Do not use a depot download for this test.
3. Compare event counts, order and timing for each query.
4. Check whether the same input/info pattern happens for different commands.
5. Only make code changes when test results support them.

## Safety rules

- Never work on `main`.
- Never call `ExecCommand`.
- Never start a depot download through Wyrd.
- Never access Steam credentials.
- Keep CDP connections on loopback.
- Never change Skyrim AppID 489830's Proton prefix or saves.
- Never change MO2 profiles, mods, downloads or load order.
- Never stop Steam, MO2 or Skyrim automatically.
- Keep the manual three-depot Copy / Mark complete workflow working.

## How to continue

Continue hands-on work in this repository and this branch. Use simple language with the user. Explain what changed and why. Do not claim a test passed until its result is checked.

At the end of the next chat, update this temporary handover file if needed and give the user another copy-and-paste prompt. Remove this file before merging into `main`.
