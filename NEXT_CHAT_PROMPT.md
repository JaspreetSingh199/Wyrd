# Temporary Next-Chat Prompt — Wyrd Downgrader / MO2

> Temporary handover file. Remove before merging this branch into `main`.
> NEVER work on `main`.

Repository: https://github.com/JaspreetSingh199/Wyrd
Active branch: `v1-extension-downgrader`
Latest code checkpoint reviewed: `463a50fcb6a95320398c0d6b009fab662c788e17`\n\nThe subsequent handover-only commit is `5c23bcd75934661145b617456544529f040376e0`. Resolve the current live branch HEAD from GitHub before editing.\n\nThe handover refresh is committed after that source checkpoint. Resolve the current branch HEAD from GitHub before editing; do not rely on this historical checkpoint as the live ref.

## User's current direction

The user has accepted the current MO2 implementation and asked to leave it alone. The immediate focus is the Skyrim SE full-depot downgrader. They asked that this handover file be kept updated as development continues.

Do not add new side quests or refactor unrelated areas. Keep V1 small and maintainable.

## Latest downgrader work (current session)

Implemented a disk-space preflight and richer Apply confirmation:

- `qt-ui/skyrim_downgrade_transaction.py`
  - Added `inspect_download_space()`: before a new Steam download session, checks free space on the Skyrim game-library filesystem for:
    - the target catalogue's approximate depot download size (20 GB);
    - a staging-copy proxy based on the current Skyrim game-folder regular-file size;
    - a reserve of max(1 GiB, 5% of combined estimate).
  - Symlinks are not followed while estimating the current installed game size.
  - Added `inspect_staging_space()`: immediately before creating the stage, measures unique relative depot files and checks exact staging payload size plus max(1 GiB, 5%) free-space reserve on the staging filesystem. Symlinks/special files are refused.
  - `prepare_staging_directory()` calls the exact staging preflight before creating the temporary staging directory and returns staged size, file count and space metadata.
  - Added `preview_backup_directory()` and optional `backup_directory` argument to `apply_staged_downgrade()`. Apply validates the sibling path/name and rechecks that it does not exist before renaming anything.
- `qt-ui/downgrader_workflow.py`
  - New download sessions run the approximate download+stage disk check before saving session state or opening Steam Console. Existing sessions resume without repeating the new-download estimate.
  - Saves exact stage byte count, file count and space preflight values in the Wyrd session.
  - Apply confirmation now shows source/target runtime, game path, verified staging path, staged payload size and file count, required/available space from the staging preflight, and exact backup destination.
  - Passes that same previewed backup destination into the transaction.
- `qt-ui/ui_pages.py`
  - Updated Start/Resume and Verify/Stage tooltips and safety text to explain disk-space checks and backup details.
- `docs/SKYRIM-DOWNGRADER-DESIGN.md`
  - Updated workflow and transaction requirements to match the implemented disk-space checks and Apply confirmation.

Commits in this work:
- `3209d19f8b521c03230b08a71bab80ac8d3423cf` — add disk-space preflight and backup path planning
- `422c922b9cf7918b17d90170d8c6df29f6efe608` — wire download preflight and detailed Apply confirmation
- `11820a678b23636f7edf6cb55f0237e92f613893` — fail closed on unsafe disk-space paths
- `7f02624b60475327cc098ac50945655b1a290e76` — include space details in Apply confirmation
- `f43dc7629ae9d08579433d759f746350ced69d49` — update UI tooltips
- `5562254bfc8b40bf9161f27136a0c24b9fa1d59c` — update downgrader design document

## Downgrader V1 scope and current implementation

Steam Skyrim Special Edition AppID: `489830`

Supported full-depot targets:
- `1.5.97.0`
- `1.6.640.0`
- `1.6.1170.0`

Manifest source is Jackify Game Downgrader v0.2.7 (released 2026-11-30):
https://github.com/Omni-guides/JackifyGameDowngrader/blob/v0.2.7/games/skyrim_se.json

The pinned nine depot manifest IDs were compared with that upstream JSON and matched.

Core files:
- `qt-ui/downgrader_workflow.py`: session persistence, Steam startup/Console workflow, per-depot UI state, prepare/apply/restore.
- `qt-ui/skyrim_depot_catalog.py`: pinned full-downgrade catalogue.
- `qt-ui/steam_client_downloader.py`: command generation, Steam depot discovery, per-depot completion validation, loopback-only CEF inspection and bounded passive spew listener.
- `qt-ui/downgrade_preflight.py`: read-only /proc checks for Steam, MO2 and Skyrim process state.
- `qt-ui/skyrim_downgrade_transaction.py`: disk-space checks, staging, content conflict checks, executable version validation, directory swap, full backup, rollback and restore.
- `docs/SKYRIM-DOWNGRADER-DESIGN.md`: scope and safety rules.
- Tests exist in `qt-ui/tests/test_downgrade_preflight.py`, `test_skyrim_depot_catalog.py`, `test_skyrim_downgrade_transaction.py`, and `test_steam_client_downloader.py`.

Workflow:
1. Select target.
2. For a new session, disk-space estimate checks approximate depot download + current-game-size stage proxy + reserve.
3. Wyrd starts Steam if needed, opens Steam Console, and copies depot command 1.
4. User manually runs each pinned command and confirms Steam's `Depot download complete` message using Mark complete. Later commands stay locked until the previous depot is confirmed.
5. After all three depots complete, user closes Steam; Wyrd validates one unambiguous Steam content root and all three non-empty depot folders.
6. Exact stage-size preflight runs before creating the stage. Staging merges unique files, accepts duplicate paths only when byte-identical, rejects symlinks/special files, and verifies staged `SkyrimSE.exe` is exactly the requested version.
7. Apply requires Steam/MO2/Skyrim closed and explicit confirmation. It shows current/target version, source game path, stage path, staged bytes/file count, pre-stage free-space figures and exact backup path. It renames the original full game folder to a sibling backup and renames the stage into place; the transaction verifies installed version and attempts rollback on failure.
8. Restore can restore a retained Wyrd backup and retains the currently installed version as another sibling.

## Steam CEF investigation

Optional diagnostics are experimental and read-only:
- Loopback-only ports 8080, 1337, 9222.
- Read-only inspection of `SharedJSContext`, `SteamClient.Console.ExecCommand` and `RegisterForSpewOutput` type availability.
- A bounded 15-second listener counts allowlisted backend/CEF event categories and explicitly unregisters.
- No event text stored.
- **No Steam Console ExecCommand is called.** The supported download workflow remains manual Copy → run → confirm.
- Do not implement automatic Steam command execution without explicit user direction and robust backend completion proof.

