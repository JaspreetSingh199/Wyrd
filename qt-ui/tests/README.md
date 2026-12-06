# Wyrd test and regression policy

This policy applies to every change on every Wyrd branch. Tests are part of the implementation, not optional follow-up work.

## Required workflow for every code change

1. Inspect the existing tests beside the production code before editing. Identify the contracts and safety boundaries the change can affect.
2. Add or update tests in the same change as the production code. Do not leave the tests for a later cleanup pass.
3. For a bug fix, write a regression test that reproduces the reported failure against the old implementation first. Confirm that it fails for the intended reason, then make the smallest production fix and confirm the test passes.
4. Keep the regression test permanently. A future refactor must continue to satisfy it. Do not delete, skip, weaken, or broaden its assertions merely to make CI green.
5. When product behavior intentionally changes, update the old test to assert the new explicit contract and add coverage for the replaced behavior. Record why the contract changed. Never change an expected value just because the current code happens to produce it.
6. Add negative and safety tests as well as the happy path. Cover invalid input, mismatched versions/snapshots, missing files, symlinks/path escapes where relevant, cancellation/rollback, and no-side-effect guarantees.
7. Keep test fixtures deterministic and isolated in temporary directories. CI tests must not inspect or mutate a real Steam library, Skyrim installation, AppID 489830 prefix, saves, MO2 instance, or user's backup.
8. For UI changes, update the Qt smoke/contract coverage to check the current UI and meaningful interactions. Remove tests for retired UI only when they are genuinely obsolete, and replace them with equivalent coverage of the current workflow where appropriate.

## Required validation before asking the user to pull

Run checks in this order and report each result truthfully:

1. The new or changed regression test(s).
2. The directly related module test file(s).
3. The full test suite.
4. Python compile checks.
5. Qt import and current-window smoke tests for UI changes.
6. Shell syntax checks for shell changes.
7. GitHub Actions tests and release-bundle jobs.

Do not mark a change ready or ask the user to pull while relevant checks are failing or still running. A passing focused test is not a substitute for the full suite. If CI has a pre-existing failure, identify the exact failing assertion/traceback and fix or explicitly isolate it without hiding it or weakening unrelated coverage.

## Regression test quality

A regression test should:

- Name the bug or invariant it protects.
- Fail when the original bug is reintroduced.
- Assert observable behaviour and relevant safety properties, not incidental implementation details.
- Include the specific input/fixture that triggered the real report where possible.
- Remain independent of the order in which the suite runs.

Examples of protected Wyrd invariants include:

- Bethesda Installed Path must be read back from Proton's live registry export; registry value-name matching is case-insensitive. Do not replace this with an immediate system.reg filesystem check.
- Protect Manifest does not require a separate full Skyrim game-folder backup. The manifest patcher creates and verifies its own original `appmanifest_489830.acf` backup for exact restore. Downgrader Apply remains separate: it must reject a backup whose exact staged source game-tree hash or Creation Club inventory hash does not match.
- Skyrim AppID 489830 prefix and saves must not be reset, migrated, copied, or symlinked by unrelated workflows.
- MO2 external instances/profiles and third-party mods must remain untouched by Wyrd maintenance operations.
- Existing SteamCompat launch context must be preserved; never silently bypass qt-ui/steamcompat.py with a generic Proton launch.

## Updating this policy

When adding a feature or fixing a regression, update the relevant test files and this document if the test process, a protected invariant, or the required validation changes. Also update NEXT_CHAT_PROMPT.md with the new regression coverage, exact test names, CI run and commit. Keep the handoff concise and current.

- Skyrim version transition / SKSE handoff: `test_version_transition_workflow.py` covers the exact Steam 1.6.1170.0 → SKSE 2.2.6 mapping, the optional SKSE-menu prompt after a successful depot download, menu-only Yes/No behavior (no preparation from the prompt), and environment refresh after Apply and Restore. The download prompt is target-aware; the SKSE page inspects the currently installed runtime until the selected target is applied.

- SKSE restore handoff regressions in `test_version_transition_workflow.py`: a successful restore must offer the SKSE page even when runtime/store inspection finds no catalogue match or temporarily cannot detect the game; Yes must navigate and refresh the SKSE page, while No must not navigate.


- SKSE preparation refresh regression in `test_skse_workflow_refresh.py`: after a Wyrd SKSE preparation attempt, refresh both the full environment/MO2 launch inventory and the SKSE status card. The refresh reads MO2 `customExecutables`; it does not create or modify those entries.

