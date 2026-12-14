# Wyrd ENB V1 Rework — Handover

Repository: https://github.com/JaspreetSingh199/Wyrd
Working branch: \`v1-extension-enb-rework\`
Current head at handover: \`8668f4b62c99198b6792d310b7de879be5811453\`

Do not modify \`main\`. Do not merge or open a PR unless explicitly asked.
The old \`v1-extension-enb\` branch is retained untouched as a historical
reference; do not copy its physical Apply/Deactivate implementation back.

## Current state

The ENB feature has been rebuilt from scratch on this branch, including the
manager UI, immutable package library, Wyrd-owned activation state and
production MO2 OverlayFS launch integration.

Latest GitHub Actions run:
https://github.com/JaspreetSingh199/Wyrd/actions/runs/47869362283

Result: **306 tests passed**, Python compile checks passed, Qt application
import/window construction/paint smoke checks passed, shell syntax checks
passed, and the source release bundle built successfully.

No local checkout or local test run was performed. CI is the validation
evidence. No real FUSE mount or in-game ENB test has been performed yet.

## V1 product behavior

- User-supplied archives only. Wyrd does not download, mirror, host or bundle
  ENB distributions.
- One cohesive \`Modding Tools → ENB\` page with a single library table and
  active-stack summary.
- Exactly one active wrapper and one active preset per detected game.
- Wrapper imports exactly \`d3d11.dll\` and \`d3dcompiler_46e.dll\` from a
  \`WrapperVersion\` archive folder.
- Preset imports \`enbseries.ini\` and supported assets under \`enbseries/\`.
  Preset archives cannot supply DLLs, executables or scripts.
- \`enblocal.ini\` is excluded from preset import and remains user-managed.
- Import, update, selection, disable and remove operate only on Wyrd's package
  library and one per-game \`activation.json\`. They never write to Skyrim.
- Update imports a new immutable revision first; if selected, Wyrd switches
  the active pointer only after the new package verifies. Previous packages
  are retained for rollback.
- A preset requires a wrapper. Disable the preset before disabling the wrapper.
- Damaged active packages remain identifiable so they can be disabled.
  \`Reset ENB Selection\` archives and resets only Wyrd's activation manifest;
  imported packages are retained.
- The old game-root ENB ownership file and stale physical ownership recovery
  no longer exist on this branch.

## Launch integration

The registered MO2 launch uses the existing private rootless FUSE OverlayFS
session. The session layers are ordered low-to-high:

1. SKSE, when prepared and not explicitly disabled.
2. ENB wrapper, when selected.
3. ENB preset, when selected.

All SKSE and ENB required-file hashes are pinned into the session config and
verified inside the mount before MO2/Proton starts. Imported-but-inactive ENB
packages are never injected.

Supported launch states covered by tests:
- SKSE only.
- SKSE + ENB wrapper + preset.
- ENB only when SKSE has been explicitly disabled.
- No SKSE/ENB selected: existing base-only fallback.
- SKSE preparation failure: fail closed.
- SKSE/ENB destination collision: fail closed.
- Existing physical ENB destinations, symlinks and case-insensitive path
  collisions: fail closed.
- Existing physical \`dxgi.dll\` or an active Wyrd ReShade DXGI proxy with ENB:
  fail closed. Wyrd does not guess ENB/ReShade chaining.

The direct unmodded Skyrim button remains base-only. SteamCompat AppID 489830,
the existing Proton environment, MO2 instance/profile handling, XAudio2/audio,
SKSE, ReShade, Downgrader, prefix and saves remain on the preserved foundation.

## Runtime configuration limitation

V1 does not persist runtime edits made by ENB to preset files in the disposable
OverlayFS upper. \`enblocal.ini\` is not overlaid. User edits to the physical
game folder remain user-owned and are never removed or rewritten by Wyrd.
Do not reintroduce automatic runtime writeback until the basic ENB launch has
passed a real mount and in-game test, and any writeback has separate atomicity
and crash-recovery coverage.

## Key implementation files

- \`qt-ui/enb_manager.py\`: immutable package library, archive root discovery,
  manifest/hash verification, per-game activation, update/remove/reset.
- \`qt-ui/enb_archive_io.py\`: ZIP/7z/RAR archive safety and staged extraction.
- \`qt-ui/enb_virtual_layer.py\`: active package re-verification, destination
  collision/physical-file checks and ordered wrapper/preset payload selection.
- \`qt-ui/enb_workflow.py\`: consolidated Qt page workflow and background work.
- \`qt-ui/enb_workers.py\`: QThread worker for archive/library operations.
- \`qt-ui/ui_pages.py\`: single ENB Manager page.
- \`qt-ui/main.py\`: ENB workflow mixin and worker lifecycle.
- \`qt-ui/steam_mo2_launch.py\`: production SKSE + ENB session composition.
- \`qt-ui/virtual_deployment_session.py\`: shared FUSE session supervisor.
- \`docs/enb-v1-rework.md\`: V1 design and acceptance constraints.
- \`docs/virtual-layer-contract.md\`: current SKSE/ENB OverlayFS contract.
- \`qt-ui/tests/test_enb_manager.py\`: package import/state/selection/update/reset tests.
- \`qt-ui/tests/test_enb_virtual_layer.py\`: layer verification/collision tests.
- \`qt-ui/tests/test_steam_mo2_launch_enb.py\`: production launch composition tests.

## Next required action: user-side validation

The code is ready for a first real-system validation only after confirming
the latest branch head/CI. Ask the user to pull the branch and test in order:

1. Open ENB Manager; verify the single library page loads.
2. Import the actual user-supplied wrapper archive and preset archive.
3. Verify the wrapper imports the two expected DLLs and the preset excludes
   \`enblocal.ini\`.
4. Select the wrapper and preset with the new "Use in MO2" action.
5. Launch through MO2 with SKSE selected and confirm Wyrd's log reports the
   layer order SKSE → ENB wrapper → ENB preset.
6. Verify ENB actually loads in game.
7. Exit normally and launch again. Preset runtime edits are not expected to
   persist in this initial V1.
8. Verify audio and existing SKSE behavior remain intact.
9. Disable the preset, then wrapper, and confirm the next launch is SKSE-only.
10. Explicitly remove/disable SKSE and verify ENB-only mode; then disable ENB
    and verify the base-only fallback.

Do not ask the user to install ReShade; they do not have it installed.
Do not ask them to manually delete state files or game files. Do not perform
physical file cleanup, prefix resets or save changes. If an unexpected physical
hook file exists, keep Wyrd fail-closed and diagnose it rather than overwrite it.

No merge or PR until the user has tested the new manager and real ENB launch.


## ENB consolidated UI regression coverage

Added a dedicated qt-ui/tests/test_enb_workflow.py suite for the one-page
ENB Manager. It covers:
- Combined wrapper/preset library row rendering and selection preservation.
- Active stack labels and truthful status wording.
- Preset selection blocked until a verified wrapper is active.
- Wrapper disable blocked until the selected preset has been disabled.
- Damaged activation manifest keeps package actions blocked and exposes only
  the explicit Wyrd selection reset path.
- Missing Skyrim detection leaves the table empty and import/selection actions disabled.

The design doc's stale "launch integration not yet complete" text has been
replaced with the actual implementation state: production MO2 OverlayFS
composition is implemented and CI-validated; real FUSE/in-game validation is
still pending. Runtime config writeback remains intentionally out of V1.


## Latest UI coverage and CI refresh (2026-12-07)

- Added qt-ui/tests/test_enb_workflow.py for the consolidated Manager UI.
- Six UI regressions pass: combined wrapper/preset table and row persistence;
  active-stack status copy; preset requires verified wrapper; preset must be
  disabled before wrapper; broken activation blocks mutations and exposes
  Reset ENB Selection; missing Skyrim clears the view and disables import.
- Updated the design doc implementation status to reflect the completed
  production MO2 launch composition. Real FUSE and in-game validation remain
  explicit user-side acceptance gates.
- Latest UI-test commit: 8ad67fece9f34ff147c4ee1af47d463edee63b18.
- Latest full CI: 306 tests passed; release bundle passed.


## ENB folder-profile implementation (2026-12-10)

Current branch: `v1-extension-enb-rework`

Latest implementation work:
- Added Wyrd-managed ENB profile registry and separate per-profile content folders.
- Profiles support create, rename, select, disable and delete. Deletion is blocked while active and the UI asks for explicit confirmation warning that all files in that profile folder will be permanently deleted.
- Profile content is opaque: no archive import, classification, extension filtering or content rewriting. Launch preparation only inventories regular files for hashes, validates safe relative paths, rejects symlinks/case collisions and protects existing physical Skyrim destinations.
- The selected profile is appended after the wrapper in the same disposable MO2 OverlayFS lower-layer stack. Legacy imported preset packages remain readable as a compatibility layer, but new UI no longer offers preset archive import.
- New empty profile folders are intended to be cleaned up after the monitored file-manager process exits without added content. Direct file-manager process monitoring is used where supported; `xdg-open` fallback only tracks its launcher process and does not trigger automatic empty-folder deletion.
- Wyrd blocks its own close while a directly tracked profile file-manager process is still running.
- Regression tests added for profile CRUD, wrapper requirement, opaque arbitrary files, symlink/case-collision refusal and launch layer composition.
- UI workflow now has wrapper management plus named profile controls; no local test run has been performed from this connector session.

Important remaining validation:
1. Review latest CI result for the profile changes.
2. Verify Dolphin process lifetime behavior on the user's KDE/CachyOS desktop; `QProcess` only proves the launched process lifetime, not an unrelated pre-existing file-manager window.
3. Test create profile -> add files -> close folder -> select profile -> launch MO2 -> verify OverlayFS view -> exit cleanup.
4. Test create profile -> add nothing -> close folder -> confirm empty folder/profile cleanup.
5. Verify no physical Skyrim, AppID 489830 prefix or saves are changed.



## ENB folder-profile implementation update (2026-12-10, latest)

Source branch: `v1-extension-enb-rework`
Last source-code commit before this handoff note: `655cbb0c7952ea71f7629796df76c5fd73484c2a`

The user clarified the destructive behavior: deleting a profile must delete its folder and contents, but only after an explicit confirmation warning that this permanently deletes all files inside that profile. Do not delete any other path.

Implemented on the branch:
- Replaced the ENB preset-archive UI with a folder-profile manager. Wrapper archive import/verification remains.
- Multiple named profiles: create, rename, select, disable, open folder and delete.
- Profiles are stored in Wyrd-managed per-game folders with a separate Wyrd-owned JSON index. Profile content is opaque; no extraction, classification, extension filtering or rewriting.
- Launch preparation hashes regular files for OverlayFS integrity, rejects symlinks, unreadable directories, unsafe relative paths and case-insensitive collisions, checks SKSE/wrapper/profile collisions, and keeps the existing physical Skyrim destination protection.
- Selected profile is added after the wrapper in the same disposable OverlayFS session as SKSE. Legacy archive presets remain supported for existing activation manifests but cannot be combined with a new folder profile; the UI exposes an explicit reset path for legacy selections.
- Wrapper cannot be disabled while a profile or legacy preset remains active.
- Deleting the last profile prunes only empty Wyrd-created profile/state directories. Empty new profiles are also cleaned up after a tracked Dolphin process closes without files being added.
- Dolphin is launched directly with `QProcess` and `--new-window`; Wyrd blocks its own close while that directly launched process is alive. Other file-manager fallbacks are launcher-only and do not trigger automatic empty-folder deletion.
- Regression tests cover profile CRUD, profile deletion/empty-directory cleanup, wrapper dependency, legacy-preset migration guard, opaque arbitrary files, symlink/case-collision rejection and combined launch order.

Validation:
- No local test execution was available in this connector session.
- GitHub Actions run for source commit `655cbb0c7952ea71f7629796df76c5fd73484c2a`: queued at handoff time, run ID `48601643252`.
- Do not claim CI passes until the latest branch-head run completes. Many per-commit Actions runs are queued because the connector updated files through individual contents commits.
- Real CachyOS/Dolphin process-lifetime validation and real FUSE/in-game validation are still pending.

Next steps:
1. Wait for/check GitHub Actions on the latest branch head and fix any regression immediately.
2. Inspect the complete diff for accidental UI/activation regressions.
3. User test on CachyOS: create profile, add actual ENB files, close Dolphin, select profile, launch MO2/Skyrim, verify virtual view and session cleanup.
4. Test an empty new profile and confirm its folder is pruned only after Dolphin closes.
5. Verify physical Skyrim, Steam AppID 489830 prefix and saves remain untouched.
6. Keep working only on `v1-extension-enb-rework`; never touch `main`, and do not merge/open a PR unless explicitly requested.



### Final review notes (latest source commit: 2026-12-10)

- Latest source-code commit before this note: `fc54da29e85fe09acc5d4be0f306d62ece67d026`.
- Added validation for case-insensitive directory collisions and file-vs-directory path conflicts inside profile folders; non-portable Linux filenames containing literal backslashes are rejected.
- Managed ENB state, package and profile storage paths now reject symlinked ancestors on reads.
- Profile folder storage prunes only empty Wyrd-created directories after the final empty profile is deleted.
- Legacy preset layer type remains `enb-preset` for compatibility with existing launch diagnostics/tests; new profile layer type is `enb-profile`.
- Latest source commit's Actions run: `48601890530` (queued at the time this note was written). No pass/fail result is available yet.

## ENB UI simplification and session-safety follow-up (2026-12-11)

Working branch remains `v1-extension-enb-rework`. Do not modify `main`,
merge, or open a PR unless explicitly asked.

Latest implementation changes:
- Reworked the ENB page around a single logical wrapper control and a
  table-driven list of named ENB profiles.
- Wrapper archives are no longer presented as multiple user-selectable
  versions. Importing a replacement updates the selected/current library
  package through the existing immutable revision flow; prior package data
  remains retained by the library implementation.
- Wrapper enable/disable is one contextual button. It is blocked while an
  ENB profile is active.
- Profiles are shown in a two-column table (name and state). Profile actions
  are reduced to Create, Open Folder, Rename, Use/Disable, and Delete.
- The old wrapper package table remains hidden as an internal selection model
  for compatibility with the package library methods; it is not part of the
  visible ENB page.
- Updated `test_enb_workflow.py` for the new table and contextual controls.
- Updated the CI Qt smoke test to stop asserting removed archive-preset
  controls and to exercise the new wrapper/profile control states.

Overlay session safety:
- The launch and SKSE-removal warnings shown by the user are the existing
  fail-closed guard: the session supervisor found live processes in the
  recorded Wyrd mount namespace.
- Do not force-unmount or delete a session while MO2/Skyrim processes still
  own that namespace. Doing so can break the live game or corrupt its view.
- User should close MO2 and Skyrim normally, then retry the launch/SKSE action;
  stale-session recovery will verify process exit and unmount before deleting
  Wyrd's session directory. Existing tests explicitly verify that live
  namespace processes block recovery and are not signalled.
- No physical Skyrim files, Steam AppID 489830 prefix or saves are touched.

Validation status at handoff:
- The previous branch-head CI run failed in the Qt construction smoke test
  because its assertions still expected old wrapper/preset table labels and
  the removed preset archive control. This has been updated alongside the UI.
- A new CI run must be checked after the latest handoff commit. Do not claim
  green until the tests job completes.
- No local test execution was performed in this connector session.
- Real CachyOS/Dolphin folder-window lifecycle and actual FUSE/in-game ENB
  validation remain pending.

Next session:
1. Check CI for the latest branch HEAD; fix any failures before asking for
   user-side testing.
2. Confirm the ENB table shows profiles, only one wrapper control is visible,
   and the contextual buttons enable/disable correctly.
3. Import/update one user-supplied ENB wrapper archive; enable it; create a
   profile, add the user's files, select it, then validate the launch stack.
4. Recheck normal MO2/Skyrim exit and automatic OverlayFS cleanup.
5. If the overlay warning reappears, close MO2/Skyrim normally first and
   inspect the session diagnostics; never force-kill unrelated Proton/Steam
   processes or manually delete session state.

## UI simplification validation update (2026-12-11)

- Latest source/test commit: `ca1a84f1aa478510ca4811b54c137cc972fdf708`.
- GitHub Actions run: https://github.com/JaspreetSingh199/Wyrd/actions/runs/48620448986
- Result: **tests job passed; release-bundle job passed**.
- The run includes the updated Qt construction/paint smoke test and the full
  314-test suite.
- The single failure in the preceding run was a stale expected layer label in
  `test_steam_mo2_launch_enb.py`: folder profiles correctly produce
  `enb-profile`, while legacy archive presets retain `enb-preset`. The
  regression assertion now expects `enb-profile` for the folder-profile
  scenario. The latest run is green.
- No local test run or real FUSE/in-game validation was performed.

For tomorrow's test, pull `v1-extension-enb-rework` at or after
`ca1a84f1aa478510ca4811b54c137cc972fdf708`. The latest handoff-only commit
will be newer; check its CI run before treating that exact head as validated.

## Unmodded launch popup and Skyrim detection correction (2026-12-14)

Working branch remains `v1-extension-enb-rework`. Do not touch `main`,
merge or open a PR unless explicitly asked.

Changes:
- Removed the post-success informational QMessageBox from the direct unmodded
  Skyrim launch flow. The pre-launch confirmation remains, as do Steam-not-ready
  and launch-failure warnings. A successful launch now logs its result and
  updates the status label without an extra acknowledgement dialog.
- Corrected startup game-path precedence in `environment_workflow.py`:
  a fresh successful Steam AppID 489830 manifest scan is authoritative.
  The saved Wyrd game path is used only if Steam discovery fails, and the
  fallback path is canonicalized before storing it in runtime state.
- `skyrim_detection.py` itself was checked against the pre-ENB baseline
  commit `fc54da29e85fe09acc5d4be0f306d62ece67d026` and is unchanged
  (same blob SHA). The detector's Steam root/library/manifest algorithm was
  not rewritten. Existing tests cover default and alternate Steam libraries.
- This specifically prevents a stale saved path or a symlink-spelling
  difference from overriding a fresh valid Steam detection.

Commits:
- `6b127775b88ee1960b3b1a127ecdd6e5ad673406` — remove unmodded launch
  success popup.
- `8a97101df0494e4b32eb9f99c83375387842b030` — prefer fresh Steam
  detection over saved-path fallback.

Validation:
- The exact success popup is absent from `start_skyrim_direct()`.
- Static source inspection confirms live Steam detection wins and saved path
  is fallback-only.
- CI for the latest branch head must be checked before asking the user to pull.
- No local test run or actual desktop launch was performed in this session.
- No physical Skyrim files, AppID 489830 prefix, saves, or detection manifests
  were modified.

Next:
1. Check latest GitHub Actions run for this branch head.
2. If green, ask user to pull and verify Skyrim appears in the Launch page.
3. Verify the displayed detected path is the actual Steam library install.
4. Launch unmodded Skyrim: retain the initial confirmation, but no success
   popup should appear after the launch request is accepted.
5. If detection still fails, collect the Wyrd startup log's Steam roots checked,
   the appmanifest_489830.acf location and detected game path before changing
   the detector itself.

## Ensure Bethesda Installed Path prompt on every MO2 launch route (2026-12-14)

User confirmed the earlier Skyrim detection precedence fix resolved the
"Skyrim not detected" issue. They then showed the existing "Fix Skyrim's game
location?" prompt and clarified that it must appear wherever Wyrd launches MO2.

Findings:
- Header-level Open MO2 already calls `ensure_skyrim_registry()` after Steam
  becomes ready and before `launch_mo2_gui()`.
- The modded Skyrim route (Launch Skyrim / launch selected MO2 executable)
  previously verified the Steam launch context and then called
  `_start_modded_skyrim_after_steam()` without running the Bethesda
  Installed Path check. That is why the prompt did not appear on this route.
- The installer is not an MO2 application launch and does not need this check.

Changes:
- `launch_workflow.py`: after Steam readiness and
  `verify_skyrim_launch_context()`, run `ensure_skyrim_registry()` before
  starting the MO2 -> Skyrim chain. Continue asynchronously only through the
  success callback. If the user declines repair or verification fails, the
  callback is not invoked and MO2 is not launched.
- `tests/test_steam_registry_regressions.py`: added a regression assertion
  that the modded launch flow invokes the registry check before calling the
  MO2 launch continuation.
- Existing standalone Open MO2 flow is preserved; no duplicate prompt occurs
  when the registry path is already correct because the check is read-only and
  skips regedit in that case.

Commits:
- `114c94e8569128e82746838022bdb4abeb408bed` — check registry path before
  modded MO2 launch.
- `a1ad1b8663988838d4c5d48bba4359000c58da1d` — add regression test.

Safety:
- The prompt still defaults to No.
- Repair continues to update only the existing Bethesda Installed Path
  registry value in the existing Steam AppID 489830 compatibility data.
- No prefix reset, save, MO2 instance/profile, mod, or physical game-file
  changes.
- No local tests or desktop launch performed in this session.

Next validation:
1. Wait for CI on the latest branch head.
2. Pull only after CI passes.
3. Test both Header Open MO2 and Launch Skyrim through MO2 with a deliberately
   missing/mismatched Bethesda Installed Path (only if safe to reproduce).
4. Confirm the prompt appears before MO2 in both paths; choose No and verify
   MO2 does not launch. Choose Yes only when intentionally testing repair.
5. With a correct path, confirm both paths continue without a prompt.

## ENB profile folder UX: allow multiple open folders (2026-12-14)

User confirmed the folder-profile approach works with both individual file
insertion and nested folder insertion. The screenshot shows a profile folder
containing an `enbseries/` directory, a nested `Data/meshes/sky/atmosphere.nif`
tree, and `enbseries.ini` / `enblocal.ini`. This validates that profile
contents are handled as supplied, including folder trees.

User then showed the blocking message:
"Close the currently opened ENB profile folder first."
They asked to remove this restriction.

Changes on `v1-extension-enb-rework`:
- Removed the one-folder-at-a-time guard. Users can open another ENB profile
  folder (or the ENB library) while a previous file-manager window is open.
- Replaced single global cleanup state with per-QProcess properties:
  `wyrd_tracks_enb_window` and `wyrd_enb_cleanup_profile_id`.
  This keeps empty-profile cleanup associated with the correct newly-created
  profile even when several folder windows coexist.
- Track all file-manager QProcess instances in `_enb_folder_processes`.
  Wyrd still refuses to close while a directly tracked Dolphin window is open,
  so clean empty-folder cleanup can complete.
- File-manager errors keep the new profile folder; only a successful tracked
  Dolphin exit removes a still-empty newly-created profile.
- Added regression coverage asserting multiple folder windows are permitted
  and cleanup metadata is process-specific.

Commits:
- `91b1b7c9367de3cbf6085c597c0a9f17f3435d60` — allow multiple ENB profile
  folder windows and per-process cleanup tracking.
- `d83705032e1ce0a95e6eaa57095de670a3b1d895` — track all open folder windows
  when handling Wyrd shutdown.
- `b650a6837219ae2aca1255d3f877dede16371e10` — add regression test.

No local tests or desktop validation were run. Check CI on the latest branch
head before pulling. Do not touch `main`, Steam AppID 489830 prefix/saves,
or physical Skyrim files.

## ENB named folders and central backup manager (2026-12-14)

User confirmed the ENB config file is visible in MO2's file explorer. This
confirms that the selected profile file reaches MO2's virtual game view; do
not add more INI verification plumbing or treat visual differences as proven
without an in-game comparison.

### ENB profile folder names
- New profile folders are stored as `profiles/<entry name>/` rather than
  `profiles/<random profile id>/`.
- Internal 32-character `profile_id` is unchanged and remains the activation
  and OverlayFS reference, so the storage rename does not change profile
  identity.
- Existing legacy ID-named folders are migrated to their display name on the
  next profile inspection/load. Migration uses a same-filesystem directory
  rename only; user files and nested folders are not copied or rewritten.
- Rename in the UI now renames the underlying folder and index entry together,
  with a best-effort rollback if the index write fails.
- Folder names are validated as safe portable single path components. Invalid
  legacy names remain accessible by their old ID folder until the user renames
  them to a valid name. Ambiguous duplicate ID/name folders fail closed.
- Added regression coverage for name-matched creation, physical folder rename,
  unchanged nested files, legacy migration and unsafe folder-name rejection.

### Central Backup Manager in Troubleshooting
- Added `qt-ui/backup_manager.py` for a read-only inventory and guarded cleanup
  operations, plus `qt-ui/backup_workflow.py` for the Qt UI.
- The Troubleshooting page now contains one table with type, name, modified
  time, size and state, plus Refresh / Open Folder / Restore / Delete actions.
- Large folder-size scans run in a QThread, not on the UI thread. Actions are
  disabled while scanning; another refresh requested during a scan is queued.
  Wyrd waits for the scan worker before closing the application.
- Inventory currently includes:
  - Wyrd Skyrim game backups (pre-Apply, Wyrd backup and before-restore).
  - Original Steam AppID 489830 appmanifest backups, with metadata/SHA-256 and
    active update-protection state.
  - ContentCatalog original transaction backups and displaced regenerated
    catalogs retained during restore.
  - ReShade's previous D3DCompiler 47 rollback copy and unreferenced copies.
  - Inactive ENB wrapper/package revisions retained by wrapper updates.
  - Archived corrupt ENB activation manifests.
- Restore/delete delegates to existing subsystem operations wherever possible.
  Skyrim game restore and delete continue using their existing validation and
  confirmation routes. Manifest, ContentCatalog and ReShade compiler restore
  retain their owner-specific checks. ENB inactive revisions are removed only
  through `remove_enb_package`, which refuses active packages.
- Backups still required by active Steam manifest protection are protected.
  Game backups referenced by a currently staged job's `pre_apply_backup`
  record are also protected from deletion. The Delete path re-reads job
  references immediately before invoking the existing game-backup deletion
  handler. If job references cannot be inspected, game-backup deletion fails
  closed.
- ContentCatalog transactions in prepared/deactivated state are restorable but
  not deletable. Only restored, hash-verified original transactions can be
  deleted. Displaced regenerated catalogs are listed separately and can only
  be deleted by a restricted Wyrd filename/path check; they are not presented
  as automatic restore points.
- ReShade compiler rollback has been moved out of the ReShade maintenance task
  checklist and into Backup Manager to avoid duplicate restore controls.
- Existing version-manager restore panel and duplicate manifest/Catalog restore
  buttons are hidden; backup creation/protection operations remain in their
  appropriate version-management workflows.
- Nothing has been deleted, renamed or moved in the user's Wyrd data by this
  implementation; it only changes future profile-folder naming/migration when
  the manager next inspects profiles and provides the UI to manage backups.

### Tests / CI
- Added `qt-ui/tests/test_backup_manager.py` covering manifest backup
  verification and protection, inactive manifest deletion, ContentCatalog
  lifecycle, staged pre-Apply protection, compiler orphan cleanup and
  displaced catalog cleanup.
- Added `qt-ui/tests/test_backup_workflow.py` for Troubleshooting wiring and
  backup action delegation.
- Updated `test_enb_manager.py` with named-folder and legacy migration tests.
- Updated the Qt construction smoke test to assert the Troubleshooting backup
  table and controls.
- Successful pre-final runs:
  - `49242743382` — tests and release bundle passed for commit
    `ca313ead`.
  - `49242840625` — tests and release bundle passed for commit
    `16b9941d`.
  - `49243164995` — tests and release bundle passed for commit
    `c538a9bf`.
  - `49243137100` — tests and release bundle passed for commit
    `868c9a67`.
  - `49243077414` — tests and release bundle passed for commit
    `cbf52b89`.
- Latest additional workflow assertion commit `bdeba2fa` has a queued CI run;
  verify its completion before asking the user to pull.
- No local test run or CachyOS application run was performed in this session.

### Tomorrow / next validation
1. Check CI for the latest branch head and pull only after both jobs pass.
2. Open ENB Manager and refresh profiles; verify the existing random-ID folder
   migrated to the entry name, and verify all profile files/subfolders remain.
3. Create, rename and open a new profile; confirm its folder name exactly
   matches the entry name.
4. Open Troubleshooting > Backup Manager. Confirm inventory, sizes and
   protected states. Do not delete any backup until its purpose is clear.
5. Confirm a staged job's required pre-Apply backup cannot be deleted.
6. Test restore only with a backup intentionally selected for recovery.
7. No game files, Steam AppID 489830 prefix, saves, MO2 instance data or user
   profile contents should be modified by these inventory operations.

## ENB feature status clarification (2026-12-14)

User considers the ENB manager implementation feature-complete. Proper in-game
validation is still pending, specifically confirming that the intended ENB
files are actually loaded and applied by the game.

The user clarified that the ENB file-explorer/game-view check is positive:
the correct files are showing as applied in the explorer. Treat this as
evidence that the profile/overlay file path is delivering the expected files
to the game view. Do not reopen the ENB manager design or add more file
verification plumbing without a concrete failure from runtime testing.

Next ENB work should be validation only:
- Launch with a known selected ENB profile and verify intended files appear in
  the game view.
- Confirm ENB runtime actually loads and the expected preset effects are
  visible in-game.
- Compare with ENB disabled to isolate any issue.
- Only implement a fix if a specific incorrect/missing file or runtime issue
  is observed.

Current conclusion: ENB manager is considered done; implementation confidence
is positive from the explorer check, but final runtime correctness is not yet
confirmed by an in-game test.

## ENB Manager visual redesign (2026-12-14)

Implemented on branch v1-extension-enb-rework:
- Removed the "N verified wrapper(s) in the Wyrd library" count line. The
  UI presents one logical current wrapper; retained immutable revisions remain
  internal and are not exposed as choices or counts.
- Reworked the page with a compact Nordic hero header and existing bundled
  Azura night artwork.
- Moved Import / Update Wrapper and Enable / Disable Wrapper into the
  Next MO2 Launch card. Existing wrapper package selection, verification,
  activation, reset and import workflows remain in place.
- Rebuilt ENB Profiles as a stacked empty/list experience. With no profiles,
  users see a centered "No ENB Profiles Yet" state and a Create Profile action.
  Once profiles exist, the existing table and Open Folder / Rename / Use in
  MO2 / Delete controls are shown.
- Replaced the always-visible long safety panel with a collapsed How It Works
  disclosure that explains profile folder usage, OverlayFS projection and
  physical game-folder safety.
- Added workflow regression tests for the empty-state stack and removal of the
  wrapper count line; updated the Qt main-window CI smoke test to check the
  new layout and preserve wrapper/profile control behavior.

Validation:
- No local Qt run or CachyOS UI validation was performed in this connector
  session. GitHub Actions must be checked for the new branch head before
  asking the user to pull.
- ENB runtime behavior still needs the user's in-game validation; the UI
  redesign does not change the OverlayFS or ENB deployment backend.

Next:
1. Check CI for this commit and fix any failures.
2. Pull v1-extension-enb-rework after the tests and release-bundle jobs pass.
3. Inspect the ENB page at normal and smaller window sizes; confirm the wrapper
  actions stay in Next MO2 Launch, the empty state shows Create Profile, and
  the populated profile list keeps all existing actions.
4. Re-test wrapper import/update/enable/disable and profile create/open/rename/
  use/delete. No changes to physical Skyrim files, AppID 489830 prefix or
  saves are intended.
5. Continue with the pending in-game ENB validation separately.

## ENB header removal and even modding-tool tabs (2026-12-14)

- Removed the ENB hero/header card (title, subtitle, rune and decorative artwork).
  The Next MO2 Launch card is now the first ENB content, with consistent
  18px page margins.
- Made the SKSE / ReShade / ENB tab bar use equal-width tabs across the
  available horizontal space, avoiding the short left-clustered tab row.
- Removed unused stylesheet rules for the deleted ENB hero.
- Updated the Qt CI smoke test to assert the ENB hero is absent and the three
  modding-tool tabs have equal widths.
- No ENB backend, wrapper, profile, OverlayFS, or launch behavior changed.

Validation:
- Check CI for the latest branch head before asking the user to pull.
- No local desktop/CachyOS layout validation was performed in this connector session.

## Modding Tools parent-card removal and Backup Manager relocation (2026-12-14)

- Removed the shared QTabWidget pane border/background/padding for
  moddingToolsTabs only. SKSE, ReShade and ENB keep their own panels and
  cards; the tabs no longer sit inside an extra parent card.
- Moved the full central Backup Manager table and Refresh / Open Folder /
  Restore / Delete actions from Troubleshooting back to Version Manager,
  below the saved-downloads/staging tools in the former Recovery & Restore
  area. The old per-game restore widgets remain hidden only to preserve their
  existing workflow-handler references; the central manager is the visible UI.
- Backup inventory now refreshes when Version Manager opens. Troubleshooting
  still refreshes ReShade maintenance and no longer triggers a backup scan.
- Updated Qt CI smoke checks for the transparent Modding Tools pane and
  Backup Manager's Version Manager placement.
- No backup data or Skyrim/Steam files were changed by this UI relocation.

Validation:
- Check tests and release-bundle jobs for the new branch head.
- On CachyOS, confirm no parent border around SKSE / ReShade / ENB, and confirm
  Backup Manager appears in Version Manager and refreshes on entry.

CI correction for Backup Manager relocation:
- The first run exposed a missing QTableWidget import in the embedded Qt smoke
  script. The placement assertion now uses the existing widget's runtime type;
  application code is unchanged by this correction.

Backup Manager layout attachment correction:
- Attached the relocated Backup Manager panel to the Version Manager layout
  after moving its construction block. This ensures it is actually visible
  there rather than merely constructed.

## SKSE / ReShade visual pass and ENB profile onboarding (2026-12-14)

- Reworked SKSE to use an ENB-style runtime-first accented card with a stronger
  status line and a two-column action grid. Removed the redundant large page
  heading/intro and moved long deployment details into a compact disclosure.
- Reworked ReShade to use a runtime-first accented card, clearer Shader Effects
  and Presets cards, and a collapsed Installation Safety disclosure. Removed
  duplicate page heading/intro.
- Fixed the missing visible Configure Search Paths action in the Shader Effects
  row.
- Split ReShade preset selection and management actions into separate rows.
  Preset actions now use a two-column grid, avoiding the clipped single-row
  layout in the user's screenshot.
- ENB How It Works now opens expanded by default. Its instructions explicitly
  tell users to extract the author's preset archive, copy the extracted files
  and subfolders while keeping their structure, keep wrapper DLLs out of the
  profile folder, and then select Use in MO2.
- Opening a profile folder now displays an OK-only instruction dialog first.
  The file manager is launched only after OK; dismissing the dialog leaves the
  file manager unopened. This applies to both newly-created and existing
  profile folders.
- Added regression tests for prompt-before-open ordering and prompt dismissal,
  plus CI checks for the new page controls and expanded ENB help state.

Validation:
- Check CI for the new branch head before asking the user to pull.
- No local CachyOS desktop rendering or ENB runtime validation was performed.

Review correction before CI:
- Exposed the ReShade preset panel as a MainWindow attribute for the Qt smoke
  assertion.
- Corrected the ENB folder dialog unit-test fixture to populate the workflow's
  internal profile index.

ReShade page registration correction:
- Restored the ReShade scroll area and tab registration after the page layout
  rewrite, and removed the obsolete preset-row layout reference. The previous
  generated block replacement had clipped this tail; the next CI run validates
  the import and tab construction again.

Qt smoke assertion correction:
- Exposed the ReShade shader action row and check Configure Search Paths in
  that nested row layout (rather than the parent panel layout).

## ENB profile-folder shutdown cleanup fix (2026-12-14)

- Removed the modal "File manager is open" shutdown blocker. Wyrd can close
  normally while a tracked ENB profile folder window is open.
- Before accepting shutdown, Wyrd inspects only profile IDs associated with
  the create-and-open workflow (cleanup ID on tracked Dolphin windows). It
  deletes a profile only if the manager inventory validates its path and the
  folder is still empty.
- Any profile folder containing a file or subfolder is preserved. Existing
  profiles opened manually are not marked for cleanup and are not considered.
- Cleanup is best-effort and fail-closed: unreadable inventory, unsafe paths,
  filesystem errors or manager deletion errors are logged and do not block
  application shutdown or trigger deletion.
- Added regression tests for empty-only deletion and inventory-failure safety,
  plus a Qt smoke assertion that the blocking dialog is gone and cleanup is
  connected to closeEvent.

Validation:
- Check CI on the new branch head.
- On CachyOS, create a new empty ENB profile, open its folder, and close Wyrd:
  Wyrd should close without the old dialog, and the empty profile should be
  cleaned up. Repeat after adding a file: the profile and file must remain.

Shutdown cleanup safety refinement:
- The shutdown cleanup helper now skips profile IDs whose tracked file-manager
  process is still running. This prevents deleting an empty directory while
  the user may still be preparing to copy files into it.
- Only already-finished tracked setup windows can trigger empty-folder cleanup.
  Populated folders and folders with still-open file managers are both kept.

CI fixture fix:
- The fail-closed inventory test's fake file-manager process now exposes the
  QProcess state used by shutdown cleanup.

## MO2 Tool Integration R&D (2026-12-14)

A new research branch was created from the ENB rework branch:
- Branch: v1-extension-mo2-tool-integration
- Base commit: 7078b3b157ab4d3c2d772448d9c616a3e50c8670
- No production code, MO2 INI, game files, Steam prefix or mod data has been changed.

Research document:
- docs/research/MO2-TOOL-INTEGRATION-RD.md

Decision:
- Pandora, BodySlide/Outfit Studio and DynDOLOD 3/TexGen should be registered as
  MO2 executables and run through MO2's VFS.
- Wyrd owns discovery, recipe guidance, read-only verification, prerequisite
  checks, safe output plans and diagnostics.
- MO2 remains authoritative for mod installation, profile/load order, tool
  registration and USVFS. Do not build another VFS or write MO2 executable
  configuration in the first iteration.

Key tool findings:
- Pandora: install as an MO2 mod; create Pandora Output; use explicit -o
  because its README warns against relying on MO2's generic output redirect.
  --tesv is for alternate/multiple game roots.
- BodySlide: install as a mod; add BodySlide/Outfit Studio from MO2's Data
  view; set the active Skyrim Data path and a dedicated BodySlide Output mod in
  BodySlide's own settings.
- DynDOLOD/TexGen: standalone tool install, MO2 executable registrations,
  -sse, -d and -o; output path must be external staging, not game/Data,
  SteamApps, or any mod-manager folder. Run TexGen, install its output mod,
  then run DynDOLOD and install its output mod.

Current Wyrd code map:
- mo2_instances.py already parses executable title, binary, arguments and
  working directory read-only.
- mo2_targets.py is intentionally game/SKSE-specific; do not loosen it.
  Add a separate generic tool resolver.
- registered_executable_workflow.py is a candidate but must be audited:
  it uses the shared LaunchSession/process monitor, and Skyrim AppID 489830
  currently takes a Skyrim-specific detection path.
- MO2's upstream run command supports configured executable names and declares
  forwarding to the primary MO2 process. This must be validated against
  Wyrd's exact installed MO2 release and Proton before use.
- mo2-storage-architecture.md currently defines Wyrd's MO2 discovery as
  read-only. Keep the initial approach as "configure inside MO2, then Wyrd
  verifies"; no automatic INI writer yet.

Next R&D steps:
1. Verify the exact MO2 2.5.2 command-line source contract (including whether
   the run command and primary-process forwarding behavior match current
   master).
2. Prove VFS inheritance using a benign test executable and marker file from
   an enabled MO2 mod, first with MO2 closed and then with it already open.
3. Design tool-specific process tracking so generator runs are not mistaken
   for Skyrim/SKSE launch sessions.
4. Implement Pandora as the first prototype only after the above tests pass.
5. Then BodySlide; DynDOLOD/TexGen last due separate staging and output import.

ENB remains feature-complete; actual in-game runtime visual confirmation is
still a separate pending validation. No production code has been changed in
this R&D phase.


## MO2 Tools UI foundation (2026-12-14)

A fourth tab was added to Modding Tools:
- Tab: `ᛗ MO2 TOOLS`.
- It groups Pandora Behaviour Engine+, BodySlide / Outfit Studio, and
  DynDOLOD 3 / TexGen in one workspace because all three are intended to be
  configured and launched through MO2.
- The page explains that MO2 owns executable registration and USVFS execution;
  Wyrd will own setup guidance and read-only verification.
- Each tool has a concise installation/output recipe. The UI explicitly says
  registration/launch integration is not implemented yet.
- This is presentation-only. No MO2 INI, tool files, mod data, game files,
  prefix or saves are changed.
- CI's Qt construction/paint smoke test now expects four Modding Tools tabs
  and checks all three MO2 tool cards.

Next:
1. Run/check CI for the latest branch head.
2. Review the new page at normal and smaller window sizes; confirm card spacing
   and copy fit the existing Nordic UI.
3. Continue R&D Stage 0: verify the exact MO2 2.5.2 CLI run contract, then
   prove USVFS inheritance before wiring any launch actions.


## MO2 generator integration — first implementation (2026-12-14)

Working branch: `v1-extension-mo2-tool-integration`. Do not modify `main`.

Implemented:
- Added `qt-ui/mo2_tool_integration.py`: read-only live MO2 instance reinspection, generator identification, executable path validation, selected-profile/modlist checks, Pandora dedicated output validation, TexGen/DynDOLOD `-sse`, `-d`, and external `-o` staging checks, plus MO2 CLI launch.
- Added `qt-ui/mo2_tool_workflow.py`: separate generator session state and process attribution. It does not reuse Skyrim's `LaunchSession` or mark a generator as Skyrim.
- MO2 Tools now has a selected Skyrim instance/profile picker, Open selected MO2, Refresh & Verify, a registered generator table, and per-entry Run actions.
- Run invokes `ModOrganizer.exe --instance <name> run --executable <registered title>` through Proton. The registered executable's MO2 arguments and USVFS remain MO2-owned.
- Existing MO2 process forwarding is allowed only when `/proc` proves the already-open process is the selected instance. Multiple or mismatched MO2 processes fail closed.
- Launch refuses while Skyrim/SKSE or the same generator is already running. Wyrd never edits MO2's executable list or tool files.

Validation status (2026-12-14):
- Latest source-code commit: `bca1afffa22308b9875c014a80590ffecefe178b`.
- GitHub Actions run `49340066601` passed: Qt application import/construction/paint, compile checks, all 347 tests, shell syntax checks and release bundle.
- New regression coverage includes disabled MO2 source mods, unsafe Pandora output destinations, TexGen staging path rules, process-token/ancestry attribution, MO2 CLI invocation, fail-closed process-scan handling and refusal when a different MO2 instance is already open.

User-side validation still required:
1. Pull the branch on CachyOS and open Modding Tools → MO2 Tools. Confirm the selected Skyrim instance/profile appears.
2. Add the real Pandora, BodySlide/Outfit Studio, TexGen and DynDOLOD executable registrations manually in MO2. Wyrd never edits MO2's INI.
3. Click Refresh & Verify. Review any blocked reasons and warnings before running.
4. Test a harmless registered probe first, then prove that it can read a marker file supplied by an enabled test mod through USVFS.
5. Test with the selected MO2 instance closed and already open. Confirm unrelated instances are refused.
6. Test process exit reporting and tool output locations. Wyrd reports process exit only; it does not claim successful generation or auto-enable output mods.
7. Confirm physical Skyrim, AppID 489830 prefix, saves, MO2 INI files, tool installs and generated outputs remain untouched unless the user/tool explicitly writes them.

No local Proton/VFS execution was possible in this connector session. The MO2 CLI forwarding contract, USVFS inheritance and real generator runs remain CachyOS acceptance tests.