## Known limitations / remaining work

1. No actual end-to-end Steam download → depot verify → stage → apply → restore run has been performed by the user yet.
2. Tests and CI are paused by user request. Do NOT run tests or CI unless asked. Do not claim they passed.
3. The pre-download estimate uses the current installed game size as a proxy for stage size and the catalogue's approximate 20 GB download estimate. The exact depot payload is checked again before staging. If a Steam setup stores the content depot on a different filesystem from the detected Skyrim library, revisit the initial estimate to check that volume too.
4. The disk-space estimate currently executes synchronously from Start/Resume; if it causes noticeable UI delay on large installations, move the estimate into a worker without weakening the fail-closed gate.
5. No free-space guarantee can prevent another process consuming disk during copying; failed staging cleans up only the Wyrd-owned stage and leaves the installed game untouched.

## Current MO2 implementation — user accepted; leave it alone

- Header Open MO2 uses MO2's native `--pick` Instance Manager and does not require Wyrd to discover an instance first.
- Per-instance actions:
  - global instances use `--instance`;
  - portable instances are identified from the MO2 executable directory and use the native picker, because passing their basename to `--instance` made MO2 look for a missing global instance under AppData.
- Steam readiness wait and AppID 489830 Proton context are preserved.
- Before first-launch completion and before opening MO2, Wyrd checks the Bethesda Skyrim SE `Installed Path` value. If it already matches the dynamically discovered Proton Windows path, regedit is skipped. If missing/incorrect, it repairs only that value in the existing prefix and verifies `system.reg`.
- Launch readiness and MO2 game-mapping checks no longer depend on the Bethesda registry value.
- Remove MO2 Completely targets only known dedicated MO2 install/instance roots and Wyrd's exact MO2 installer cache. It clears MO2's stale HKCU `CurrentInstance` pointer only; it preserves Bethesda `Installed Path`, the AppID 489830 prefix itself, Skyrim game files and saves. External custom storage is reported and left alone.
- Do not add changes to the above unless the user reports a regression or asks.

## Non-negotiable safety rules

- Never work on `main`.
- Never reset/recreate/replace Steam compatdata/AppID 489830.
- Never touch Skyrim saves, migrate/copy/symlink saves, or modify MO2 profiles/mods/downloads/load order/custom storage.
- Never kill Steam, MO2 or Skyrim.
- Never silently select a Proton compatibility tool.
- Never hardcode S: or Z:; use verified dynamic Proton drive mapping.
- Never use Steam ExecCommand or automate depot downloads in Wyrd.
- Never edit Steam appmanifest/localconfig/update-policy files silently.
- Never delete or mutate Steam-owned depot-cache folders.
- Full downgrade only; no Best of Both Worlds, Creation Kit or GOG in V1.
- Keep registry writes explicit, narrowly scoped and read-back verified.
- Remove this temporary prompt file before merge to `main`.

## Latest static-review pass (continued)

Reviewed the handover and then tightened downgrader transaction edge cases. User asked to keep this prompt file updated. Current source HEAD is `463a50fcb6a95320398c0d6b009fab662c788e17`.

New commits after the prior disk-space pass:
- `cf5343ab860a2e665432d15a3716322a6a137edc` — recheck staging capacity and backup destination before deployment.
- `6937f21eed15f6dc250a0a70f54040762e6289a5` — fail closed on symlinks during initial game size estimate.
- `9a00d456a0ad28f98b92f3327d9385245938e5ff` — hash duplicate depot entries during exact staging space preflight; conflicting same-relative-path contents block staging before stage allocation.
- `4b3e126b453e223ed4c736fca7682e1382194ada` — verify staged destination hash and source content during staging copy.
- `7db3575da5f495a951ebf1169ebc146aab0c5e1b` — verify that source content did not change during copy.
- `463a50fcb6a95320398c0d6b009fab662c788e17` — revalidate retained-game destination before restore swap.

### Current transaction protections
- Initial new-download preflight estimates the target catalogue download (about 20 GB) plus current game-folder size as the stage proxy, plus max(1 GiB, 5% of combined estimate).
- Initial installed-game size walk now refuses symlinks and special filesystem entries instead of silently underestimating.
- Before stage allocation, the exact depot scan measures unique relative-path files, hashes duplicates, rejects conflicting content, checks regular-file/symlink/special-file safety, then checks actual free space plus max(1 GiB, 5% reserve).
- Stage creation re-runs that exact check immediately before allocating the Wyrd-owned temp stage.
- During copy, each unique source is hashed; identical duplicates count once; destination hash and source hash-after-copy must still match. Any mismatch cleans only the Wyrd-owned stage and leaves installed Skyrim untouched.
- Staged executable version must exactly match selected target before Apply.
- Apply confirmation displays current/target version, game/stage paths, stage size/file count, required/free space at last pre-stage check, exact sibling backup destination, rename behaviour and safety consequences.
- Exact previewed backup path is passed to transaction; transaction validates sibling/name, checks destination absent and rechecks parent/destination immediately before renaming the game.
- Restore retains current game in a distinct sibling directory; retained destination is validated for parent and collision/symlink before rename, including an immediate recheck.

### Review scope and remaining caveats
- Static source inspection only. No Python compile, unit tests, CI, GUI run, Steam download or end-to-end downgrade/restore was executed in this pass.
- Existing transaction tests currently cover 9 named cases; they do not yet cover the new disk-space helpers, duplicate-content preflight, source mutation check, or destination collision races.
- Consider adding focused tests for: insufficient initial free space; insufficient exact staging free space; identical duplicate relative paths counted once; conflicting duplicate paths rejected before stage allocation; symlinks/special entries rejected; source mutation/copy hash mismatch cleanup; backup/retained destination collision.
- Exact stage preflight hashes each unique file, then staging hashes files again during copy; this is intentionally conservative but adds I/O for large depots.
- Pre-download estimate checks free space on the detected Skyrim game library filesystem. The Steam content depot may be on a distinct filesystem if the user's Steam library/content configuration differs; detect and check the actual Steam depot filesystem too before calling the estimate comprehensive.
- A free-space check cannot reserve disk blocks. A different process can consume space between check and write; stage failure cleans only Wyrd-owned stage.
- Initial disk scan is currently synchronous in the UI-triggered action; if slow on a large game folder, move it to a worker without weakening its fail-closed gate.
- Verify the full current source syntax before any tests are resumed. Do not infer correctness from successful GitHub writes alone.

