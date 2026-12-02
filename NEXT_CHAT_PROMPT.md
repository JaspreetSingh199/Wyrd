# Temporary Next-Chat Prompt — Wyrd Downgrader and MO2 Registry Repair

> Temporary handover file. Remove before merging this branch into `main`.
> Never work on `main`.

Repository: https://github.com/JaspreetSingh199/Wyrd
Branch: `v1-extension-downgrader`

## Current focus
The user paused tests/CI work and wants the Skyrim Downgrader working. The latest reported regression is MO2's instance creation wizard showing Skyrim at an outdated `S:/steamapps/common/Skyrim Special Edition` path with Next disabled.

Historical commit review established that the intended approach is dynamic Proton drive discovery (not hardcoded S:) and a Bethesda registry Installed Path value inside Skyrim's existing Steam AppID 489830 prefix.

## Latest work on this branch
- Added an Environment Checks preference: **Ask whether to repair Skyrim's registry path when opening MO2** (enabled by default, persisted in Wyrd settings). When enabled, Open MO2 asks Yes/No. Yes runs the explicit verified repair, refreshes checks, then continues opening MO2; No opens MO2 without changing the registry. The separate Maintenance repair action remains.
- Added `repair_skyrim_se_registry()` in `qt-ui/steam_game_registry.py`.
  - Explicitly invoked only; normal refresh remains read-only.
  - Requires the existing AppID 489830 compatdata prefix, existing pfx/system.reg, safe Proton launcher, real SkyrimSE.exe and dynamically verified Windows path.
  - Imports a .reg file containing only the Bethesda Skyrim SE `Installed Path` value.
  - Reads the value back through Proton `reg query` and independently checks `pfx/system.reg`.
  - Does not reset the prefix or touch saves, MO2 data or game files.
- Added a QThread workflow and explicit confirmation in `qt-ui/environment_workflow.py`.
  - Requires Steam, MO2 and Skyrim closed (read-only process scan; never terminates anything).
  - Confirms detected prefix is exactly AppID 489830 compatdata.
  - Requires dynamic mapping and Proton path verification before repair.
- Added **Maintenance → Skyrim Game-Path Repair → Repair Skyrim Registry Path** in `qt-ui/ui_pages.py`.
- Updated this handover.

## Commits
- `d854fc6` initial explicit registry repair service
- `2c0ebd2` corrected registry file/path escaping
- `fbf273f` guarded repair workflow
- `c40e79f` Maintenance UI action
- `e162980` hardened prefix and Proton checks
- `90bd301` safe UI preflight error handling
- `b950372` ensure the repair worker always reports completion
- Follow-up commits add the optional Yes/No prompt, persist its checkbox setting, and continue the MO2 launch only after a successful repair

## Important next steps
1. Review the current branch diff carefully before adding anything.
2. Do a syntax/import/static review of the three changed Python files. User asked to pause tests and CI; do not run the test suite or CI unless asked.
3. Verify the repair .reg formatting and Proton command semantics against the historical working implementation.
4. Check that `mo2_state["prefix"]` is the actual Skyrim AppID 489830 prefix for both Wyrd-managed and external MO2 detection.
5. User should pull this branch, close Steam/MO2/Skyrim, use the Maintenance repair action, then reopen MO2 and test creating/selecting Skyrim SE instance. Do not claim this has been tested on their machine.
6. If repair reports success but MO2 still rejects Skyrim, inspect the actual drive mapping and MO2 wizard path; do not assume registry was the only issue.

## Safety
- Never work on `main`.
- Never reset or recreate AppID 489830 compatdata.
- Never touch Skyrim saves, MO2 profiles/mods/downloads/load order, or game files.
- Never kill Steam, MO2 or Skyrim.
- Never use hardcoded S:; use verified dynamic Proton mapping.
- Do not invoke Steam Console ExecCommand or start depot downloads through Wyrd.
- Keep all registry writes explicit, narrowly scoped, and read-back verified.
- Do not claim tests/CI passed; user asked to pause them.

Continue hands-on GitHub work on this branch, explain changes plainly, and provide a fresh copy-paste handover prompt at the end.
