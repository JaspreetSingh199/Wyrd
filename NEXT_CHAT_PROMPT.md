# Temporary Next-Chat Prompt — Wyrd Steam Event Checks

> **Temporary handover file. Remove this file before merging this branch into `main`.**
> Do not merge this file into `main`.

Repository: https://github.com/JaspreetSingh199/Wyrd

Branch: `v1-extension-downgrader`

Current known commit when this note was written: `e0cf82ef13d4ea4f1c0537ba0b1c4af629a278ff`

Never work on `main`.

## What we are doing

We are checking what Steam's output listener tells us when someone types a command into Steam Console.

Wyrd must not run Steam Console commands yet. We are only watching events from commands typed by the user.

## What the user tested

Three screenshots show these results:

| Test | Commands typed by user | Backend input events | Backend info events | Total |
|---|---:|---:|---:|---:|
| Idle test | 0 | 0 | 0 | 0 |
| One-command test | 1 | 1 | 1 | 2 |
| Three-command test | 3 | 3 | 3 | 6 |

All three tests showed:
- CEF console events: 0
- Listener cleanup: confirmed
- No Steam Console command was run by Wyrd

### Timing shown in the screenshots

One-command test:
- Event 1: 2563.092 ms, backend, input
- Event 2: 2573.534 ms, backend, info
- Time between them: 10.442 ms

Three-command test: the visible bottom of the list showed:
- Event 4: 2887.696 ms, backend, info
- Event 5: 3315.034 ms, backend, input
- Event 6: 3419.727 ms, backend, info

The screenshot says samples were not truncated. The first three rows were above the visible part of the list and were not captured in the screenshot.

## What we think so far

The events seem to match manual Steam Console input:
- No command gave zero events.
- One command gave one input and one info event.
- Three commands gave three input and three info events.

This is a strong match, but we do not know exactly what Steam means by `input` and `info`.

Do not say that either event proves a command was accepted, started, finished, or succeeded.

## Current code

- Commit `8f81fba` added event sequence numbers and elapsed time.
- Commit `e0cf82e` added a Show Details section to the result dialog.
- The details show sequence, time, channel, category, truncation and cleanup status.
- The report only shows safe event metadata. It must not show raw Steam output or console arguments.

## CI status when this note was written

Workflow #46747148249:
https://github.com/JaspreetSingh199/Wyrd/actions/runs/46747148249

The release-bundle job passed. The test job was running after being retried because the first attempt was cancelled. Check its final status before making changes.

## Next steps

1. Check the final CI result.
2. Check the branch head. Do not assume this note's commit is still the latest.
3. Ask the user to test two different harmless Steam Console queries, one at a time. Do not use a depot download for this test.
4. Compare event counts, order and timing for each query.
5. Check whether the same input/info pattern happens for different commands.
6. Only make code changes when the test results support them.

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

Continue hands-on work in this repository and this branch. Use simple language when talking with the user. Explain what changed and why. Do not claim a test passed until its result is checked.

At the end of the next chat, update this temporary handover file if needed and give the user another copy-and-paste prompt. Remember to remove this file before merging into `main`.