### Current branch comparison
- Comparison base: `cfb4d6ea19c3157d89cf7a07d9e2d4fa3fbcefeb`.
- Branch currently ahead by 80 commit(s), behind by 0.
- Temporary `NEXT_CHAT_PROMPT.md` remains in this feature branch and must be deleted before merge to `main`.


## Latest work — Steam depot volume-aware disk preflight

Current code checkpoint: `eb510874ced0c51be69277a770298ec1a867f2ad`. Resolve live HEAD from the branch before further edits.

Commits added in this continuation:
- `6b9e102c85198ec0fb785025257c23a83955295c` — expose existing Steam depot candidate volumes.
- `940351ca83f1adc03f99bff0eea6f9c13bdcea44` — check both game/stage and depot-cache filesystem capacity.
- `7371ab91c0165b115adcf226a52721913ee34edb` — repeat multi-volume disk preflight before new and resumed downloads.
- `df2c2d76e850dc1346c6daa89b4a88255a7a3667` — parse Steam registered library roots from read-only libraryfolders.vdf.
- `2fd271f9dc2f6a29326863837eda485b43851018` — resolve known depot content volume from registered libraries.
- `55e8acd18999c7e2eaca2fc5071d956b4b6c4d31` — repair Steam VDF parser structure.
- `096ede2b7a74302cb1f89c9602bc6b9d2ceaf4b3` — constrain cache volume resolution to the detected game library or unique existing cache.
- `21bc26d46b485015275749826b9b1465934fbed0` — consolidate Steam content candidates around registered library roots.
- `26af89234d0a624d234736fbd4d599771939acfe` — harden VDF parsing and fail closed on unreadable/malformed library config.
- `a39a4ae7267451f821d4a9dd84d31358f74254a0` — repeat depot volume check before staging and persist verified content root.
- `d2583a319210a1045312de05de904dfdadfa4e58` — persist exact registered content candidate.
- `eb510874ced0c51be69277a770298ec1a867f2ad` — update design workflow with current space-check semantics.

### Current volume preflight behaviour
- Steam library paths are read from `steamapps/libraryfolders.vdf`; Wyrd does not modify Steam VDF/configuration files.
- Before first depot output exists, the detected Skyrim library is used as the expected download-cache volume. The current free space on that volume is checked along with the game's staging filesystem.
- If existing `app_489830` content output exists in a registered library, the actual output root takes precedence. Multiple existing output roots block as ambiguous.
- Download preflight runs for both new and resumed sessions; prior checks are not treated as disk reservations.
- Immediately before staging, Wyrd rechecks depot-volume free space, validates that the content root matches a registered Steam library candidate, and persists the root and space report in session state.
- Exact staging preflight still hashes unique relative files, rejects symlinks/special files/conflicting duplicates and checks the game filesystem before creating the stage.

### Important unresolved validation
- The pre-download cache-volume assumption is based on the detected Skyrim library before any app_489830 output exists. This still needs comparison with the actual Steam Client content-output behaviour on the user's CachyOS/Linux install and any separately configured Steam root.
- Current parser supports standard quoted `"path" "..." ` fields. It should be exercised against the actual user's `libraryfolders.vdf` and fixture tests before declaring volume resolution done.
- If Steam puts app content under a client-global root rather than the game's library root, update the resolver using observed, read-only evidence; do not guess or scan every mounted filesystem.
- Resume currently requires the full original target estimate on the depot volume, not just the remaining estimated bytes. This is conservative and may block a nearly completed download with less than the full estimate free. Improve only after we have reliable per-depot remaining-size accounting.
- Depot “Complete” state is still explicit user confirmation. Wyrd does not capture Steam Console output. Directory checks and final staged executable version remain authoritative checks.
- No tests, syntax compilation, CI, GUI, actual depot download, apply or restore were run. Tests/CI remain paused unless user explicitly permits them.

### Next implementation items
1. Compare the read-only Steam library resolver with the actual user libraryfolders.vdf and actual Steam depot output path. Do not ask user for details already in handover; use local machine access only if available or request a single diagnostic output when necessary.
2. Add fixture tests for VDF parsing, multiple libraries, malformed config, symlinked library paths, unique/ambiguous content roots, free-space on separate filesystems, and new/resume checks once tests are permitted.
3. Add depot content mutation/incomplete detection so depot folders are not changing while Wyrd hashes and stages them.
4. Move long VDF/file-size/hash scans into QThreads while keeping fail-closed results and UI loader/interaction lock.
5. Perform a real Steam download → depot verify → stage → apply → restore run before calling the downgrader user-ready.


## Latest review checkpoint — Steam-volume preflight

Latest source changes are through `d1fc9d9f6a5b46f14e82fa92e8b8f56d131819b3` (resolve the live branch ref before editing). The most recent handover-only update is after the code checkpoint; do not infer branch HEAD from older SHA lists.

Additional code commits since the earlier volume-preflight work:
- `d1fc9d9f6a5b46f14e82fa92e8b8f56d131819b3` — remove unused initial single-volume preflight import from the UI workflow.

### Static review notes
- New/resumed download flow now calls `steam_client_content_root_volumes()` and `inspect_download_space_volumes()`; resume no longer skips the current space check.
- Steam library enumeration reads standard quoted `"path" "..."` entries from the detected game's `steamapps/libraryfolders.vdf`; it does not write the file.
- Existing registered `app_489830` output is preferred when unique. Before it exists, the detected Skyrim library is used as the expected cache volume. This expectation has NOT been validated against the actual user's Steam Client installation/content layout yet.
- Before staging, the workflow repeats the volume space check, inspects depot folders, requires the detected root to match a registered candidate and saves that root into the Wyrd session.
- Existing manual user confirmation of Steam's `Depot download complete` messages remains required. Wyrd does not parse Steam Console output or execute commands automatically.
- An unused direct `inspect_download_space` import was removed from `downgrader_workflow.py`.