- SKSE full-refresh regression in `test_skse_workflow_refresh.py`: Wyrd preparation completion and explicit Refresh & Verify refresh Skyrim detection, the live MO2 instance/executable inventory, and the SKSE status card. MO2 `customExecutables` remains read-only; user-owned entries are not created or changed.


- Automatic SKSE OverlayFS launch regressions: `test_virtual_deployment_session.py` verifies the required SKSE file hashes are pinned in the session config and rechecked after the bind mount inside the private child namespace. The supervisor reports `skse-loader-and-runtime-visible-in-private-game-namespace` before MO2/Proton is started.
- Per-launch OverlayFS lifecycle regressions: `test_virtual_deployment_session.py` verifies every launch gets a unique upper/work/mount under its own session directory, base-only sessions work without SKSE, normal teardown deletes the entire session tree only after mount and namespace exit, and crash recovery reaps only the exact recorded FUSE worker using PID start time/argv plus pidfd. It refuses to remove a session while the old game namespace is live or a mount remains present.
- Direct unmodded launch regression: `test_v1_contracts.py` verifies Wyrd's unmodded button bypasses MO2 but launches `SkyrimSE.exe` through the selected Proton runtime and existing AppID `489830` SteamCompat prefix inside a fresh base-only overlay.
- MO2 Run/shortcut inheritance regressions: `test_mo2_open_virtual_skse.py` verifies Wyrd's Open MO2 path starts `ModOrganizer.exe` itself inside the SKSE OverlayFS supervisor, so MO2's own Run button, executable dropdown and shortcuts inherit the mounted Skyrim view. Existing Launch Modded Skyrim contract tests verify the same supervisor is automatic even when Wyrd initially selects `SkyrimSE.exe`.
- SKSE removal/re-enable regressions: `test_skse_virtual_layer_preparation.py` creates multiple verified SKSE layers for one game, verifies removal clears all of them and only their known paths from the legacy shared OverlayFS upper (if present), preserves unrelated upper files and the single archive cache, and refuses removal while the session lock is held. The one-slot cache reuses a matching build, replaces a corrupt cache with a fresh official download, preserves/restores the old archive and metadata if cache commit fails, preserves the old archive if a new selected archive fails extraction, caches manually supplied builds, and migrates legacy official archive names even when the extracted layer is already prepared; if a user-selected active layer's archive is not in the old cache, the newest known official archive is verified before being retained as the single slot. The removal marker prevents launch-time auto-preparation; an explicit Prepare action clears the marker and can reuse the retained archive. `test_v1_contracts.py` and `test_mo2_open_virtual_skse.py` cover normal no-SKSE launch behaviour after removal.
- Removed-SKSE picker regressions: `test_skse_target_picker.py` verifies that Wyrd hides `skse64_loader.exe` / `skse_loader.exe` from the configured-executable dropdown while the explicit-removal marker is active, keeps Skyrim selectable, and warns when SKSE is the only configured target. The MO2 entry is removed by the explicit Remove SKSE action; after re-preparing SKSE, the user adds the executable back in MO2.
- MO2 SKSE registration cleanup regressions: `test_mo2_skse_executable_cleanup.py` verifies matching by resolved binary path (never display title), exact game-root scoping, flat/nested QSettings array compaction, byte-for-byte backups, preservation of unrelated entries, empty-array handling, MO2-running refusal, symlink refusal and malformed-array refusal. `test_skse_workflow_refresh.py` verifies both combined layer+MO2 removal and cleanup-only recovery when SKSE was already disabled before this update.

- Manifest protection recovery regressions in `test_depotdownloader_manifest_workflow.py`: an active record must be fully reverified before “already protected” is reported; stale protection may only be repaired from a verified original backup; an invalid/missing backup or pending Steam update work must stop without writing a new manifest patch.

- Skyrim version-switch regressions in `test_skyrim_downgrade_transaction.py`: the full live game/Creation Club snapshot must still match immediately before the directory swap. The Version Manager no longer performs a separate physical SKSE cleanup step; the original game folder is retained as a full backup.

- SKSE preparation responsiveness regressions in `test_skse_workflow_refresh.py` and `test_skse_workers.py`: Download && Extract SKSE starts a `QThread`, shows a non-cancellable indeterminate progress dialog, forwards download/archive/extraction updates, closes the dialog only on completion, refreshes Skyrim/MO2/SKSE detection, and releases the worker only after its `finished` signal. The archive utility reports download percentage when the server provides a content length, followed by archive integrity, extraction, runtime-file validation, payload hashing and virtual-layer creation.