### Still required before user can safely downgrade
1. Validate the exact Steam cache root assumption against the user's CachyOS Steam layout. Do not say this is proven by source inspection alone.
2. Add unit fixtures/tests for VDF parsing (standard/escaped paths, missing/malformed file, multiple registered libraries, symlink path), actual content-root resolution, and separate filesystems. Also test resume/new-session space guards and partial depots. Tests remain paused unless the user explicitly permits them.
3. Add depot stability checks so depot files cannot silently change while they are being inspected/hashed/copied; Steam is expected closed, but detect changes between verification and copy.
4. Move long game-size/VDF/depot-hash scans to worker threads with loader and action lock, preserving fail-closed results.
5. Validate syntax/imports once local execution is available; then, after permission, run focused tests and relevant CI.
6. Run the real Steam Console download → depot verification → staging → apply → restore workflow. Verify the target runtime in Wyrd/Steam and confirm original backup restoration. Do not touch AppID 489830 prefix or saves.

Current known concerns:
- Steam content cache placement before the first app depot exists is inferred as the detected game's Steam library. That is a provisional assumption requiring machine-specific validation.
- Resume currently reserves the full original estimated download again, rather than estimating remaining bytes. This is safe but can block a nearly-complete session unnecessarily.
- The user asked that when returning, the downgrader should be fully ready so they can downgrade Skyrim. Be honest: do not claim completion until the real environment and end-to-end path have been verified.
- Tests/CI remain paused. No tests, compile, GUI run, Steam download, apply or restore were executed during this review.


## Next actions

1. Keep work focused. Review the disk-space implementation for edge cases without broad refactors.
2. When the user is ready, resume the paused tests/CI only with permission.
3. Ask the user to run the real workflow only after static checks and any requested test work are complete; never claim machine validation from repository inspection alone.
4. After any code changes, update this file with the exact new HEAD, commit list, changed files, validation status, risks and next step.

Continue hands-on GitHub work on `v1-extension-downgrader`; explain changes plainly and provide a fresh copy-paste handover prompt when closing a substantial session.

## Test restart — 2026-12-03

The user has now explicitly authorized testing; the previous pause on tests/CI is lifted.

Latest branch HEAD at this handover refresh: `47d755abb76db9a896bb5427fd6ab10a1a14eaaa` on `v1-extension-downgrader`. This is a tree-identical CI-trigger commit whose parent contains the Steam library fixture tests. Never move to `main`.

New regression tests were added in `qt-ui/tests/test_steam_client_downloader.py`:
- Parse multiple registered Linux Steam libraries from `libraryfolders.vdf`.
- Fail closed when no `path` entries are present.
- Reject symlinked registered libraries.
- Verify fallback to the detected Skyrim library when no app content exists.
- Verify an existing app_489830 content root selects its registered library.
- Reject ambiguous app_489830 roots across multiple libraries.

Test-file commits:
- `6094f9cee3fd85a8d02c562e972c2cda9610f7fb` — add Steam library/depot volume tests.
- `4dcd97c54ef4a89a601e8ac863a1bb088d28576f` — fix fixture newline formatting.
- `47d755abb76db9a896bb5427fd6ab10a1a14eaaa` — tree-identical commit intended to trigger a full CI run.

CI investigation:
- Workflow: `.github/workflows/ci.yml`; it runs Qt imports/window construction, `python3 -m compileall -q qt-ui`, all `qt-ui/tests/test_*.py`, and shell syntax checks.
- Run `46942584070` on commit `096ede2b7a74302cb1f89c9602bc6b9d2ceaf4b3` failed at application import with `IndentationError` in `steam_client_downloader.py` around the VDF parser. The parser structure was subsequently repaired in commit `55e8acd18999c7e2eaca2fc5071d956b4b6c4d31`.
- Run `46942906518` on commit `21bc26d46b485015275749826b9b1465934fbed0` passed the Qt application import step but was cancelled during window construction; compile and tests were skipped. A job-level rerun was requested, but the run remained queued with no job results when checked.
- GitHub Actions has not yet produced a test result for current HEAD `47d755a...`. Do NOT say compile/tests passed. The new VDF regression tests have not yet executed.
- The current branch tree is 9 commits ahead of `21bc26d...`, including parser hardening, depot-root persistence, workflow integration and the VDF tests. Prefer testing current HEAD, not treating the older rerun as definitive.

Recommended local verification from the user's CachyOS checkout after pulling this branch:
```bash
git fetch origin
git switch v1-extension-downgrader
git pull --ff-only origin v1-extension-downgrader
python3 -m compileall -q qt-ui
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -v -s qt-ui/tests -p 'test_*.py'
```
Do not run a real depot download, stage, apply or restore as part of automated tests. Those remain separate user-supervised integration steps. Preserve the existing AppID 489830 prefix, saves and MO2 data.

## Local test results and fixes — 2026-12-03

The user ran local validation on CachyOS with Python 3.14.10.

### Local validation before the latest fixes
- `python3 -m compileall -q -x '(^|/)\.venv(/|$)' qt-ui` completed successfully. The first unfiltered compile command had walked into `qt-ui/.venv` and attempted to compile a Jinja template; this was an environment traversal issue, not Wyrd source syntax.
- `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -v -s qt-ui/tests -p 'test_*.py'` ran 120 tests in 4.1 seconds.
- Six tests failed: 4 errors and 2 assertion failures:
  1. `test_finds_standard_linux_steam_content_root` and `test_finds_ubuntu32_nested_steam_content_root`: test setup omitted `libraryfolders.vdf`, while discovery now correctly requires registered Steam library config.
  2. `test_open_mo2_uses_native_manager_when_multiple_instances_exist`: lightweight test double lacked the now-required `ensure_skyrim_registry` handler.
  3. Steam activation tests called the live `steam_client_status()` rather than isolating readiness; on a host with Steam already ready, activation correctly short-circuits and does not call Popen, contradicting the tests' expectations.
  4. `test_skyrim_launch_uses_mo2_and_existing_steamcompat_context`: fixture models a portable installation beside `ModOrganizer.exe`; inventory correctly names that instance `Portable`, not `Skyrim SE`. Review also revealed that launch adapter supplied `--instance Portable`, which makes MO2 look for a global instance rather than use the portable config.
- The other 114 tests passed in that run. Do not describe those 120 tests as passing; the run failed as shown.

### Fixes committed after the user's failing run
- `ed5e2ccd5acc486189c0614c95703c321930c546` — Steam library discovery tests now create a valid `libraryfolders.vdf` by default; malformed/symlink-specific fixtures still overwrite it where required.
- `ef706e53b64d462d7f8f05ca77f53fcd2a362104` — MO2 workflow test double now provides `ensure_skyrim_registry` and invokes its success callback; Steam activation tests mock the Steam readiness probe so results are deterministic; portable launch contract fixture now selects the correctly discovered `Portable` instance and expects the portable command form.
- `9ccc9800eda0050cb3bf69443cd3ac299a989157` — actual launch adapter now omits `--instance <name>` for a verified portable instance, relying on the `ModOrganizer.ini` adjacent to the executable. Named/global instances still receive `--instance <name>`. This is a targeted portable launch correctness fix; AppID 489830 environment remains unchanged.
- Latest known branch HEAD at time of this update: `9ccc9800eda0050cb3bf69443cd3ac299a989157` on `v1-extension-downgrader`. Re-fetch HEAD before editing.

### Required next verification
The user has NOT rerun the suite after the above fixes yet. Ask them to pull the latest feature branch and rerun:
```bash
git fetch origin
git switch v1-extension-downgrader
git pull --ff-only origin v1-extension-downgrader
python3 -m compileall -q -x '(^|/)\.venv(/|$)' qt-ui
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -v -s qt-ui/tests -p 'test_*.py'
```
Python version on the user's CachyOS system: 3.14.10. GitHub Actions workflow config uses Python 3.12. Confirm user-side suite result after latest fixes; do not claim tests/CI pass in advance.

No actual Steam depot download, staging, Apply, or Restore has been attempted. Do not proceed to any destructive action. After tests pass, continue with read-only validation of the actual Steam libraryfolders.vdf and actual depot-cache output path, then the supervised download and stage workflow. Preserve AppID 489830 prefix, saves, and MO2 data.



## Steam CEF startup flag — 2026-12-03

The user reminded us that Steam must start with its Chromium remote-debugging flag for Wyrd's optional CEF/CDP SharedJSContext inspection and passive spew-listener diagnostics.

- Exact Linux Steam startup flag: `-cef-enable-debugging`.
- The endpoint normally appears on loopback port `8080`; Wyrd's read-only probe also checks its existing fallback ports.
- `qt-ui/steam_client_launcher.py` now starts a closed Steam client as `steam -cef-enable-debugging`.
- If Steam is already running, Wyrd still forwards `steam://open/console` to that client, but does not kill/restart it and does not claim the CEF flag was applied. The result message explains that CEF is startup-only; the user must exit Steam normally and restart through Wyrd to enable it.
- The ordinary manual depot Copy → paste → run → Mark complete flow does not depend on CEF. CEF is required for the optional SharedJSContext/spew diagnostics.
- Regression tests were updated to assert the startup flag on cold launch and ensure a running Steam process is never restarted.
- Commits:
  - `357f8940b06929114b681ec86c3a492fcd7c9a9b` — launch Steam with CEF debugging enabled.
  - `a8d949de7bcbc0a8d03300157ceeb502605746fd` — test CEF startup flag and already-running behaviour.
- The user's successful local compile and 120/120 unit tests were on the prior code head `08ae675ca9c8dd1749a61901fdd10534218b7fb5`. These two new commits have NOT yet been tested locally or by CI. Ask the user to fast-forward and rerun compile plus the complete unittest suite before relying on this launcher change.
- Never kill Steam. If it is running without CEF, tell the user to exit it normally; Wyrd's next cold start will include the flag.


## Live CachyOS Steam CEF integration checkpoint — 2026-12-03

The user pulled the CEF-startup changes, reran the full suite, and launched Wyrd's integrated Steam workflow.

### Local validation visible in the user's screenshot

- `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -v -s qt-ui/tests -p 'test_*.py'` completed: **120 tests passed in 4.077 seconds**.
- Wyrd launched Steam and Steam opened on its Console tab. This confirms the cold-start path worked on the user's machine after the startup-flag change.
- The user clicked **Inspect Steam Console bridge** (not “Check Steam automation support”; that was an inaccurate label used in prior assistant guidance).
- Wyrd displayed: `SteamClient.Console.ExecCommand and RegisterForSpewOutput exist. This undocumented interface is build-dependent; Wyrd has not executed a command. No Steam Console command was executed.`
- This confirms the bridge inspection found the two expected methods in the current Steam build. It does NOT prove command execution, event parsing, or download completion recognition.
- The separate button is **Test Steam output listener (15s)**. It has not yet been run / its result has not yet been reported. This is a bounded passive listener, not a depot download command.

### Actual Steam library discovery on the user's CachyOS machine

The user ran the read-only Python diagnostic successfully. Output:

```text
Skyrim detected: True
Registered Steam libraries:
  /home/jaspreets/.local/share/Steam
  /mnt/2tB/SteamLibrary
Depot output candidates:
  /home/jaspreets/.local/share/Steam/steamapps/content/app_489830 (exists=False)
  /home/jaspreets/.local/share/Steam/ubuntu12_32/steamapps/content/app_489830 (exists=False)
  /mnt/2tB/SteamLibrary/steamapps/content/app_489830 (exists=False)
  /mnt/2tB/SteamLibrary/ubuntu12_32/steamapps/content/app_489830 (exists=False)
Expected download-volume roots:
  /home/jaspreets/.local/share/Steam
```

Interpretation:
- Both the primary and secondary Steam libraries are correctly discovered from `libraryfolders.vdf`.
- Skyrim is installed in the primary Steam root.
- No `app_489830` output root exists yet, as no depot has been downloaded.
- Before the first depot exists, current Wyrd logic provisionally expects downloads on the detected game's primary library volume (`/home/jaspreets/.local/share/Steam`). This is not yet proven against actual Steam output; confirm the real location after the first depot is downloaded before staging or applying.
- Do not assume the secondary `/mnt/2tB/SteamLibrary` is the depot cache simply because it is registered.

### Current next actions

1. Run **Test Steam output listener (15s)** from the Skyrim Downgrader page. During the 15-second window, switch to Steam Console and run only the documented read-only query shown by Wyrd in its status message: `find download_depot`. Report the listener summary (backend/console event counts and unregister status). Do not use `download_depot` as part of this diagnostic.
2. If listener cleanup is confirmed, bridge detection + passive event observation are validated for this Steam build. They still do not authorize or enable automatic command execution; the supported workflow remains manual command copy/paste and explicit completion confirmation.
3. Select the intended Skyrim target and start the supervised manual depot workflow. After the first depot completes, inspect the actual `app_489830` path read-only and compare it with the registered candidates. If Steam writes to a different location, stop before staging and correct the resolver based on observed evidence.
4. Keep Steam closed before Verify depots / Stage, per Wyrd's safety gate. Do not Apply until all three depots are present, verified, staged, and the staged `SkyrimSE.exe` has the exact selected version.
5. Preserve the existing AppID 489830 prefix, saves, MO2 instances, profiles, mods, downloads and storage. Do not kill Steam or automatically execute Steam Console commands.