## ReShade repair regressions

- `test_reshade_shaders.py` covers the reported missing-shader-folder state with a still-valid Wyrd ownership manifest, safe reinstallation and manifest replacement, network-failure preservation, invalid-record refusal, unmanaged-folder protection, and shader-root symlink refusal.
- `test_reshade_workflow.py` covers the ReShade page enabling Install Default Shaders only for a genuinely recoverable missing folder, keeping an unmanaged folder blocked, and running the shader restore in a background worker with live progress.
- `test_reshade_workers.py` covers progress forwarding and safe worker error reporting.
- `test_reshade_presets_workflow.py` covers ambiguous technique warnings without a NameError and makes unverified package integrity explicit while keeping Apply disabled.
- ReShade standard/add-on runtime downloads, default shader install/removal, and preset ZIP imports use `ReShadeOperationWorker`; ReShade maintenance already had its own worker. Preset dependency scans, preset activation, custom mask upload/removal, and small ReShade.ini edits remain synchronous and should be moved only if user-visible delays justify it.

- ReShade runtime dependency regressions in `test_reshade_workflow.py`: **Install Default Shaders** and search-path configuration are disabled unless the official ReShade runtime is currently installed; the install action rechecks runtime state to handle a stale UI after runtime removal. A recoverable missing shader folder remains recoverable but waits until the runtime is installed.

- ReShade preset import repair regressions in `test_reshade_preset_import_repair.py`: re-importing the original source repairs a missing or modified preset INI under the same package ID while retaining the damaged package as a hidden recovery copy; an unchanged verified duplicate is recognized without duplication; changed ZIP assets are refreshed even when the INI is unchanged; invalid ownership manifests are never replaced.

- Preset repair also matches a uniquely damaged package by the recorded preset INI SHA-256, preset filename and complete asset-name set when the re-import dialog's filename-derived display name differs from the original friendly package name. Ambiguous matches are not guessed.

## ENB archive and package manager regressions

- \`test_enb_archives.py\` covers ZIP inventory and selected extraction; rejects path traversal, absolute/drive paths, Windows-reserved names, case collisions, symlinks/special files, encryption, compression bombs, unsupported formats and unsafe destinations; verifies CRC/integrity failure cleans only the staging directory.
- \`test_enb_manager.py\` covers user-supplied binary and complete-setup archive import, wrapper-root cleanup, multiple top-level setup-folder selection (including the whole-archive option for sibling folders and root INIs), preview-hash binding against archive swaps, DLL separation, hash ownership, unmanaged destination conflict refusal, Apply/deactivate, Update snapshots, rollback after injected file-write failure, active-package deletion guard, modified package protection and ReShade \`dxgi.dll\` preservation.
- \`test_enb_workers.py\` covers background operation progress, result forwarding, invalid worker result and safe exception reporting.
- Qt smoke coverage in \`.github/workflows/ci.yml\` asserts Modding Tools order (SKSE, ReShade, ENB), ENB action controls and the unchanged five top-level application pages.
- ENB management does not configure Proton DLL overrides or claim ENB/DXVK/ReShade compatibility. ENB EULA restrictions around automated archive extraction/processing remain a release review gate.



- ENB virtual-layer regressions in test_enb_virtual_layer.py: imports synthetic binary and setup ZIPs through the existing enb_manager.import_enb_archive() path, builds an optional setup profile, prepares immutable ENB binary/setup layers, adapts an existing-format SKSE layer through the common verifier, and builds one create_virtual_session_config() containing SKSE + ENB in the expected lower-layer order. It asserts the physical game directory remains unchanged. Additional tests cover layer reuse and tampering, exact game-root identity, unrecorded files, modified imported package refusal, and unreviewed cross-layer destination collisions. This is composition/config testing; it does not mount a real Skyrim folder or enable ENB in production launch yet.


- ENB virtual-layer regressions in test_enb_virtual_layer.py: imports synthetic binary and setup ZIPs through the existing enb_manager.import_enb_archive() path, builds an optional setup profile, prepares immutable ENB binary/setup layers, adapts an existing-format SKSE layer through the common verifier, and builds one create_virtual_session_config() containing SKSE + ENB in the expected lower-layer order. It asserts the physical game directory remains unchanged. Additional tests cover layer reuse and tampering, exact game-root identity, unrecorded files, modified imported package refusal, and unreviewed cross-layer destination collisions. This is composition/config testing; it does not mount a real Skyrim folder or enable ENB in production launch yet.