### Important UI naming correction

- The bridge inspection button is labelled **Inspect Steam Console bridge**.
- The passive listener button is labelled **Test Steam output listener (15s)**.
- Prior assistant text called the first button “Check Steam automation support”; that label is wrong. Use the exact UI labels above.


## Passive Steam output listener result — 2026-12-03

The user ran **Test Steam output listener (15s)** and supplied a screenshot of the result dialog.

Exact observed result:
- `Backend spew: 2 (info: 1, input: 1)`
- `CEF console events: 0`
- `Event text was not stored.`
- `Listener unregistered successfully.`
- Detailed samples:
  - sequence 1, 2297.653 ms, channel `backend`, category `input`
  - sequence 2, 2300.224 ms, channel `backend`, category `info`
- Samples truncated: no.
- The user had run the read-only Steam Console query `find download_depot` during the listener test. No Steam depot command was executed.

Interpretation:
- The optional CEF/CDP integration has now passed bridge capability inspection on this Steam build: both `SteamClient.Console.ExecCommand` and `RegisterForSpewOutput` were found.
- The bounded passive listener successfully received two backend spew events and explicitly unregistered.
- Zero CEF Console events is a separate channel result and does not negate backend spew capture.
- This does NOT prove that Wyrd can execute Steam commands, parse depot progress, detect `Depot download complete`, or safely automate downloads. No such automation should be enabled. Continue the supported manual Copy → paste/run in Steam Console → user confirms `Depot download complete` → Mark complete workflow.
- CEF diagnostics should remain optional and bounded; no event text is retained.

### Current integration status
- Local compile passed before latest CEF startup commits; after the CEF commits the user's screenshot showed **120 tests passed in 4.077 seconds**.
- Steam cold-start from Wyrd opened the Console successfully with the new startup flag.
- SharedJSContext bridge inspection found `ExecCommand` and `RegisterForSpewOutput`.
- Passive listener observed 2 backend events and confirmed unregister; CEF Console event count was 0.
- Actual Steam depot cache path is still unverified because no `app_489830` output folders existed at the time of the read-only check.

### Immediate next supervised step
The user has Skyrim target `1.6.1170.0` selected in the screenshot context. Continue manually:
1. Use Wyrd's first depot row (depot `489831`) Copy button.
2. Paste the copied `download_depot 489830 489831 <pinned-manifest>` command into Steam Console and run it manually.
3. Wait for Steam's literal `Depot download complete` confirmation. Do not mark complete based only on apparent progress or a created folder.
4. Click Wyrd's **Mark complete** for depot 489831. Only then proceed to depot 489832; repeat for depot 489833.
5. After the first depot completes, inspect the resulting `app_489830` content path read-only and compare it with the four registered-library candidates recorded above. Confirm which volume Steam actually used before proceeding. If the real output is outside known candidates or ambiguous, stop before staging and update resolver based on observed evidence.
6. Once all three are manually confirmed complete, close Steam normally. Wyrd then performs read-only depot verification and exact staging/version checks. Applying is a separate explicit transaction and must not proceed until all validation is clear.

Keep the Skyrim install, original game backup behaviour, AppID 489830 prefix, saves, and all MO2 data protected. Never kill Steam or run `ExecCommand`; the bridge inspection and passive listener are diagnostics only.


## Direct Steam depot engine research — Reliquary comparison — 2026-12-03

The user supplied https://github.com/halgari/reliquary as a reference and clarified that the intended Wyrd workflow is automatic command submission/download orchestration, not asking them to paste Steam Console commands manually.

### Reliquary architecture (source inspected from its current GitHub main tree)

Reliquary does NOT automate the Steam desktop Console. It implements a direct Steam client:
- QR and credential login through Steam's `IAuthenticationService` APIs; obtains a refresh token.
- Opens a Steam CM WebSocket session and logs on using the refresh token; receives license information.
- Requests depot decryption keys and manifest request codes from Steam CM/content services.
- Fetches depot manifests and content chunks from Steam CDN hosts.
- Parses protobuf manifest blocks, decrypts filenames where needed, AES-decrypts chunks, decompresses Steam's VZip payloads and verifies every decoded chunk against its SHA-1 chunk ID and expected length.
- Plans file writes from manifest chunk offsets, downloads chunks concurrently, preallocates output files and writes at declared offsets.
- Maintains atomic per-version progress records; resumes by skipping chunks recorded only after bytes have been written successfully.
- Its in-place version switch hashes the existing install and diffs source/target manifests to reuse unchanged chunks; the documented switch implementation is intentionally non-transactional and has no backup/rollback. Do NOT copy that safety model into Wyrd.
- Credentials/session token are stored locally in a config file with restrictive permissions described in its design; tokens are kept out of logs/error messages/progress state.

Relevant Reliquary source paths inspected:
- `src/reliquary/steam/auth_api.clj`
- `src/reliquary/steam/auth.clj`
- `src/reliquary/session.clj`
- `src/reliquary/steam/cm/client.clj`
- `src/reliquary/steam/cm/content.clj`
- `src/reliquary/steam/manifest.clj`
- `src/reliquary/steam/chunk.clj`
- `src/reliquary/download.clj`
- `src/reliquary/switch.clj`
- `docs/superpowers/specs/2026-08-15-reliquary-design.md`
- `docs/superpowers/notes/2026-08-15-engine-live-results.md` (fetch attempted but not returned successfully in this inspection; do not make claims based on it).
Reliquary is GPL-3.0-or-later. Wyrd's LICENSE is GPL-3.0. This makes license compatibility worth assessing, but it is not permission to copy code without preserving copyright/license notices and documenting provenance. Do not bulk-vendor Reliquary code without a separate deliberate review.

Reliquary README describes the app as an early release. Downloading a selected build to a fresh directory is the most-used part; its install-switch path has been verified on individual files and a copy of a real install but has not had broad multi-machine use. Linux builds are described as planned in the Nexus listing, so don't assume a ready-made supported Linux binary.

### Alternative: SteamRE DepotDownloader

Inspected current official SteamRE/DepotDownloader docs/source:
- .NET command-line downloader using SteamKit2.
- Can accept exact AppID, depot ID, manifest ID, explicit output directory, checksum validation, concurrency settings.
- Has anonymous mode; QR login and remembered authenticated sessions are supported in its CLI.
- Its documentation warns that historical/old manifests can return 401 or no manifest request code when anonymous, and recommends authenticated login in that case.
- Current docs list .NET 8+ support; release history has moved through .NET 9, so pin and test a specific compatible version/runtime rather than assume the host has it.
- It stages files under a depot-local staging subdirectory internally and can update/delete files when asked to install over an existing depot destination. Therefore Wyrd must give it a fresh Wyrd-owned temporary destination per pinned depot, never the live Skyrim directory or Steam-owned depotcache; then Wyrd's existing read-only validation and own staging transaction remain authoritative.
- DepotDownloader's default auth/session handling is separate from the official Steam desktop client. Need audit token handling, console output, and process arguments before packaging/integrating. Never put passwords/tokens on command lines or in logs/session JSON.
- Official repo: https://github.com/SteamRE/DepotDownloader
- Official CLI documentation and examples include `-app`, `-depot`, `-manifest`, `-dir`, `-validate`, `-qr`; exact flags must be verified against the pinned release before implementation.

### Wyrd current architecture / gap

Wyrd's `qt-ui/steam_client_downloader.py` currently:
- Creates three pinned `download_depot 489830 <depot> <manifest>` strings.
- Reads Steam libraryfolders.vdf and searches registered library cache candidate paths.
- Tracks user-confirmed per-depot completion.
- Inspects the three Steam-client output folders read-only and hands them to Wyrd's existing transactional staging system.
- CEF functions only probe SharedJSContext and capture bounded event categories. `inspect_steam_cef_shared_context()` sends a fixed read-only `Runtime.evaluate` with `typeof` checks. `capture_steam_cef_spew()` installs a temporary listener and stores only event categories/counts.
- No `ExecCommand` call exists. `RegisterForSpewOutput` callback data is deliberately reduced to category and no event text is retained.
- The user has now observed on their Steam build that `ExecCommand` and `RegisterForSpewOutput` are both functions; a 15-second passive listener captured 2 backend events (1 info, 1 input), 0 CEF Console events, and unregistered successfully.
- These checks prove bridge availability and passive event subscription only, NOT command submission correctness, actual download completion matching, retries/cancellation, or automatic sequencing.

### Architectural recommendation under evaluation (not yet implemented)

Do NOT simply wire `ExecCommand` to the three command strings and assume spew means success. The bridge is undocumented/build-dependent, and the captured listener currently strips the actual response text. That would leave completion inference weak.

Preferred next step: prototype a provider abstraction for automatic downloads, with a narrow interface such as:
- `prepare(target, destination)`
- `download_depot(depot_id, manifest_id, destination, progress_callback, cancel)`
- `verify_result()`
- `close()`

Evaluate in this order:
1. Prototype a pinned, separately invoked SteamRE DepotDownloader build as an external provider, using exact pinned manifest IDs and isolated Wyrd-owned temporary download roots. Confirm Linux compatibility, QR/2FA login behaviour, historical manifest access for the target account, stdout/stderr progress and failure semantics, no secret leakage, clean cancellation, resumability, and exact file outputs. Keep all credentials out of CLI args and logs.
2. Compare the dependency/runtime and operational cost with implementing Reliquary-style CM/CDN integration natively in Python. A native implementation gives Wyrd full control and removes Steam Console dependence, but requires a substantial protocol/protobuf/crypto/CDN implementation and ongoing compatibility maintenance.
3. Treat CEF ExecCommand automation as a third/experimental provider only if the actual callback/spew contract can be safely matched to command completion, with strict command allowlisting, sequence gating, timeout/error handling and safe cancellation. Never execute arbitrary caller-supplied Steam Console commands.
4. Preserve the existing Wyrd safety boundary regardless of provider: downloads go to Wyrd-owned temp staging areas, existing Steam depot-cache directories are never mutated, no Steam prefix/AppID 489830 or saves/MO2 data are touched, and only Wyrd's existing validated stage + full backup + atomic apply/rollback can change the game directory.

No provider has yet been implemented or real depot downloaded. User is on Bessy now and says Bessy and Pauline have the same environment; do not ask them to re-verify basic OS/runtime setup. The user explicitly wants Wyrd to submit/coordinate the downloads automatically rather than requiring them to paste three commands manually.

## Latest investigation — DepotDownloader as an alternative download backend

User explicitly asked to investigate SteamRE/DepotDownloader and update this handover. This is research only: no Wyrd source code or download workflow was changed in this investigation.

Official project:
- Repository: https://github.com/SteamRE/DepotDownloader
- README / CLI usage: https://github.com/SteamRE/DepotDownloader#readme
- License: GPL-2.0.
- Built on SteamKit2; cross-platform .NET console application, not a GUI.
- The repository/release notes show .NET 9 in the 2.7.4 line; verify the exact release/runtime requirement when selecting a pinned binary. Linux x64 is a supported target.
- Current release notes surfaced 3.0.0 changes including Steam-format manifest files, Lancache support, using `depotfromapp` for manifest request codes, and not aborting the whole operation if one depot key cannot be obtained. Pin a tested release rather than tracking an unpinned latest binary.

### What it does

DepotDownloader is a genuine independent Steam content downloader, not a wrapper around Steam Console's `download_depot` command:
1. Connects to Steam's network using SteamKit2 (anonymous or a separately authenticated Steam account).
2. Resolves app/depot metadata and obtains the required depot key and time-limited manifest request code.
3. Fetches the selected manifest and downloads encrypted/compressed content chunks from Steam CDN servers.
4. Decrypts/reassembles files, verifies chunk/file integrity, and supports validating an existing download.
5. Writes the reconstructed files to a caller-selected output directory.

Relevant CLI options confirmed in source/docs:
- `-app <id>`
- `-depot <id> [<id> ...]`
- `-manifest <id> [<id> ...]` — one manifest ID per depot, in matching order.
- `-dir <directory>` — output directory.
- `-os windows` — important on Wyrd's Linux host because Skyrim's target payload is Windows game content; default OS selection follows the host.
- `-validate` — validate existing downloaded files.
- `-manifest-only` — retrieve/read manifest metadata without downloading content.
- `-max-downloads <n>` — concurrent chunk downloads (default 8).
- `-username <account>`, interactive password/2FA, `-qr`, `-no-mobile`, `-remember-password` — separate Steam authentication options.

Source details reviewed:
- `Program.cs`: parses lists of depot IDs and manifest IDs and requires the lists to have equal lengths when explicit manifests are supplied.
- `ContentDownloader.cs`: obtains manifest request codes and CDN auth tokens, downloads manifest/chunks, performs parallel chunk work, and has validation/retry handling.
- `CreateDirectories()`: without explicit `-dir`, default output separates depots under `depots/<depot>/<app-build-id>`; with explicit `-dir`, all selected depots use the same install directory.
- When multiple depots share one explicit `-dir`, the current implementation deduplicates overlapping file paths in last-depot-wins order. This is a major integration consideration for Wyrd's existing per-depot collision checks.

### Important integration finding — do NOT combine Wyrd's three depots into one output folder

Wyrd currently expects three separately identifiable depot directories, then independently inspects them, detects duplicate relative paths, rejects conflicting bytes, and stages only verified files.

DepotDownloader's custom `-dir` mode merges all selected depots into one install directory and resolves duplicate paths internally (later depot wins). That would hide cross-depot conflicts from Wyrd's own transaction checks.

**Correction after inspecting the actual `DownloadSteam3Async()` and `CreateDirectories()` source paths:** Wyrd does not need three separate processes if it uses DepotDownloader's default output layout.

The preferred first prototype should run **one DepotDownloader process for all three depots**, with:
- the same pinned AppID `489830`;
- all three depot IDs and their paired pinned manifest IDs from `skyrim_depot_catalog.py`, passed as matching ordered lists;
- explicit `-os windows`;
- **no `-dir` argument**;
- the process working directory set to a unique Wyrd-owned download workspace, so DepotDownloader's relative default `depots/<depot-id>/<app-build-id>` directories stay inside that workspace;
- bounded `-max-downloads` and captured process exit code/output.

The source creates a separate install directory per depot when `-dir` is blank. Its last-depot-wins de-duplication branch runs only when an explicit shared `-dir` is configured. Therefore, default mode preserves separate depot trees while using one Steam authentication session and one process. Confirm this output layout against the pinned release before implementation.

Do not pass a shared custom `-dir` for all three depots: that merges files and resolves duplicate paths internally, hiding conflicts from Wyrd. Do not download into the installed Skyrim folder, Steam's `steamapps/content` output, or the AppID 489830 compatdata prefix.

The three default-layout depot outputs can then enter the existing Wyrd verification and staging path, preserving independent duplicate-path comparison and the existing executable-version check. Confirm the exact default directory shape and define a safe explicit exclusion/handling policy for each depot's `.DepotDownloader` metadata/staging directories. Do not silently stage tool metadata as game content.

### Authentication and access constraints

- DepotDownloader authenticates independently. It does not reuse the already signed-in Steam desktop client's session, and it does not call Steam Console.
- Anonymous access may work for some content, but old manifests can require an authenticated account. Steam can deny historical manifest request codes even when the IDs are correct; this is an access restriction, not proof that the manifest catalogue is wrong.
- Do not assume every historical Skyrim manifest is downloadable until each of the three pinned manifests is successfully tested with the user's licensed account.
- Do not pass the user's Steam password as a command-line argument or store it in Wyrd settings/logs.
- Do not enable `-remember-password` in the first prototype. It persists a login token in DepotDownloader's own config; any credential/session persistence must remain outside Wyrd and be explicitly understood by the user.
- A QR/interactive login flow needs a usable terminal/console. If launched from Qt, ensure the child process has a real interactive terminal for QR/2FA/password prompts; do not fake or swallow interactive input. A separate terminal launch may be the simplest initial proof.
- Do not run multiple simultaneous instances under the same Steam LoginID. DepotDownloader documents a distinct `-loginid` for concurrent instances; initially run depot jobs sequentially to avoid session collisions and simplify failure recovery.

### Suggested proof-of-concept sequence — research recommendation, not yet implemented

1. Pin a specific official DepotDownloader release and verify its checksum/signature/release provenance; do not download arbitrary third-party repacks.
2. On a test copy / isolated workspace, confirm the binary starts on CachyOS and record its runtime requirements.
3. Run `-manifest-only` for one pinned Skyrim depot/manifest with explicit `-os windows`; verify that the account can obtain the manifest.
4. Download all three pinned depot/manifest pairs in one invocation with no `-dir`, setting the child process working directory to a Wyrd-owned temporary workspace. Record exit code, stdout/stderr, output tree, byte count, and whether `-validate` succeeds on a second pass.
5. Verify that the three default-layout depot folders remain separate and that Wyrd's existing independent depot inspection, duplicate-path conflict detection, staging, and exact `SkyrimSE.exe` version validation can consume the outputs without weakening safety.
6. Test interruption/resume and failure cases: authentication denied, manifest request code unavailable, CDN timeout, partial output, non-zero exit, missing depot key, disk full, cancellation, and output mutation during verification.
7. Only after that proof should the manual Steam Console backend be considered for replacement or retained as a fallback.

### Wyrd architecture recommendation

- Keep `skyrim_depot_catalog.py` as the source of pinned AppID/depot/manifest mappings; do not let the downloader resolve a different "latest" manifest.
- Introduce a narrow downloader adapter/provider boundary rather than embedding SteamKit2 or rewriting the Steam protocol in Python.
- The provider should accept an immutable, validated list of (AppID, depot ID, manifest ID, target OS, output directory) jobs and return per-depot status, exit code, output path, and sanitized diagnostics.
- Use `QProcess`/worker integration with cancellation and loader state; never block the Qt UI.
- Keep all downloads in a Wyrd-owned workspace. Never mutate Steam-owned content directories.
- Treat tool output as untrusted: validate the exact expected paths, regular files only, no symlinks/special files, no path traversal, and no unexpected metadata before handing payload to the existing transaction.
- Preserve the existing staging/apply/backup/restore transaction unchanged. Downloader success alone is not proof of a valid Skyrim runtime.
- Do not automatically install or update DepotDownloader without user consent. Decide whether to bundle it or require a user-provided binary only after reviewing GPL-2.0 distribution obligations and release packaging.

### Current decision

DepotDownloader is the strongest candidate so far for replacing the manual Steam Console copy/run/confirm workflow because it already implements Steam authentication, historical manifest retrieval, CDN chunk download, reconstruction, and validation. It is not yet approved as the production backend: the default-layout per-depot output prototype and actual licensed-account access test are mandatory first.

No Wyrd source files were edited, no tests or CI were run, no Steam download was attempted, and no game files or Steam data were touched during this investigation.
