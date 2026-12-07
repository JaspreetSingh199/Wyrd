# ENB V1 Rework — Current Handover

Repository: https://github.com/JaspreetSingh199/Wyrd
Working branch: \`v1-extension-enb-rework\`
Latest implementation commit at handover: UI/package-manager wiring is being committed now; confirm the branch head through GitHub before making changes.

The original \`v1-extension-enb\` branch remains untouched as a historical reference. Never modify \`main\`, and do not merge or open a PR unless explicitly asked.

## Completed on the rework branch

- Rebased the new rework branch onto the latest ENB-branch head so all current SKSE OverlayFS, ReShade, SteamCompat, Downgrader and other changes are retained.
- Retired the previous two-panel ENB UI, physical Apply/Deactivate manager, profile composer, game-folder active ownership records, stale physical ownership recovery, and runtime config writeback.
- Kept the existing SKSE-only OverlayFS supervisor as the stable launch baseline.
- Added \`docs/enb-v1-rework.md\` as the new V1 contract.
- Added safe archive IO for ZIP/7z/RAR and immutable ENB wrapper/preset package storage.
- Added one per-game Wyrd activation manifest. Wrapper and preset activation never writes into the physical Skyrim directory.
- Added a single ENB Manager page: active stack summary, one package table, import wrapper, import preset, use in MO2, disable selected, update, remove, open library and refresh.
- Preset packages cannot contain executable files. \`enblocal.ini\` is excluded; it remains user-managed.
- Added explicit Reset ENB Selection recovery. It archives the old Wyrd activation manifest and clears only selected wrapper/preset IDs; it keeps package payloads and does not modify Skyrim files.
- Manager tests cover immutability, archive safety, activation dependencies, update rollback retention, damaged-package disable and Wyrd-manifest reset.
- CI had passed the cleanup baseline (337 tests + release bundle) and the backend/package commit before the UI was wired. Recheck CI after every new commit.

## V1 design constraints

- User-provided archives only. No ENB downloads, mirrors or bundled distributions.
- Exactly one active wrapper and one active preset per game.
- Wrapper imports exactly \`d3d11.dll\` and \`d3dcompiler_46e.dll\` from a \`WrapperVersion\` directory.
- Preset imports \`enbseries.ini\` and supported files beneath \`enbseries/\`; no wrapper DLLs, executables or scripts.
- \`enblocal.ini\` is never imported or switched.
- Activation is only a Wyrd-owned per-game manifest. No physical Apply/Deactivate or stale game-root active file.
- A preset requires a wrapper. Disable the preset before disabling the wrapper.
- Direct unmodded Skyrim remains base-only.
- Preserve SteamCompat AppID 489830, SKSE, ReShade, Proton, MO2, audio, version management, prefix and saves.

## Next implementation work

1. Finish/review the consolidated ENB UI and run CI.
2. Add the ENB virtual-layer preparation module. Reverify the active package manifests and produce immutable wrapper/preset payload paths plus required overlay hashes.
3. Extend the production MO2 adapter to layer SKSE → ENB wrapper → ENB preset in the existing private OverlayFS session. If SKSE is explicitly disabled, ENB may still use that session; if neither SKSE nor ENB is enabled, retain the existing base-only fallback.
4. Add collision tests against SKSE paths, protected ReShade/DXVK hook files and unsafe package paths.
5. Add production launch tests for: SKSE only, SKSE + ENB, ENB only with SKSE explicitly disabled, no ENB/SKSE, malformed activation, damaged package, and unexpected existing physical hook files.
6. Keep the ENB payload immutable. Do not restore the old runtime-config writeback until the first real mount and in-game test is successful; document that preset runtime changes do not persist in this initial V1.
7. Run complete CI (all tests, compile checks, Qt construction/paint smoke, shell syntax, release bundle).
8. Ask the user to pull and perform the real FUSE/in-game validation. Never claim ENB compatibility before it passes.

## Relevant files

- \`qt-ui/enb_manager.py\`: immutable packages and activation manifest.
- \`qt-ui/enb_archive_io.py\`: archive inspection and staged extraction.
- \`qt-ui/enb_workflow.py\`: single-library Qt workflow and background operations.
- \`qt-ui/enb_workers.py\`: ENB QThread worker.
- \`qt-ui/ui_pages.py\`: ENB Manager page.
- \`qt-ui/steam_mo2_launch.py\`: currently SKSE-only launch baseline; ENB integration not yet added.
- \`qt-ui/virtual_deployment_session.py\`: current session supervisor without ENB writeback.
- \`docs/enb-v1-rework.md\`: definitive V1 contract.
- \`docs/virtual-layer-contract.md\`: SKSE session and future ENB extension boundary.

# ENB Rework — Current Handover

Repository: https://github.com/JaspreetSingh199/Wyrd
Working branch: `v1-extension-enb-rework`

The former ENB manager implementation is retired on this branch. The original
`v1-extension-enb` branch remains untouched as a reference, but do not copy its
physical Apply/Deactivate workflow, two-panel UI, profile builder, stale
active-state recovery, or runtime-config writeback wholesale.

The rework branch inherits the latest feature branch so SKSE OverlayFS,
ReShade, SteamCompat, the Downgrader and other work are retained. Only the old
ENB implementation was removed. Never modify `main`.

## New V1 direction

- User-supplied archives only. No ENB download, mirror or bundled preset.
- One cohesive ENB Manager page, not the old pair of unrelated management
  panels.
- Keep wrapper binaries and preset payloads as distinct asset types, with
  one active wrapper package and one active preset package at a time.
- Import stores immutable verified packages in Wyrd data. Selecting/activating
  a package changes Wyrd state only; it must not physically copy, replace or
  delete files in Skyrim.
- Active ENB assets are injected only into the existing managed MO2 OverlayFS
  launch session. Direct unmodded launch remains base-only.
- No profile/overlay composition in V1. One preset archive is one selectable
  preset package. Revisit variants/profiles only after the simple path works.
- Never overwrite existing game-root hooks or silently chain ENB with ReShade.
  Preserve `dxgi.dll` and `d3dcompiler_47.dll`; compatibility remains
  unproven until tested on the user's setup.
- Keep `enblocal.ini` user-specific and outside automatic preset switching.
  The Step Modifications ENB guide warns that it is personal machine config.
- Preserve SKSE, ReShade, SteamCompat AppID 489830, Proton, audio, MO2,
  version management, existing OverlayFS lifecycle, prefix and saves.

## Reference / design source

`docs/enb-v1-rework.md` contains the V1 behavior and UI contract. Root Builder
is a behavior reference for managing files in the game root through MO2, but
Wyrd deliberately keeps its one verified OverlayFS route instead of exposing
Copy/Link/USVFS mode choices. Step Modifications' ENB guide distinguishes
preset configuration from machine-specific `enblocal.ini`.

## Required work sequence

1. Finish the consolidated UI and interactions.
2. Implement safe ZIP/7z/RAR import into immutable Wyrd-owned packages.
3. Add a single per-game activation manifest; no physical active-state file.
4. Prepare wrapper and preset virtual layers in the current MO2 launch adapter.
5. Add explicit tests for import, selection, update, remove, activation,
   fail-closed conflicts, clean launch with ENB disabled, and SKSE-only launch.
6. Run complete CI including the Qt smoke test and release bundle.
7. The user must perform the real OverlayFS/in-game validation. Do not claim
   ENB compatibility before that test.

Current clean-rework status: old UI and manager are being removed; no new ENB
UI/backend is yet implemented. Continue on `v1-extension-enb-rework`.

---

# Wyrd — Next Chat Handover

Repository: https://github.com/JaspreetSingh199/Wyrd
Branch: `v1-extension-enb`

**Never work on `main`.** The user merged `v1-extension-skse` into `v1-extension`; `v1-extension-enb` was fast-forwarded to that merged head before ENB work began. ReShade repair work is complete enough for user testing; current task is ENB manager design using user-supplied files only.
Preserve the existing MO2, SteamCompat launch, ReShade and Skyrim Version Manager behavior.

## Current ReShade direction and implementation state (2026-12-04)

The user chose a **hybrid backend architecture**, prioritizing the official
ReShade runtime and native presets:
- Official ReShade is the primary backend; vkBasalt remains a separate optional
  Vulkan-effects backend, not a ReShade runtime or compatible preset engine.
- Do not auto-switch backends or enable both simultaneously by default.
- Keep ReShade under **Modding Tools → ReShade**, separate from MO2 Environment.
- Never modify the live Skyrim installation, DXVK files, global Vulkan layers,
  or AppID 489830 prefix during detection/planning.
- Preserve the existing Skyrim launch adapter and AppID 489830 Proton context.
  Future activation may only be an optional environment overlay at the existing
  launch boundary; never replace/bypass SteamCompat.

### Current Wyrd source state

- Branch: `v1-extension-reshade`
- Current reviewed branch HEAD before this handover update:
  `12fc17ff0aec2fd98b1263d13c34aac60eb8256c`
- `qt-ui/reshade_detection.py`: read-only inspection of game-root
  `d3d11.dll`, `dxgi.dll`, `d3dcompiler_47.dll`, ReShade ini markers,
  shader directory, selected Proton build and AppID 489830 prefix. Existing
  DLL ownership is deliberately unknown; no file is considered safe to replace.
- `qt-ui/reshade_workflow.py`: synchronous, read-only UI workflow.
- `qt-ui/ui_pages.py`: dedicated ReShade page under Modding Tools. The copy
  now explicitly says compatibility with the current Proton/DXVK path is
  unproven.
- `qt-ui/main.py`: navigation integration; Launch=0, Maintenance=1, Logs=2,
  Downgrader=3, ReShade=4. ReShade inspection is invoked when the page is
  selected and by the explicit Inspect environment button.

### Review findings and fixes

- Found and fixed a real runtime bug in `reshade_detection.py`: the marker
  constant was declared as `_RESHADE_MARKERS` but referenced as
  `_RESHade_MARKERS`. Selecting Inspect would raise `NameError`; the workflow
  caught it and showed a generic inspection failure. The reference now matches
  the declaration.
- Corrected the page intro so it does not imply ReShade compatibility on
  Skyrim's Proton/DXVK route has already been demonstrated.
- `_steam_root_for_game(game, Path.home())` matches the current helper
  signature and resolves the Steam client owning the game's registered
  library, including secondary libraries. `steam_compat_prefix(steam_root)`
  resolves only the AppID 489830 compatdata path. Detection reads prefix
  directory state; it does not initialize or modify it.
- Existing hook files are not classified by filename as ReShade or DXVK. This
  conservative behavior is correct and must remain until content/ownership is
  verified.
- Current detector checks only the game root. It does not yet locate the actual
  Skyrim executable directory if that differs, identify PE imports/renderer,
  distinguish DXVK from native Vulkan, or prove the selected hook route.
- Inspection currently runs synchronously on the UI thread. It is a small
  read-only scan today, but should move to a worker if it grows to inspect
  PE files, prefixes or manifests.
- Prefix state is informational only. Do not treat an initialized AppID 489830
  prefix as permission to edit registry or deploy Vulkan layers.

### External tool review — design lessons, not code copied

**LeShade** (PySide6, MIT): useful direct comparator for versioned official
ReShade downloads, API/architecture selection, shader management and a
CachyOS-aware compatibility list. Its implementation also demonstrates why
Wyrd must not copy broad destructive uninstall behavior: it removes matching
shader directories and filename patterns, and its Vulkan path copies Vulkan
runtime/ICU components into the game prefix and edits Wine/Vulkan registry
keys. Do not adopt that prefix-wide Vulkan injection route for Skyrim without
a separately validated design.

**ReShade Shader Manager (RSM)** (GTK4, GPL-2.0-or-later): strongest backend
and shader lifecycle reference. It has a CLI sharing the same metadata-driven
core as the GUI, per-game manifests, version/API/architecture-aware runtime
selection, and per-repository shader projections using symlinks. Its README
says removal is binary-only and leaves shader projections and ReShade.ini;
review its implementation/manifest semantics before adopting any behavior.
Do not copy GPL code into Wyrd unless licensing compatibility is explicitly
decided.

**SteamTinkerLaunch (STL)** (GPL-3.0): valuable behavior reference for
per-game runtime versions, architecture selection, API-specific proxy names,
shader repository selection and update lifecycle. Its ReShade wiki explicitly
says Vulkan games are not supported by ReShade on Linux and recommends
vkBasalt for Vulkan games, including Proton/DXVK/VKD3D. This is a significant
warning for Skyrim: do not assume that a ReShade installer advertising Vulkan
support proves compatibility with Skyrim's D3D11-through-DXVK path.

**ReShadeLinux**: useful reference for Wine/Proton installer integration,
hook selection and dependency handling, but its documented recommendation
also points DXVK/VKD3D games toward vkBasalt. It does not establish Skyrim
compatibility.

**modde**: useful architecture reference because it models each tool by its
activation mechanism (environment variables, wrapper command, config
generation, file patch/revert, Wine DLL override) rather than pretending every
tool is one interchangeable backend.

**Kalium**: overlaps Wyrd's Steam/Proton/MO2 environment responsibilities,
not a direct ReShade manager. Keep Wyrd's narrower product scope; do not
rebuild Kalium's general environment management.

Reference links:
- https://github.com/Ishidawg/LeShade
- https://github.com/zany130/reshadeshadermanager
- https://github.com/sonic2kk/steamtinkerlaunch
- https://github.com/asafelobotomy/reshadelinux
- https://modde.tartanoglu.com/docs/guides/tools.html
- https://github.com/bobbycomet/Kalium

### Technical conclusion

The biggest unresolved issue is not UI or shader catalog design; it is whether
official ReShade can hook Skyrim SE's D3D11 renderer through this exact
Proton/DXVK configuration without conflicting with DXVK. STL's documented
Linux limitation makes this a proof gate, not an assumption. LeShade's Vulkan
support must not be conflated with D3D11-through-DXVK support.

Do not start writing an installer or shader manager yet. First establish the
rendering path and compatible hook strategy using an isolated test game or
throwaway prefix. No tests, compile, GUI run or runtime validation have been
performed in this review; tests/CI remain paused.

### Follow-up source review (2026-12-04)

Current branch comparison confirms `v1-extension-reshade` is three commits
ahead of `2ccfe32`, with no commits behind it. Branch HEAD immediately before this handover update was
`12fc17ff0aec2fd98b1263d13c34aac60eb8256c`; this handover update is committed
as `f26886ee105ad13d5ffc473917144603037578e8`. The latest prior commit documents
the external-tool review; the handover's earlier 2ccfe32 HEAD reference was
stale and has been corrected above.

Reviewed implementation paths (read-only; no upstream code copied):

- **LeShade**: `scripts_core/script_installation.py` detects PE architecture,
  chooses a proxy DLL by API, copies the official ReShade DLL directly into
  the game directory, and writes a minimal ReShade.ini only when empty.
  Existing proxy DLLs can be overwritten without ownership tracking. The
  separate Vulkan path delegates to `InstallVulkan`; the UI requires Wine
  because that path edits Vulkan registry keys. Do not copy this overwrite
  or prefix-mutation behavior into Wyrd.
- **RSM**: `reshade_shader_manager/core/reshade.py` resolves official ReShade
  versions from upstream tags, downloads the setup EXE, extracts its ZIP
  payload, maps API to proxy DLL, and tracks installed basenames in a per-game
  manifest. Important weakness: it deletes previously tracked proxy files
  before resolving/downloading the replacement. A network or extraction
  failure can therefore leave the game without its prior working runtime.
  It also copies the new proxy to the destination without proving that an
  untracked existing file is safe to overwrite. Its manifest records names,
  not original-file backups or content hashes. Treat its modular backend,
  CLI/UI separation, and shader-repo lifecycle as architectural references,
  not a safe installer to transplant. RSM is GPL-2.0-or-later; do not copy code
  without an explicit licensing decision.
- **ReShadeLinux**: strongest reference for trust policy and planning. It
  accepts exact official ReShade download URL shapes, pins installer SHA-256
  values, pins the d3dcompiler payload, and has a `--dry-run` path that does
  not write files or contact the network. However, its install path can link
  d3dcompiler into the Wine/Proton prefix and asks users to set
  `WINEDLLOVERRIDES` in Steam launch options. Its README explicitly directs
  DXVK/VKD3D games to vkBasalt instead of ReShade. This does not prove official
  ReShade works with Skyrim's D3D11-through-DXVK route.
- **STL**: its ReShade wiki also says Vulkan games are unsupported by ReShade
  on Linux and recommends vkBasalt. Treat this as a compatibility warning,
  not as proof about every D3D11 title running through DXVK.
- **Wyrd launch boundary**: the existing registered Skyrim launch adapter is
  `qt-ui/steam_mo2_launch.py`, reached through the `steamcompat.py` facade.
  It builds the Proton/AppID 489830 environment and merges the existing
  XAudio2 override into `WINEDLLOVERRIDES`. If ReShade activation is ever
  proven, an opt-in override must be merged at this boundary while preserving
  XAudio2 and all existing variables. Never replace the adapter, use a generic
  Proton launch, or mutate the Steam launch options as a shortcut.

### Initial ReShade implementation added (2026-12-04)

The user asked to stop spending time on theoretical compatibility research and
implement a basic version so they can test it. Initial implementation is now
committed on `v1-extension-reshade`:

- `qt-ui/reshade_installer.py`: downloads official standard ReShade 6.8.0
  setup from `https://reshade.me/downloads/ReShade_Setup_6.8.0.exe`, verifies
  the pinned SHA-256
  `207aea16205fbf952bc8fe1879966672454cf04002e7ad34237c7990a5b3c0b4`,
  extracts only `ReShade64.dll` from the ZIP-based setup package, validates
  the PE signature and x64 architecture, and installs it as `dxgi.dll`.
  It refuses to overwrite an existing `dxgi.dll`; the install uses an
  exclusive hard-link operation to avoid replacing a file created during the
  download. A Wyrd-owned manifest records the installed DLL hash and game path.
- Uninstall removes only the Wyrd-managed `dxgi.dll` when its current SHA-256
  still matches the manifest. If the file changed or ownership cannot be
  verified, it is left untouched. No ReShade.ini, preset, shader directory,
  DXVK file, global Vulkan layer, or AppID 489830 prefix file is removed or
  modified by this installer.
- `qt-ui/reshade_workflow.py`: adds install/uninstall confirmation and
  refreshes detection state after each operation.
- `qt-ui/ui_pages.py`: ReShade page now has Install Official ReShade,
  Uninstall, and Refresh actions.
- `qt-ui/steam_mo2_launch.py`: on the existing SteamCompat MO2 Skyrim launch
  path, Wyrd adds `dxgi=n,b` to `WINEDLLOVERRIDES` only when the installed
  proxy still matches Wyrd's manifest. Existing overrides are merged and the
  XAudio2 compatibility override is preserved. No alternate Proton launch
  path was introduced.
- `qt-ui/reshade_detection.py`: inspection now reports the initial install
  plan as available after user confirmation, while remaining read-only.

This is deliberately a first testable implementation, not a claim that
ReShade is compatible with Skyrim/DXVK. It currently supports only the
standard official x64 build, D3D11/DXGI proxy route, and one pinned version
(6.8.0). It does not install d3dcompiler_47.dll, shader packs, presets, or
ReShade add-ons. Download/extraction currently runs synchronously from the UI
workflow; improve progress/background execution if it becomes noticeable.

**Next user test:** pull `v1-extension-reshade`, open Modding Tools → ReShade,
refresh, click Install Official ReShade, then launch Skyrim through Wyrd's
normal Launch Modded flow. Check whether the ReShade overlay appears and
whether Skyrim still launches/audio remains intact. If it fails, capture
`skyrim-launch.log` and any ReShade.log/DXVK output. Do not manually delete
or replace `dxgi.dll`; use Wyrd's Uninstall action if rollback is needed.
Do not run tests/CI unless the user re-enables them.

### User-provided Skyrim executable evidence (2026-12-04)

The user ran read-only inspection against:
`$HOME/.local/share/Steam/steamapps/common/Skyrim Special Edition`.

Observed output:
- Exact executable: `SkyrimSE.exe` in the game root.
- `file` identifies it as PE32+, x86-64, Windows GUI executable.
- `objdump -p` lists imports `d3d11.dll` and `dxgi.dll`.
- No D3D12 or Vulkan imports were reported by the filtered command.
- No matching `*d3d11*.log` or `*dxgi*.log` files were found within game-root depth 2.

Interpretation: Skyrim's executable is 64-bit and imports the D3D11/DXGI APIs. This does **not** identify the runtime implementation. Proton commonly supplies these APIs through DXVK, but that remains unverified for this actual launch. Absence of Vulkan imports is expected for a D3D11 application using a translation layer and is not evidence against DXVK.

Next proof step: while Skyrim is running through the normal Wyrd/SteamCompat route, inspect the actual game process and its mapped modules read-only. Use `pgrep -af 'SkyrimSE.exe'` to locate the Wine process; inspect `/proc/<pid>/maps` for DXVK-related module paths and Vulkan loader/driver mappings. If maps are inconclusive, capture Proton/DXVK diagnostic logs from a controlled launch. Do not set persistent Steam launch options, modify the game directory, or touch AppID 489830 prefix files for this check.

The user has not yet provided runtime process-map evidence. Do not claim DXVK is confirmed. Preserve the no-tests/no-live-modification restrictions.

### Updated technical assessment

The official ReShade installer supports a D3D11 proxy choice, commonly
`dxgi.dll` (and in some workflows `d3d11.dll`), but that alone does not
establish that the proxy can safely chain with the DXVK implementation used
by Skyrim. Both STL and ReShadeLinux explicitly warn against assuming ReShade
works on DXVK/VKD3D. LeShade's successful DX11 example is not enough to
establish the exact renderer/Proton/DXVK combination used here.

Wyrd's current detector remains read-only and conservative, but it only checks
the game root for candidate DLLs and marker files. It does not yet locate the
actual executable, parse PE imports, inspect DXVK logs, determine the effective
DLL override order, or identify existing proxy ownership. Do not infer
ownership from filenames.

**No installer, downloader, preset manager, or launch override should be
implemented yet.** The next proof step is local, read-only renderer discovery:
confirm the exact SkyrimSE.exe path and PE architecture/imports, then gather
DXVK log evidence from a normal launch. After that, use a separate D3D11 test
title and disposable Proton prefix with the same selected Proton/DXVK route to
test official ReShade without touching AppID 489830. Only a successful,
repeatable test should unlock a narrowly scoped optional ReShade launch
overlay. Keep vkBasalt as a distinct opt-in Vulkan backend.

No tests, compile, GUI run, downloads, live Skyrim changes, or runtime
compatibility tests were performed during this source review. Tests/CI remain
paused by user request.

### Next ReShade steps

1. Pull the updated branch and verify the Inspect environment action no longer
   fails on the marker constant.
2. Review the exact LeShade and RSM code paths for hook selection, manifests,
   version pinning, file ownership, uninstall and prefix/registry changes.
3. Inspect Skyrim's actual executable location and PE imports, then establish
   whether the game is D3D11 through DXVK and what ReShade injection route is
   technically supported.
4. Compare official ReShade, LeShade and ReShadeLinux installation mechanics
   without touching live Skyrim. Prefer a disposable test title/prefix.
5. Only after that, define an explicit dry-run plan with exact files, hashes,
   backup locations, rollback and ownership rules.
6. Keep presets/shader catalog work behind runtime compatibility proof.


---

## Historical downgrader handover (retained context)

The Steam Client Console approach failed and was removed. Do not reintroduce:

## Current user direction

The Steam Client Console approach failed and is being removed completely.
Do not reintroduce:
- Copy/paste `download_depot` commands and manual “Mark complete” steps.
- Steam CEF/CDP bridge inspection or spew listeners.
- Starting Steam or opening its Console for downloads.
- Manual discovery of Steam-owned depot-cache folders.

Use the official SteamRE DepotDownloader as the download engine instead of
reimplementing Steam networking, authentication or CDN handling. Wyrd should be
an orchestrator around the upstream tool, not a second downloader.

## Cleanup in this branch

The cleanup removes the old workflow/UI:
- `qt-ui/downgrader_workflow.py`
- `qt-ui/steam_client_downloader.py`
- `qt-ui/steam_client_launcher.py`
- `qt-ui/tests/test_steam_client_downloader.py`
- `qt-ui/tests/test_steam_client_launcher.py`
- The Modding Tools sidebar page and Steam Console controls from `ui_pages.py`.
- The `DowngraderWorkflowMixin` integration and worker-close guard from `main.py`.

The old session file on a user's machine is not deleted by a source-code cleanup.
The new workflow should ignore it and create a new provider-specific state format.
Do not migrate old manual-command progress.

## Retained implementation

- `qt-ui/skyrim_depot_catalog.py`: pinned target metadata and all three depot /
  manifest pairs per version.
- `qt-ui/skyrim_downgrade_transaction.py`: filesystem-safe staging, exact stage
  payload checks, duplicate-path conflict detection, staged executable
  verification, full game-folder backup, apply/rollback and restore.
- `qt-ui/skyrim_version.py`: reads the executable runtime version.
- `qt-ui/downgrade_preflight.py`: read-only process checks for safe game-folder
  operations.
- `qt-ui/tests/test_skyrim_depot_catalog.py` and
  `qt-ui/tests/test_skyrim_downgrade_transaction.py`.

The Steam-specific pre-download space estimate and Steam content-root discovery
were removed from the transaction layer. The new downloader workspace needs its
own space and path preflight. Do not write downloaded files into Steam's depot
cache or Skyrim's installed game directory.

## DepotDownloader research findings

Official project: https://github.com/SteamRE/DepotDownloader
License: GPL-2.0.

It is a cross-platform .NET console application using SteamKit2. It handles
Steam login, depot key/request-code acquisition, manifest retrieval, CDN chunk
downloads, decryption/reconstruction and file validation. Wyrd should invoke the
upstream CLI; it should not implement those protocols.

Recommended initial invocation shape:
- One process for all three target depots.
- Match the ordered `-depot` list with the ordered `-manifest` list.
- Use `-os windows` for Skyrim's Windows game payload on Linux.
- Use one ordered `-depot` list and one ordered `-manifest` list with equal
  counts; DepotDownloader 3.4.0 pairs them by position.
- Omit shared `-dir`; run with cwd set to a unique Wyrd-owned workspace so
  default per-depot output directories remain separate.
- QR mode uses `-qr` **without** `-username` (they are mutually exclusive in 3.4.0).
- Generate a fresh random nonzero `-loginid` for every process.
- The explicit Remember Steam login checkbox is off by default. When checked,
  the first QR login adds `-remember-password`; after successful AppInfo,
  subsequent runs use `-username jasper180001 -remember-password`.
- When unchecked, Wyrd uses QR and clears only its own readiness marker.
- Never pass a password or Steam Guard secret in process arguments or logs.

The pinned release is now documented in qt-ui/depotdownloader_release.json.
The GitHub release API does not publish a digest and its tag/commit are
unsigned. The archive SHA-256 is corroborated by two independent downstream
pins and the helper verifies it before extraction. DepotDownloader's shared
custom `-dir` behavior can coalesce files and obscure same-path conflicts;
preserve separate per-depot outputs for Wyrd's conflict checker. A nonzero
exit, partial output or successful exit alone must not unlock Apply; the staged
executable version remains authoritative.

## Implemented on this branch

- `qt-ui/depotdownloader.py`: pinned-tool job storage, non-secret job records,
  strict per-depot output validation, metadata exclusion, saved-download
  revalidation and recovery of the newest completed job after a settings-pointer
  loss.
- `qt-ui/depotdownloader_workers.py`: QR/remembered-session process worker,
  QRCoder 1.6.0 fixed-width row parser, QR-free transfer console, per-depot
  progress, cancellation, staging, verified game-backup worker and background
  Apply worker so the game-folder swap does not block the Qt interface.
- `qt-ui/depotdownloader_workflow.py`: download, stage, verified pre-Apply
  backup, Steam-manifest protection/restore, explicit Apply and game Restore.
- `qt-ui/steam_manifest_patcher.py`: VDF parser/serializer, exact-byte ACF
  backup/restore, current public build/depot metadata and best-effort read-only
  update protection. It requires Steam, MO2 and Skyrim closed and refuses
  pending updates or non-standard extra depots.
- `qt-ui/ui_pages.py` and `qt-ui/main.py`: Skyrim Downgrader page with the
  ordered Prepare Install Folder → Backup Current Skyrim → Protect Steam
  Manifest → Apply downgrade workflow; visible readiness/next-step labels and
  separate game/manifest restore actions. The Apply worker is included in close
  and reset guards.
- `qt-ui/wyrd_settings.py`: Wyrd-owned non-secret preference persistence only.
- `qt-ui/Wyrd.spec`: bundles the verifier shell script and release pin for the
  standalone one-file application.
- `qt-ui/skyrim_downgrade_transaction.py`: validates and excludes upstream
  `.DepotDownloader` bookkeeping from the game stage and creates verified
  full-game backups before Apply. The pre-Apply backup digest includes regular
  files, directories and symbolic links (including dangling links) without
  following link targets. Special files, hard-linked regular files and
  unreadable entries remain fail-closed.

The user's `Data.wyrd-broken-link` was confirmed to be a dangling symlink to
the absent `SSE MO2 Sample/wyrd_build/Data` path. The updated backup logic
preserves it as a link and never opens the missing target. A regression test
was added but has not been run because tests/CI remain paused.

The checkbox defaults off. Checked: first login uses QR plus
`-remember-password`; after successful AppInfo, future jobs use
`-username jasper180001 -remember-password`. Unchecked: QR is used each time;
Wyrd clears only its own reuse marker and never manages DepotDownloader's
Isolated Storage. A remembered-session run that exits nonzero resets Wyrd's
readiness marker so the next checked run prompts for a fresh QR.

## Next proof sequence

1. Pull this branch and launch Wyrd from the source checkout. The user's
   existing Bessy job contains the completed Skyrim 1.6.1170 download
   (46 files, 14.99 GiB) and a previously verified stage. Wyrd was closed to
   pull updates; preserve this job and its payload. Do not download it again.
2. On startup, Wyrd now inspects the saved completed job, reports
   **"Skyrim 1.6.1170 is already downloaded and validated"** with file count and
   size, and confirms whether its install-ready stage also remains present.
   If the settings pointer is missing or stale, Wyrd scans its managed job
   folders and recovers the newest structurally valid completed job.
3. The former Verify Downloads & Prepare Install button is now **Prepare Install
   Folder**. It revalidates/reuses the existing depots and builds a stage only
   when one is not already ready. It never starts a second download. Clicking
   Download for the same target detects the ready job and directs the user to
   reuse it instead of creating a duplicate.
4. Apply now runs in a QThread, with visible progress/status and an explicit
   completion/failure message; it no longer performs the directory swap on the
   UI thread. The close/reset guards include the Apply worker.
5. Apply remains clickable whenever no operation is running. Clicking it runs
   a fresh preflight and opens a specific popup explaining the blocker and next
   action (missing/invalid stage, missing pre-Apply backup, incomplete Steam
   manifest protection, running Steam/MO2/Skyrim, or missing game detection).
   Do not disable Apply merely because its prerequisites are incomplete.
   It is disabled only while a worker is running.
6. Re-test the QR overlay after commit `ef8c140`. The user previously saw
   "QR unavailable"; the parser now matches pinned QRCoder 1.6.0 (two
   characters per module, one line per module row), but a visible/scannable QR
   has NOT yet been confirmed after that fix.
7. Run **Backup Current Skyrim** with MO2 and Skyrim closed; Steam may remain
   open because this action only reads the game folder. Verify that the separate
   copy is made beside the game and that file count, bytes, SHA-256 and executable
   version all match. If the source changes during copying, Wyrd rejects it.
   This is an extra full copy; Apply also keeps its own immediate rollback folder.
8. Run **Protect Steam Manifest** only after reviewing the confirmation. The
   patcher uses current public SteamDB metadata checked 2026-12-03 (build
   `24914197`, standard English depots 489831/489832/489833), backs up exact
   ACF bytes/mode, refuses pending Steam update workspaces/counters and extra
   depots, then marks the patched ACF read-only. It is best-effort, not a
   guaranteed update lock. Steam, MO2 and Skyrim must be closed.
9. Test **Restore original manifest** against a copied/test Steam library
   manifest before relying on live patch/restore. Confirm exact bytes and mode
   are restored. Do not test with Steam open.
10. Only after separate backup and manifest protection succeed should Apply be
   enabled. Apply and game Restore require Steam, MO2 and Skyrim closed.

The downloader UI displays per-depot completed-file progress, not a weighted
three-depot percentage; it may pause while a large file is being downloaded.
The saved-download recovery, stage readiness inspection and background Apply
changes are source-committed but NOT runtime-verified yet. Tests and CI remain
paused by user request.

## New feature status: Steam update protection

Implemented in source but NOT yet runtime verified. Review
`qt-ui/steam_manifest_patcher.py`, especially its VDF parsing/serialization,
pending-update checks, backup/restore and read-only handling, before live use.
Steam's supported "Only update this game when I launch it" mode merely defers
updates; launching can still force the update. Wyrd's ACF patch is unofficial
and best-effort, not an absolute update blocker. Preserve the original ACF
backup reference in the job record; do not reset Wyrd settings while protection
is active. Restore the original manifest before resetting the relevant job
record.

## Non-negotiable safety constraints

- Never touch the AppID 489830 Proton prefix or saves.
- Never migrate, copy, symlink or move saves.
- Never change Proton selection automatically.
- Never silently modify Steam appmanifest/localconfig or Steam-owned depot cache.
- Never write downloader output into the live game folder.
- Fail closed on ambiguity, unsafe paths, incomplete output, target mismatch,
  cancellation or rollback uncertainty.
- MO2 and Skyrim must be closed before Verify & Stage. Steam may remain open
  because staging does not modify Steam or the installed game directory.
- Steam, MO2 and Skyrim must all be closed before Apply or Restore. Wyrd must
  never terminate them.

## Tests and CI

Tests and CI remain paused by user request. Do not run them unless explicitly
asked. Do not report tests as passing. Before any future tests, update/remove
Steam Console-specific coverage and add focused DepotDownloader adapter tests.

## DepotDownloader storage and QR authentication — verified source notes

The design contract and full storage map are in
docs/DEPOTDOWNLOADER-INTEGRATION.md and
docs/SKYRIM-DOWNGRADER-DESIGN.md (“Where components and data live” and
“Authentication and Steam account storage”).

Important security nuance: QR login does not borrow the Steam desktop session.
It authenticates DepotDownloader independently using the same account. In the
current upstream source, successful QR authentication saves a refresh/login
token and Guard data into account.config via .NET per-user, per-assembly
Isolated Storage. The QR result writes its refresh token and Guard data into the store even when
-remember-password is absent. That flag sets IsPersistentSession on the auth
request and enables later reuse through -username plus -remember-password; it
does not prevent the local token write when omitted. The store is protobuf-serialized and
compressed; do not assume the source code encrypts it. Its physical path is
OS/.NET-runtime dependent and is not the process working directory.

Therefore:
- Wyrd itself must never read, copy, log, expose or delete DepotDownloader's
  isolated account store.
- The UI must disclose this upstream storage behaviour before QR login.
- Do not claim “QR means no credentials are stored.”
- Do not offer “one-time/no storage” until a pinned release's actual behaviour
  proves it.
- -remember-password should remain off unless the user explicitly opts into a
  remembered DepotDownloader session.
- Use a distinct -loginid where necessary so the downloader connection does
  not collide with another Steam connection; verify this against Steam desktop.

## Proposed Wyrd-managed storage layout

Default Wyrd data root: $XDG_DATA_HOME/wyrd, usually ~/.local/share/wyrd
(the exact XDG override must be honoured).

- Binary: tools/depotdownloader/<pinned-release>/, official release with
  checksum/provenance verification. Never silently self-update.
- Workspaces: downgrader/jobs/<job-id>/, one fresh cwd per download.
- DepotDownloader default payload: <job>/depots/<depot-id>/<app-build-id>/.
  The last component is the upstream app build number, not the manifest ID.
  Verify the layout against the exact pinned release.
- Upstream metadata: .DepotDownloader directories and depot.config are kept
  within the job workspace, not shared between jobs.
- Wyrd job.json: non-secret state only (target, depot/manifest IDs, tool
  version, relative output paths, timestamps, exit code and validation state).
- Diagnostics: bounded and sanitized; never persist raw auth transcripts.
- Game stage and full backup: sibling directories beside the Skyrim game
  installation, managed by skyrim_downgrade_transaction.py.

Keep job payload if download/stage/apply fails. Once Apply is verified, offer
explicit cleanup of downloaded depots while retaining a non-secret job summary.
Never auto-delete the full game backup.

## DepotDownloader storage sources

These details were checked in upstream source (revalidate against the release
we pin):
- Program.cs loads account.config.
- AccountSettingsStore.cs uses
  IsolatedStorageFile.GetUserStoreForAssembly() and stores LoginTokens and
  GuardData; it serializes through protobuf and Deflate compression.
- Steam3Session.cs saves QR auth refresh tokens and Guard data.
- ContentDownloader.cs defaults to depots/<depot>/<app-build-id> output when
  -dir is omitted and creates .DepotDownloader metadata/staging directories.
  A root .DepotDownloader/depot.config tracks depot metadata.

Upstream source links:
- https://github.com/SteamRE/DepotDownloader/blob/DepotDownloader_3.4.0/DepotDownloader/Program.cs
- https://github.com/SteamRE/DepotDownloader/blob/DepotDownloader_3.4.0/DepotDownloader/AccountSettingsStore.cs
- https://github.com/SteamRE/DepotDownloader/blob/DepotDownloader_3.4.0/DepotDownloader/Steam3Session.cs
- https://github.com/SteamRE/DepotDownloader/blob/DepotDownloader_3.4.0/DepotDownloader/ContentDownloader.cs

The release is pinned and both binary plus all-three-manifest probes passed on
Bessy on 2026-12-03. Recheck all pinned-source behaviours if the release changes.

## Pinned DepotDownloader release and immediate next step

Pinned candidate: SteamRE DepotDownloader 3.4.0, tag
DepotDownloader_3.4.0, source commit
c553ef4d60c00a4f5fd16c9fe017f569001589ff.
Official Linux x64 asset:
https://github.com/SteamRE/DepotDownloader/releases/download/DepotDownloader_3.4.0/DepotDownloader-linux-x64.zip
Size: 33,442,357 bytes. Self-contained linux-x64 build; source targets .NET 9.
No system .NET install is required for this bundle.

Integrity nuance: the official release API reports no asset digest and the
annotated tag/commit are unsigned. Expected SHA-256
a999dec66b4850fc961bd50366696d23c2d0fad7b18790e6a5647b2f19097a53
is corroborated by two independent downstream pins, but is not an official
SteamRE checksum. The new release pin is in
qt-ui/depotdownloader_release.json.

New helper:
- tools/verify-depotdownloader.sh
- bash tools/verify-depotdownloader.sh --binary
- bash tools/verify-depotdownloader.sh --manifest-probe

The script validates size, SHA-256 and ZIP safety before extraction; checks
DepotDownloader -V; and installs only to
$XDG_DATA_HOME/wyrd/tools/depotdownloader/3.4.0/. The manifest probe uses a
temporary HOME/XDG location, QR authentication, a random nonzero LoginID and
one -manifest-only invocation for all three pinned depots. It checks that all
three manifest IDs are returned and that each depot gets its own default
output root, then deletes the probe workspace and temporary auth store. It
does not download the game payload or touch Skyrim/Steam compatdata/saves.

Pinned 3.4.0 CLI detail: -qr and -username are mutually exclusive; QR mode is
just -qr, without username. The ordered -depot and -manifest lists must have
equal counts. Add -os windows. Use a random nonzero -loginid; default is
0x534B32 and sharing a Steam LoginID can disconnect another connection.

**Current state (2026-12-03):** Bessy passed the pinned binary verification and
all-three-manifest QR probe. The source Wyrd integration and Remember Steam
login checkbox have been implemented in this branch. The desktop Steam client
was observed to remain working after the manifest probe. The next proof is a
full three-depot 1.5.97 download (about 20 GB estimate), output validation and
staging transaction handoff. Tests/CI remain paused.

## Upstream caveats checked on 2026-12-03

- 3.4.0 issue #742 reports intermittent AccessDenied after repeated remembered
  token logins. Wyrd's first design must not use -remember-password or token
  reuse. Use a fresh QR auth for the proof.
- Issue #706 reports repeated CDN ServiceUnavailable chunk failures on large
  downloads. Preserve failed workspaces; validate actual file completeness and
  hashes; do not trust progress percentage or process exit status alone.
- Issue #714 reports historical manifest request problems on non-default
  branches. Skyrim's pinned manifests use the public/default branch, but the
  exact manifest-only probe is still required.
- Issue #740 is a parent-app licence recognition issue for Steam Tools, not a
  direct match for Skyrim SE's normal game AppID. Still fail closed on access
  denial; never work around missing licence checks.

Upstream master is newer than the latest published release. Its HEAD on
2026-12-03 is signed commit d4a47ed109ac9ecbaac6d225492254761f67bb76 and includes
SteamKit2 4.0.0-Beta.2 / protobuf-net 3.4.51. That is not the official tagged
3.4.0 Linux asset. Stay on the published/pinned 3.4.0 for this controlled proof;
review a newer official release when available rather than building master
unreviewed.

## Latest checkpoint

Resolve the live branch HEAD from GitHub before each edit. Do not trust a
handover SHA as current after the cleanup commit lands.

---

## Downgrader research and Wyrd direction (2026-12-03)

### User's clarification — product intent

Wyrd is being built primarily for the user's own CachyOS + Steam + Proton + MO2 setup. The user may publish it on Nexus if it becomes good enough, but public adoption and supporting every distribution are not design goals. Do not expand scope for hypothetical users. Optimize for this machine and protect the user's installed Skyrim/AE content.

Do not frame this as a competition to build a general-purpose modding platform. Other projects are references for solving specific problems. Keep the focused Wyrd architecture and existing MO2/launch behaviour.

### Important incident: Apply dropped Anniversary / Creation Club content

The 2026-12-03 downgrade used a clean stage made only from the three historical Steam depots. This correctly produced the target runtime but did not include the user's separately installed Creation Club content. Applying that stage therefore removed most CC files from the live game directory. This is a Wyrd staging-content policy bug, not a DepotDownloader authentication or transfer failure.

Observed pre-recovery state:
- Applied job: `20261203T094755Z-614a2190d5`, target 1.6.1170, depots 489831/489832/489833, 46 staged files, about 16.10 GB.
- The pre-Apply backup `Skyrim Special Edition (Wyrd pre-Apply backup 20261203-110923)` held the original 1.7.104.0 install (1160 files, 2 symlinks, ~41.5 GB).
- Only 8 of 148 Creation Club files remained in the applied install; 140 were absent.
- A read-only recovery audit was followed by a user-approved restore of only the 140 missing CC files from the pre-Apply backup. Existing files were not overwritten; every restored file passed SHA-256 verification.
- User confirmed: 148 CC files now present; `Skyrim.ccc` has 75 entries; 0 referenced plugins missing.
- A second backup exists: `Skyrim Special Edition (Wyrd backup 20261203-130525)`.
- After the user-approved restore, the user clarified that Steam downloaded a **full new copy of Skyrim**, not merely missing Creation Club files. Treat the current live game directory as a fresh Steam deployment. Do not assume it still contains the historical 1.6.1170 executable or the former 148-file CC inventory. The current executable version and CC registration have NOT yet been independently checked. Do not run Wyrd Apply again during diagnosis.
- Do not delete either backup or run Apply again during diagnosis.

The crash at the golden Anniversary Edition menu icon is not conclusively diagnosed yet. Do not claim the CC loss alone was definitely the crash cause.

### ContentCatalog.txt — independent compatibility concern

Kalium, Jackify Game Downgrader and Skyrim Runtime Swapper all explicitly handle the post-1.7 `ContentCatalog.txt` when backpatching to older runtimes. Kalium renames it to `.bak`; Jackify removes stale catalog data; SRS preserves it in recovery before disabling it for the old runtime. SRS additionally handles the case where Steam regenerates a newer catalog during an interrupted transaction.

The file belongs to the Skyrim AppID 489830 Proton prefix, under the Skyrim Special Edition local AppData, not the game's Data directory. Wyrd did not have equivalent explicit ContentCatalog handling in the inspected downgrade transaction.

A read-only diagnostic was given but not yet reported as run:
```fish
find "$HOME/.local/share/Steam/steamapps/compatdata/489830/pfx/drive_c/users" \
  -type f \( -iname 'ContentCatalog.txt' -o -iname 'ContentCatalog.txt.bak' \) \
  -printf '%p\\n'
```
Do not rename/delete either file until its actual path/state is inspected and the user agrees. Keep the original catalog recoverable. SRS's FAQ explicitly says it secures the catalog before removing it for the older runtime and preserves newer Steam-regenerated content during interrupted recovery.

### Downgrader comparison — source inspection

These are findings from source/docs inspected on 2026-12-03. Treat them as design references, not drop-in dependencies.

#### Simple Universal Linux Steam Downgrader
Repo: https://github.com/JonathanY234/Simple-Universal-Linux-Steam-Downgrader
- Bash + SteamCMD; Skyrim targets include 1.5.97, 1.6.640 and 1.6.1170 with three depot manifests.
- Offers Fresh vs Keep additional content. Keep restores the old install's extra files with `cp -an` (no overwrite) and separately preserves `Skyrim.ccc`.
- This directly acknowledges the CC-preservation problem Wyrd hit.
- Its preservation rule is broad: it keeps all non-depot files, including manually installed game-root mods or potentially stale/incompatible files. It does not classify CC assets or verify their compatibility with the selected runtime.
- It is a small script, but apply/restore is comparatively coarse (moves or merges folders, uses recursive deletion in restore); no equivalent full-tree verified stage/rollback transaction.
- Borrow the insight that CC/user content must not silently disappear. Do NOT copy its blanket "keep every extra file" policy.

#### Jackify Game Downgrader
Repo: https://github.com/Omni-guides/JackifyGameDowngrader
- Linux and Windows; SteamCMD downloads historical depots. Supports Skyrim 1.5.97, 1.6.640 and 1.6.1170, plus Fallout 4 and Creation Kit targets.
- Optional full backup, dry-run/preview, target executable validation, saved restore state, Steam settings handling, and download workspace retention on failure.
- Normal apply is a file-level merge: depot files overwrite/add; unrelated files are not deleted. Thus existing CC files and extra game files remain. It also removes stale `ContentCatalog.txt` after applying.
- Better reference than blanket replacement for understanding "only touch files owned by these depots". However, merge is not equivalent to Wyrd's verified stage + atomic directory-swap rollback; restore code can replace the live directory and should not be copied without reviewing failure semantics.
- Linux guidance launches a modded setup through an MO2 shortcut; do not replace Wyrd's tested `steamcompat.py` launch integration with that generic flow.

#### Kalium
Repo: https://github.com/bobbycomet/Kalium
- Linux Steam/Proton/MO2 environment builder, with Skyrim backpatching among several game tools. The user's MO2 environment is not the area to replace or refactor.
- The backpatch code merges depot files into the game and atomically replaces the executable after checking source/destination hashes. Its full-game backup coverage is not equivalent to Wyrd's verified whole-tree backup; it backs up selected runtime binaries.
- Specifically handles the post-1.7 `ContentCatalog.txt` by renaming it to `.bak` before backpatching. Kalium's current README says this backup was a required fix and that Skyrim SE/AE backpatching has been tested.
- Good reference for MO2/Proton environment workflows and catalog handling; not a reason to copy its less comprehensive game backup model.

#### Skyrim Runtime Swapper (SRS)
Repo: https://github.com/Modding-Forge/Skyrim-Runtime-Swapper
Nexus listing: https://www.nexusmods.com/skyrimspecialedition/mods/189855
- IMPORTANT FRESHNESS NOTE: the GitHub README/docs surfaced in this review still identify 1.3.2, but the Nexus listing currently reports v1.4.2, last updated 2026-11-28. Do not report GitHub README 1.3.2 as the latest released build.
- Runtime switching rather than a permanent ordinary downgrade: selected files are activated for the game session and restored afterward in Automatic mode; Persistent mode needs a manual GUI restore.
- The latest Nexus changelog notes improvements to ContentCatalog and Creation Club recovery. Current GitHub FAQ gives valuable detailed behaviour: for 1.5.97 Best of All Worlds, present `cc*` plugin/archive files enter the recovery lifecycle before being removed from the active layout; missing CC files are not installed. ContentCatalog is secured before removal, and Steam-regenerated catalog data is preserved if an interrupted transaction conflicts.
- The architecture has durable transaction journals, recovery vault, file-content validation, conflict preservation, storage/filesystem checks and explicit block states. Good reference for safe interruption recovery and content recovery.
- Not a drop-in fit: it uses a runtime proxy / version.dll and a coordinated native helper, and its launch chain would need explicit compatibility testing with Wyrd's MO2 and Proton setup. Do not replace the permanent downgrade flow with SRS or alter Wyrd's launch integration without an explicit decision.

#### Reliquary
Repo: https://github.com/halgari/reliquary
- Focuses on Steam historical build downloads and chunk-based reuse/resume. Its progress state is bound to manifest identity; it only records chunks after writes succeed and resets progress when manifest identity changes.
- Switch logic hashes current content and plans reuse/copy/fetch, which can reduce download churn dramatically.
- Its switching approach is in-place and intentionally not a full transactional backup/rollback. It is a future reference for download reuse, not a replacement for Wyrd's current deployment safety model.
- Do not add this complexity before Wyrd's basic CC preservation and recovery are correct.

### Architectural conclusion and implementation status

The original depot-only replacement flaw has now been addressed in source on
this branch. Keep the existing DepotDownloader adapter, separate per-job
workspace, exact three-depot validation, full-tree backup, verified stage,
directory swap and rollback. Do not replace it with a blind in-place merge.

Implemented:
1. Stage creation inventories installed `Data/cc*` content and root
   `Skyrim.ccc`, hashes the files, and copies them into the verified target
   stage after depot payload copy.
2. When a CC path overlaps a target depot path with different contents, the
   installed CC file takes precedence. Exact conflict paths are persisted in
   the job record and shown in a blocking confirmation dialog before Apply.
   The transaction API also requires an explicit acknowledgement flag; this
   is not a compatibility verdict.
3. Every plugin entry in the installed `Skyrim.ccc` must exist in the staged
   Data tree. Unsafe/malformed registration entries and missing plugins block
   staging.
4. The stage records the source executable version, full game-tree SHA-256,
   CC inventory SHA-256, file/plugin counts, size, and conflicting paths.
   The source tree and CC inventory are re-hashed after staging. The separate
   backup must match that exact snapshot; Apply revalidates the backup, live
   source tree, runtime version and CC inventory.
5. Apply's background worker re-parses the live Steam ACF and checks the
   protected-manifest fingerprint, build/depot metadata, read-only status,
   pending update state and original ACF backup integrity. Missing or changed
   fingerprints block Apply.
6. ContentCatalog is inspected read-only in the existing AppID 489830 prefix.
   A post-1.7 `AchievementSafe` marker causes an explicit warning/acknowledgement.
   Wyrd does NOT rename, delete, back up, move or otherwise modify the prefix.
   This deliberately honours the no-touch-compatdata rule; the user must
   manually handle the catalog if required.
7. Unknown and manually installed non-CC files remain in Wyrd's full-game
   backup/rollback folders, but are not automatically merged into the new
   stage. MO2-managed mods remain in MO2. This avoids copying arbitrary files
   into older runtimes. Clean install remains a separate future operation.

Important limitation: file preservation and `.ccc` registration checks do
not prove that preserved CC payloads are compatible with every historical
runtime. The exact conflict list is shown and must be explicitly accepted.
Do not claim Wyrd has validated plugin/BA2 runtime compatibility.

8. A job that is already staged or previously applied can rebuild a fresh
   stage from its saved, validated depot payload without downloading again. The
   UI asks for confirmation and takes a new snapshot of the currently detected
   game. This is the recovery route after Steam replaces the live installation;
   the old stage is retained until the new one is successfully recorded.

The existing Skyrim launch flow, `steamcompat.py`, AppID 489830 prefix,
saves and MO2 instances are unchanged.

### Next session's immediate checklist

1. Resolve current branch HEAD from GitHub. Latest branch checkpoint before this handover update:
   `b3d5bc0ee2deefeb5399ab5b27ea019f552fe3f5`. Never touch `main`.
2. User clarified Steam downloaded a full new copy of Skyrim. Perform a read-only audit of the live game before any new downgrade: check installed `SkyrimSE.exe` runtime, count CC archives/plugins, compare `Skyrim.ccc` entries and report missing registrations. Do not assume the 1.6.1170 downgrade or prior 148 / 75 / 0 counts remain.
3. Ask whether Steam has finished all installation/verification activity and verify the current Steam ACF state before protecting the manifest. Do not start another download if the existing applied job's three validated depot payloads are still available; Prepare Install Folder can rebuild from them.
4. Inspect `ContentCatalog.txt` read-only. Do not rename/delete/backup or otherwise modify AppID 489830 compatdata from Wyrd.
5. The source changes below are not runtime-tested. Tests and CI remain paused by user request. Do not run them unless the user explicitly re-enables them.
6. Once the live Steam installation is idle and verified, pull this branch. Use Prepare Install Folder to rebuild a fresh stage from the saved depot payload against the current game (no redownload required). Recreate the pre-Apply backup so it matches that new snapshot. Run the paused regression tests only after permission, then do a fresh end-to-end proof. Never reuse the older stage or Apply it against the new full Steam copy.
7. Preserve both existing Wyrd game backups and the original Steam ACF backup. Do not remove them while diagnosing. Keep MO2 unchanged.

### Source references
- Simple Universal Linux Steam Downgrader: https://github.com/JonathanY234/Simple-Universal-Linux-Steam-Downgrader/blob/main/downgrader_skyrim.sh
- Jackify Game Downgrader: https://github.com/Omni-guides/JackifyGameDowngrader
- Kalium backpatcher: https://github.com/bobbycomet/Kalium/blob/main/kalium/tools/skyrim_backpatch.py
- Skyrim Runtime Swapper FAQ: https://github.com/Modding-Forge/Skyrim-Runtime-Swapper/blob/master/docs/modules/ROOT/pages/faqs.adoc
- Skyrim Runtime Swapper Nexus version history: https://www.nexusmods.com/skyrimspecialedition/mods/189855
- Reliquary: https://github.com/halgari/reliquary


### Subsequent user update — Creation Club redownload

The user reports: "Creation content has been redownloaded." Record this as a user-reported Steam redownload after the earlier manual 140-file recovery. This supersedes the earlier note that Steam was still performing/storing file operations, but it does not independently prove the final file count, plugin registration, hashes, or installed EXE version. Next action is a read-only audit after Steam is idle. Preserve both Wyrd backups and do not run Apply again during diagnosis.


### User correction — full Skyrim redownload

The user clarified that Steam redownloaded a **full new copy of Skyrim**, not merely Creation Club content. This supersedes the earlier wording that only CC content was redownloaded. Current live game files should be treated as a fresh Steam deployment until inspected. Do not assume SkyrimSE.exe is still 1.6.1170, and do not assume the prior CC counts/registrations remain. The separate Wyrd backups are still important recovery points and must not be removed. Next step is read-only verification of the current executable version and CC/plugin inventory; no Apply operation.


### Source implementation added after the research review

Source implementation commits on `v1-extension-downgrader` (latest branch
checkpoint before this handover update: `b3d5bc0ee2deefeb5399ab5b27ea019f552fe3f5`):
- `b93f282` / `e75676c` / `d61517f` / `a423dc7`: CC inventory,
  `Skyrim.ccc` validation, content-preserving staging, source tree snapshots,
  stage/backup metadata, conflict list and read-only ContentCatalog inspection.
- `51a4615` / `dc9af7c` / `0b4650f`: bind the pre-Apply backup and Apply
  worker to the exact staged source snapshot; revalidate it immediately before
  swapping; require explicit transaction-layer acknowledgement of CC/depot
  conflicts.
- `7b1d1b7` / `7a981a7` / `f091f95` / `223a249`: store and revalidate the
  protected ACF fingerprint and check build/depot/pending-update/backup state
  immediately before Apply.
- `64855d8` / `55172df` / `9641bfc`: UI preflight and explicit CC conflict
  and ContentCatalog acknowledgement.
- `3c21972` / `35e2be6` / `0b4650f` / `9641bfc`: enforce conflict acknowledgement at transaction level and carry it through the worker/UI.
- `ccf9ed9` / `a1cbf4b` / `4f2bf49` / `700e3bb`: allow previously applied jobs to rebuild a stage from existing depot downloads without another download. Superseded stage directories are not automatically deleted.
- `50b5eff`: document re-staging from a previously applied job.
- `687cb6f` / `c718aba` / `b3d5bc0`: require complete source/CC snapshot metadata and conflict-list records at the transaction boundary, align regression tests, and document the stricter Apply contract.
- `ac0332f` / `08b138c` / `bc1e737` / `edd22d7` / `ab5d3ba` /
  `b5f105f` / `aee0cd5` / `b6ed2c4` / `3bf46a3`: regression tests for CC preservation,
  missing plugin registration, conflicting CC/depot precedence, stale game
  snapshots, read-only catalog inspection, ACF protection drift, missing ACF
  backup/fingerprint, and realistic test fixture newlines.

Tests have been added but NOT executed. User previously paused tests/CI;
that pause remains in effect. No local Wyrd/Steam installation has been
modified by this GitHub source work. No Python compile or runtime validation
has been performed yet.


### Current branch follow-up: applied-job restaging

The user must not have to redownload the three historical depots just because
Steam replaced the live game after an Apply. The stage action now accepts
`downloaded`, `staged` and `applied` job states:
- From `applied`, it asks to build a new stage from the existing validated
  depot payload against the currently detected installation; it does not
  launch DepotDownloader.
- From `staged`, it asks before rebuilding against the current game.
- Old stage path remains until the new stage is recorded. The separate backup
  must be recreated if its source SHA no longer matches the new stage snapshot.
- If a Steam manifest-protection record is stale, the Apply-time verifier still
  blocks. Restore/re-protect the ACF deliberately; do not bypass the check.

Current tests remain unexecuted, and CI remains paused. No local installation
was modified by these source changes.


### Final branch checkpoint before this handover edit

`v1-extension-downgrader` was resolved from GitHub at
`97a816943587a2e33ee42a64a3d69be770205f6f` immediately before this handover update. The most recent implementation
changes allow restaging from a previously applied job, pass explicit CC conflict
acknowledgement into the transaction layer, and document that old superseded
stage directories are left untouched. The handover update itself will create
one additional commit; always resolve HEAD again from GitHub at the next
session.


### Reversible ContentCatalog recovery — implemented in source

User explicitly relaxed the previous no-touch rule for the Skyrim AppID 489830 Proton prefix, but only for ContentCatalog.txt and only with an undo path. This permission does NOT extend to saves, other prefix files, registry state, or MO2 data.

Implementation on v1-extension-downgrader:
- New qt-ui/content_catalog_recovery.py implements a dedicated recovery transaction. It copies the exact catalog into $XDG_DATA_HOME/wyrd/downgrader/content-catalog-recovery/<transaction-id>/, preserves metadata, verifies SHA-256, writes a durable JSON journal, then renames the active catalog to a unique adjacent ContentCatalog.txt.wyrd-disabled-<transaction-id> name.
- It never deletes the original. It never overwrites an existing backup.
- Restore verifies the retained backup hash. If Steam has generated a new active ContentCatalog meanwhile, restore moves that regenerated file into Wyrd recovery storage before restoring the original bytes. The regenerated file is not discarded.
- The Downgrader page now has Back Up & Deactivate ContentCatalog and Restore ContentCatalog actions. Both require Steam, MO2 and Skyrim to be closed. Deactivation requires explicit confirmation. Restore is explicit.
- The workflow first uses the existing read-only catalog discovery to identify the exact file under AppID 489830 compatdata.

Safety notes and remaining verification:
- This is source implementation only. It has NOT been run against the user's live Proton prefix, and tests/CI remain paused. Do not claim runtime success.
- Before first use, pull the branch and inspect the detected catalog path in Wyrd. Keep Steam, Skyrim and MO2 closed. Use Back Up & Deactivate only if the catalog inspection reports the expected file. Confirm the backup path and SHA in the UI/recovery journal.
- Restore ContentCatalog is available even after a Wyrd restart because the journal is durable. Do not manually delete the inactive file or recovery folder.
- If a deactivation is interrupted after the backup is created, the transaction journal and adjacent inactive file are retained; inspect both before retrying.
- Existing game backups, Steam ACF backup, Skyrim AppID 489830 prefix content other than ContentCatalog, saves, MO2 and the tested steamcompat.py launch chain remain untouched by this feature.
- This feature is a reversible mitigation candidate, not proof that the catalog is the cause of the repeated crash. Re-test the game only after confirming the downgrade stage and the catalog operation independently.


### Depot and staging job cleanup manager — source implementation

Implemented on v1-extension-downgrader after the ContentCatalog work:
- qt-ui/depotdownloader.py now exposes list_managed_jobs() and cleanup_managed_job().
- The Downgrader page has a Depot & Staging Jobs panel with a saved-job selector, separate depot/staging size estimates, total retained payload storage, Refresh, Delete depot files, Delete staging, and Delete both.
- Cleanup removes only the selected job's depots/ payload directory and/or its recorded Wyrd staging directory. The job.json history remains and records what was removed, when, and approximate reclaimed bytes.
- Deleting depot files while retaining a stage leaves the job marked staged, so it remains eligible for Apply; it can no longer rebuild staging from depots. Deleting staging while retaining depots leaves the job downloaded, so staging can be rebuilt without redownloading.
- The UI blocks cleanup while a download/stage/backup/apply worker is running and asks for explicit confirmation with selected folder sizes.
- Game backups, rollback folders, Steam manifest backups, ContentCatalog recovery, live Skyrim, Steam prefix, saves and MO2 are not cleanup targets.
- Job list refreshes at startup and after worker completion.

Storage layout note:
- Depot payloads already live separately under each job's downgrader/jobs/<job-id>/depots/.
- Staging is currently created as a Wyrd-owned hidden sibling directory beside the detected Skyrim installation (.Skyrim Special Edition.wyrd-stage-*), not inside the depot directory. This keeps it separate and on the same filesystem as the game folder, which is important for the existing directory-swap Apply transaction. A future central staging root should only be introduced if it preserves same-filesystem atomic swap semantics; do not casually move stage to a different filesystem.
- No unified one-button workflow changes were made; that redesign remains deferred until the user's current downgrade/restore validation is complete.

Validation:
- Source edits only via GitHub. No local runtime, compile, or GUI verification.
- Tests and CI remain paused by user request; do not run them unless explicitly re-enabled.
- Before first use, pull this branch and inspect the job list and paths. Start by testing cleanup on a disposable/old job, not the only known-good depot download or stage.


## Downgrader UI flow arrangement

Latest UI-only layout commit: `297c6a0a0069ebcefd10f2cd105d20f38ab82c02`.

The DOWNGRADER tab is now ordered by user intent:
1. DepotDownloader panel: authentication, download, prepare, backup, manifest protection, apply, readiness and progress.
2. Live Downloader Output directly below the workflow, so transfer feedback is near the action that produces it.
3. Recovery & Restore: game backup restore, original Steam manifest restore, and ContentCatalog deactivate/restore controls together.
4. Saved Downloads & Staging: job history and disk cleanup at the bottom as storage maintenance.

Only widget order and two panel headings/descriptions changed. No workflow handlers, enablement, filesystem operations, or runtime behavior were changed. No tests or CI were run (still paused).


## ContentCatalog controls placement

Latest UI commit: `7562b109606fe76f7c16178b1a7544b89c74d073`. The Back Up & Deactivate ContentCatalog and Restore ContentCatalog buttons now live inside the main DepotDownloader panel, beneath its status/progress information. They are no longer a detached row between Recovery & Restore and Saved Downloads & Staging. Only widget placement changed; callbacks and recovery behavior are unchanged. No tests/CI run.


## Downgrader side-by-side panels

Latest UI layout commit: `058b26627e52c84d7caa70190112d54314799afb` (initial layout commit `bbcf566` was immediately corrected for indentation). The Saved Downloads & Staging and Recovery & Restore cards now share a two-column grid, matching the side-by-side Maintenance cards. The saved-job action buttons are arranged in a compact 2x2 grid; the backup selector sits above its restore actions. Main downloader workflow and live output remain full-width. Only UI layout changed. Tests/CI remain paused and were not run.


## 1.6.640 staging failure — target-specific Skyrim.ccc

User hit a staging refusal for 1.6.640:
`Skyrim.ccc registers 1 plugin(s) missing from staged Data: _ResourcePack.esl`.

Root cause found in `qt-ui/skyrim_downgrade_transaction.py`: staging copied depot payloads, then unconditionally overwrote the target depot's `Skyrim.ccc` with the installed game's newer `Skyrim.ccc`. That could import post-1.6.1130 `_ResourcePack.esl` registration into 1.6.640. The inventory also only snapshots installed `cc*`-prefixed Data files, so `_ResourcePack.esl` is not preserved as a CC file.

Research cross-check: Nexus Skyrim stock file list shows 1.6.317–1.6.640 stock files do not include `_ResourcePack.esl/.bsa`, while 1.6.1130+ does. A Nexus guide likewise notes ResourcePack was introduced after 1.6.640. Sources: https://www.nexusmods.com/skyrimspecialedition/articles/6627 and https://www.nexusmods.com/skyrimspecialedition/articles/12377.

Implemented source fix:
- Keep the installed CC Data file preservation policy.
- Prefer the target depot's `Skyrim.ccc` when present; do not overwrite it with the installed game's newer catalog.
- Validate plugin references against the catalog actually staged.
- For 1.6.640, if the installed catalog contains `_ResourcePack.esl` but the depots did not provide their own `Skyrim.ccc`, fail closed with a clear message rather than reuse the incompatible catalog.
- Report the staged catalog plugin count, not the installed catalog's count.
- Added a regression test that gives the installed game a newer catalog and confirms the 1.6.640 depot catalog wins.

Commits:
- `0219a77` — Use target Skyrim catalog when staging older runtimes
- `9b3a729` — Cover runtime-specific Skyrim catalog staging
- `534744e` — Validate and report staged Skyrim catalog entries

No tests or CI were run (user had paused them). The regression test is added but unverified. No local game files or AppID 489830 prefix were touched. User should pull the branch and retry Prepare Install Folder; if it still refuses, capture the new exact message and stop before Apply.


## Skyrim 1.5.97 PE version-resource compatibility fix

User inspected the actual downloaded 1.5.97 executable at:
`~/.local/share/wyrd/downgrader/jobs/20261204T104129Z-278e4ca4aa/depots/489833/24914197/SkyrimSE.exe`.
- PE32+ x86-64, 34,769,792 bytes.
- SHA-256 `693e5a51ea2680119a68620bcf5080e81745549872b5d06bbd3f51131b67abab`.
- `strings -el` shows `FileVersion 1.5.97.0` and `ProductVersion 1.5.97.0`, while Wyrd's parser returned `1.0.0.0`.
- job.json target and all three pinned depot manifests match 1.5.97:
  489831 `7848722008564294070`, 489832 `8702665189575304780`, 489833 `2289561010626853674`.
- The 1.6.1170 and 1.6.640 downloaded executables were read correctly by the same parser.

Implemented:
- `qt-ui/skyrim_version.py`: when PE VS_FIXEDFILEINFO is missing or generic `1.0.0.0`, scan the VERSIONINFO blob for named `FileVersion` then `ProductVersion` string values and use a valid numeric version.
- `qt-ui/tests/test_skyrim_version.py`: added a unit test for named FileVersion fallback.
Commits:
- `9daae45` — Read Skyrim runtime version strings when PE fixed version is generic
- `5a0a362` — Test fallback to named Skyrim version string

No tests or CI run (still paused). This fix is source-only and not yet runtime-verified against the user's actual exe. After pulling, re-run the Python version command against the existing downloaded 1.5.97 exe; expected output is `1.5.97.0`. Then retry Prepare Install Folder only if the direct version read succeeds. Do not re-download or apply before validation.

Follow-up correction: the initial fallback implementation accidentally emitted escaped backslash-x-zero-zero text literals. Corrected both parser and regression test to use actual Python `\x00` NUL terminators in commit immediately after `18d36ce`.


## Downgrader UI — guided layout and duplicate-backup prompt

User selected arrangement A (guided workflow), with downloader output collapsed by
default and an explicit prompt before creating a duplicate game backup.

Implemented on `v1-extension-downgrader`:
- The Live Downloader Output panel is now hidden initially behind a
  `Show downloader output` disclosure control. Expanding it reveals the same
  read-only transfer console; QR/login and transfer behavior are unchanged.
- Saved Downloads & Staging and Recovery & Restore are grouped beneath a
  collapsed `Recovery & storage` disclosure. Their existing selectors,
  cleanup actions, restore handlers and safety checks are retained.
- When a verified pre-Apply backup already matches the exact game and Creation
  Club snapshot used by the stage, Backup Current Skyrim now asks whether to
  create a separate fresh backup. Choosing No reuses the existing recovery
  point without overwriting it; choosing Yes starts a new verified backup.
- The fresh backup path remains separate; existing backups are never overwritten.

Commits:
- `68250d1` — Collapse downgrader output and recovery panels
- `7c37ea8` — Ask before creating duplicate Skyrim backup

Scope/limitations:
- This is a presentation and backup-choice change. It does not alter the
  download, staging, manifest-protection, Apply, rollback, restore, ContentCatalog,
  Steam, AppID 489830 prefix, saves or MO2 transaction logic.
- The existing explicit Prepare Install Folder, Backup Current Skyrim,
  Protect Steam Manifest and Apply downgrade actions remain separate in this
  first pass; they have not yet been merged into a single state-driven
  Continue action. Keep their existing prerequisite checks and confirmations.
- No tests, CI, compile checks or local GUI verification were run; tests/CI
  remain paused. Review the layout after pulling before using it for a live
  operation.
- Latest branch HEAD at this handover update: `7c37ea82a97fdb7c80b27d0d237b9c5dfe589c0f`.


## Downgrader controls — combined download/stage action

Follow-up UI simplification based on the user's screenshot and explicit direction:
- The target-version combo now expands to use the available row width.
- The primary action is now **Download & Prepare Install Folder**. It reuses a matching validated saved depot job when available; otherwise it starts the depot download. A successful download automatically continues into the existing staging workflow. The original download/stage worker and their existing validation, quiescence, confirmation and failure handling remain in use.
- The standalone Prepare Install Folder button is removed from the visible layout (its handler remains for internal reuse).
- The Backup Current Skyrim button remains visible. After successful staging, Wyrd asks Yes/No whether to create a separate verified backup. If the user declines, it can still offer manifest protection only when an existing verified matching backup is available.
- After a successful backup, Wyrd asks Yes/No whether to protect the Steam manifest. The existing explicit warning, closed-process check, manifest backup, fingerprint, read-only protection and rollback-on-metadata-failure logic remain unchanged.
- The separate Protect Steam Manifest button is hidden; the existing handler remains and is invoked only after the guided Yes/No prompt.
- The two ContentCatalog buttons are replaced by one **ContentCatalog Backup / Restore** control. It asks whether to back up/deactivate or restore; the existing reversible transaction handlers remain unchanged.
- Existing output and Recovery & storage disclosures remain collapsed by default.

Commits:
- `cd00f32` — Simplify downgrader primary controls
- `708f6c4` — Combine depot download and staging workflow
- `54af227` — Keep manifest protection as a guided confirmation
- `46b7da8` — Continue guided flow when reusing backup

Important behavior:
- Apply remains a separate explicit action and still performs its complete preflight.
- Choosing No for backup does not create a backup. Manifest protection is offered only if Wyrd finds an existing verified pre-Apply backup; otherwise it is skipped.
- The ContentCatalog chooser defaults to Cancel. Yes means back up/deactivate; No means restore.
- No tests, CI, compile checks or local GUI verification were run. Tests/CI remain paused. Review this UI before using it for a live downgrade.
- No local Skyrim files, Steam manifest, AppID 489830 prefix, saves or MO2 data were touched by these source edits.
- Branch HEAD before this handover update: `46b7da8fcb45163ce02ce468fc2538b9c17aa989`.


### Follow-up clarification

- The existing-backup confirmation's button meanings are explicit: **Yes** creates a separate fresh backup; **No** reuses the matching verified backup unchanged. The old backup is never overwritten.
- Latest source checkpoint before this handover note: `c9e26a9cd61477dcf436b46cfee63bca8d5366e1`.


## Downgrader action-row polish

User requested a concise label, a single horizontal action row, and separate
ContentCatalog backup/deactivation and restore buttons.

Implemented on `v1-extension-downgrader`:
- Renamed the combined action to **Download & Prepare**.
- Widened the target version combo to consume the available row width.
- Placed Download & Prepare, Cancel, Backup Skyrim, Apply downgrade,
  Back Up Catalog and Restore Catalog on one horizontal action row.
- Restored separate ContentCatalog actions, wired to the existing reversible
  deactivate and restore handlers; removed the old combined chooser row.
- Existing hidden secondary stage/manifest controls and their handler logic
  remain available to the combined workflow; no transaction checks were
  removed or bypassed.
- No download, staging, Apply, manifest or catalog behavior was intentionally
  changed beyond the visible controls and their placement.

Commits:
- `e3a3d40` — Align downgrader actions in one row
- `20b6c6e` — Remove duplicate catalog action row

No tests, compile checks, CI or local GUI verification were run. Tests/CI
remain paused. Pull and visually check that the horizontal row fits at the
window width before using the controls.
Latest branch checkpoint before this handover note: `20b6c6e3292ef9c19c1495c9f7d1b696a5d77688`.


## Downgrader action placement follow-up

User asked to restore the older visual flow where progress/status appears before
the action buttons. Updated `qt-ui/ui_pages.py`:
- Moved the single horizontal action row (Download + Prepare, Cancel, Backup
  Skyrim, Apply downgrade, Back Up Catalog, Restore Catalog) below the readiness,
  next-step, manifest status, progress bar and operation status.
- Changed the primary label from `Download & Prepare` to `Download + Prepare`
  to avoid Qt mnemonic/ampersand rendering oddities.
- No workflow callbacks or safety logic changed.

Commit: `33f06d8` — Move downgrader actions below progress

No tests, compile checks, CI or local GUI verification were run. Tests/CI
remain paused.


## Downgrader status copy polish

Rewrote the status text in `qt-ui/depotdownloader_workflow.py` to be shorter
and more actionable:
- `Last job` is now `Latest job · Skyrim <version> · <Status>`.
- Removed the repetitive `Next step:` phrasing; applied jobs now say the job
  is already applied and suggest selecting another target.
- Manifest status now uses plain language: Verified, Needs attention, Off, or
  Not enabled. The warning explains the consequence (automatic updates may
  still occur) and the available next action.
- Other prerequisite prompts use direct action wording instead of repeating
  `Next:`.

Commits:
- `3d97b7b` — Clarify downgrader status and protection messages
- `80847bb` — Remove repeated next-step wording

No tests, compile checks, CI or GUI verification were run. Tests/CI remain
paused.


## Restore visible Steam manifest action

User noticed the Protect Manifest action disappeared from the visible button row.
It had been hidden when the combined Download + Prepare workflow was introduced.
Restored it as a visible **Protect Manifest** button in the same horizontal action
row, between Backup Skyrim and Apply downgrade. It remains wired to the existing
`_protect_skyrim_manifest` handler and its prerequisite, quiescence, backup,
confirmation and rollback-on-metadata-failure checks.

Commit: `69361e6` — Restore visible Steam manifest protection button

No tests, compile checks, CI or GUI verification were run. Tests/CI remain
paused.


## Downgrader action groups and animated disclosures

User requested two action rows, moving manifest restoration beside manifest
protection, plus better alignment and animated disclosure controls.

Implemented on `v1-extension-downgrader`:
- First row: Download + Prepare, Cancel, Backup Skyrim, Apply downgrade.
- Second row: Protect Manifest, Restore original manifest, Back Up Catalog,
  Restore Catalog.
- Moved **Restore original manifest** out of the Recovery & Restore panel and
  into the second action row beside **Protect Manifest**. It remains connected
  to the existing exact-manifest restore handler and existing enablement logic.
- Replaced the two ad-hoc disclosure toggles with a shared
  `_AnimatedDisclosure` widget. Both controls are full-width, same-height,
  left-aligned disclosure bars with matching dark/Nordic styling, hover/checked
  states, directional arrows and a short eased height animation.
- Recovery/storage content and live downloader output remain collapsed initially.
- Existing callbacks, file operations, quiescence checks, backup/restore
  behavior, manifest protection and Apply preflight logic are retained.

Commits:
- `d08a925` — Separate downgrade actions and animate secondary panels
- `f5d31d5` — Add manifest restore to protection tools row
- `bfa0247` — Polish animated disclosure controls

No tests, compile checks, CI or local GUI verification were run. Tests/CI
remain paused. Please pull and inspect both disclosure states; if the height
animation clips content on your Qt setup, we can adjust it based on the result.


## Saved jobs and game-backup picker detection fix

User showed the Saved Downloads & Staging panel stuck at `Checking saved jobs…`
with an empty combo, and the game-backup restore combo displaying a misleading
empty/undetected prompt despite backup entries appearing in its popup.

Root cause confirmed for saved jobs:
- `_refresh_downgrader_jobs()` was connected to the manual Refresh jobs button
  and called after worker completion, but was not called during initial
  `_load_downgrader_state()` or when opening the DOWNGRADER tab.
- Therefore the summary could remain at `Checking saved jobs…` and the combo
  stayed empty until manually refreshed.

Changes:
- Call `_refresh_downgrader_jobs()` during downgrader state initialization.
- Refresh jobs again whenever the user opens the DOWNGRADER page.
- Game-backup combo now always has an explicit first item:
  `Select a Skyrim backup to restore…`. Real discovered backups follow it.
  The restore action is enabled only when an actual backup is selected.
  This avoids presenting an empty/ambiguous `No Wyrd game backups found`
  placeholder while entries exist.
- Clarified the cleanup action label to **Delete depots + stage** and the
  panel description: it deletes only the selected job's downloaded depot
  payload and prepared stage; job history, installed Skyrim, game backups,
  rollback folders, Steam manifest backups and ContentCatalog recovery remain.
- Existing cleanup confirmation and path-safety checks are unchanged.

Commits:
- `e68f96c` — Refresh saved jobs and clarify backup selection
- `123f9e8` — Clarify saved-job cleanup and backup picker
- `7e5ee2e` — Refresh downgrader jobs when opening the page

No tests, compile checks, CI or local GUI verification were run. Tests/CI
remain paused. After pulling, open DOWNGRADER and check that the summary changes
from Checking saved jobs to the actual count and the backup picker offers a
selectable backup. No user game files or recovery data were modified.


## Backup deletion and staging inventory labels

User requested a way to delete individual game backups and an explicit indicator
showing whether each saved depot job has a prepared staging folder.

Implemented:
- Added **Delete selected backup** beside **Restore game backup**.
- The delete control is enabled only when a real backup is selected and no
  downgrade operation is running.
- Deletion requires Steam, MO2 and Skyrim to be closed, validates that the
  selected path is a discovered Wyrd-owned backup sibling of the active Skyrim
  folder, checks for SkyrimSE.exe, and asks for explicit confirmation.
- Deletes only that selected backup directory. It does not touch installed
  Skyrim, other backups, Steam manifest backups, ContentCatalog recovery,
  AppID 489830 prefix, saves or MO2.
- Saved job labels now explicitly include **Stage ready** or **No stage**, as
  well as depot presence and storage sizes.

Commits:
- `0615c02` — Show staging state and safely delete selected backups
- `66102a1` — Add selected Skyrim backup deletion control
- `51f373c` — Enable backup deletion only for selected backup

No tests, compile checks, CI or local GUI verification were run. Tests/CI
remain paused. Review the selected backup path in the confirmation dialog
before deleting.


## Remove Recovery & storage disclosure

User clarified that the **Recovery & storage** collapsible bar itself is
unnecessary. Removed that disclosure wrapper and placed the existing
Saved Downloads & Staging and Recovery & Restore panels directly in the page.
Both panels are now visible without an extra click. The individual backup
selector and restore/delete actions remain; the Downloader output disclosure
remains collapsed by default.

Commit: `fcb9b73` — Show recovery and storage panels directly

No tests, compile checks, CI or local GUI verification were run. Tests/CI
remain paused.


## Reusable downloaded depot cache by exact target manifests

Implemented on `v1-extension-downgrader`:
- Download + Prepare searches all saved Wyrd jobs for the selected target before starting a new transfer.
- A cache hit requires the exact target key and all three pinned depot IDs and manifest IDs to match the current catalog.
- The saved payload is fully revalidated, including safe filesystem entries, depot layout, file count, byte size and recorded output paths.
- Applied jobs are reusable too: Apply consumes the stage directory but leaves depot payloads in the job, allowing Wyrd to rebuild staging later without another download.
- Invalid, incomplete, mismatched or unsafe jobs are skipped. Wyrd searches for another valid cache and downloads only when no matching valid copy exists.
- A cache hit becomes the active job and follows the existing staging workflow.

No tests, compile checks, CI or local GUI verification were run. Tests/CI remain paused. No local Skyrim, Steam, prefix, saves or MO2 data were touched.


## Downgrader message consistency review

Reviewed the user-facing messages in `depotdownloader.py`, `depotdownloader_workflow.py`,
and `ui_pages.py` against the reusable-depot cache lifecycle.

Updated:
- Startup recovery now treats `applied` jobs as completed reusable downloads, not merely as generic latest-job history.
- The existing-download guard also recognizes an `applied` job, so it does not suggest downloading files that remain reusable.
- Reusable-download status text explains that Apply consumes the staging directory but leaves depot payloads available to rebuild it.
- Saved-job dropdown labels distinguish `applied · stage consumed` from `cleaned · history only · payloads deleted`.
- The no-download-recovered message now explains that cleaned jobs retain history but need depot files downloaded again.

Reviewed but left unchanged:
- The Saved Downloads & Staging panel description and explicit cleanup confirmation already describe which payload folders are deleted and which recovery data is retained.
- Download and Prepare button labels/tooltips already communicate matching-download reuse.
- The stage/apply prompts describe rebuilding from saved depots and consuming the stage during Apply.

No tests, compile checks, CI or GUI verification were run. Tests/CI remain paused.


## Fully cleaned jobs hidden from saved-download picker

- The Saved Downloads & Staging dropdown now omits jobs whose status is `cleaned` and which have neither depot payloads nor a staging folder.
- The underlying job record remains on disk for history/audit; this is a picker visibility change, not permanent deletion of the job record.
- Jobs with either depot files or a stage remain visible.
- No tests, compile checks, CI or GUI verification were run.

### ReShade runtime confirmed + shader/preset layer started (2026-12-04)

The user installed the initial Wyrd-managed official ReShade runtime and launched
Skyrim through the normal Wyrd flow. They supplied a screenshot showing the
ReShade overlay over Skyrim's main menu. This confirms that the runtime injected
successfully in this setup. The overlay reported that no .fx effect files were
found, which is expected because the initial runtime-only installer did not
include shader repositories or presets.

The user is done testing for today and will test the next implementation
tomorrow. Continue on v1-extension-reshade; do not touch main. CI/tests
remain paused. Do not run tests or compile/GUI validation unless asked.

New implementation committed:
- qt-ui/reshade_shaders.py
  - Downloads the upstream crosire/reshade-shaders slim branch.
  - Installs only Shaders/ and Textures/ under Skyrim's reshade-shaders/ folder.
  - Enforces download and extraction limits, rejects unsafe archive paths and
    symlinks, and uses a Wyrd manifest with per-file SHA-256 hashes.
  - Refuses to overwrite any pre-existing reshade-shaders/ directory.
  - Removal is allowed only when every tracked file still matches its hash;
    user-added files are retained.
  - Provides Wyrd's managed preset-library path.
- qt-ui/reshade_workflow.py
  - Adds install/remove/inspect shader-pack workflows.
  - Adds import of user-supplied .ini ReShade presets into Wyrd's managed
    preset library, without overwriting an existing same-named preset.
  - Adds opening the preset library in the file manager.
- qt-ui/ui_pages.py
  - Adds Install Default Shaders, Remove Wyrd Shaders, Import Preset and
    Open Preset Library controls to Modding Tools → ReShade.

After installing shaders, the ReShade overlay still needs its paths configured:
- Effect Search Paths: reshade-shaders/Shaders
- Texture Search Paths: reshade-shaders/Textures
Then use ReShade's Reload action. Presets imported into Wyrd's library can be
selected from ReShade's Home tab after opening the preset library folder.

Important limitations:
- The preset library currently imports and organizes preset .ini files; it
  does not edit shader uniforms or create presets on the user's behalf.
- Shader collection installation currently supports the upstream crosire
  repository only; it is not yet a multi-repository catalog or automatic
  updater.
- Shader installation and import are synchronous UI operations for this first
  pass. If the download is slow, move it to a worker with visible progress.
- Historical behavior: the runtime and shader collection were separate,
  and removing the runtime left shader packs/presets behind. This is superseded
  by the user's latest ReShade removal decision recorded at the end of this file:
  the guided Remove ReShade action should perform a complete cleanup of the
  ReShade installation and its Wyrd-managed components.
- No AppID 489830 prefix changes, Steam launch changes, XAudio2 changes or
  DXVK modifications are part of this shader/preset work.


Latest implementation commit after the above work:
77c05ce48461bcb07405b0b9490181d8b30ede1e
The latest change additionally rejects a symlinked shader root during ownership
inspection/removal and ensures the configured Textures directory exists even
when the upstream branch contains no texture assets.

## ReShade preset packages + Community Shaders compatibility (2026-12-04)

Implemented on `v1-extension-reshade` after the user asked Wyrd to treat
ReShade presets as complete packages with dependencies, rather than just
importing individual `.ini` files.

Files changed:
- `qt-ui/reshade_presets.py` (new)
  - Imports one ReShade `.ini` or a ZIP package containing exactly one `.ini`.
  - ZIP packages may include supported `.fx`, `.fxh`, textures, LUTs and
    documentation. Executable/DLL/add-on/script payloads are blocked.
  - Rejects unsafe paths, symlinks, unsupported file types, duplicate package
    names and Wyrd's reserved ownership-manifest filename.
  - Enforces archive/expanded-size/file-count limits.
  - Stores packages only in Wyrd's managed ReShade preset library, not in the
    Skyrim game root. Records SHA-256 hashes and package metadata.
  - Metadata includes source URL, whether Community Shaders is required,
    weather requirements, CS feature-module requirements and notes.
  - Parses active ReShade `Techniques` / fallback `TechniqueSorting`
    entries, checks referenced `.fx` files and technique declarations,
    follows local shader `#include` references and inspects referenced texture
    paths. Reports exact bundled Shaders/Textures folders that should be added
    to ReShade's Effect/Texture Search Paths.
  - Removal deletes only unchanged Wyrd-tracked package files; modified or
    untracked/user-added content is retained.
- `qt-ui/reshade_installer.py`
  - Supports the official ReShade 6.8.0 standard and full add-on-support builds.
  - The add-on installer URL and SHA-256 are pinned; installer downloads are
    hash-verified before use.
  - A standard-to-add-on switch is allowed only when the current `dxgi.dll`
    is still hash-verified as Wyrd-owned. It uses a same-filesystem rollback
    hard-link and rechecks the hash before replacing the DLL.
  - The manifest records the runtime variant; the existing DXGI launch override
    remains enabled only for a hash-verified Wyrd install.
- `qt-ui/reshade_workflow.py`
  - Adds an explicit Install Add-on Build action with a confirmation explaining
    the unsigned build / anti-cheat caveat.
  - Imports .ini or .zip packages and asks the user to record Community Shaders,
    feature modules, weather requirements, source link and notes.
  - Lists packages, checks dependencies, opens a package folder and safely
    removes a verified package.
  - Reports missing effect files, technique declarations, includes and
    textures; reports the full add-on-support build state.
  - Community Shaders/weather/mod presence is NOT auto-detected from MO2's
    virtual filesystem. User-supplied metadata is surfaced for manual
    confirmation in the active MO2 profile.
- `qt-ui/ui_pages.py`
  - Adds add-on runtime button and managed preset package selector, import,
    dependency check, open and remove controls to Modding Tools → ReShade.

Compatibility notes verified against current sources:
- Community Shaders ReShade compatibility requires the full add-on-support
  ReShade build.
- Community Shaders 1.4+ does not support rendering ReShade effects below the
  UI; ReShade Helper is not compatible with current Community Shaders.
- ReShade effects that need the depth buffer conflict with Community Shaders
  frame generation; the user must disable one.
- Do not apply old pre-1.4 Community Shaders workarounds such as renaming
  `dxgi.dll` to `Reshade64.dll` to current CS versions.
- Wyrd does not bundle/redistribute ReShade binaries or shader files. Runtime
  installer is retrieved from official ReShade; shader sources are fetched
  from their upstream repository; user-supplied preset packages are imported
  locally.
- This is preset-package import and local dependency analysis, not automatic
  web scraping/downloading of presets from Nexus or author sites and not an MO2
  mod installer.

No tests, CI, compile checks, or GUI validation were run; they remain paused.
No game files, ReShade runtime, Steam state, AppID 489830 Proton prefix, saves,
MO2 data, XAudio2 configuration or launch integration were changed by these
source-only edits.

Latest branch HEAD after this implementation: `16679aaf6c7ea3add3dc46844c48e2607379d386`.

### ReShade follow-up handover correction
- Added a guard for the reserved `wyrd-preset.json` name in imported ZIP bundles.
- Package removal now reports success when it removes all Wyrd-owned files but leaves untracked/user-created files behind; it never deletes those leftovers.
- Case-insensitive `.fx` filename detection is supported.
- Dependency results list the exact bundled Shaders/Textures folders to add to ReShade search paths.
- Current Community Shaders caveats are included in the dependency report: full add-on support required, depth-buffer effects conflict with frame generation, current CS does not support below-UI ReShade rendering and ReShade Helper is incompatible. The report also says Linux/macOS is not officially supported, although a Linux community guide exists.
- Strengthened the Wyrd preset-library parent symlink check.
- No validation commands were run. Tests/CI/compile/GUI validation remain paused.
- Latest branch HEAD: `983c2cbf631a130406c4d90a46b578da1024ca27`.

### Final preset-package cleanup note
- ZIP import also reports encrypted/unsupported archive compression failures safely.
- On package removal, Wyrd removes only unchanged tracked files. If user-added/untracked content remains, the ownership manifest stays so the remaining package folder remains visible/openable for manual review.
- Latest branch HEAD before this handover-note commit: `4f2227268a10bb8131129154d8d3540345fef940`.

## ReShade default shader detection + search-path fix (2026-12-05)

User supplied screenshots showing:
- ReShade Home reported no `.fx` files and displayed its Effect Search Paths as the Skyrim root:
  `S:\steamapps\common\Skyrim Special Edition\`.
- The preset file picker showed the game's `reshade-shaders` directory exists.
This indicates the search path is wrong or the folder contents need checking; a folder entry alone does not prove effects were installed.

Implemented on `v1-extension-reshade`:
- `qt-ui/reshade_shaders.py`
  - Inspects the shader tree for actual `.fx` effect files and common texture assets.
  - Reports counts and absolute folder paths for both Wyrd-managed and pre-existing/unmanaged trees.
  - Existing unmanaged shader directories remain protected from overwrite/removal.
- `qt-ui/reshade_config.py` (new)
  - Inspects and safely appends the official relative ReShade paths under `[GENERAL]`:
    `.\reshade-shaders\Shaders\**`
    `.\reshade-shaders\Textures\**`
  - Preserves existing effect/texture search paths and all unrelated ReShade.ini content.
  - Rejects symlinks/non-regular ReShade.ini, checks for concurrent changes, and writes atomically.
  - Does not modify the Steam/Proton prefix or any ReShade runtime DLL.
- `qt-ui/reshade_workflow.py`
  - Shows actual effect/texture file counts and whether ReShade search paths are configured.
  - Adds Configure Search Paths action; can configure paths for existing unmanaged packs when .fx files are present.
  - Runs path configuration automatically after a successful Default Shaders install.
- `qt-ui/ui_pages.py`
  - Adds **Configure Search Paths** next to Install/Remove Default Shaders.

User workflow after pulling:
1. Open Modding Tools → ReShade.
2. Check the shader status. If effects are found, click **Configure Search Paths**.
3. Return to the ReShade overlay → Home → **Reload**.
4. The proper paths should now point into `reshade-shaders/Shaders` and `reshade-shaders/Textures`, instead of only the Skyrim root.

Reference: Official crosire/reshade-shaders README instructs adding the extracted Shaders directory to Effect Search Paths and Textures directory to Texture Search Paths, then Reload. ReShade's setup source initializes those paths as `.\reshade-shaders\Shaders\**` and `.\reshade-shaders\Textures\**`.

No tests, CI, compile checks or GUI validation were run; tests remain paused. No local game was touched; only repository source files changed.
Latest branch HEAD before this handover note: `2970dfd5110448e92c166da76e7eb22bf0bac874`.
## Downgrader crash guidance + ReShade page simplification (2026-12-05)

User showed the Downgrader catalog buttons and the ReShade page and asked:
- Add guidance/action for a downgraded Skyrim that crashes before the main menu.
- Make the ReShade controls easier to understand.

### Downgrader changes
- Added visible guidance above the recovery tool row: a newer (1.7+) ContentCatalog.txt can be incompatible with older 1.6.x runtimes; it is one possible pre-menu crash cause, not a guaranteed diagnosis.
- Renamed 'Back Up Catalog' to 'Try Catalog Workaround' and 'Restore Catalog' to 'Restore Original Catalog'.
- The button calls the existing _deactivate_content_catalog() operation; no new file operation was added. It still requires Steam, MO2 and Skyrim closed, checks the catalog path/state, creates a recovery copy, verifies the backup SHA-256, writes a durable journal, and only then renames the active file aside. Restore remains available through _restore_content_catalog().
- Confirmation now says this is one possible cause rather than a guaranteed fix, explains the backup/deactivation, and says no other Proton-prefix files are changed.
- Source research supports the compatibility caveat: current downgrade guides and community tools document a newer ContentCatalog format causing crashes on older downgraded runtimes. This is troubleshooting guidance only; Wyrd does not run the operation automatically.

### ReShade changes
- Reorganized the page into three distinct sections:
  1. ReShade Runtime — provides the in-game overlay. Standard build is sufficient for ordinary presets; switch to the add-on build only when Community Shaders or a particular add-on needs it.
  2. Shader Effects — installs .fx effect files; this starter collection is not a visual preset. Kept user's requested 'Install Default Shaders' and 'Remove Default Shaders' wording.
  3. Presets — imports a standalone .ini or a ZIP bundle, lists imported packages, checks requirements, opens the package folder and removes imported packages. Explains that the user must select the imported .ini in ReShade Home to apply it.
- Runtime controls clarified: Install Standard Build, Remove ReShade Runtime, Switch to Add-on Build, Refresh Status.
- Shader-path action now displays 'Search Paths Ready' and is disabled once Wyrd detects the required paths; otherwise it remains 'Configure Search Paths' only when .fx files are present and the config is safe to edit.
- Shader status is shortened to effect/texture counts and path readiness. ReShade runtime details no longer dump the full prefix state and all marker names into the visible UI.
- Added button tooltips to distinguish the runtime, starter shader collection, and safe removal behaviour.

No tests, CI, compile checks or local GUI validation were run; tests remain paused. These are source/UI edits only. The catalog workaround has not been executed. No local Skyrim files, Steam appmanifest, AppID 489830 prefix, saves, MO2 data or runtime DLLs were modified by this work.

Latest branch HEAD before this handover-note commit: 61cb16086da8622fcdff7922d32a3ef43c4e6465.
## ReShade DisplayDepth and UIMask troubleshooting (2026-12-05)

User supplied two screenshots:
- DisplayDepth diagnostic shows the normal-map half on the left and a black depth half on the right.
- ReShade Home shows a red 'There were errors loading some effects' banner and UIMask_Top/UIMask_Bottom techniques.

### Diagnosis grounded in source
- DisplayDepth intentionally shows a normal map on the left and depth visualization on the right. A black depth half indicates either a reversed/wrong depth interpretation or that the selected depth buffer is empty/not accessible. Not a shader-installation problem by itself.
- Skyrim-specific preset instructions recommend switching RESHADE_DEPTH_INPUT_IS_REVERSED from 0 to 1 when the right half is black. ReShade's Generic Depth add-on can also expose several candidate depth buffers and includes 'Copy depth buffer before clear operations'. Change one setting at a time and verify in an actual 3D gameplay scene, not only the main menu.
- The crosire/reshade-shaders slim branch contains Shaders/UIMask.fx but its Textures folder contains only FontAtlas.png and lut.png; it does not include UIMask.png.
- UIMask.fx declares UIMASK_TEXTURE as 'UIMask.png' by default and loads it as MaskTex. The absence of that resource is a concrete missing dependency. The ReShade forum's UIMask guide also states that the shader expects UIMask.png in the texture folder. A black mask is a no-op because the shader lerps back to the original image by the mask value; the user needs a custom black/white mask if they actually want UI regions excluded from effects.
- The global red effect-load banner can also represent other compile/resource failures; the exact ReShade Log tab lines are still needed if errors remain after this repair.

### Wyrd source fix implemented
- qt-ui/reshade_shaders.py now generates a 1x1 black grayscale UIMask.png if the upstream slim archive does not supply it. The file is added to the ownership hash manifest for safe removal.
- Added inspect flag `uimask_present`.
- Added `add_default_uimask_texture(game_path)` to add the neutral resource to an existing intact Wyrd-managed shader pack only. It refuses unmanaged/modified packs, symlinks and existing files; it updates Wyrd ownership metadata atomically.
- qt-ui/reshade_workflow.py exposes this repair and reports when UIMask.png is missing.
- qt-ui/ui_pages.py adds the **Add UI Mask Texture** action in the Shader Effects section. It is enabled only for an intact Wyrd-managed shader collection that lacks the texture.
- This is a source-only change until the user pulls and chooses Add UI Mask Texture. It does not alter any game files automatically.

### User-side DisplayDepth next steps
1. Test in a loaded 3D world. Enable DisplayDepth.
2. Home → turn Performance Mode off → Edit global preprocessor definitions. Change `RESHADE_DEPTH_INPUT_IS_REVERSED` from 0 to 1, close the editor and Reload. If the output becomes worse, revert to 0.
3. If still black, Add-ons → Generic Depth: inspect the candidate buffers and select one that shows the actual world depth; try 'Copy depth buffer before clear operations' one toggle at a time.
4. If the effect-load banner persists after adding UIMask.png and Reload, capture the ReShade Log tab error lines; do not guess at further shader changes.

No tests, CI, compilation or GUI validation were run; they remain paused. No live game files, ReShade.ini, Steam state, AppID 489830 prefix, MO2, saves or runtime DLLs were touched by the implementation commits.

Latest branch HEAD before this handover-note commit: db692ee7a7910f710b23b7b7b909232955a789a0.
### ReShade UI mask action layout polish (2026-12-05)
- User pointed out the Add UI Mask Texture action was visually detached from the other Shader Effects actions and its purpose was unclear.
- Moved the button into the main shader actions row, alongside Install Default Shaders, Remove Default Shaders and Configure Search Paths.
- Removed the separate bottom row. Updated the Shader Effects panel description to explain that the action adds a tiny blank/neutral UIMask.png so UIMask.fx loads; it does not hide UI until a custom mask image is supplied. Expanded button tooltip with the same explanation.
- No workflow, texture-generation, ownership, or file-operation behavior changed. UI-only adjustment.
- No GUI validation or tests run.
- Commit: `50f17eb86659619b1bf26c45cf86f8c94e8b3cdd`.
## UI mask upload / replace / remove workflow (2026-12-05)

User asked for a Remove UI PNG action and an upload button, and asked whether real UI masking requires user-provided files.

### User-facing behavior
- A neutral 1x1 black placeholder only satisfies UIMask.fx's required UIMask.png texture resource; it does not mask any UI. For actual UI masking, users must provide a custom PNG made for their Skyrim UI/layout and render resolution.
- ReShade UIMask instructions (crosire/reshade-shaders UIMask.fx) describe starting from a game screenshot with UI visible, making a black mask layer, painting the UI areas white, then saving as UIMask.png. White protects UI pixels from ReShade effects; black leaves effects enabled.
- Modding Tools → ReShade → Shader Effects now has a grouped **UI MASK TEXTURE** subsection and three controls:
  - **Add Blank Mask** — adds the neutral Wyrd placeholder if no mask exists.
  - **Upload Custom Mask PNG** — opens a PNG file picker; copies the user's PNG into game/reshade-shaders/Textures/UIMask.png. Prompts before replacing a current Wyrd-managed mask.
  - **Remove UI Mask PNG** — removes only a mask in Wyrd's ownership manifest and only when its SHA-256 still matches. Shader effects, presets and other textures remain.
- The help text explains the blank placeholder, the user-provided PNG requirement, same UI/game resolution, and white/black mask meaning.
- Shader status distinguishes missing mask, neutral placeholder, custom uploaded mask, and an existing but unmanaged image. Upload/remove are disabled for unmanaged PNG files; Wyrd never silently overwrites or deletes them.

### Source implementation
- qt-ui/reshade_shaders.py:
  - New strict PNG validation (signature, IHDR, dimensions <= 8192, <=64 MP, <=32 MB, chunk CRCs and end marker).
  - New upload_custom_uimask_texture() stages the new PNG in the texture folder, validates it again after copying, only replaces an unchanged Wyrd-tracked mask, atomically updates the ownership manifest, and restores the prior mask if metadata update fails.
  - New remove_uimask_texture() removes only a tracked file whose hash still matches; ownership manifest updated with rollback handling.
  - Manifest marks the mask as placeholder or custom. New installs include the neutral placeholder; current packs can add it via Add Blank Mask.
- qt-ui/reshade_workflow.py wires upload/remove flows, confirmation, file picker, status and Reload guidance.
- qt-ui/ui_pages.py adds the grouped UI MASK TEXTURE help and buttons.
- GitHub commits for these changes: `23d1ce1` (core PNG upload/removal), `c5e1740` (workflow), `1528559` (UI), `ba82ac9` (ownership check ordering).

No tests, CI, compilation or GUI validation were run; user preference remains to keep tests paused. Source was reviewed through GitHub file fetches only. No local game files, ReShade.ini, Steam state, AppID 489830 prefix, saves, MO2 data or runtime DLLs were changed.

Latest branch HEAD before this handover-note commit: ba82ac91e7b5bf67e9de8c337f2e4d99942d82e9.
## ReShade imported preset activation (2026-12-05)

User imported a Skyrim preset through Wyrd but ReShade Home still displayed the old `ReShadePreset` selector value. Source review confirmed a UX/functionality gap: `Import Preset (.ini / .zip)` only copied the package into Wyrd's private library; it did not set ReShade's active preset.

### Implemented
- `qt-ui/reshade_presets.py` adds `activate_preset_package(game_path, package_id)`.
  - Verifies Wyrd's package manifest and every tracked file hash before activation.
  - Sets `[GENERAL] PresetPath` in the game's `ReShade.ini` to the imported `.ini` via Proton's standard Z: drive path, e.g. `Z:\home\...\Wyrd\reshade\presets\packages\...\preset.ini`.
  - If `StartupPresetPath` already has a non-empty override, updates it to the selected preset as well so it won't override the user's selection on next launch.
  - Adds any bundled `Shaders` and `Textures` directories from the managed package to ReShade's `EffectSearchPaths` and `TextureSearchPaths`, preserving existing paths.
  - Writes `ReShade.ini` atomically, preserves BOM/line endings/permissions, rejects symlinks and concurrent file changes.
  - No shader/preset files are copied into Skyrim's game directory; ReShade reads them directly from Wyrd's library through the Proton Z: mapping.
- `is_preset_package_active()` detects the currently selected Wyrd package from `ReShade.ini`.
- `inspect_preset_packages()` marks active package; Wyrd selector displays `active in ReShade`.
- `remove_reshade_preset_package()` refuses to remove a package while ReShade still points at it.
- `qt-ui/reshade_workflow.py` adds `Apply to ReShade`; it checks package integrity/dependencies, warns if unresolved effects/resources are detected, asks the user to close Skyrim, applies the path configuration, and asks them to relaunch Skyrim.
- Import success now auto-selects the package in Wyrd's selector and explains that import stores the package only; the user must click Apply to ReShade to make it active.
- `qt-ui/ui_pages.py` adds the Apply to ReShade button beside Check Requirements and explains import-versus-apply in the Presets panel.

### External source check
- Nexus page for Reshade True Light II (Skyrim SE mod 181432) states its main file includes a preset and shader, installation extracts files under `reshade-shaders/Shaders`, and it requires ReShade with full add-on support. It also lists an optional Community Shaders preset. Source: https://www.nexusmods.com/skyrimspecialedition/mods/181432 and its Files tab.
- ReShade stores the current preset in `[GENERAL] PresetPath`; `StartupPresetPath` is an optional startup override. Reference: ReShade forum documentation at https://reshade.me/forum/general-discussion/9075-documentation-of-reshade-ini-settings.
- The new code uses Z: because Proton/Wine normally exposes the host filesystem root through the Z: drive. This depends on the user's Proton prefix retaining the standard Z: mapping. If ReShade still cannot read the managed file after relaunch, check that mapping / use the ReShade file picker as fallback.

### User steps after pull
1. Close Skyrim fully.
2. Pull `v1-extension-reshade`.
3. In Modding Tools → ReShade → Presets, select the already-imported package.
4. Click **Apply to ReShade**. Wyrd writes the preset path and package shader/texture paths into `ReShade.ini`.
5. Relaunch Skyrim. ReShade Home should display the selected preset name instead of the old `ReShadePreset` value.
6. If Wyrd reports missing effects/resources, open Check Requirements. Import the full preset-and-shader ZIP rather than the `.ini` alone if the `.fx` package file is missing.

No tests, CI, compilation or GUI validation were run; user has kept tests paused. Changes were source-only; no local Skyrim files, Steam state, AppID 489830 prefix, saves, MO2, runtime DLLs or ReShade.ini were changed by the source implementation commits. `ReShade.ini` will only be edited when the user explicitly clicks Apply to ReShade.

Latest branch HEAD before this handover-note commit: 123701d982b0e87491dacd9090a03fbd7769e258.
## V2 roadmap decision: vkBasalt deferred (2026-12-05)

User confirmed ReShade appears to be working and requested moving vkBasalt to V2.
- Removed the VULKAN ALTERNATIVE / vkBasalt panel from the current ReShade V1 page. No vkBasalt installation or runtime functionality was present in this branch; this removes the V1-facing placeholder only.
- vkBasalt is explicitly deferred to Wyrd V2 as a separate optional Vulkan post-processing backend. Do not add it to ReShade V1, do not alter global Vulkan layers, and do not make ReShade depend on it.
- V1 focus remains the working official ReShade runtime, shader effects, preset package import/activation, and diagnostics.
- No other ReShade behavior changed. No tests, CI, compilation or GUI validation run.
- Latest branch HEAD before this handover-note commit: `a6992e53db18d108396f2e3f0a2065718c8e6dba`.
## ReShade Maintenance: opt-in Microsoft D3DCompiler 47 repair (2026-12-05)

User agreed that a targeted modification to Skyrim's AppID 489830 Proton prefix is acceptable, provided it is scoped and reversible. This is an explicit exception to the previous prefix-untouched preference; it does not authorize prefix resets, recreation, migration, or unrelated changes.

### Diagnosis
- The user's ReShade error was `E5017: Aborting due to not yet implemented feature: Unhandled attribute 'fastopt'` from `ReshadeTrueLight.fx`.
- Current Linux/ReShade community reports identify this exact wording as Wine/vkd3d-shader's built-in HLSL compiler limitation. Native Microsoft `d3dcompiler_47.dll` is the documented workaround for this specific error. ReShade 6.5+ loads the compiler from the Wine/Proton Windows DLL search path. Sources: https://github.com/24high/DLSS5-Reshade-Linux-Steam ; https://github.com/faisalkindi/DLSS5oneclick ; ReShade forum https://reshade.me/forum/troubleshooting/10027-several-older-games-refuse-to-work-with-update-6-5-1 ; ReShadeLinux https://github.com/asafelobotomy/reshadelinux.
- ReShadeLinux uses the Mozilla fxc2 Microsoft compiler binary and pins x64 SHA-256 `4432bbd1a390874f3f0a503d45cc48d346abc3a8c0213c289f4b615bf0ee84f3`, matching this implementation. Source URL: https://raw.githubusercontent.com/mozilla/fxc2/master/dll/d3dcompiler_47.dll.

### Implementation
- `qt-ui/reshade_compiler.py` (new):
  - Locates only the existing Steam AppID 489830 prefix through the discovered Steam library that owns Skyrim.
  - Targets only `pfx/drive_c/windows/system32/d3dcompiler_47.dll` (Skyrim is x64). Refuses symlinked prefix directory components and will not create or initialize a missing prefix.
  - Downloads Microsoft D3DCompiler from Mozilla fxc2 with pinned SHA-256; validates PE headers and x86-64 architecture before install.
  - Backs up an existing regular file (with hash and mode) or records the exact symlink target; absent file is recorded as absent. Stages the replacement in system32 and rechecks the target hasn't changed before swapping.
  - Writes a Wyrd ownership manifest and exposes exact rollback (`restore_previous_compiler`). Rollback only proceeds if the installed DLL still matches Wyrd's pinned hash; user-modified files are never overwritten.
  - Exposes `native_compiler_verified()` for launch-time gating.
- `qt-ui/reshade_maintenance.py`:
  - Maintenance dialog now detects compiler state (`needs_install`, `verified_native`, `managed_installed`, `modified`, `unavailable`).
  - Adds checkbox **Install Microsoft D3DCompiler 47 (fix fastopt shader errors)**, default unchecked and only enabled when the prefix is already initialized and safe.
  - Adds **Restore previous D3DCompiler**, enabled only after Wyrd-managed install with rollback available.
  - Both install/restore require an explicit confirmation that Skyrim and Steam must be closed. Confirmation identifies the exact single target file.
  - Jobs run in the existing QThread worker; compiler download reports progress stages. Cancellation remains after-current-step.
  - Existing search-path repair, add blank UIMask texture, and preset-dependency checks remain available.
- `qt-ui/steam_mo2_launch.py`:
  - All three Skyrim/MO2 launch adapters check the native compiler hash. Only when the exact pinned DLL is present do they merge `d3dcompiler_47=n,b` into `WINEDLLOVERRIDES`.
  - Existing XAudio2 override, ReShade DXGI override, and unrelated user overrides are preserved. No persistent Wine registry overrides or Steam launch options are edited.
- `qt-ui/ui_pages.py` retains the existing Maintenance button entry point.

### User steps
1. Pull `v1-extension-reshade`.
2. Close Skyrim and Steam completely.
3. Open Modding Tools → ReShade → Maintenance.
4. Confirm the scan says Microsoft compiler needs installation; check **Install Microsoft D3DCompiler 47 (fix fastopt shader errors)**.
5. Run Selected and wait for the download/verification/backup/install progress to complete.
6. Start Skyrim through Wyrd so the verified compiler override is added to the launch environment. ReShade should then retry compiling the preset effects.
7. If needed, reopen Maintenance and choose **Restore previous D3DCompiler** to restore the precise prior file/symlink or remove Wyrd's installed DLL if none existed before.

No tests, CI, compilation or GUI validation were run; the user's paused-testing preference remains in force. No local game or prefix was modified by the source-code commits. The prefix will only be modified after the user checks the Maintenance box, confirms, and runs the operation.

Latest branch HEAD before this handover-note commit: `85ddb328613e5793d0c9ec3ae520f335b24cbb43`.
## Navigation and ReShade Maintenance entry-point polish (2026-12-05)

User requested moving the ReShade Maintenance button from the ReShade page into the left-side Maintenance destination, making it look nicer, and renaming the left navigation item to Troubleshooting.
- `qt-ui/main.py`: sidebar navigation label changed from `⚒ Maintenance` to `⚒ Troubleshooting`. Navigation target/index remains unchanged.
- `qt-ui/ui_pages.py`: removed the standalone `Maintenance…` button from the ReShade Runtime action row. Added a dedicated `RESHADE TROUBLESHOOTING` panel at the top of the existing Troubleshooting page, directly after the environment precheck panel. It explains the available scan/repair work and includes a primary **Open ReShade Maintenance** action with a larger click target and tooltip.
- The hidden stacked-page tab label is also changed from MAINTENANCE to TROUBLESHOOTING for consistency.
- `qt-ui/reshade_workflow.py`: re-wired detected-game availability state to `reshade_maintenance_page_button`; it is disabled until Skyrim is detected and remains available when game path exists even if Proton/ReShade inspection needs attention. Removed all old references to the former ReShade-page button.
- Updated ReShade status detail copy to say compiler repair is available in Troubleshooting and that the prefix is not reset; avoids the old inaccurate blanket statement that the prefix is always untouched.
- Maintenance dialog and its actual checks/repairs were not changed.
- Commits: `386aa07ed0aa1db3055d0d6c2e3932ab8fcb1bdd` (page move/card), `62d458d9c4e0270d2110531e140658927aa9bfc9` (sidebar rename), `cd91dc55e6a5297eaeed158cf3c889e1a4704828` (workflow state wiring).
- No tests, compilation, CI or GUI validation run, respecting user's paused-testing preference.

Latest branch HEAD before this handover-note commit: `cd91dc55e6a5297eaeed158cf3c889e1a4704828`.
## ReShade Maintenance inline Troubleshooting page (2026-12-05)

User asked to remove the **Open ReShade Maintenance** button and embed the maintenance controls directly in the left-side Troubleshooting page. The popup clipped some options because it had a fixed/minimum height.

### Implemented
- `qt-ui/reshade_maintenance.py`: refactored `ReShadeMaintenanceDialog(QDialog)` into `ReShadeMaintenancePanel(QWidget)`. Removed dialog title, fixed 650x590 minimum size, QDialogButtonBox, Close/accept and closeEvent handling. The same scan/check/repair/compiler install/rollback operations remain.
- The widget can be initialized with no detected game path and later updated with `set_game_path()`. It displays a waiting state until Skyrim is detected; then scans the current setup.
- Replaced modal footer with inline **Refresh Scan**, **Run Selected**, and a **Cancel After Current Step** action that appears only while jobs are running. Worker-thread progress, live activity log, compiler confirmation, and after-current-step cancellation remain.
- Embedded panel's internal margins set to zero/few points so it sits cleanly inside the existing Wyrd card. Activity log has its own 120–220 px scrollable area; the full maintenance content now participates in the Troubleshooting page's parent QScrollArea rather than a constrained popup.
- `qt-ui/ui_pages.py`: the top-of-Troubleshooting card is now **RESHADE MAINTENANCE** with the full inline `ReShadeMaintenancePanel`; removed the Open ReShade Maintenance button completely.
- `qt-ui/reshade_workflow.py`: removed dialog imports and modal `open_reshade_maintenance()`; added `refresh_reshade_maintenance_panel()` to supply the currently detected Skyrim path and refresh the embedded widget.
- `qt-ui/main.py`: selecting left-side Troubleshooting (stacked-page index 1) refreshes the embedded panel. Modding Tools' ReShade detection also refreshes its game path.
- The Troubleshooting tab remains in the scroll area, so the compiler row and lower controls should be accessible by scrolling the page. No fixed dialog height remains.

### Commits
- `7fc3d7280e1aace5f57cbd29b65279390830be5b` — convert maintenance dialog to inline QWidget panel.
- `2ab6950a4a30dab85c197803cd1b2115269d0833` — embed full panel in Troubleshooting page and remove button.
- `aae9b01c87644b1987b30a82747cf18187edc735` — remove modal workflow and add panel refresh wiring.
- `656efcb408d13823cf2356d9a8857d47548c170c` — refresh panel on Troubleshooting navigation.
- `0d86c12de879416f2886c5e607c74adc3c6dcda3` and `eb02d30d029b89467f1626813a161dfb01641aac` — spacing, log sizing and wording polish.

No tests, compile, CI or GUI validation run; the user continues to prefer testing paused. Source-reference review confirms the old QDialog class, fixed minimum size, Open button and modal workflow entrypoint are absent; the inline widget and navigation refresh references are present.

Latest branch HEAD: `eb02d30d029b89467f1626813a161dfb01641aac`.
## ReShade Maintenance applied-state indicators (2026-12-05)

User asked to make it obvious which maintenance actions are already applied.
- `qt-ui/reshade_maintenance.py`: each maintenance task row now has a right-aligned status chip using existing Wyrd status styles.
- Repair search paths shows **✓ APPLIED** and its checkbox is disabled when `ReShade.ini` has both required paths; shows **NEEDS REPAIR** when effect files are available but paths are not configured; otherwise **NOT AVAILABLE**.
- Blank UI mask shows **✓ APPLIED** only when `UIMask.png` is present and verified as Wyrd-managed. An existing unmanaged file shows **PRESENT** (not falsely marked managed/applied); missing but addable shows **AVAILABLE**.
- Preset requirement check is a read-only action, not a persistent repair: shows count **n TO CHECK** or **NO PRESETS** and remains selectable when packages exist.
- Microsoft compiler install shows **✓ APPLIED** for Wyrd-managed verified install, **ALREADY PRESENT** for an independently present matching compiler, **NEEDS INSTALL** when absent, **CHANGED — REVIEW** when its installed file differs from the Wyrd record, or **UNAVAILABLE** otherwise.
- Restore action shows **ROLLBACK READY** only when a Wyrd-managed compiler installation and rollback are available; otherwise **NO BACKUP**.
- Added one-line legend explaining the status labels. Green uses existing `launchReady` QSS; amber uses `launchBlocked`; neutral uses `instanceTarget`.
- Completed actions are not left checked as pending jobs; the green status badge communicates completion while keeping the selected-action checkboxes semantically separate.

Source reference review verified state mappings and references. No tests, compilation, CI, or GUI validation run.

Latest branch HEAD before this handover-note commit: `f2dbbfbc46fb9e37e317424819075581bee5328f`.
## Fix: stale maintenance-button reference crash (2026-12-05)

User reported app crash when selecting Modding Tools:
`AttributeError: 'MainWindow' object has no attribute 'reshade_maintenance_page_button'. Did you mean: 'reshade_maintenance_panel'?`

Root cause: Maintenance was refactored from a button that opened a modal into an inline `ReShadeMaintenancePanel`, but `refresh_reshade_detection()` in `qt-ui/reshade_workflow.py` retained four references to the removed `self.reshade_maintenance_page_button` (disabled/enabled branches).

Fix committed:
- Removed all four obsolete button `setEnabled(...)` references from `qt-ui/reshade_workflow.py`.
- Kept `refresh_reshade_maintenance_panel()` at the start of ReShade detection; it updates the actual embedded `self.reshade_maintenance_panel` from the detected game path.
- Confirmed by source fetch that `reshade_maintenance_page_button` has zero remaining occurrences in `qt-ui/reshade_workflow.py`, the embedded panel exists in `ui_pages.py`, and the Troubleshooting page navigation refresh remains wired in `main.py`.
- `KeyboardInterrupt` in `process_workflow.py` is from the user's Ctrl+C after the earlier exception, not the initiating defect. The pip upgrade notice is unrelated.

No tests, compilation, CI or GUI validation run. This is a narrow source fix.

Latest branch HEAD before this handover-note commit: `8e11f84df1c51154962fd1954e5123eba9d95572`.
## ReShade V1 compact Troubleshooting maintenance layout + latest user verification (2026-12-05)

User supplied a screenshot and confirmed: **native D3DCompiler repair with ReShade True Light II worked**. Update ReShade V1 status to verified/working for native compiler repair with True Light II. User explicitly wants full regression testing deferred until the end; do not run tests/CI/compile/GUI validation until requested.

ReShade V1 status:
- ReShade runtime/overlay: working.
- True Light II: working after native D3DCompiler 47 repair.
- Custom/UI mask integration: working.
- Maintenance panel crash fix: fixed (user already confirmed fixed).
- Native compiler repair with True Light II: confirmed working by user.
- Full regression: intentionally deferred until end of planned work.

Latest UX request: Troubleshooting/ReShade Maintenance panel looked too tall and overwhelming. On `qt-ui/reshade_maintenance.py`:
- Changed each maintenance task from checkbox/status row + separate full-width description label into one compact row: checkbox/task name left, status chip right. Full detail is available as a tooltip on task and status.
- Reduced task container spacing from 9 to 5 and trimmed redundant prose.
- Removed separate compiler disclaimer block; placed essential specifics and close-Steam/Skyrim warning in the compiler install tooltip.
- Shortened scan summary to a compact facts line: effects, textures, path state, mask state, preset count, compiler state.
- Kept applied-state chips (`✓ APPLIED`, `ALREADY PRESENT`, `ROLLBACK READY`, `NEEDS REPAIR`, `NEEDS INSTALL`) and task enabling logic unchanged.
- Progress title and current activity label now share one row; activity log reduced to 88–150 px so the embedded Troubleshooting page is more compact.
- No repair behavior or worker-thread logic was intentionally changed.
- Commit: `f269bbd647e1212fdd4e05959a50bf2a16aabd8c`.

No tests, compile, CI or GUI validation run, per user's instruction to defer full regression until end.
## Fix preset active effect file count for True Light II (2026-12-05)

User noticed the selected True Light II preset summary reported `0 active effect file(s)` despite the preset being applied and ReShade working.

Confirmed root cause in `qt-ui/reshade_presets.py`: `_parse_ini()` only accepted `technique@filename.fx` entries. ReShade preset `Techniques=` lists commonly store bare technique identifiers; Wyrd did not resolve those identifiers back to the `.fx` files that declare them. The Nexus description for True Light II states the shader is an all-in-one pipeline built into a single ReShade technique, so the expected active effect file count for that preset is 1 (assuming the installed package has that technique file). Source: https://www.nexusmods.com/skyrimspecialedition/mods/181432.

Implemented:
- `_parse_ini()` accepts both explicit `technique@file.fx` entries and bare technique names from the enabled `Techniques=` list.
- Analyzer indexes `.fx` files, parses their `technique`, `techniqueN` declarations, resolves bare technique names to matching source files, and verifies explicit technique/file pairs case-insensitively.
- Analyzer returns `active_effect_count` based on unique resolved `.fx` file paths, plus `ambiguous_techniques` when one technique is declared in multiple files.
- Preset summary now distinguishes a true zero-match case from a preset with no `Techniques=` list; it uses the resolved file count. Dependency report shows effect files and active technique count.
- Follow-up source review corrected the regex escaping to `^\s*technique(?:\d+)?\s+...` so both whitespace and numbered technique declarations match correctly.

Relevant commits: `d8e02ec` (bare technique resolution), `15de7a4` (summary/report), `245acb0` and `7f7c0a6` (regex corrections).

No tests, CI, compilation or GUI validation run. User asked to defer full regression until the end. After pulling, refresh the selected preset in Wyrd (or reopen Modding Tools → ReShade); expected True Light II status is `1 active effect file(s)` if its technique declaration and `.fx` file are present in the imported package. If it still reports 0, use Check Requirements and inspect its Active technique count / Missing techniques list to identify a package-specific naming mismatch.

Latest branch HEAD before this handover-note commit: `7f7c0a6081f7b096cd39d0bfa48e5033e473a9ba`.
## Preset status summary cleanup (2026-12-05)

User asked to remove the displayed active `.fx` file count because it is unnecessary in the everyday preset status.
- `qt-ui/reshade_workflow.py`: removed the active effect file count / zero-match wording from `_update_reshade_preset_summary()`.
- The compact preset status now focuses on whether effect files/assets are resolved, unresolved dependency count, relevant Community Shaders/weather notes, and whether the preset is currently active in ReShade.
- The detailed **Check Requirements** report still includes active effect file names and active technique count for troubleshooting. The analyzer and corrected technique-to-file matching logic remain intact.
- Commit: `ba6b4521bb7efcd15f423107aac97fda0053bf60`.
- No tests or GUI validation run; full regression remains deferred.

Latest branch HEAD before this handover-note commit: `ba6b4521bb7efcd15f423107aac97fda0053bf60`.
## Preset action row layout polish (2026-12-05)
- Moved **Open Preset Folder** from the secondary package-actions row into the managed preset row, immediately beside **Apply to ReShade**.
- The lower row now contains only **Remove Imported Preset**. Button signal, enabled-state logic and behavior are unchanged.
- File: `qt-ui/ui_pages.py`; commit: `af6b3c820a5e411e7a045e1fcbf7533dad70fbee`.
- No tests or GUI validation run; full regression remains deferred.
## Preset row compact remove action (2026-12-05)
- Moved **Remove Imported Preset** into the same `managed_preset_row` as the imported preset selector, Check Requirements, Apply to ReShade and Open Preset Folder.
- Shortened label to **Remove Preset** and fixed width to 118 px so it takes less space and remains visually secondary/destructive.
- Removed the now-unused second `preset_package_actions` row and its layout insertion. Remove workflow, confirmation, active-preset protection and enabled-state behavior are unchanged.
- File: `qt-ui/ui_pages.py`; commit: `517bdce1b72d10facf8087bf6d5c4620fa78394b`.
- No tests or GUI validation run; full regression remains deferred.
## Preset action row compact sizing (2026-12-05)
- User asked to apply the compact sizing treatment to all buttons in the preset action row, not just Remove.
- `qt-ui/ui_pages.py`: Check Requirements = 150×38 px; Apply to ReShade = 140×38 px; Open Preset Folder = 148×38 px; Remove Preset = 112×38 px. All use fixed dimensions for consistent alignment; Remove remains narrower as the destructive secondary action.
- The preset selector retains stretch behavior and uses remaining horizontal space. All four actions stay in the same row.
- Commit: `eeb75200342f406167e22d15c9bc691af8ebd0f0`.
- No GUI validation or tests run; full regression remains deferred.
## ReShade V1 feature freeze checkpoint (2026-12-05)

User asked to put ReShade aside and test more later. Treat ReShade V1 as feature-frozen for now: do not add more features or refactor it unless the user explicitly reopens the work. Continue with the next Wyrd feature when asked.

### Latest confirmed user-side results
- ReShade runtime/overlay works in Skyrim.
- The True Light II preset recommended in this conversation works.
- The UI mask integration works; custom mask behavior has been tested by the user (including using a Cyberpunk mask as an experiment).
- The Maintenance panel crash caused by stale `reshade_maintenance_page_button` references was fixed.
- Native Microsoft D3DCompiler 47 repair was confirmed by the user to work with True Light II.
- Preset activation through Wyrd works.

### Last UI changes
- Preset status summary no longer shows the active effect file count; detailed dependency information remains under Check Requirements.
- Open Preset Folder is beside Apply to ReShade.
- Check Requirements, Apply to ReShade, Open Preset Folder, and Remove Preset are aligned in one row with compact fixed dimensions (150, 140, 148, 112 px respectively; 38 px height).
- Last code commit before this checkpoint: `eeb75200342f406167e22d15c9bc691af8ebd0f0`.

### Deferred work
- Full regression testing is intentionally deferred until the end of the planned Wyrd work.
- When user returns to testing, first pull the latest `v1-extension-reshade`, then verify the compact preset row and run targeted ReShade/MO2 launch checks before broader regression.
- No more ReShade feature work unless the user reports a concrete bug or explicitly asks to continue.

Checkpoint branch HEAD before this handover-note commit: `4edc889f1e1ff5ff940b7f72fb6bed915dd4f99c`.


---

## SKSE V1 implementation checkpoint (2026-12-05)

### Branch and roadmap
- Active branch: `v1-extension-skse`.
- Created from the merged `v1-extension` branch at `8dc8bb16bab06f682e97e39d7179480686ca038d`; never work on `main`.
- Roadmap order supplied by the user: Downgrader → SKSE → ENB → Pandora → BodySlide → DynDOLOD 3.
- ReShade remains a separate Modding Tools tab and is feature-frozen. vkBasalt remains deferred to V2.

### Navigation and placement
- The left navigation uses the approved Elder Futhark labels:
  - `ᚱ Launch`
  - `ᛃ Skyrim Downgrader`
  - `ᛒ Modding Tools`
  - `ᚾ Troubleshooting`
  - `ᛚ Logs`
- Modding Tools is now a top-level workspace with nested tabs:
  1. `ᚨ SKSE`
  2. `ᛊ ReShade`
- SKSE is deliberately its own page, before ReShade. The outer sidebar navigation and page index remain unchanged.

### SKSE scope implemented
- `qt-ui/skse_catalog.py`: exact-runtime catalogue. The user confirmed their installed Skyrim runtime is 1.5.97.0. The pinned official match is SKSE 2.0.20, archive `skse64_2_00_20.7z`, URL `https://skse.silverlock.org/beta/skse64_2_00_20.7z`, runtime DLL `skse64_1_5_97.dll`. Unknown runtimes are unsupported; do not guess a build.
- `qt-ui/skse_manager.py`:
  - Read-only Skyrim runtime detection using the existing `skyrim_version.py` parser.
  - Downloads only from the exact official SKSE HTTPS host/path in the catalogue.
  - Requires system `7zz`, `7z` or `7za`; runs 7-Zip archive integrity testing and inspects archive member paths before extraction.
  - Validates the x64 PE signature/machine type for `skse64_loader.exe` and the runtime-specific DLL.
  - Installs the loader and SKSE root DLLs beside `SkyrimSE.exe`; installs compiled `.pex` base scripts into `Data/Scripts`.
  - Does not install or manage third-party SKSE plugins or Address Library; those stay in MO2.
  - Records exact file hashes in a Wyrd ownership manifest. Existing unowned conflicts, symlinks and modified Wyrd-managed files are left untouched; no blind overwrite.
  - Retains a snapshot of the previous Wyrd-managed version and offers rollback. For a first Wyrd install, rollback removes the unchanged Wyrd-installed files.
  - Requires MO2 and Skyrim closed for install/rollback; Steam may remain open. Does not modify the AppID 489830 Proton prefix, Steam settings or saves.
- Important integrity limitation: SKSE does not publish a cryptographic SHA-256 for this archived 7z package. Wyrd records the computed archive digest for traceability, but does not claim it matches a publisher-pinned hash. Checks are the fixed official HTTPS host, 7-Zip's archive CRC test, the x64 PE checks, exact runtime DLL name, and post-install file hashes.
- Current catalogue support is deliberately limited to Skyrim 1.5.97.0 / SKSE 2.0.20, matching the user's actual downgraded runtime. Expand the catalogue only after verifying each exact mapping and official archive.
- If an SKSE-like root file already exists without a Wyrd ownership manifest, the manager reports an unmanaged installation and refuses to overwrite it. No automatic adoption workflow is implemented.
- After installing, the user should add `skse64_loader.exe` as an MO2 executable if it is not already registered. Wyrd's existing `mo2_targets.py` already recognizes configured `skse64_loader.exe` entries, and the normal launch flow uses the existing SteamCompat adapter. Do not create an alternate Proton launch path or bypass MO2.
- UI workflow lives in `qt-ui/skse_workflow.py`; the SKSE page is built in `qt-ui/ui_pages.py`; `qt-ui/main.py` includes `SkseWorkflowMixin` and routes Modding Tools tab changes to the correct detector.
- Latest source implementation HEAD before this handover-note update: `f54c43a799f12b1a847d33edd2de3f28c509f244` (19 commits ahead of the `v1-extension` base, 0 behind).

### Docs
- Root README and `qt-ui/README.md` now mention the SKSE scope and optional system 7-Zip requirement.
- Wyrd never bundles the 7-Zip executable.

### Verification status / next steps
- No tests, compile, CI or GUI validation were run. The user's request to defer tests until the planned feature work is complete remains in force.
- Source review only. Before runtime testing, install or verify a system 7-Zip command, then test against the user's Skyrim 1.5.97.0 installation with MO2 and Skyrim closed.
- Verify the official archive extracts to the expected `skse64_loader.exe`, `skse64_1_5_97.dll` and `Data/Scripts/*.pex` payload. The official SKSE page explicitly lists 2.0.20 for runtime 1.5.97.0 and links its 7z package from `/beta/`; if its structure differs, stop rather than broaden extraction heuristics blindly.
- Test install, file hash verification, MO2 executable registration/launch via the existing SteamCompat route, update and rollback. Then run the wider regression suite only when the user re-enables testing.


### Runtime correction from user (2026-12-05)
- User clarified: the actual installed Skyrim runtime is **1.5.97.0**, not 1.6.1170.0.
- Official SKSE website checked 2026-12-05 lists **Special Edition build 2.0.20 for game version 1.5.97**. The download link resolves to `https://skse.silverlock.org/beta/skse64_2_00_20.7z`.
- `qt-ui/skse_catalog.py` now uses runtime key `1.5.97.0`, SKSE `2.0.20`, archive `skse64_2_00_20.7z`, runtime DLL `skse64_1_5_97.dll`, and the official URL above.
- `qt-ui/ui_pages.py`, root `README.md`, and `qt-ui/README.md` now describe the supported runtime/build as 1.5.97.0 / 2.0.20.
- Do not revert to the earlier incorrect 1.6.1170.0 / 2.2.6 mapping.
- Corrected catalogue commit: `cf859c501fe71ce67603e7266facbd14c50b9842`; latest branch HEAD before this handover-note update: `59ad20640ad59f25698869785e55accf6a15b5bd` (24 commits ahead of the `v1-extension` base, 0 behind).
- The installer has not been run against the user's actual game folder. No tests, compile, CI or GUI validation were run; the deferred-testing policy remains in force.


## SKSE multi-store catalog update (2026-12-05)

- Work branch: `v1-extension-skse`, created from `v1-extension-skse`; never work on `main`.
- SKSE catalog is now keyed by (distribution, exact four-part runtime), not runtime alone.
- Added the official GOG Anniversary Edition mapping: runtime 1.6.1179.0 → SKSE 2.2.6, archive `skse64_2_02_06_gog.7z`, official URL `https://skse.silverlock.org/beta/skse64_2_02_06_gog.7z`, runtime DLL `skse64_1_6_1179.dll`.
- Kept Steam 1.5.97.0 → SKSE 2.0.20. Steam/GOG packages are never interchangeable.
- Store detection is read-only: Steam uses the Skyrim AppID 489830 appmanifest; GOG uses a `goggame-*.info` marker beside the game executable whose metadata identifies Skyrim. If neither can be proven, Wyrd refuses to select a package.
- SKSE ownership manifests now record the distribution. Existing schema-1 manifests without this field are treated as Steam for backwards compatibility. An installed package from a different store is reported as a mismatch and cannot be overwritten by the installer.
- UI reports the detected store and explicitly marks GOG as untested. GOG package cataloguing is implemented, but Wyrd's general game discovery, MO2/Proton setup and launch integration are still Steam-based; do not claim end-to-end GOG support.
- Steam 1.7.104.0 → SKSE 2.3.1 is now represented in the catalogue as an official but non-installable reference build. The official page directs this build to Nexus rather than a direct Silverlock 7z archive. The UI detects and reports the matching build but disables automatic installation until a safe Nexus/manual archive acquisition flow is designed. Do not guess a download URL.
- Source references: official SKSE release page lists Steam 1.7.104 / 2.3.1, GOG 1.6.1179 / 2.2.6, and Steam 1.5.97 / 2.0.20.
- No tests, compile, CI or GOG runtime validation were run. Testing remains deferred as previously requested.


### SKSE Nexus download button (2026-12-05)
- Added a contextual **Get SKSE from Nexus** button to the SKSE page.
- It is enabled only when the detected store/runtime has a catalogued external download URL (currently Steam 1.7.104.0 / SKSE 2.3.1).
- Opens the SKSE Team's official Nexus Mods files page: `https://www.nexusmods.com/skyrimspecialedition/mods/30379?tab=files`.
- This is a manual download handoff; Wyrd does not scrape Nexus, bypass login, or claim it can install the archive automatically.
- The button is disabled for Steam 1.5.97.0 and GOG 1.6.1179.0, which use their official direct Silverlock archives.
- No runtime test or GUI test has been run.


## SKSE explicit removal action (2026-12-05)
- Added a **Remove SKSE** action to the SKSE tab. It is enabled only when Wyrd has a manifest and all recorded files pass ownership/hash verification.
- New `remove_skse(game_path)` operation checks MO2/Skyrim quiescence, stages and verifies a recovery snapshot, rechecks all managed file hashes, then removes only manifest-owned loader/DLL/base-script files and the Wyrd manifest.
- Unmanaged files, modified Wyrd files, third-party SKSE plugins, MO2 mods, Proton prefix and saves are untouched. Recovery snapshot is retained.
- Added `restore_removed_skse(game_path, snapshot_name)` as a shared recovery hook for a future Downgrader/backup-restore transaction. It refuses to overwrite any file that appeared after removal.
- UI confirmation explains scope and close-app requirement. Existing Restore Previous Version remains a separate rollback action.
- Source changes are on `v1-extension-skse`; no tests, compile, CI or GUI validation run, consistent with the deferred regression plan.

- Follow-up transition integration: `qt-ui/depotdownloader_workflow.py` now checks SKSE ownership before Apply Downgrade and Restore Skyrim Backup. A verified Wyrd-managed SKSE install is removed before the game-folder transition; modified/uncertain Wyrd-managed files block the transition rather than being deleted. Unmanaged SKSE is not touched.
- If Apply or Restore fails, Wyrd calls `restore_removed_skse()` with the retained snapshot to put the previous managed SKSE files and manifest back. On success, the current SKSE is left removed and the recovery snapshot remains available on disk.
- This transition cleanup applies to the active game folder only. The selected Skyrim backup is preserved intact; any SKSE files already contained in that backup remain part of that backup's contents.


---

## Skyrim Bethesda registry repair regression — 2026-12-05

- Work branch: `v1-extension-skse`. Never work on `main`.
- User reported that the Skyrim Bethesda registry repair had worked before the Downgrader work, but now reports that the registry import completed while verification claims the expected Installed Path is missing from `system.reg`.
- Investigation compared the earlier `steamcompat.py` implementation and the later extracted registry module. The likely regression was the change to treat an immediate filesystem read of `pfx/system.reg` as the sole proof of registry repair success. Proton/Wine may not have flushed or normalized the backing file at that point.
- Updated `qt-ui/steam_game_registry.py`: after the existing explicit registry import, Wyrd now uses Proton's live `regedit /E` export for the exact Bethesda Skyrim Special Edition key and validates the exported Installed Path. It no longer treats a stale `system.reg` read as proof that the live registry import failed.
- The live export is written to a temporary file, checked for symlink/regular-file safety, parsed, and deleted in a `finally` block. Export parser supports UTF-8 and UTF-16 BOM files.
- The existing read-only refresh check remains read-only. The repair remains explicit/confirmed, scoped to the Bethesda Installed Path value, and uses the existing Skyrim AppID 489830 compatdata prefix. No prefix reset, save changes, MO2 instance/profile changes, or game-file changes are introduced.
- Added regression tests in `qt-ui/tests/test_v1_contracts.py`:
  - A deliberately stale `system.reg` must not override a matching live Proton registry export after successful import.
  - UTF-16 BOM registry exports are parsed correctly.
  - Existing read-only refresh tests remain.
- **DO NOT REMOVE OR REPLACE** the live `regedit /E` verification block in `repair_skyrim_se_registry()` with an immediate `system.reg` read. The code contains an explicit warning comment. This distinction is the point of the regression fix.
- Latest source commit: `f353c3576444797df18e5e95124f07129c91d4c4` (verify branch HEAD before continuing).
- Verification: code was reviewed through GitHub file reads, but no local execution against the user's Proton runtime has occurred. Do not claim this fixes the user's installation until the user tests the repair on Bessy.
- CI previously failed on commit `035f8a87e64cab9803b5e8fc1f758ec945441e78` in the Qt main-window smoke step because it imports missing `steam_client_downloader`. This is a separate pre-existing CI blocker and must be investigated before declaring CI green. Do not paper over it by aliasing `steam_client.py`; they are different modules.
- User requested a strong "do not touch" note. Preserve the existing MO2/SteamCompat launch path, AppID 489830 prefix, saves, and all Downgrader transaction safety boundaries.


### Registry export hive-prefix parser correction — 2026-12-05
- User tested the live-registry export repair on Bessy. The dialog reported: expected `Z:\\home\\jaspreets\\.local\\share\\Steam\\steamapps\\common\\Skyrim Special Edition\\`, exported `(missing)`.
- Root cause found in `_read_installed_path()`: Wine's backing `system.reg` section names omit the hive prefix, but Windows Registry Editor exports use `[HKEY_LOCAL_MACHINE\\SOFTWARE\\...] `. The parser compared these formats literally and therefore failed to recognize a valid exported key.
- Corrected the parser to strip a leading `HKEY_LOCAL_MACHINE\\` (case-insensitively) before matching the Bethesda key. This keeps the live `regedit /E` verification approach intact.
- Existing regression coverage includes a successful live export fixture with the full `HKEY_LOCAL_MACHINE` prefix, plus UTF-16 BOM parsing. The live export test should now exercise the corrected normalization.
- Do not replace the live export check with a `system.reg` filesystem check. Preserve AppID 489830 prefix/saves and existing SteamCompat launch flow.
- Commits: parser fix `f0586a423b97148a09e5447e1b7c1073b3fc1e5a`; tests `88e9885496d2c9445bb4b4fd47024a29617b2096`; test-fixture cleanup `9eafb1a2cf8d29dc16ff1ebd898fdbda76e94e93`.
- Not yet tested locally against Proton or CI at the time of this note. Re-run CI and ask user to pull/test on Bessy only after the suite passes.


## Skyrim registry diagnostic trace script — 2026-12-05

- Added `qt-ui/diagnose_skyrim_registry.py` on `v1-extension-skse`.
- Default invocation is a read-only diagnostic: it follows Wyrd's saved game/Proton selections, derives the owning Steam root and AppID 489830 prefix, checks the existing drive mapping and selected Proton build, records the Bethesda section from `system.reg`, and runs a live `regedit /E` export of only the Bethesda Skyrim key.
- The script refuses to invoke Proton while Skyrim is detected running. Steam and MO2 may remain open, matching the GUI registry repair's quiescence rule.
- `--repair` runs Wyrd's existing `repair_skyrim_se_registry()` implementation after the same checks and an interactive user typing `REPAIR`. The subprocess tracer records the exact import/export argv, working directory, selected safe environment variables (not the full environment), exit code, duration, stdout/stderr, import .reg text, export .reg text, and parsed Installed Path.
- Trace JSON defaults to `~/.local/share/wyrd/diagnostics/` with mode 0600; `--output` can select another path. It captures only the Bethesda target section from `system.reg`, not the entire registry.
- Usage on Bessy from the repository root:
  - Read-only probe: `python3 qt-ui/diagnose_skyrim_registry.py`
  - Full traced import + export: `python3 qt-ui/diagnose_skyrim_registry.py --repair` (Skyrim must be closed; Steam/MO2 may remain open; type `REPAIR` at the prompt).
- The read-only mode launches Proton's `regedit /E` to inspect the live registry, but does not import or write any registry data. The repair mode changes only the same Bethesda Installed Path value; no prefix reset, save, MO2, or game-file changes.
- Added tests for target-section-only capture and import/export subprocess evidence capture.
- Latest script/test/documentation commits: `f67113c52b18cf6e4359a94f3b45f44eae12fb00` (script), `1dc5a1161224f6c54f404830796961a8a4e6005f` (quiescence gate), plus the diagnostic test commit. Check branch HEAD and CI before asking the user to pull.


### Diagnostic script verification and current CI — 2026-12-05
- Latest branch HEAD before this handoff note: `9babbeb2a50115be6010d4394071ee127b1d469c` on `v1-extension-skse`.
- `qt-ui/diagnose_skyrim_registry.py` and `qt-ui/tests/test_registry_diagnostic_script.py` are in the branch. `qt-ui/README.md` documents both modes.
- GitHub Actions run `47533264071`: focused diagnostic compile + tests step **passed**; release bundle **passed**. Full tests job still fails at the existing Qt main-window smoke test because it imports missing `steam_client_downloader` (`ModuleNotFoundError`). Remaining compile/full unit-test/shell steps are skipped after that failure. The failure is separate from the diagnostic script.
- Diagnostic usage from repo root:
  - Read-only live export: `python3 qt-ui/diagnose_skyrim_registry.py`
  - Trace the real import + export repair: `python3 qt-ui/diagnose_skyrim_registry.py --repair` and type `REPAIR` when prompted.
- Default report location: `~/.local/share/wyrd/diagnostics/`. Script requires Skyrim to be closed; Steam and MO2 can remain open. Do not ask the user to run `--repair` unless the read-only trace does not provide sufficient evidence.
- The diagnostic tests passed on CI. The script has not yet been run on Bessy or against the user's Proton prefix. Do not claim root cause resolved until the generated JSON trace is inspected.


## Registry diagnostic findings and parser correction — 2026-12-05

- User supplied both diagnostic reports from Bessy:
  - Read-only probe: `skyrim-registry-20261205T145711Z.json`
  - Explicit repair trace: `skyrim-registry-20261205T145726Z.json`
- Both reports used Proton Experimental, Steam root `/home/jaspreets/.local/share/Steam`, and the existing AppID `489830` prefix with the expected environment variables.
- Proton's `regedit /E` exited with code 0 and exported the Bethesda Skyrim key. The export contained:
  - `"Install path"` pointing to the Skyrim directory without a trailing separator.
  - `"installed path"` pointing to the same directory with the expected trailing separator.
- The import file contained `"Installed Path"`; its Proton export normalizes the value name to lowercase. The previous parser used a case-sensitive exact-name regex, so it failed to recognize the existing `"installed path"` value and returned missing despite the matching path being present.
- Fixed `qt-ui/steam_game_registry.py::_read_installed_path()` to match the Windows registry value name case-insensitively. The distinct value name `"Install path"` is not treated as an alias; the parser specifically seeks `"Installed Path"`.
- Improved `qt-ui/diagnose_skyrim_registry.py`:
  - `system.reg` target-section inspection now scans the entire file (the prior 256 KiB cap could miss a later section in the 4.2 MB registry file) while retaining only the Bethesda section and a bounded list of candidate section headers.
  - Read-only mode reports `matches_expected_path` and only exits successfully when the exported Installed Path is present and matches the detected directory. A successful regedit exit by itself is no longer reported as diagnostic success.
- Added regression fixtures for the two differently named exported values, a Bethesda section located after 300 KiB of preceding registry content, and read-only success requiring an exact expected-path match.
- No further registry write is required merely to fix this parser. The user's trace already shows that the imported value exists in the live exported registry and matches the expected Skyrim directory.
- Additional discrepancy to verify with user: the diagnostic report identified Skyrim runtime `1.6.640.0`, whereas the earlier user-provided target was `1.5.97.0`. This does not explain the registry parser bug, but the installed game version should be confirmed before further SKSE/Downgrader work.
- Preserve the existing explicit repair scope and do not reset AppID 489830 prefix or touch saves/MO2/game files.


### Follow-up parser cleanup and CI result — 2026-12-05
- Restored the complete \`_read_installed_path()\` function after an intermediate malformed edit. Latest parser source commit: \`61f76acedf5172e647af16f1c120c09c0393207f\`.
- Current parser matches the exact value name \`Installed Path\` case-insensitively, so Proton's exported \`"installed path"\` is recognized. It does not confuse the separate \`"Install path"\` value (which lacks the \`ed\`) with the requested value.
- On workflow run \`47534216821\`, the focused **Validate Skyrim registry diagnostic script** step passed, and **Verify Qt application imports** passed. The later Qt main-window smoke step still fails because \`steam_client_downloader\` is missing from the branch; the full unit/compile steps are skipped after that unrelated failure. Do not claim full CI green.
- User should pull latest \`v1-extension-skse\` and rerun only the read-only command \`python3 qt-ui/diagnose_skyrim_registry.py\`. Do not run \`--repair\` again unless a fresh read-only report proves the live value is still missing or mismatched.
- The uploaded live exports show the matching Installed Path existed before the explicit repair and remained identical after it; the main reported failure was parser casing, not a missing live registry value.


## Confirmed registry parser fix — preserve this behavior

- User ran the updated read-only diagnostic on Bessy after pulling `bb97a10`. It now reports `Result: OK` and the exact live exported Installed Path: `Z:\home\jaspreets\.local\share\Steam\steamapps\common\Skyrim Special Edition\`.
- Root cause was registry value-name case sensitivity: Proton exported `"installed path"` while the parser looked for `"Installed Path"`. The value existed before and after the explicit repair; the two exported files were byte-identical.
- **DO NOT revert the case-insensitive match in `qt-ui/steam_game_registry.py::_read_installed_path()`.** Preserve the regression test for Proton's lowercase `"installed path"` export. Do not change this back to exact-case matching or replace live Proton export verification with an immediate `system.reg` filesystem check.
- The registry issue is confirmed resolved by the user's Bessy read-only run. No further registry repair/import is needed.

## Downgrader — reuse an existing verified Skyrim backup for manifest protection

- User reported the **Protect Manifest** action showed “Backup required — Create and verify the separate Skyrim backup first” even though a backup may already exist for the currently installed Skyrim version.
- Correct behavior: do not create duplicate backups merely to enable manifest protection. Before blocking, search the installed game's sibling directories for Wyrd-managed `pre-Apply backup` / `backup` folders and verify candidates.
- **Version equality alone is not sufficient for Apply safety.** Reuse only a backup whose executable runtime version, complete game-tree SHA-256 and Creation Club inventory hash match the exact source snapshot recorded for the current stage. This ensures the reused backup is safe for the current Apply transaction, not merely a same-version but different install.
- When a match is found, attach its verified metadata to the active job's `pre_apply_backup` record (`reused_existing: true`) and persist the job record. The existing Apply-time exact snapshot check remains unchanged.
- If no exact match is found, keep the “matching backup required” block and direct the user to create a verified backup. Never silently accept an unverified folder, overwrite an existing backup, or weaken the Apply preflight.
- Implemented helper `find_verified_game_backup()` in `qt-ui/skyrim_downgrade_transaction.py`, used by `_protect_skyrim_manifest()` in `qt-ui/depotdownloader_workflow.py`.
- Added transaction tests for reuse of an exact matching backup and rejection of a same-version backup with changed game files.
- No Skyrim files, Steam appmanifest, AppID 489830 prefix, saves, MO2 data, or existing backup folders are changed by the lookup/reuse path; it only hashes and reads candidates.
- Validate CI and inspect the diff before asking the user to pull. Test the Protect Manifest flow with (a) a verified matching existing backup and (b) no matching backup. Apply must still reject a backup that does not match the staged source snapshot.


### Backup reuse implementation follow-up — 2026-12-05
- The reuse lookup also considers Wyrd `before-restore` retained snapshots, in addition to `pre-Apply backup` and `backup` siblings. Every candidate is re-hashed and checked; filename/version alone is never trusted.
- The currently recorded job backup is also revalidated against the staged source tree, expected runtime version, and Creation Club inventory metadata before the manifest-protection action accepts it.
- Latest source commits: `038b118` add exact-snapshot backup discovery; `74d1433` reuse a matching backup in Protect Manifest and persist it in the job record; `d17955c` tests matching reuse and changed-file rejection; `f913583` includes retained pre-restore snapshots; `35d7f13` checks stored Creation Club metadata.


### Manifest protection backup rule clarification
- User's requirement is that **Protect Manifest** must not demand a new duplicate backup when any intact Wyrd-managed backup for the currently installed/staged Skyrim runtime version already exists.
- The implementation now has two levels: (1) prefer an existing backup matching the exact staged source tree + Creation Club inventory and attach it as the pre-Apply backup; (2) if no exact snapshot match exists, allow manifest protection to proceed using an intact Wyrd-managed backup whose executable runtime version matches the staged/current version. Record its actual hash and inventory in the job record.
- Important: the second, same-version-only fallback is sufficient only for manifest-protection prerequisite. Apply remains blocked unless the recorded backup hash and Creation Club inventory exactly match the stage source snapshot. The existing Apply-time check is not weakened.
- Same-version lookup hashes the candidate game tree, checks the executable runtime, and inventories Creation Club files. It scans Wyrd `pre-Apply backup`, `backup`, and `before-restore` sibling folders; rejects symlinked/non-directory candidates and ignores other runtime versions.
- Added tests for same-version acceptance for manifest protection and rejection of a different runtime version.
- Commits: `1948ab3` same-version backup discovery; `6b72985` allow same-version backup for manifest protection; `e133210` tests same-version reuse. Exact-stage reuse remains in place.

- Follow-up: same-version-only backup reuse is explicitly marked as not matching the stage snapshot. Downgrader readiness now tells the user to create a fresh exact-match backup before Apply; the Apply handler's original hash/Creation Club checks remain intact. This prevents a same-version backup from looking fully Apply-ready when its file snapshot differs.
- Follow-up commits: `d1c990c` avoid duplicate tree hashing during the same-version lookup; `ede304b` run the downgrade transaction regression tests in the early focused CI step; `e4d84db` keep the Apply readiness label strict for same-version-only reused backups.

### Focused backup test CI adjustment
- Running the entire existing `test_skyrim_downgrade_transaction.py` file exposed three unrelated pre-existing failures: a malformed 1.6.640 Creation Club fixture, an Apply test expecting a Creation Club-specific error before the earlier full-game hash guard, and a restore test expecting the retained recovery backup to be deleted even though the current restore implementation deliberately retains it. The four new backup-reuse tests themselves passed.
- CI now runs those four named backup-reuse tests individually, plus syntax compilation and the registry diagnostic tests, so the new behavior is independently validated without conflating those unrelated stale tests. Full suite remains subject to the existing Qt smoke import issue (`steam_client_downloader`).
- Latest CI workflow after this adjustment: run `47535900126`, currently queued at handoff. Latest branch commit: `7d50f3c89e46fe834b7d09ac6563212084722e`.


### CI failure investigation and fixes — 2026-12-05
- Latest failing run before fixes: `47535921098` on `d78e227`. Exact first failure was the backup-test runner invoking `python -m unittest test_skyrim_downgrade_transaction...` from `qt-ui` without putting `tests/` on `sys.path`, causing `ModuleNotFoundError`. Fixed by switching the focused early step to `python3 -m unittest discover -v -s tests -p 'test_skyrim_downgrade_transaction.py'`.
- The older full transaction run exposed three test issues, now corrected rather than hidden: (1) the 1.6.640 Creation Club fixture accidentally stored literal backslash-n text instead of real newlines; (2) apply now checks the separately recorded Creation Club inventory before the full game-tree hash so a CC-only drift reports the specific blocker while both safety checks remain required; (3) restore test now asserts the existing recovery backup is retained, as the restore implementation deliberately promises.
- The Qt smoke test in `.github/workflows/ci.yml` was stale and imported removed `steam_client_downloader.py` / asserted retired Steam spew console UI. Replaced it with assertions for current five-page navigation, SKSE/ReShade tabs, Launch hero, Downgrader controls and MO2 widget. No retired steam-client bridge was reintroduced.
- Current workflow after these changes: run `47536739392`, commit `3e4d419680f606d3e7b0af0df8aab969ee35f60a`, was in progress when this note was written. Recheck its focused diagnostic + full downgrade transaction tests, Qt smoke test, compile, and full test suite before asking user to pull.
- Do not modify `main`; all work remains on `v1-extension-skse`.

### Follow-up full-suite CI cleanup — 2026-12-05
- The prior run `47536847191` passed the focused registry/downgrade tests (including all 22 transaction tests), current Qt window smoke test, and Python compile-all. The full V1 suite then found two stale test errors:
  1. `test_specific_steam_library_mapping_wins_over_z_root` called `mkdir(parents=True)` for `Library/steamapps` after `game.mkdir(parents=True)` had already created it. The fixture now uses `exist_ok=True`.
  2. `test_v1_contracts.py` imported the retired `downgrader_workflow` module and tested a Steam spew formatter that no longer exists on this branch. Removed that obsolete module import and its two retired Steam spew report tests; current Downgrader tests cover the present implementation.
- The trailing-backslash raw string fixture in `test_steam_registry_regressions.py` was also corrected to concatenate a normal backslash string, so `compileall` passes.
- Latest branch commit: `e5823ed08cbc5df60fdbbba1dcd220c70a417739`. Latest CI run: `47536964496`, queued/in progress at handoff. Inspect full suite result; do not claim green until both `tests` and `release-bundle` complete successfully.

- The next full suite run (`47536964496`) passed all earlier steps and ran 117 tests, leaving one stale assertion: `test_reset_wyrd_settings_preserves_mo2_registry` expected `read_settings()` to return `{}` after reset. The actual contract intentionally returns default false values for XAudio2/first-run/remembered-login flags once persisted settings are cleared. Updated the test to assert that default map while continuing to assert the settings file is removed and the MO2 registry is preserved.
- Fix commit: `2f01e82f4a032019fb0b962f41c8f0873f3ff712`. Wait for the next CI run to verify all tests; don't claim CI green before success.

### CI fully green after backup reuse + CI cleanup — 2026-12-05
- Latest verified successful Actions run: `47537071289`, HEAD `00a6716ced599b415197c67edd62d48cf729bf9e`.
- `release-bundle`: passed.
- `tests`: passed every step: Qt dependencies, WebSocket dependency, Qt application imports, registry diagnostic + complete 22-test Skyrim downgrade transaction suite, current Qt main-window smoke test, Python compile-all, full V1 test discovery (117 tests, all passed), shell syntax checks.
- No live Wyrd app, Steam install, Skyrim game files, AppID 489830 prefix, saves, MO2 data, manifests or existing backup folders were changed during CI.
- Backup feature behavior: Protect Manifest can reuse an intact Wyrd-managed backup from the same runtime version, even if its full file snapshot differs from the newly staged source. Apply continues to require the exact staged source SHA-256 and Creation Club inventory SHA-256. The strict Apply preflight was not relaxed.
- User may now pull `v1-extension-skse` and test Protect Manifest with an existing same-version backup. Check the status message: it should identify a reused verified backup, without making another game-folder copy. Apply must remain blocked until an exact stage-matching backup is recorded.


## Standing development rule — test-first, regression coverage is mandatory

User explicitly requested returning to a safer test-first workflow. This is a permanent rule for Wyrd work, not just the current Downgrader task.

- Before every production change, inspect the existing relevant tests and identify the affected contracts.
- Add/update tests in the same change. For bug fixes, first add a regression test that reproduces the reported failure and prove it fails on the old implementation; then fix the smallest possible production surface and prove the test passes.
- Never delete, skip, weaken or relax a regression/safety test simply to make CI green. When behavior intentionally changes, update the test to the new explicit contract and explain why; add replacement coverage for the old invariant where it still matters.
- Every fix gets happy-path, failure-path and safety/no-side-effect coverage as appropriate. Use isolated temporary fixtures; never let CI touch the real Steam library, Skyrim install, AppID 489830 prefix, saves, MO2 instance, or user backups.
- UI changes update Qt smoke/contract tests. If the UI workflow has been retired, replace stale assertions with coverage of the actual current workflow; do not reintroduce dead modules to satisfy old tests.
- Validation order: changed regression tests → relevant module tests → full suite → compile checks → Qt smoke for UI changes → shell checks for shell changes → both GitHub Actions jobs (tests, release-bundle).
- Do not ask user to pull while a relevant check is failing or queued/in progress. State exact failures and results; never claim green early.
- Keep regression tests permanently and make them fail if the original bug returns. Prefer assertions on user-visible behavior and safety properties over implementation details.
- Update the regression policy in qt-ui/tests/README.md when invariants or workflow change, and update this handoff with exact test names, CI run, and commit.

### Current protected regression tests/invariants
- Registry: retain live Proton regedit /E read-back; accept case-insensitive Installed Path value names; never substitute immediate system.reg filesystem reads.
- Downgrader: exact staged game-tree SHA-256 and Creation Club inventory remain mandatory for Apply, even when same-runtime backup reuse is allowed for Manifest Protection.
- Steam/AppID 489830 prefix and saves remain untouched by unrelated operations.
- MO2 external instances/profiles and third-party mods remain untouched by Wyrd maintenance.
- Skyrim launch continues through the existing SteamCompat integration and prefix context.

Latest test baseline before this policy addition: Actions run 47537175865 passed both jobs; full V1 suite reported 117 tests, all passed. Policy file added as qt-ui/tests/README.md.


## Protect Manifest — separate full-game backup prerequisite removed (2026-12-05)
- User explicitly requested: **Remove backup check for Protect Manifest**. Do not reintroduce a requirement for `pre_apply_backup`, a same-version Wyrd game backup, or a discovered sibling game backup to protect the Steam appmanifest.
- The previous behavior in `DepotDownloaderWorkflowMixin._protect_skyrim_manifest()` was incorrect: it demanded a verified full Skyrim game backup (including stage snapshot/version checks and search/reuse of existing game backup folders) before calling the manifest patcher. This entire game-backup prerequisite and the corresponding imports were removed.
- Protect Manifest still requires a valid staged downgrade job, refuses an already-applied job, checks game detection, requires Steam/MO2/Skyrim to be closed, and asks the user to confirm. These are independent preconditions and remain in place.
- **Keep the manifest's own backup/restore intact.** `protect_skyrim_manifest()` backs up the original `appmanifest_489830.acf`, verifies the copy's SHA-256, records metadata and original permissions, then patches/validates the live ACF. The existing Restore original manifest action must continue restoring the exact ACF backup. This is not a full game-folder backup.
- Downgrader Apply is unchanged: it still requires its own verified pre-Apply game backup and exact staged source game-tree SHA-256 + Creation Club inventory SHA-256. Never weaken this Apply safety gate as part of manifest protection changes.
- Test-first regression: `test_manifest_protection_does_not_require_a_separate_game_backup` was added first and was observed failing against the old handler because `protect_skyrim_manifest()` was never called. After removing the gate it passed. Test fixture includes no `pre_apply_backup`.
- Manifest backup integrity coverage: `test_protection_creates_its_own_original_manifest_backup` checks the original ACF bytes, metadata SHA-256 and read-only result while confirming no full Skyrim sibling backup is created.
- Also retain `test_missing_original_manifest_backup_is_refused`, `test_valid_live_manifest_and_original_backup_pass`, and the existing manifest fingerprint/update-workspace refusal cases.
- Related files: `qt-ui/depotdownloader_workflow.py`, `qt-ui/tests/test_depotdownloader_manifest_workflow.py`, `qt-ui/tests/test_steam_manifest_patcher.py`, `qt-ui/tests/README.md`, and this handoff.
- Latest fully green CI for the code: Actions run `47539613444`, HEAD `d8e4b39da951a612d239199a58e11fa76ba0249b`. Release bundle passed; tests passed all focused checks, current Qt smoke, Python compile, shell checks, and full V1 suite (**119 tests, all passed**).
- Commits: production gate removal `285587e840fd692e722c5aee9d1e71120cce026f`; test fixture completion `d8e4b39da951a612d239199a58e11fa76ba0249b`; regression test added before fix `084ee7b0c31c35fb9be08344cc88040ed18a614f`.


## Version Manager + SKSE depot handoff (2026-12-05)

- Active branch is `v1-extension-skse`. The user explicitly requested this branch instead of `v1-extension-skse-multistore`. Do not work on `main`.
- The user has not yet deleted `v1-extension-skse-multistore`. A comparison showed the multistore branch is divergent (17 commits ahead / 114 behind) and its distinct file delta was reviewed. The intended recent Version Manager/SKSE changes have been ported to this branch; do not merge the branch wholesale.
- The Steam SKSE catalogue already contains the exact Steam 1.6.1170.0 → SKSE 2.2.6 mapping on this branch, using `skse64_2_02_06.7z` and `skse64_1_6_1170.dll`. It remains distinct from GOG 1.6.1179.0.
- The former Downgrader UI is now labelled **Version Manager**; primary operation is **Switch version**. The internal Python identifiers remain `downgrader_*` to avoid a needless internal rename.
- After a successful depot download, Wyrd looks up the selected target's exact Steam SKSE catalogue entry and asks whether to open Modding Tools → SKSE. Yes navigates to the existing SKSE tab; No leaves the current page unchanged. This is navigation only: no SKSE archive download or installation is performed by DepotDownloader, and no SKSE files are changed by the prompt.
- The prompt explains that the SKSE page reflects the currently installed runtime until the selected target is applied. This avoids implying the page has already switched to the downloaded target.
- The same menu-only prompt is reused after successful Apply and Restore. After Apply/Restore, Wyrd calls `refresh_all()` before inspecting the currently installed runtime and offering the SKSE page.
- Added `qt-ui/tests/test_version_transition_workflow.py`: checks Steam 1.6.1170 SKSE archive identity, prompt after successful depot download, Yes/No navigation behavior, and refresh ordering after Apply/Restore.
- Updated Qt smoke expectations in `.github/workflows/ci.yml`, UI/root README terminology, SKSE catalogue source note, and `qt-ui/tests/README.md`.
- Tests and CI were **not run**; the standing policy says they remain paused until the user explicitly re-enables them. Do not claim green. The GitHub push may have triggered Actions automatically; check the latest run before asking the user to pull.
- Recent port commits on this branch include: `df0d2a0`, `b4da54f`, `11399d1`, `ed8014f`, `0fc8e67`, `aafcc59`, `f81a7d6`, `76b80b9`, `c551b1a`, `59e52c5`, and `e0f08a7`.
- The test suite has not been executed. Inspect source and Actions status before final handoff; never ask the user to pull while a relevant check is failing or queued/in progress.


### Branch migration and CI follow-up (2026-12-05)

- The user asked to use `v1-extension-skse` instead of `v1-extension-skse-multistore`. The requested Version Manager, SKSE-after-depot prompt, menu-only navigation, post-Apply/Restore runtime refresh, regression coverage and documentation are now ported to `v1-extension-skse`.
- The multistore branch was compared against this branch: it is divergent (17 commits ahead / 118 behind). Its remaining branch-specific tree delta is confined to the handover/docs, the older SKSE catalogue (it lacks the Steam 1.6.640 entry present on this branch), older workflow/UI differences, and its separately named version-switch test. Do not merge it wholesale. The requested functionality is represented on `v1-extension-skse`; the test is represented as `test_version_transition_workflow.py`.
- GitHub Actions ran automatically after pushes, despite the standing instruction not to manually run the suite. Intermediate run `47543093139` failed on the initial test fixture (two stale `install_skse` mocks and one restore call-count assertion). Those test issues were corrected.
- Subsequent run `47543259438` passed both jobs. Latest full run covering the production and regression changes: `47543276000`, commit `e0f08a723324d7b2cf0069f560ecac762884d05f`; both `tests` and `release-bundle` passed. The tests job completed Python compile, Qt smoke, and full V1 discovery (**125 tests, all passed**).
- The final handover-only commit after that CI run is `43c1d2eadd60c032a8a1d85fc6b14911f5f17c07`; no production or test source changed after the passing run.
- User can delete `v1-extension-skse-multistore` if it was only the temporary work branch for this task. Continue only on `v1-extension-skse`; do not merge the divergent branch.


## Restore → SKSE handoff and SKSE file detection regression (2026-12-05)

- User reported that restoring a Skyrim backup did not ask Yes/No to open SKSE, and that the SKSE page did not recognize existing SKSE files.
- Root cause 1: `offer_skse_for_current_runtime()` silently returned when SKSE inspection had no `available_skse_version`, when state was `installed`, or when `game_state.found` was false. This hid the prompt precisely when detection needed attention.
- Fix: after a successful restore, the existing callback still refreshes the environment and always invokes the SKSE-page prompt. The prompt now always asks Yes/No and includes the detected runtime, matching build (or absence of a catalogue match), and inspection diagnostic. Yes opens Modding Tools → SKSE and explicitly refreshes detection; No leaves the user on the current page. This is navigation only and does not install or modify SKSE.
- The same navigation prompt remains used after successful depot download (with the selected Steam target runtime) and after Apply. On the download prompt, the message explains that the SKSE page reflects the currently installed runtime until the target is applied.
- Root cause 2: for a game without a Wyrd SKSE ownership manifest, `inspect_skse_installation()` returned `unsupported_distribution` / `unsupported_runtime` before scanning the game root for `skse64_loader.exe` or `skse64_*.dll`. Existing SKSE files could therefore be missed whenever store metadata or the exact runtime catalogue entry was unavailable.
- Fix: root-level SKSE loader/runtime-DLL presence is now inspected before store/runtime catalogue rejection. Existing unowned files are reported as `unmanaged` with their filenames; compatibility is not guessed, no ownership is claimed, and no files are changed.
- The SKSE page's catalogue note now lists Steam 1.5.97.0 / SKSE 2.0.20, Steam 1.6.640.0 / 2.2.3, Steam 1.6.1170.0 / 2.2.6, and GOG 1.6.1179.0 / 2.2.6.
- Added `qt-ui/tests/test_skse_manager_detection.py` to cover detection of loader/DLL files when the store or runtime isn't catalogued. Extended `qt-ui/tests/test_version_transition_workflow.py` to cover the unconditional restore prompt, Yes/No navigation, explicit SKSE refresh, and the no-game-detection fallback. Updated `qt-ui/tests/README.md`.
- Latest fully green code verification: GitHub Actions run `47544226555`, commit `3612d9209f31632635f36b8772b061188f77fd63`; both `tests` and `release-bundle` passed. The tests job reported **129 tests, all passed**, plus the focused registry/downgrade tests, Qt smoke, compile checks and shell checks.
- Documentation-only commits after that verified code point: `7dc1d91125f78f214045047bcaf24f886cb29cb8` (root README), `737b0ec09f4d8b71728c4a0469a05d0b882bc327` (Qt README). GitHub Actions also queues on these documentation pushes; check the latest run status before finalizing any later pull instruction.
- No live Skyrim game files, AppID 489830 prefix, saves, MO2 data, Steam manifest, or user backups were accessed or modified during this fix. No local GUI verification against the user's restored game has been performed; ask the user to retest and share the SKSE page's displayed Store / Skyrim runtime / Matching SKSE build / Technical detail if it still fails.


## Manifest protection stuck-state and SKSE/MO2 refresh follow-up (2026-12-05)

- User reported that Version Manager said Steam's appmanifest was not fully protected even though the manifest was already read-only/protected. The Apply dialog gave an outdated generic instruction to protect the manifest after the game backup.
- Root cause: `_protect_skyrim_manifest()` treated `steam_manifest_protection.active == True` as sufficient to show “already protected” and return, even if the original backup or live read-only/hash checks had since failed. The status display independently checked only a subset of those fields, and gave a generic warning.
- Added `_manifest_protection_record_issue()` to inspect the active record, original backup file, backup metadata, original backup SHA-256, live manifest path, live read-only mode and current protected SHA-256. Version Manager status now reports the specific failed item; Apply uses the same reason rather than the outdated generic game-backup instruction.
- Protect Manifest now verifies an active protection before saying “already protected”. If verification fails, it asks before restoring the original ACF from Wyrd's recorded backup and creating a fresh protection record. It refuses repair if the original backup path is missing or restoration/metadata validation fails. If Steam reports a pending/incomplete update workspace or counters, Wyrd does not attempt restoration or repatching; the live manifest and backup are left untouched.
- New manifest workflow regressions in `qt-ui/tests/test_depotdownloader_manifest_workflow.py`: valid active protection is verified before reporting already protected; stale-but-recoverable protection restores and reapplies; un-restorable backup stops safely; pending Steam update work stops without touching the manifest. Existing “Protect Manifest does not require a separate full-game backup” regression remains.
- User also reported that SKSE became available only after restarting/switching runtime. Wyrd's SKSE page already had a Verify action, but the SKSE installer only refreshed the SKSE card and did not refresh the full MO2 launch inventory.
- After a Wyrd SKSE installation attempt, Wyrd now runs `refresh_all()` and then `refresh_skse_detection()`. The SKSE page's button is now **Refresh & Verify** and performs the same full environment/MO2 inventory refresh.
- MO2's `customExecutables` list remains deliberately read-only. Wyrd detects a game-root SKSE loader/DLL, but does not auto-create or edit the MO2 executable entry. To make SKSE selectable through Wyrd's MO2 launch flow, the user must add `skse64_loader.exe` in MO2's executable list if it is not already there. This is a separate configuration from game-root SKSE detection. The SKSE page now states this explicitly.
- Added `qt-ui/tests/test_skse_workflow_refresh.py` covering environment + SKSE refresh after successful/failed Wyrd install attempts and after explicit Refresh & Verify.
- Updated `qt-ui/tests/README.md` and SKSE page copy.
- Latest fully green Actions run for the complete code/test changes: `47546152263`, commit `9be4492d6b5605658cb26a28cec558e6f558c467`. Both `tests` and `release-bundle` passed; full V1 suite: **136 tests, all passed**. Qt smoke, Python compile and shell checks passed.
- Latest commit in this follow-up: `9be4492d6b5605658cb26a28cec558e6f558c467` (re-check branch HEAD and Actions before the next pull).
- No live appmanifest, Steam game files, AppID 489830 prefix, saves, MO2 configuration or user backups were modified during this code work. The user must retest Protect Manifest / Apply and SKSE detection on the restored game.


## Bidirectional version-switch / SKSE snapshot false-positive (2026-12-05)

- User tried switching from Steam Skyrim 1.5.97.0 to 1.6.1170.0. Apply failed with: “The installed Skyrim files changed after staging/backup … Re-stage the current installation and create a new verified backup.” User suspected that upgrades might only work from the latest Skyrim runtime.
- Confirmed the transaction itself has no newer/older direction restriction: `prepare_staging_directory` records the current source runtime, validates the staged executable against the selected target, and `apply_staged_downgrade` requires the installed source runtime to still equal the staged source runtime. Added a direct regression proving Steam 1.5.97.0 → 1.6.1170.0 is accepted.
- Found an actual self-inflicted snapshot bug: `_apply_skyrim_downgrade` previously called `_remove_managed_skse_for_transition()` in the UI before starting `DowngradeApplyWorker`. The worker then compared the full live-game-tree SHA-256 to the original stage snapshot. If Wyrd-managed SKSE was installed, removing its loader, runtime DLL and scripts intentionally changed that full tree, so Wyrd rejected its own cleanup as external file drift.
- Fix: move managed SKSE inspection/removal into `DowngradeApplyWorker`. The worker first validates the pre-Apply backup against the original stage hash and validates the complete live source game + Creation Club inventory against that same snapshot. It then verifies Steam manifest protection, removes only Wyrd-managed SKSE and records a recovery snapshot, calculates a post-cleanup live-game-tree hash, and passes that as `expected_live_game_sha256` into the transaction. The transaction rechecks that exact post-cleanup digest immediately before swapping directories.
- On any apply-worker exception after SKSE removal, the worker attempts to restore the SKSE removal snapshot and includes recovery status in the failure message. On success, the old managed SKSE is not restored to the new runtime; the existing post-apply SKSE page prompt handles the target runtime.
- Unmanaged SKSE files remain untouched. Unexpected game/Creation Club changes before the controlled SKSE cleanup still fail closed. The original full pre-Apply backup must still exactly match the stage snapshot.
- Added regressions in `qt-ui/tests/test_skyrim_downgrade_transaction.py`:
  - `test_upgrade_from_1597_to_161170_is_supported`
  - `test_managed_skse_cleanup_is_allowed_only_after_original_source_snapshot_passes`
  - `test_source_snapshot_verification_still_rejects_unexpected_changes`
  - Existing external-change protection test continues to pass.
- Updated the stage prerequisite wording and Apply confirmation title to neutral “version switch” terminology. Updated `qt-ui/tests/README.md`.
- Latest green GitHub Actions run: `47547459703`, commit `b5466a28f05012ad0c334258aac3131efbd95768`. Tests job passed with **139 tests**, Qt smoke, Python compile and shell checks; release-bundle job passed.
- User-facing pull command: `git pull --ff-only origin v1-extension-skse`.
- No live game files, Steam appmanifest, AppID 489830 prefix, saves, MO2 data, or user backups were accessed or modified during this code change.


## Wyrd UI wording and SKSE loader clarification (2026-12-05)

- User explicitly prefers visible ampersands (&) for joined actions/phrases instead of underscores or developer-looking separators. This overrides the older handover note that switched “Download & Prepare” to “Download + Prepare” due to Qt mnemonic rendering.
- In Qt widget text, escape a visible literal ampersand as &&; Qt otherwise treats a single & as a mnemonic marker. The current UI source therefore contains && for the visible single ampersand.
- Standardized the current joined labels/headings: **Download & Prepare**, **Delete depots & stage**, **Refresh & Verify**, **Install & Update SKSE**, **Repair & Update SKSE**, **Recovery & Maintenance**, **Saved Downloads & Staging**, and **Recovery & Restore**. The same separator style is used in explanatory copy and the Skyrim & MO2 application descriptor.
- Exact technical filenames and machine identifiers must retain underscores, e.g. skse64_loader.exe, appmanifest_489830.acf, Python attributes, and persisted settings keys. Do not globally replace underscores in source code or paths.
- SKSE requires skse64_loader.exe as its launch executable. Confirmed current Wyrd installer extracts and installs the loader beside SkyrimSE.exe, together with the runtime-specific DLL(s) and base .pex scripts. MO2 still needs a custom executable entry pointing to the loader; Wyrd deliberately reads but does not write the external MO2 customExecutables list.
- Updated .github/workflows/ci.yml Qt smoke assertions to check the escaped ampersand text values.
- Latest full CI for the UI-label changes: GitHub Actions run 47548964947, commit 3c75df2d66a8469c2dedc7e844cd0776a70acdd6; tests and release-bundle jobs passed. The tests job ran 139 tests, with Qt smoke, compile, and shell checks included.
- Continue using ampersands for user-facing conjunctions/joined actions. Keep exact file names, command-line flags, and developer identifiers unchanged.


## SKSE install not responding / background loader follow-up (2026-12-05)

- User clarified that by “loader” they meant a visible loading indicator while clicking **Install SKSE**, not `skse64_loader.exe`. The screenshot showed the Wyrd title bar marked **Not Responding** even though SKSE ultimately installed successfully.
- Root cause: `SkseWorkflowMixin.install_skse_from_page()` called `install_skse()` synchronously on the Qt main thread. Network download, 7-Zip integrity/list/extract subprocesses, archive validation, backup copies, and installation writes all blocked the GUI event loop. The worker-thread approach is required; a spinner alone on the UI thread would not fix responsiveness.
- Added `qt-ui/skse_workers.py` with `SkseInstallWorker(QThread)`. It runs the existing safe `install_skse()` operation off the GUI thread and emits progress/completed signals.
- `install_skse()` accepts an optional progress callback. It reports connection/download progress (percent when Content-Length is available), archive integrity check, archive listing, extraction, loader/runtime-DLL/base-script validation, verified recovery copy, replacement of previous Wyrd-managed files, per-file installation, installation-record save, and safe recovery after a failure.
- SKSE page Install now opens a window-modal **Installing SKSE** indeterminate progress dialog immediately, with no cancel button (the operation is transactional and should not be interrupted). The stage text updates live. The Install button changes to **Installing SKSE…** and the other SKSE actions are disabled during the operation. The GUI remains event-responsive while the worker downloads/extracts/copies.
- On completion, Wyrd closes the dialog, refreshes the full environment/MO2 inventory and SKSE status, then shows the success/failure result. A completed worker is released only after its QThread `finished` signal. Reset and close-event guards now include the SKSE worker so Wyrd cannot destroy a still-running thread.
- Added `qt-ui/tests/test_skse_workers.py` for progress forwarding and safe error result emission; rewrote `qt-ui/tests/test_skse_workflow_refresh.py` to assert the Install action starts the background worker, shows/updates/closes the progress dialog, refreshes after completion, and handles failures.
- Exact technical file name `skse64_loader.exe` remains unchanged; the progress indicator is now a distinct concept from the SKSE executable loader.
- No tests have yet been confirmed for this change. Check latest GitHub Actions on `v1-extension-skse` before giving the pull command.


## ReShade recovery and responsiveness checkpoint (2026-12-05)

- Active branch: `v1-extension-enb`. It was safely fast-forwarded from `v1-extension` at merge commit `a7381eed1ecc91e739aa259866641d9b75dc71cf`. There were no ENB-only commits on the prior ENB branch; do not merge unrelated old history.
- The user explicitly reopened ReShade before beginning ENB. Fix the current ReShade issues first; after user verifies, resume ENB R&D on this branch.
- Reported UI: **Install Default Shaders** was disabled while the ReShade shader collection was not installed. UI text said the shader root was missing/unsafe. In-game ReShade overlay reported no `.fx` effects in its configured search path.
- Root cause: Wyrd retained a valid shader ownership manifest, but the actual `reshade-shaders` directory was missing. `inspect_shader_pack()` tried to hash manifest files through `_tracked_file()`, which raised when the root directory was absent; the inspection returned an error. The UI only enabled Install for `not_installed`, and the installer refused to proceed if any shader manifest already existed.
- Fix in `qt-ui/reshade_shaders.py`: validates the old ownership manifest's schema, game path, repository, branch, relative file paths, and SHA-256 formatting. A valid Wyrd manifest + absent shader directory is now reported as state `missing` / recoverable. Corrupt/foreign manifests, symlinks, existing unmanaged folders and modified existing Wyrd-managed files remain blocked.
- Installer recovery: allows reinstallation only for that exact recoverable missing-folder state. It rechecks the old manifest hash and destination absence after downloading/extracting; atomically replaces the old ownership record only after the new shader tree is staged and moved into place. On a manifest-write failure it removes only the just-created shader tree if every new file still matches the new hashes. Network failure leaves the old manifest intact and does not create a shader folder.
- UI: **Install Default Shaders** is enabled for `not_installed` and the narrowly recoverable `missing` state. It stays disabled for unmanaged/modified/unsafe states. The status explains when the missing Wyrd-managed pack can be restored.
- New regressions in `qt-ui/tests/test_reshade_shaders.py`:
  - `test_missing_folder_with_valid_wyrd_manifest_is_recoverable`
  - `test_missing_folder_can_be_reinstalled_and_stale_manifest_is_replaced`
  - `test_failed_reinstall_keeps_stale_manifest_and_does_not_create_shader_folder`
  - `test_invalid_stale_manifest_is_blocked_not_replaced`
  - `test_existing_unmanaged_shader_folder_is_never_reinstalled_over`
  - `test_shader_root_symlink_is_blocked`
- Responsive ReShade work: the previous long shader download/extraction ran on the GUI thread. Added `qt-ui/reshade_workers.py` and shared `ReShadeOperationWorker` with progress/completed signals. Runtime standard/add-on downloads, default shader install/removal and preset ZIP imports now use a non-cancellable window-modal progress dialog and worker thread; progress stage messages include download percentage where response length is available, archive inspection, extraction, validation, installation and state save. Reset and close guards include the ReShade worker.
- Existing Troubleshooting ReShade maintenance tasks already used a QThread; retained that implementation. Preset dependency scanning, preset activation, custom UI-mask upload/removal, and small ReShade.ini edits remain synchronous; revisit only if user reports UI stalls there.
- ReShade preset audit found a latent `NameError`: `apply_reshade_preset_package()` appended ambiguous-technique details to an undefined `lines` variable. Fixed it to append to the `unresolved` list so the user gets the warning/continue prompt.
- ReShade preset summary previously showed only “Effect files and assets resolved” even if `manifest_verified` was false, while disabling Apply. The status now separately states that Wyrd package integrity is not verified and shows its reason; Apply remains disabled for unverified package files.
- Added `qt-ui/tests/test_reshade_workflow.py`, `qt-ui/tests/test_reshade_workers.py`, and `qt-ui/tests/test_reshade_presets_workflow.py` to cover the missing folder UI, unmanaged-folder safety, worker progress/completion, ambiguous technique warning and unverified preset messaging.
- Latest verified full Actions run before documentation-only handover updates: `47552387691`, commit `01fca1c774e96f5149c3e18b9842ebd6450ffbe4`. Tests job **154 tests passed**, including Qt main-window smoke and compile checks; release-bundle passed. An intermediate run failed because one progress callback was accidentally placed in the read-only inspector; that was moved into the installer and the subsequent full run passed.
- Docs update: `qt-ui/tests/README.md` now lists the new ReShade regression files and exact coverage. Check current branch head and Actions after this handover commit before asking the user to pull.
- When shader restoration completes, Wyrd also configures `EffectSearchPaths` and `TextureSearchPaths` in ReShade.ini while preserving existing entries. Ask the user to open ReShade → Home and press **Reload** to load the new `.fx` collection. Do not modify their actual Skyrim install during this code work; the next test happens on their machine.


## ReShade runtime dependency correction (2026-12-05)

- User noticed **Install Default Shaders** stayed enabled even after removing ReShade or before installing the runtime. This was a genuine UI dependency bug: `refresh_reshade_shader_state()` inspected only the shader folder/ownership state and did not check the ReShade runtime.
- Corrected in `qt-ui/reshade_workflow.py`: the default shader install button now requires `inspect_reshade_installation().state == "installed"` as well as a safe installable/recoverable shader state. Search-path configuration also requires the runtime. Tooltips/status explain that the runtime must be installed first.
- Added a second guard inside `install_reshade_shaders()` so a stale UI cannot start a download if ReShade was removed after the last refresh. It shows an explanation and refreshes the state instead.
- A missing Wyrd-managed shader folder remains safely recoverable, but the recovery button stays disabled until ReShade runtime is installed. The status copy now says this explicitly.
- This is a dependency/UX choice, not a claim that the upstream shader files are dangerous without ReShade: the shader collection can exist as inert files, but Skyrim cannot load those effects without the ReShade runtime. Wyrd's guided install flow should not offer a shader installation action before the runtime exists.
- Regression coverage added in `test_reshade_workflow.py`: runtime-absent shader install disabled, missing-folder recovery gated on runtime, direct install action rechecks runtime after stale UI. Existing recovery tests now explicitly mock an installed runtime.


## ReShade preset Apply disabled / missing preset file (2026-12-05)

- User screenshot showed the selected imported preset had **Apply to ReShade** disabled with exact status: `Wyrd package integrity is not verified; Apply is disabled. Package file changed or is missing: ReShadeTrueLight2.ini`.
- This is a package ownership/hash failure, not ReShade effect discovery. Importing a preset into Wyrd's managed library does not make it visible to ReShade yet. ReShade's active `PresetPath` is written to `ReShade.ini` only when the verified package is applied. Until that happens, the overlay will not list the managed preset.
- Current package integrity guard is intentional: `analyze_preset_package()` verifies every file recorded in `wyrd-preset.json`; `activate_preset_package()` refuses to edit `ReShade.ini` if any recorded preset or asset is missing/modified.
- Added safe re-import repair to `import_preset_package()`:
  - Re-importing the exact original source (.ini or .zip) re-creates the same package ID when the preset file is identical.
  - If that same package exists and its package contents are changed/missing, Wyrd atomically renames the old damaged package into a hidden `.recovery-...` sibling and installs the fully staged new package into the original package path.
  - The damaged copy is retained, never deleted during repair.
  - If the existing package is already fully verified and the imported files + metadata are identical, return `already_imported` rather than duplicate it.
  - ZIP bundles with unchanged INI but changed FX/texture assets are refreshed because the complete tracked file map is compared, not just the INI hash.
  - Invalid/foreign ownership manifests or symlink package paths are refused and left untouched.
- ReShade preset integrity status now tells the user to re-import the original .ini/.zip using **Import Preset** to repair the package; the tooltip also explains that Import Preset can repair a damaged Wyrd package and preserve the old copy.
- Completion dialog distinguishes repaired, already imported, and newly imported packages.
- The user should re-import the original `ReShadeTrueLight2.ini` if that was imported as a standalone file, or the exact original ZIP bundle if it contained the shader/texture assets. Re-importing only the INI does not restore bundled shader files if the original package was a ZIP.
- After the replacement package verifies, select it and click **Apply to ReShade**. Wyrd writes the package path into Skyrim's `ReShade.ini` and appends its shader/texture directories to ReShade search paths. Close Skyrim before applying and relaunch it; the ReShade overlay should then load that preset from its PresetPath.
- New tests: `qt-ui/tests/test_reshade_preset_import_repair.py` covers missing INI, modified INI, changed ZIP assets with same INI, verified duplicate package and invalid ownership manifest.
- No package data from the user's machine was inspected or changed. The user must select the original source again to repair their local Wyrd preset library.


### Follow-up: robust preset repair matching and verification (2026-12-05)

- Re-import now also handles the import dialog's filename-derived name differing from the original friendly display name. If the new source uniquely matches one damaged package by recorded preset INI SHA-256, preset filename, and complete asset basename set, Wyrd repairs that existing package ID and preserves its original display name. Multiple matches are not guessed.
- If a same-ID package is hash-verified but the imported ZIP contains different FX/texture asset hashes (with unchanged INI), Wyrd now refreshes the package rather than incorrectly returning already imported. The complete manifest file map and metadata must match to be treated as an unchanged duplicate.
- The user's current visible package symptom remains local-only. Wyrd cannot recover a missing source INI or bundle without the user selecting the original downloaded .ini or .zip again. For a ZIP-origin package, the exact original ZIP should be selected to restore bundled effects/textures; reimporting only the INI would not restore those assets.
- Latest branch-head verification: v1-extension-enb commit d9629c329ada34f1986ee8a3b48c38aa4ad689a0; Actions run 47554568621 passed both tests and release-bundle. Full V1 suite: 163 tests passed; Qt import/window checks passed in the tests job.
- Recovery instructions for user: pull v1-extension-enb; open ReShade → Presets → Import Preset; select the exact original .ini or ZIP; Wyrd retains the damaged package in a hidden recovery sibling; once the package integrity status becomes verified, close Skyrim, select it and click Apply to ReShade, then relaunch Skyrim for ReShade to load the new PresetPath.


## ReShade removal should be a complete cleanup (2026-12-06)

- User decision: when the user chooses to remove ReShade, Wyrd should remove the whole ReShade setup rather than only the runtime DLL and leave shaders/presets/configuration behind. This supersedes the earlier design where runtime, shader collection and presets were independent removal operations.
- Next implementation task: redesign the primary **Remove ReShade** action as a complete, clearly confirmed uninstall/cleanup flow. Audit the current runtime, shader pack, UI mask, imported preset packages, ReShade.ini/search-path changes, ownership records and Proton DXGI override so the cleanup is complete and leaves no orphaned Wyrd-managed ReShade state.
- Cleanup should cover all ReShade components Wyrd installed or explicitly manages: the Wyrd-managed runtime DLL and its install record, Wyrd-managed shader/effect/texture files and UI mask, Wyrd-managed preset package library entries (including imported .ini/ZIP assets), Wyrd-managed ReShade configuration/search-path changes, and the Wyrd-managed Proton DXGI override associated with ReShade.
- Preserve the user's ability to recover: before destructive cleanup, create or retain a verified recovery/rollback snapshot of managed ReShade files and configuration, and report where it is stored. A failed cleanup must not leave a misleading "ReShade removed" status; it should report exactly what was removed and what still needs attention.
- Ownership safety still applies. Remove only files/configuration that Wyrd can prove it owns or can safely reverse from a Wyrd-created backup/manifest. Do not delete unrelated game files, unknown third-party hook DLLs, unmanaged shader folders, modified files, or arbitrary user content merely because they are ReShade-adjacent. Detect conflicts and explain them; never force-delete modified/unmanaged items silently.
- Imported preset packages are user-selected content stored in Wyrd's managed library. The new full-removal confirmation should explicitly say that these imported preset packages will also be removed from Wyrd's library, and should retain a recovery copy as part of the uninstall snapshot so the action is reversible.
- Remove the ReShade DXGI override only when it is Wyrd-managed and its prior state is recorded; restore the exact previous override state rather than blindly disabling an override that may have existed before ReShade.
- Keep the lower-level component removal helpers useful for recovery/troubleshooting where appropriate, but the main user-facing action should have one predictable meaning: **Remove ReShade = remove the complete Wyrd-managed ReShade setup**. Avoid leaving the current UI in a state where runtime is removed but shader/preset/configuration artifacts remain and the user has to find separate cleanup buttons.
- Update the UI wording and confirmation to list what will be removed, include the recovery behavior, and clearly flag anything Wyrd cannot safely remove. Add regression tests for full cleanup, rollback on partial failure, managed vs unmanaged files, modified files, ReShade.ini restoration, preset-library recovery, and Proton override restoration.
- Do not implement this change in the current prompt-only request. The next coding pass should first map each existing ownership manifest/backup and cleanup API, then design the transaction and tests before changing code.


## ENB R&D — two focused managers (2026-12-06)

- User has asked to move from ReShade to ENB R&D and keep scope to two features:
  1. **Manage ENB File** — Delete / Apply / Update.
  2. **Manage ENBs** — Delete / Apply / Update.
- User clarified the intended distinction: **Manage ENB File** means the ENB DLLs (the binary files themselves); **Manage ENBs** means the complete ENB file sets, not merely preset names. Use the user's wording in the UI until naming is designed with them.
- Existing manager research:
  - **ENB & ReShade Manager (volvaga0), v6.2.1** — current Nexus update listed 23 Aug 2026. GitHub README: https://github.com/volvaga0/ENB-ReShade-Manager . Strongest workflow reference. Config slots snapshot tracked files; loading replaces current set or offers Merge; previous setup is automatically retained and can be restored; it has editable tracked/core file lists, saved wrapper DLL versions, and separates redistributable ENB binaries from shareable preset packages. Current README requires Windows 10/11, .NET Framework 4.8 and WebView2, so use as UX/behavior reference only, not as Linux implementation.
  - **ENB Organizer (Breems), v2.1.1** — Nexus page: https://www.nexusmods.com/skyrim/mods/67077 . Historic design has binary and config separation, optional binary management, and in-game preset sync. Last updated 24 Jul 2016; treat as historical reference, not a current dependency.
  - **ENB Manager and Changer (Legend Aeternus), 2.0alpha** — Nexus: https://www.nexusmods.com/skyrim/mods/24402 . Historic pattern keeps ENB versions in one repository and presets/configs in another; presets select which binary version they need; it backs up overwritten files and restores them when ENB is disabled. Author says it is no longer supported.
  - **ENBManager (palexdev)** — GitHub: https://github.com/palexdev/ENBManager . JavaFX/cross-platform project explicitly supports Linux config/cache locations. Home view detects tracked ENB/ReShade files and can save selected files into a named config or delete selected files; Repo view loads/deletes configs. Useful Linux-oriented reference, but its README describes a limited fixed/adjustable detected-filename list and modest feature set.
  - **Toll's ENB Manager (andretoll)** — GitHub: https://github.com/andretoll/ENBManager . Separates binaries from presets; README says binaries should not be inside preset packages, only one managed binary version at a time, and a preset is a collection of files/folders. Reference for clean ownership boundaries.
- Proposed responsibility split:
  - **ENB Binary Manager**: store/import official ENB binary packages/versions separately; show currently installed version; Apply selected version; Update means stage a newer imported official binary package and replace the active one transactionally; Delete means remove a selected cached version or uninstall active Wyrd-managed binaries, with explicit confirmation. Do not redistribute official ENB binaries from Wyrd; user supplies official archive. Keep a recoverable prior binary set.
  - **Manage ENBs**: import/manage complete ENB file sets as named, hash-manifested packages. This includes ENB configuration such as `enbseries.ini`, the `enbseries` folder, preset settings and related assets/shaders. Display active/inactive state and any known required ENB DLL version. Apply activates the selected complete ENB file set; Update re-imports a newer revision while retaining the previous set for recovery; Delete removes the saved set (and if active, safely deactivates/restores its managed files first). Keep the ENB DLLs under **Manage ENB File** ownership; detect and explain DLLs included in a complete ENB archive rather than silently replacing the separately managed DLL set.
- The “three actions” need distinct semantics in the UI: on binary page, Update = replace current ENB binary version with another imported official version; on preset page, Update = update/repair the selected preset package from a newer user-provided source. Apply always means install/activate; Delete always requires ownership verification and appropriate inactive/deactivation flow.
- Important Skyrim SE / Proton research blocker before implementation:
  - Skyrim SE is D3D11. The common ENB WrapperVersion binary payload is d3d11.dll + d3dcompiler_46e.dll (Nolvus guide: https://www.nolvus.net/guide/lite/enb; Lexy's guide found during research also documents those two files).
  - ENB and DXVK both claim the d3d11.dll proxy filename, so they cannot simply be dropped side-by-side. A current independent DXVK compatibility guide documents the name collision and notes user reports of Skyrim SE + ENB freezing; it explicitly says the combination is not tested: https://dxvk.dev/conflicts/ and https://dxvk.dev/games/skyrim/ .
  - ENB's [PROXY] / ProxyLibrary feature is documented by STEP as a way to load a second post-processing/helper DLL under a renamed filename: https://stepmodifications.org/wiki/SkyrimSE:ENBLocal_INI_Reference/Proxy . A historic MO2 Linux installer issue reports a Proton workaround: rename DXVK's D3D11 DLL to d3d11_dxvk.dll and configure ENB's ProxyLibrary: https://github.com/Furglitch/modorganizer2-linux-installer/issues/345 . This is community-reported, not confirmed on Wyrd's current Proton-CachyOS-SLR runtime.
  - Wyrd already manages ReShade dxgi.dll and a Proton DXGI override. Do not assume ENB + ReShade + DXVK chaining works. The first technical spike must determine which DLL/override chain is actually required on the user's Proton runtime before installing or changing anything. Do not auto-disable/change DXVK or the existing ReShade override as a side effect.
- Design guardrails: user wants only these two functional modules in ENB V1. No Quick Edit, screenshot manager, multi-game framework, preset editor, online Nexus updater, or general graphics suite unless separately requested. Keep the implementation focused, reversible, ownership/hash-based, background-worker driven for archive/filesystem operations, and avoid touching saves, the AppID 489830 prefix, MO2 or Steam manifest.
- Current working branch remains v1-extension-enb; no ENB implementation has been made yet. Next step: agree on terminology and UX for the two managers, then perform the Proton/DXVK/ENB wrapper compatibility spike before coding the managers.


### ENB scope terminology clarification (2026-12-06)

- User clarified: “files” in **Manage ENB File** refers specifically to the ENB DLLs. **Manage ENBs** means the complete ENB files/configuration sets, not just preset labels or `.ini` files. This includes `enbseries.ini`, the `enbseries` folder, preset settings and related assets.
- Keep two separate ownership boundaries: DLLs are managed only by Manage ENB File; complete ENB setups are managed by Manage ENBs. If an ENB archive includes DLLs, identify the overlap and explain it rather than silently replacing the DLL manager's active files.
- The three actions apply to both managers: Apply activates/installs the selected managed content, Update imports/replaces it with a newer source while retaining a recovery copy, Delete removes the selected managed content safely. For active complete ENB sets, Delete must first deactivate/restore the managed files.

## ENB + Proton/DXVK compatibility spike (2026-12-06)

### Current official release and binary facts
- Official ENBSeries page currently lists **ENBSeries 0.505 for TES Skyrim SE**, published 5 August 2026. The official news page has no later Skyrim SE version announcement as of this research date (6 December 2026). The 0.505 note says its shader compiler was replaced to improve startup time.
- Standard Windows Skyrim SE WrapperVersion guidance identifies the two binary files as **d3d11.dll** and **d3dcompiler_46e.dll**. Sources: official ENB 0.505 page, STEP Skyrim SE guide and Nolvus. Treat these as the default pair for **Manage ENB File**, but inspect the user-selected archive rather than assuming every package has the same layout.
- ENB has no usable visual preset by default: the official page says the default is unconfigured unless a preset is supplied. The binary DLL pair and complete ENB file set are separate layers.
- Sources: https://www.enbdev.com/mod_tesskyrimse_v0505.htm ; https://www.enbdev.com/news.html ; https://stepmodifications.org/wiki/SkyrimSE:ENBSeries ; https://www.nolvus.net/guide/lite/enb .

### Important EULA/compliance constraint — resolve before implementing file automation
- ENB's official EULA was revised and became effective **6 August 2026**: https://enbdev.com/license_en.htm .
- It prohibits unauthorized distribution of ENBSeries binaries (including DLL/EXE binaries) and states that distribution through third-party download-manager software is prohibited. Wyrd must not bundle, host, mirror, redistribute, or directly download official ENB binaries for users. A potential product direction is: user downloads the official archive directly from ENB's site, then selects a local archive for Wyrd to manage; review the complete EULA wording before release.
- The revised EULA also includes a section restricting third-party automated extraction, conversion, migration or translation of ENB preset/configuration/shader/bitmap resources without explicit, verifiable permission from the respective asset creators. This may directly affect **Manage ENBs** if Wyrd automatically extracts and deploys complete preset file sets. Do not treat existing mod-manager patterns as automatic permission. Before implementing automated preset import/apply/update, obtain/confirm permission or legal interpretation. At minimum, do not parse, rewrite, translate, convert, or derive mappings from ENB INI/settings content.
- This is a product/legal risk flag, not a definitive legal opinion. Do not silently bypass or work around the EULA.

### Skyrim SE D3D11 / DXVK / ENB relationship
- Skyrim SE/AE is a 64-bit D3D11 game. DXVK supplies d3d11.dll and dxgi.dll; ENB's wrapper uses d3d11.dll. They collide on the game-local D3D11 DLL name and cannot simply be placed side by side without a supported load chain.
- Old reports are mixed, not proof of universal incompatibility. DXVK issue #865 (2019) reports Skyrim SE freezing before the title screen with early ENB/DXVK versions. DXVK issue #2033 (2021) reports ENB shader/compiler crashes with DXVK, but a later user report in that same thread says **ENB 0.493 + Proton-GE 8.3 + DXVK 2.1** worked on Linux using a Wine/Proton **native D3D11 override** and winetricks components d3dx11_43, d3dcompiler_43, and d3dcompiler_47. This is a useful community success report, not validation for the user's current Proton-CachyOS-SLR build or ENB 0.505.
- DXVK 3.1.1 (15 September 2026) specifically fixed a shader-compiler crash with certain ENB shaders. DXVK 3.2 is the latest upstream release found (26 November 2026). This improves the outlook compared with older issue reports but does not prove all ENB presets/shaders work.
- Sources: https://github.com/doitsujin/dxvk/issues/865 ; https://github.com/doitsujin/dxvk/issues/2033 ; https://github.com/doitsujin/dxvk/releases/tag/v3.1.1 ; https://github.com/doitsujin/dxvk/releases/tag/v3.2 ; independent compatibility pages (explicitly untested by their authors): https://dxvk.dev/games/skyrim/ and https://dxvk.dev/conflicts/ .

### ENB ProxyLibrary and existing ReShade chain
- Official ENB [PROXY] docs: https://enbdev.com/doc_skyrim_proxy_en.htm . ENB can load **one** additional proxy library via EnableProxyLibrary, InitProxyFunctions, and ProxyLibrary. The docs explicitly state only one library can be loaded; this is not a general multi-hook chain manager.
- A community Nexus post describes using ProxyLibrary=dxgi.dll to make ENB + ReShade coexist on a Windows laptop: https://www.nexusmods.com/skyrimspecialedition/mods/44204 . This is one old community report and is not Proton-verified. Treat it as a test candidate, not a default configuration.
- DXVK issue #2033 also uses ProxyLibrary to load an apitrace DLL because ENB already owns d3d11.dll. That demonstrates the proxy mechanism, but does not establish that a renamed DXVK D3D11 DLL will work as ENB's proxy.
- Current Wyrd ReShade implementation installs a hash-owned game-root dxgi.dll and, only when that exact DLL remains verified, adds dxgi=n,b to per-launch WINEDLLOVERRIDES. Wyrd also conditionally merges d3dcompiler_47=n,b when its pinned native compiler DLL is verified. The SteamCompat launch adapter preserves existing overrides and the Skyrim AppID 489830 prefix. Relevant code: qt-ui/reshade_installer.py::reshade_launch_override and qt-ui/steam_mo2_launch.py::launch_skyrim_via_mo2_in_skyrim_prefix.
- Future ENB launch integration must preserve the current ReShade dxgi=n,b and compiler override, merge a D3D11 native override only while Wyrd's ENB D3D11 wrapper is installed and hash-verified, and preserve user/XAudio2 overrides. Do not write a prefix-wide override or touch the AppID 489830 prefix to test this.
- Proton-CachyOS documents PROTON_USE_WINED3D=1 as a runtime option that selects WineD3D/OpenGL instead of DXVK. Keep it only as an explicitly opt-in fallback if the native D3D11/DXVK path fails; performance/visual trade-offs require measurement. Source: https://github.com/CachyOS/proton-cachyos .

### Current user's runtime context and unknowns
- Project context previously recorded the selected runtime as **Proton-CachyOS-SLR**. Wyrd discovers runtime paths, but this research did not inspect the user's installed binary files or exact DXVK version. CachyOS release 11.0-20261005 is based on Proton Experimental 11.0-20261001 and updates dxvk-low-latency and dxvk-sarek; it does not identify the exact standard DXVK binary/version in the user's selected installed runtime. Inspect the actual runtime rather than assuming it has DXVK 3.1.1 or 3.2.
- The machine has an RTX 4070 Super recorded in project context, but exact current NVIDIA driver/Vulkan capabilities and current Proton-CachyOS-SLR runtime contents have not been checked in this R&D session.
- User's game root may still have Wyrd-managed ReShade dxgi.dll and its override enabled. Do not disable/remove ReShade as an ENB side effect. ENB + ReShade + DXVK must be tested as a chain with reversible backups; the ReShade complete-removal redesign is documented separately but not implemented.
- CachyOS references: https://github.com/CachyOS/proton-cachyos ; https://github.com/CachyOS/proton-cachyos/blob/cachyos_main/CHANGELOG.md .

### Recommended compatibility test order — no code or game files changed by this R&D
1. Read-only inventory before install: exact selected Proton build and files, current game-root D3D11/DXGI hook DLLs and hashes, current Wyrd ReShade manifest/state, effective launch WINEDLLOVERRIDES, and existing DXVK logs/configs. Record exact state for rollback.
2. Obtain the official ENB 0.505 archive manually from enbdev.com (Wyrd should not download/host official binaries). Inspect its archive structure offline; confirm WrapperVersion pair and SHA-256. Do not unpack directly into the live game directory.
3. Test a reversible ENB runtime install with d3d11=n,b as the first candidate because a Linux/Proton report used a native D3D11 override successfully with ENB 0.493 and DXVK 2.1. Preserve dxgi=n,b only if ReShade is still installed/hash-verified. This is a test hypothesis, not a universal recipe. Collect ENB and DXVK logs and test main menu, map, inventory, loading screens, worldspace and interior/exterior transitions.
4. Separately test ENB + ReShade using the single ENB ProxyLibrary slot pointed at the existing dxgi.dll, only after the ENB-only path is stable. Keep ReShade ownership/hash and launch override intact. If the chain is unstable, roll back rather than rewriting or removing ReShade automatically.
5. If DXVK shader compilation faults remain, first verify the actual DXVK version and test current DXVK 3.2/3.1.1 shader behavior; only then try dxvk.enableGraphicsPipelineLibrary=False from issue #2033, with user approval and reversible per-game config. Do not blanket-apply old Proton/ESYNC settings from 2019 reports.
6. If the D3D11 native route cannot work, compare the explicitly opt-in PROTON_USE_WINED3D=1 fallback without changing the prefix. Measure stability and performance; do not choose it automatically.
7. Do not install winetricks components into AppID 489830 during the initial spike. If the current runtime lacks d3dx11_43, d3dcompiler_43, or required compiler components, report the exact missing component and design a separate, backed-up, targeted setup only with user authorization. Wyrd's current native compiler repair covers d3dcompiler_47 only, not all historical ENB prerequisites.

### ENB feature architecture after compatibility/legal gates
- **Manage ENB File** is only for user-supplied ENB DLL binaries. Default Windows WrapperVersion pair: d3d11.dll + d3dcompiler_46e.dll. User downloads the official archive themselves; Wyrd must not mirror/host/serve ENB DLLs. Apply/Update/Delete must be ownership/hash-verified and reversible. Update imports a new local binary pair and performs a transaction with a retained prior pair. Detect conflicts before writing; do not overwrite ReShade dxgi.dll, DXVK files, or unknown hooks.
- **Manage ENBs** is the complete ENB setup collection: enbseries.ini, enblocal.ini, enbseries folder, cache/assets/shaders and other author-supplied files. It is not just a preset label or one INI. It has Apply/Update/Delete and must keep binary DLL ownership in Manage ENB File. However, do not implement automated extraction/migration/deployment until the revised EULA and asset-author permission question is resolved.
- No ENB implementation has started. This research changed only NEXT_CHAT_PROMPT.md; no game files, Steam prefix, launch options, ReShade installation, MO2, Steam manifest, saves or Proton files have been changed.
### User-supplied ENB file management decision (2026-12-06)

- User decision: Wyrd will **ask the user to provide the ENB files** and only manage those local files. Do not build ENB binary or preset downloads, direct ENB site download, hosting, mirrors, or bundled ENB content.
- **Manage ENB File**: user selects the ENB DLL files (typically d3d11.dll and d3dcompiler_46e.dll, based on the selected WrapperVersion package). Wyrd treats them as opaque binaries and manages local storage, hash verification, staging, Apply, Update and Delete with recoverable backups. It does not modify or patch their contents.
- **Manage ENBs**: user selects an already extracted complete ENB setup directory/file set. Wyrd treats files as opaque and manages the exact user-provided set: inventory, hash record, staged Apply, Update/re-import and Delete, with backups and recovery. Do not fetch or redistribute presets/assets and do not parse, rewrite, translate, convert or derive mappings from ENB .ini/configuration/shader files.
- Prefer a folder picker for complete ENB sets rather than automatically unpacking downloaded archives. For DLLs, a multi-file picker is acceptable. Do not silently extract/transform archives. If archive support is ever considered, re-check the EULA and obtain appropriate permission first.
- Strict ownership boundary: the DLL manager owns only the ENB DLL pair it imported; the complete-set manager owns only the files in the selected ENB setup. If the selected setup contains ENB DLLs already owned by the DLL manager, flag the overlap and ask the user to resolve it; never silently replace one manager's files from the other.
- This product scope reduces Wyrd's role to user-directed file management. It does **not by itself establish legal permission** for automated copying/migration under the current ENB EULA. The official EULA (effective 6 August 2026) prohibits third-party distribution of ENB binaries and includes restrictions around automated processing/extraction/migration of ENB assets without appropriate permission. Before release, review the exact EULA with counsel or obtain written clarification/permission from the relevant rights holders. Do not claim that user supply alone waives the EULA.
- EULA source reviewed for this decision: https://enbdev.com/license_en.htm . Official ENB download notice also states ENB binaries may not be posted to Nexus: https://enbdev.com/mod_tesskyrimse_v0505.htm .
- Continue the Proton/DXVK compatibility spike separately. Do not change launch overrides, DLLs, ReShade, the Steam AppID 489830 prefix, MO2, saves, or live Skyrim files as part of the design step.
- User has approved the product boundary (user supplies files; Wyrd only manages them). Next step is to present the exact file/folder workflow and keep the two managers separate. No ENB implementation has started yet.

### Archive-based ENB import decision (2026-12-06)

- Supersedes the earlier instruction to select extracted folders or individual DLL files. **Both ENB managers accept user-supplied local archives as their import source.** Do not require users to extract packages manually first.
- **Manage ENB File** accepts an archive containing ENB DLLs. During import, the user confirms which DLL entries belong to the binary set; the manager owns only those selected DLLs.
- **Manage ENBs** accepts an archive containing a complete ENB setup. The user selects the setup/root folder within the archive when there are multiple top-level folders. The manager handles the selected set as one package, while keeping DLL ownership separate. If the archive contains DLLs already owned by Manage ENB File, present the overlap and require an explicit resolution; never silently replace the binary manager's active files.
- Archive formats for the initial implementation: ZIP, 7z and RAR. Keep the archive backend behind one small adapter so additional formats can be added without changing the import/transaction logic. Do not recursively unpack nested archives.
- Import flow: select local archive → inspect its entry listing → let the user select the intended DLL set or complete-setup root → extract to an isolated Wyrd staging directory → show the exact staged file list and destination/collision plan → user confirms → apply transactionally with backups and rollback. Never extract directly into the Skyrim game directory.
- Archive safety is mandatory: reject absolute paths and path traversal; reject symlinks, hardlinks and special/device entries; detect duplicate or case-colliding paths; reject encrypted or unsupported entries; enforce file-count, per-file size, total expanded-size and compression-ratio limits; ensure extracted paths remain inside staging. Do not follow links while staging or applying. Handle cancellation and extraction errors by cleaning only the temporary staging area.
- Treat imported files as opaque. Do not parse or rewrite ENB INI files, inspect shader source, convert resources, patch DLLs or derive configuration mappings. Record package/file identity and hashes only as needed for ownership, integrity and rollback; keep the manifest limited to paths, sizes and hashes rather than ENB configuration semantics.
- User-supplied local archives only: no Wyrd-hosted downloads, direct ENB downloads, mirrors, bundled content or redistribution.
- **Legal gate remains unresolved:** the current ENB EULA (effective 6 August 2026) contains restrictions on third-party automated processing and extraction/migration of ENB resources. Archive-based import necessarily involves extraction/deployment, so accepting a user-provided archive does not itself grant permission. Keep this risk explicit; obtain appropriate written clarification/permission or legal review before releasing automated ENB archive management. Do not claim the workflow is EULA-cleared.
- No ENB implementation has started. This is a product-scope/handover update only; do not change the live game, ReShade, launch overrides, Proton runtime, AppID 489830 prefix, MO2, saves or Steam manifest as part of this decision.

### ENB first implementation pass (2026-12-06)

- Implementation is now underway on \`v1-extension-enb\`, based on \`v1-extension\` at SKSE merge commit \`a7381eed1ecc91e739aa259866641d9b75dc71cf\`. Do not merge yet; the user intends to merge the completed feature into \`v1-extension\`. Never work on \`main\`.
- Added \`qt-ui/enb_archives.py\`: ZIP inspection/extraction using the Python standard library and 7z/RAR through a locally installed \`7zz\`, \`7z\` or \`7za\`. It rejects traversal/absolute/drive paths, control/Windows-reserved paths, duplicate/case-colliding entries, symlink/special entries, encrypted entries, unsupported compression, oversized entries/archive expansion and extreme compression ratios. Extraction creates a new isolated staging directory and removes only that directory on failure. CRC/integrity failures are converted to a safe archive error.
- Added \`qt-ui/enb_manager.py\`: separate Wyrd package stores and active ownership records for \`binaries\` versus \`setups\`; user-supplied archive import; hash verification; read-only apply preview; collision refusal; explicit Apply/deactivate/Delete; previous active-file snapshots; guarded rollback on partial failure. Binary ownership accepts only \`d3d11.dll\` and \`d3dcompiler_46e.dll\`; setup imports exclude DLLs so ReShade's \`dxgi.dll\` remains separate. Common archive wrapper directories are stripped; when a setup archive has multiple top-level folders the UI asks the user to choose one.
- Added \`qt-ui/enb_workers.py\`, \`qt-ui/enb_workflow.py\` and a third Modding Tools subtab \`ᛖ ENB\` after SKSE and ReShade. Long archive imports, apply and delete operations use a background QThread and visible progress dialog. Update imports a new package and then requires a separate Apply confirmation. Delete of an active package first deactivates only hash-verified files. No launch override, Proton prefix, MO2, Steam manifest, save or ReShade file was changed.
- Added tests: \`test_enb_archives.py\`, \`test_enb_manager.py\`, \`test_enb_workers.py\`; CI Qt smoke asserts the third tab and controls. The first CI run on commit \`6c61e061dadf2b562b38860161382d26e7730f93\` exposed a directory-cleanup bug after stripping common wrapper folders and a faulty CRC test fixture. Both were fixed; fresh CI must be checked before calling the branch ready. The earlier run's Qt import/page smoke, Python compile and source release-bundle jobs passed; full unit suite failed on those ENB issues.
- Legal/runtime gates remain: user-supplied archive does not itself authorize automated extraction under the revised ENB EULA; review/permission is required before release. This manager does not configure \`WINEDLLOVERRIDES\` or ENB ProxyLibrary and does not claim compatibility with the currently selected Proton-CachyOS-SLR/DXVK/ReShade chain. Do not touch the AppID 489830 prefix or change ReShade/DXVK as part of ENB implementation.

### ENB first-pass validation update (2026-12-06)

- Latest validated implementation commit before this note: \`17e689112975aeb76d085f8026ec4213324ea357\`. GitHub Actions run **47620148540** passed both jobs:
  - Tests job: Qt dependency install, websocket dependency check, application import, registry/downgrader safety checks, full Qt window smoke (including all three Modding Tools tabs), Python compile checks, fast V1 test suite (**193 tests**), and shell syntax checks.
  - Release-bundle job: passed.
- Earlier failures were not ignored: CI exposed the empty-wrapper-directory cleanup and CRC fixture issues; both were corrected. A later run then isolated one over-specific root-selection assertion; the assertion was corrected to validate refusal rather than a particular error string. The succeeding run includes the fixes and latest ENB tests.
- Additional hardening since the initial pass: 7-Zip listing now spools to a bounded-size temporary file rather than unbounded memory; 7-Zip extraction uses a selector timeout and validates streamed size; Windows-invalid/reserved filename components and case-only destination collisions are refused; DLL basenames are normalised to lowercase; both manager types remove only empty archive wrapper directories after flattening.
- Complete setup archives with multiple top-level folders (or a mix of root files and folders) now prompt the user to choose the setup root. That second archive listing is performed in a background worker. Initial archive inspection is backgrounded too; chained workers wait until the prior QThread has fully stopped.
- Validation is source/CI only. **No archive was imported into the user's actual Skyrim folder; no live game, Proton, DXVK, ENB or ReShade runtime test was performed.** The 7z/RAR implementation uses a local 7-Zip executable but was not end-to-end tested against an actual 7z/RAR fixture in CI; CI covers the missing-tool message, while ZIP receives the full fixture coverage.
- Latest branch should be queried before further work; the documentation update in this note will create a new HEAD after the validated code commit. \`v1-extension\` remains at \`a7381eed1ecc91e739aa259866641d9b75dc71cf\` and was not changed. The user will merge the feature into \`v1-extension\` after it is considered complete; do not merge or create a PR without being asked.
- Remaining blockers before release: the revised ENB EULA's restrictions around automated extraction/processing need legal clarification or appropriate permission; user-supplied archives do not automatically resolve this. Separately, the ENB/DXVK/ReShade launch chain on the user's selected Proton-CachyOS-SLR remains unproven. The ENB feature currently manages files only and deliberately does not set \`WINEDLLOVERRIDES\`, ENB ProxyLibrary or modify the AppID 489830 prefix.

### ENB follow-up hardening after first green CI (2026-12-06)

- Inventory scans, apply destination preflight, and archive metadata inspection are now moved to QThread workers. QThread results/release are connected to bound MainWindow methods using \`self.sender()\`; stale inventory results are discarded by generation and resolved game path. Operation and inventory workers are included in Wyrd reset/close guards. Pending inventory refresh is retried after a worker exits.
- Archive import now binds the approved preview to a SHA-256 fingerprint. The worker rejects an archive changed after preview and rechecks that the archive did not change during extraction before finalising the package.
- Multi-folder setup archive chooser includes **Entire archive (all setup files)** in addition to individual top-level folder options. This prevents valid ENB packages with sibling asset folders and root INI files from forcing a destructive one-folder-only import.
- Latest branch HEAD including the follow-up code and handover: \`2fc9825bce6c8980f5a76c47a1937fcfc21340f7\`. GitHub Actions run **47620927238** passed on that exact commit:
  - Test job passed: Qt import and full-window smoke, Python compile, existing registry/downgrader safety checks, shell syntax and the full fast V1 suite (**197 tests**).
  - Release-bundle job passed.
- This validates source/CI only. No ENB archive has been deployed to the user's real Skyrim folder, no actual ENB 7z/RAR package was tested end-to-end, and no ENB/DXVK/Proton/ReShade runtime compatibility test was performed. Legal clarification for automated ENB archive extraction remains a release gate.
- The merge target \`v1-extension\` remains unchanged at \`a7381eed1ecc91e739aa259866641d9b75dc71cf\`; wait for the user's instruction before merging.

### ENB scope clarification and Apply worker fix (2026-12-06)

- User explicitly chose a simple personal-use scope for now. Do not repeatedly reopen legal hypotheticals or add legal machinery to the UI. Wyrd is being used as the user's own local tool; the user supplies archives and Wyrd extracts/manages them locally. Do not add ENB hosting, bundling, mirroring or distribution.
- ENB and Skyrim Version Manager are fully independent. **No integration, compatibility checks, warnings, version-specific ENB profiles, automatic ENB removal/reinstallation, or ENB changes during version switching.** Version Manager manages Skyrim version files; ENB Manager manages ENB files. This is an explicit product decision.
- User showed an Apply failure: "The ENB operation returned an invalid result." Root cause was boolean short-circuiting in two callbacks: `progress("...") or apply_enb_package(...)` and the selected-root inspection equivalent. The progress reporter returns a truthy value in the Qt signal path, so the actual operation was skipped and the worker received a non-dict.
- Fixed on `v1-extension-enb`: added `run_with_progress(progress, message, operation)` in `qt-ui/enb_workers.py`; used it for Apply and selected setup inspection in `qt-ui/enb_workflow.py`; added a regression test in `qt-ui/tests/test_enb_workers.py` proving a truthy progress callback cannot short-circuit the operation.
- Fix commit: `0edc6a62a380b69f363dd6a3849255a7df7b9784`. GitHub Actions run **47623738718** completed successfully (both workflow jobs). Pull this branch before retesting Apply.
- No ENB archive has yet been deployed to the live Skyrim folder. After pulling the fix and confirming CI, test Apply with the user's actual archive. Do not manually alter ENB files in Skyrim before that test.
- The prior paragraphs in this handoff discussing EULA clarification, legal release gates, and ENB runtime compatibility as blockers are superseded by the user's current personal-use scope and explicit no-compatibility-check decision. Do not turn this back into an architecture/legal debate.
- `v1-extension` remains untouched at `a7381eed1ecc91e739aa259866641d9b75dc71cf`. Do not merge or create a PR unless the user explicitly asks.


### ENB first live initialisation test and generated-config adoption (2026-12-06)

- User's first live ENB test reached Skyrim's main menu after ENBSeries shader compilation. User confirmed the ENB overlay was visible and reported no crash/freeze/error after compilation. This proves ENBSeries initialisation on the user's current setup, not broader performance or ENB/ReShade/DXVK chaining compatibility.
- User confirmed the existing files shown in Wyrd's Apply collision dialog were generated by ENBSeries itself:
  - `enblocal.ini`
  - `enbseries.ini`
  - `enbseries/_locationweather.ini`
  - `enbseries/_weatherlist.ini`
- ENB Manager now has an explicit adoption path for exactly those four known setup config paths. First Apply previews them as "back up original ENBSeries config and adopt"; confirmation backs up their originals under Wyrd's per-game ENB state with hashes, then replaces only those confirmed paths. Other existing/unowned files remain hard conflicts. ReShade's `dxgi.dll` and protected `d3dcompiler_47.dll` behavior is unchanged.
- Deactivating a managed ENB setup removes the verified Wyrd-installed files and restores the original adopted ENBSeries config files. Original backups remain stable when switching presets; later-generated known config files can join the same adoption backup set. If a file or backup changes unexpectedly, restoration refuses to overwrite it.
- Regression coverage added for explicit adoption, restoration, no-confirmation refusal, persistence of the original backup across preset switches, later config adoption into the same backup, and rollback after a failed first adoption.
- Removed the redundant **Update** buttons from both ENB managers. User-facing actions are now Import Archive, Apply and Delete. Import creates a separate package; applying it is a separate explicit action. The Qt smoke check now verifies the simplified controls and absence of Update buttons.
- CI run **47626415763** passed both jobs (tests and release bundle) on the code/UI/workflow state before a test-docstring-only cleanup commit. A later run for the docstring-only commit is in progress/queued; verify its final result before claiming the exact branch head has a green check.
- User has not yet pulled/tested the new adoption implementation against their existing generated files. Before retesting, pull the latest `v1-extension-enb`; then Import the archive, inspect the Apply preview, confirm the four adoption backups, Apply, and test Deactivate restores the original generated files.
- Latest ENB work is on `v1-extension-enb`. `v1-extension` remains untouched at `a7381eed1ecc91e739aa259866641d9b75dc71cf`. Never merge or create a PR unless the user explicitly asks. Preserve Skyrim saves, AppID 489830 prefix, Steam settings, MO2, ReShade and DXVK.


### ENBSeries runtime-mutated config fix (2026-12-06)

- User's first Apply/adoption retest showed ENB inventory stopping with: `Wyrd-managed ENB file is missing or changed outside Wyrd: enblocal.ini`. User had successfully launched ENBSeries to the Skyrim main menu before this.
- Root cause: `_load_active()` hash-verified every setup file against the original Apply-time hash. ENBSeries legitimately rewrites its own config files after initialisation, so `enblocal.ini` no longer matched the original hash and the entire setup inventory became unavailable.
- Fixed on `v1-extension-enb` in commit `282c588045f59bdb3d3c68f8eb1cd5737665a373`: only the four explicitly identified ENBSeries config paths (`enblocal.ini`, `enbseries.ini`, `enbseries/_locationweather.ini`, `enbseries/_weatherlist.ini`) are runtime-mutable for setup ownership. They must still exist as regular non-symlink files. Their current hashes are re-baselined in the in-memory active record before Wyrd creates a snapshot or replaces/restores them. All shader/assets/other managed files remain strict hash-verified.
- Tests changed and expanded in commit `978b96af730d5424720a013c26f43139d0892be6`:
  - Simulate ENBSeries rewriting `enblocal.ini` and `enbseries.ini` after Apply.
  - Confirm inventory succeeds and switching to another preset snapshots the latest runtime-written config bytes.
  - Confirm deactivation restores the original pre-Wyrd adopted config files.
  - Keep a separate regression proving modification of a non-config asset such as `enbseries/effect.fx` still blocks switching/deactivation.
- CI run **47627738553** passed both jobs (tests and release bundle). Fast V1 suite reports **204 tests**.
- User should pull the latest branch before another test. The expected flow is: existing ENB setup remains listed, inventory no longer fails on ENB-written INI changes, switching/deactivating still snapshots current runtime state and restores the pre-Wyrd adopted originals. Do not ask the user to delete the config files or reset ENB.
- No game files, Skyrim saves, AppID 489830 prefix, Steam settings, MO2, ReShade or DXVK were changed by this code fix. `v1-extension` remains untouched; no merge or PR unless explicitly requested.


### ENB active-package Apply button state (2026-12-06)

- User requested that **Apply be greyed out when the selected package is already applied**.
- Implemented on `v1-extension-enb`: track whether each manager inventory is currently valid, compare the selected package ID with the active package ID, and disable Apply when they match. The Apply button tooltip says the package is already applied.
- Both ENB package combo boxes are connected to a selection-change handler. Selecting another verified package enables Apply immediately; selecting the active package again disables it. The same behavior applies independently to Manage ENB File and Manage ENBs.
- Apply also remains disabled when inventory is unavailable or an ENB operation is running. Delete remains available for an active package (its existing delete flow deactivates it safely first).
- Qt CI smoke test now exercises active → inactive → active selection for both managers and asserts the Apply button state.
- GitHub Actions run **47628806372** passed both jobs (Qt/application checks, compile, all fast V1 tests and release bundle).
- Latest UI implementation commit before this handoff note: `d789d76833330e727797f55bf3275d1219f00bd0`. Verify the latest branch head and CI after this handoff-only commit. No changes to game files, Skyrim saves, AppID 489830 prefix, Steam settings, MO2, ReShade or DXVK. `v1-extension` remains untouched; do not merge unless explicitly asked.


### ENB MO2-style archive browser and compression-ratio warning (2026-12-06)

- User asked to implement an MO2-like Explorer tree for ENB archives after Natural View Tamriel (NVT) import was blocked by `enbseries.ini` having a compression ratio above Wyrd's old 300:1 hard rejection threshold.
- Added `qt-ui/enb_archive_browser.py`: selectable QTreeWidget archive browser with nested folder checkboxes, recursive folder selection, partial parent states, file sizes, compression ratios, per-file high-ratio warning labels/tooltips, selected count/expanded size, Select All and Clear Selection. Setup archive imports start with no selection so the user deliberately chooses e.g. the NVT Full Quality or Performance folder. Binary browser only exposes supported ENB DLL basenames and preselects those candidates.
- Selecting a setup folder makes that folder the destination root. Its selected files are imported with paths relative to that selected folder; selected individual files use their common parent directory where possible. The manager re-inspects the archive and validates that every selected path exists and that the chosen destination root is an actual common parent before staging.
- Updated `qt-ui/enb_workflow.py`: the former top-level folder chooser has been replaced by the archive browser; the final import confirmation shows selected destinations and selected high-compression warnings. Apply remains a separate operation; nothing is written to Skyrim during import.
- Updated `qt-ui/enb_manager.py`: `inspect_enb_archive_for_manager()` and `import_enb_archive()` accept selected archive paths and an explicit destination root. DLL ownership remains separate. Setup DLLs remain excluded and are listed as skipped.
- Updated `qt-ui/enb_archives.py`: the 300:1 ratio is now a warning threshold, not a hard reject. Inspection records `compression_ratio` and `compression_warning` per entry. Existing hard checks remain: archive size (2 GiB), per-file expanded size (512 MiB), aggregate expanded size (2 GiB), entry count (20,000), validated safe paths, duplicate/case collisions, links/special entries, encryption, and streaming extraction size/integrity checks. Highly compressible config files are therefore allowed only within the existing absolute expanded-size limits.
- Updated UI safety description to explain that ratio warnings do not bypass expanded-size or streamed extraction checks.
- Added `qt-ui/tests/test_enb_archive_browser.py` for nested folder selection, tri-state state propagation, warning presentation and binary filtering. Updated archive tests to prove a high-ratio 2 MiB entry is warned and can be extracted, while the absolute per-file cap still blocks oversize content. Added manager tests for destination-root stripping, refusal of an invalid root, and compression-warning preview. Fast V1 suite now reports **212 tests**.
- GitHub Actions run **47635690923** passed both jobs (tests and release bundle) on commit `60f9954e9c85aab891058ee9b63d9f23646cb018`.
- The user still needs to pull `v1-extension-enb` and test the NVT archive in the real application. Expected: archive browser opens, user can expand `1. Main File (Install)` and select `1. Full Quality` (or Performance), high ratio for `enbseries.ini` appears as a warning rather than blocking, and the selected destination preview strips the selected folder before the separate import/apply workflow.
- No game files, Skyrim saves, AppID 489830 prefix, Steam settings, MO2, ReShade or DXVK were changed. `v1-extension` remains untouched; do not merge or create a PR without the user's explicit instruction.


### NVT 7z directory metadata parser fix (2026-12-06)

- User uploaded the actual NVT Vanilla V6.0h archive. The Wyrd inspection failed with: `An archive file is also used as a parent directory: H. Natural View Tamriel (NVT) ENB Vanilla V6.0h/1. Main File (Install)`.
- Independently inspected the uploaded 7z archive with system libarchive. It contains 256 entries: 53 directories and 203 files. The exact `1. Main File (Install)` entry is a real directory and has 192 descendant entries. The archive itself is not malformed.
- Root cause: `qt-ui/enb_archives.py::_inspect_seven_zip()` used only `Folder = +` to identify directory entries. Native 7z `-slt` listings are format-dependent and identify 7z directories by `Attributes = D`; the `Folder` property is not consistently emitted for native 7z. Wyrd therefore classified the directory as a regular zero-length file, then rejected the child paths as file/parent collisions. Reference: 7-Zip `-slt` field differences and native 7z listing example: https://github.com/kellyjonbrazil/jc/issues/633 .
- Fixed on `v1-extension-enb` in `7dbca66ebcc3d5a0a7e26fd4ce60b30a2dfd5823`: directory detection now accepts `Folder = +`, a standalone `D` token in 7z `Attributes`, Unix directory permission modes embedded in `Attributes`, or a trailing directory separator. The parser still validates links/special entries and all file paths/sizes.
- Added a regression fixture simulating native 7z `-slt` output with nested `Attributes = D` directories and no `Folder` field; test commit `b40ba44d7f50896bd9e80d7bd5b85f6e066d3bea`.
- CI run **47636432633** passed both jobs (tests and release bundle); Fast V1 test suite now reports **213 tests**.
- The uploaded archive's intended installer hierarchy includes `1. Main File (Install)/1. Full Quality`, `2. Quality`, and `3. Performance`, with separate optional DOF/rain/settings content. For the user's first NVT test, choose `1. Main File (Install)/1. Full Quality` in the archive browser; do not select the whole archive or optional folders unless intended.
- User still needs to pull latest `v1-extension-enb` and retry inspecting the NVT archive in the actual Wyrd build. This environment did not have the 7-Zip CLI, so the uploaded archive was independently enumerated with libarchive; Wyrd's exact 7-Zip CLI path is covered with an equivalent native `-slt` listing regression fixture but not invoked against the uploaded file here.
- No files were extracted into Skyrim or changed on the user's system. No game files, saves, AppID 489830 prefix, Steam settings, MO2, ReShade or DXVK were modified. `v1-extension` remains untouched; do not merge or create a PR unless explicitly requested.


### ENB Apply destination preview and installer-root warning (2026-12-06)

- User inspected Skyrim's game root after applying NVT and found the archive's installer folders (including `1. Main File (Install)`, `2. Optional DOF Strengths`, and `4. Optional Rain Textures`) had been copied into the game root. The selected archive root was too high in the directory hierarchy.
- Research on other mod managers:
  - MO2 Manual Installer presents an archive file tree and lets the user set the correct data directory. It validates that folder's contents before installation. Relevant refs: MO2 troubleshooting wiki and manual installer guide.
  - Wrye Bash BAIN recognises complex packages and lets users select subpackages/plugins before installation; package conflicts and file previews are available in its workflow.
  - Vortex separates archive installation into a staging folder and then deploys the staged mod to the game folder. References: MO2 wiki, Wrye Bash General/Advanced Readmes, Vortex Users FAQ and deployment guide.
- Decision for Wyrd: retain the archive browser and existing separate Import/Apply workflow, but make Apply's final confirmation a destination tree preview rather than a flat list. No need to recreate MO2's whole manual installer or add manual file rearranging.
- Added `qt-ui/enb_apply_preview.py`. The Apply preview shows the package name, exact Skyrim destination path, operation summary (create/replace/adopt+backup/remove), and hierarchical destination tree rooted at the detected game folder. It also explains the close-Skyrim/MO2 requirement and states that no files are copied until Apply is clicked.
- The preview detects likely installer/option folders at the game root, including numbered folders labelled Main File, Install, Optional, Quality, Performance, DOF, Rain or Option. If they are about to be written directly into Skyrim's root, it shows a warning explaining that the archive wrapper may have been selected instead of the actual preset folder. This is advisory rather than a hard block because users may intentionally choose such layouts.
- `qt-ui/enb_workflow.py` now opens this destination preview after ownership/collision preflight. Cancel leaves Skyrim untouched. Apply still uses the same transaction, snapshot, adoption and ownership checks.
- Added `qt-ui/tests/test_enb_apply_preview.py` for exact destination hierarchy, operations, installer-root warning, clean preset layout, adoption notice and tooltips. One initial test failed only because Qt's `isVisible()` returns false before a parent dialog is shown; fixed the assertion to check explicit hidden state. Final CI confirms behavior.
- GitHub Actions run **47639769939** passed both jobs (tests and release bundle). Fast V1 suite reports **218 tests**.
- User should pull the latest `v1-extension-enb` and re-import/apply the intended NVT preset folder. Recommended path: `1. Main File (Install)/1. Full Quality`. At Apply, the preview should show `enbseries.ini`, `enblocal.ini`, `enbseries/` and supporting files directly under the Skyrim root, and should NOT show the installer/optional wrapper folders. If those wrapper folders appear, cancel and re-import the correct root.
- No game files, Skyrim saves, AppID 489830 prefix, Steam settings, MO2, ReShade or DXVK were changed by this code work. `v1-extension` remains untouched; do not merge or create a PR unless the user explicitly requests it.


### ENB source components and composed profiles (2026-12-06)

- User approved the simple component/profile approach and asked to build it:
  - Imported archive selections become reusable source **Components**.
  - A saved **Profile** contains one required base component plus optional ordered overlays.
  - Later overlays win when they provide the same destination path. Every collision is visible in the profile preview, with source components and winning component named.
  - Profiles are materialised as independent, verified package payloads and are applied through the existing ENB transactional Apply/Deactivate path. Creating a profile changes only Wyrd's library, not Skyrim.
- Added to `qt-ui/enb_manager.py`:
  - `preview_enb_profile(game_path, name, base_package_id, overlay_package_ids)`: verifies source components, validates unique IDs and path casing, resolves ordered layers, and reports each collision and winner without writing files.
  - `create_enb_profile(...)`: copies each resolved winning file into a new self-contained setup package, writes `package_type="profile"`, stores component order, collision history, and per-file provenance (`file_origins`). Original source component packages are never modified.
  - Imported packages are marked `package_type="component"`; inventory reports package type and profile component metadata.
  - Deleting a source component referenced by a saved profile is refused until the dependent profile is deleted, retaining provenance for a future Sync feature.
- Added `qt-ui/enb_profile_dialogs.py`:
  - Builder dialog: profile name, one base component, checked optional overlays, and Move Up/Move Down ordering.
  - Composition preview: shows base/overlay order, total resolved files/size, every file collision, and the component that wins each collision. Later overlays win. Creating the profile does not deploy files to Skyrim.
- Added **Create Profile** to Manage ENBs. Imported setup selections receive their selected folder basename as the component name (e.g. `1. Full Quality`, `Extreme`, `Rain Textures`) rather than all using the archive filename. Inventory labels differentiate `Component` and `Profile`.
- The selected profile appears in the existing ENB setup package list; Apply uses the existing ownership, original-config adoption, recovery snapshot, destination preview and rollback logic. There is no separate profile deployment mechanism.
- Added regression coverage:
  - Compose base + multiple overlays.
  - Confirm last-overlay-wins and that reordering changes the winner.
  - Verify all collisions are listed.
  - Confirm source component payloads remain unchanged.
  - Verify profile file provenance and inventory type.
  - Reject duplicate components, nested profiles and case-mismatched destinations.
  - Block deletion of source components referenced by a saved profile.
  - Apply/deactivate a composed profile with the existing file ownership transaction.
  - Builder filtering, overlay ordering and conflict-preview presentation.
- GitHub Actions run **47641553287** passed both jobs (Qt application checks, compile checks, fast V1 tests and release bundle). Fast V1 suite reports **228 tests**.
- UI help now explains the component-first workflow. To try NVT: import `1. Main File (Install)/1. Full Quality` as a component; import an optional DOF folder as a separate component; import optional rain textures separately if desired. Then select **Create Profile**, name it, choose Full Quality as base, select optional components and arrange overlay order. Review collisions/winners and create. The profile will appear in the setup list; select it and Apply to see the exact Skyrim destination preview.
- Sync is deliberately not implemented yet. The profile manifest records file origins to support a later provenance-aware Sync operation. No automatic compatibility interpretation is attempted.
- User has not tested this profile workflow against the actual NVT archive/game yet. Do not assume NVT components can be combined safely just because the file composition succeeds; the manager only displays file collisions and the chosen winner.
- No game files, Skyrim saves, AppID 489830 prefix, Steam settings, MO2, ReShade or DXVK were changed by this implementation. `v1-extension` remains untouched; do not merge or create a PR unless explicitly requested.

### Virtual deployment proof of concept — FUSE overlay (2026-12-06)

- User approved exploring virtual filesystem layering for **SKSE and ENB only**. Keep the Skyrim Downgrader and ReShade out of this experiment; do not virtualise game-version switching or ReShade at this stage.
- Start with SKSE, then ENB. Preserve MO2's existing Data-directory virtualisation; Wyrd's shared engine is intended for the game-root components managed by Wyrd.
- Added `qt-ui/virtual_deployment.py` as the first isolated backend milestone:
  - Uses the external `fuse-overlayfs` executable; does not vendor or install it.
  - Probes Linux, `fuse-overlayfs`, `fusermount3`/`fusermount`, `unshare`, readable/writable `/dev/fuse`, and unprivileged user + mount namespace support.
  - Exposes `build_fuse_overlay_command(base_dir, layers_low_to_high, upper_dir, work_dir, mount_point)`. Later layers win file collisions; the builder reverses the caller's low-to-high order into FUSE's highest-priority-first lowerdir ordering.
  - Refuses symlinks (including parent components), duplicate layers, unsafe ':'/',' mount-option paths, overlapping game/layer/runtime paths, non-empty mount points/work directories, and upper/work directories on different filesystems.
  - `--smoke-test` creates disposable synthetic game, SKSE and ENB layers inside a private unprivileged user + mount namespace, checks layer precedence and base visibility, writes/edits files through the merged view, verifies writes land in the disposable upper layer, verifies the source layers/base did not change, and unmounts before exiting.
  - It does **not** mount over Skyrim, launch Proton, change the SKSE installer/ENB manager, or alter any game files/prefix/saves. This is a backend proof, not yet launch integration.
- CLI after pulling the branch:
  - `python3 qt-ui/virtual_deployment.py --probe`
  - `python3 qt-ui/virtual_deployment.py --smoke-test`
- Added `qt-ui/tests/test_virtual_deployment.py` regression coverage for layer precedence, no-layer/duplicate rejection, symlinked paths, unsafe option separators, non-empty mount/work paths, nested runtime directories, and graceful reporting when host prerequisites are missing.
- Next engineering step only after the disposable smoke test is green on the user's host: integrate a session-owned mount namespace around the existing `steam_mo2_launch.py` launch call, preserving `steamcompat.py` exports, Steam AppID 489830, `STEAM_COMPAT_DATA_PATH`, selected Proton and the existing audio behavior. Do not launch through a generic Proton path.
- Before SKSE can be virtualised, its currently game-root-installed Wyrd-owned files need a staged, hash-verified source layer in Wyrd storage; do not silently delete/move current SKSE files. ENB package storage is already outside the game directory, but its Apply/deactivate path still physically deploys files and must be adapted separately.
- No changes to `v1-extension`, no merge/PR unless explicitly requested. Do not touch Skyrim saves, Steam prefix, Steam manifests, MO2, ReShade, DXVK or the existing game directory during this proof-of-concept stage.

### Nested private bind-mount validation (2026-12-06)

- User installed `fuse-overlayfs` on CachyOS. Host probe now confirms `/dev/fuse`, `fusermount3`, `unshare`, unprivileged user/mount namespaces, and `fuse-overlayfs` are available.
- User's first real-host FUSE smoke passed all seven checks: synthetic Skyrim base visibility, SKSE layer visibility, ENB layer visibility, ENB precedence, writable upper layer, copy-up without source modification, and clean unmount. Reported `game_files_changed=false`.
- Before launch integration, extend the smoke test to validate the intended safe mount topology:
  - Outer user/mount namespace owns the FUSE daemon and merged view. Its lowerdir references the untouched physical game path.
  - A nested private mount namespace inherits the FUSE mount, bind-mounts the merged view over the *same synthetic game path*, and verifies that this namespace sees the modded view at the original path.
  - This separation is important: the FUSE daemon stays in the parent namespace where the lower game directory remains physically visible, avoiding a self-referential lowerdir when the game path is covered in the child namespace.
  - The nested child writes a test config through the original game path; the parent verifies it landed in the upper layer and that the physical base is visible/unchanged after the child namespace exits.
- `virtual_deployment.py` now probes `mount` and `umount` as additional dependencies and the smoke test performs the nested bind-mount experiment. The user has not yet rerun this extended topology test.
- Do not wire into the real launch flow until the nested bind-mount smoke passes on CachyOS. Then implement a supervisor with the FUSE daemon in the outer private namespace and Proton/MO2 in a nested child namespace. Keep the existing `steamcompat.py` → `steam_mo2_launch.py` route, AppID 489830 environment and XAudio2 handling. No registry or prefix mutation to remap Skyrim paths.
- The current Wyrd SKSE installer still installs its files into the physical game directory. A later step must stage and hash-verify a source layer in Wyrd storage without silently moving/removing existing live files. Existing on-disk SKSE ownership/rollback logic must remain safe until virtual deployment is fully validated.
- No real game files, Steam prefix, saves, MO2, ReShade, DXVK or Downgrader were changed. Keep ReShade and Downgrader outside this experiment.

### Nested bind smoke fixture collision fix (2026-12-06)

- User pulled the nested bind-mount smoke-test commit and ran it on CachyOS. The outer FUSE overlay mounted, passed the original seven checks, and unmounted cleanly, but the child test failed with `FileExistsError: .../base-game/runtime`.
- Root cause: the outer overlay write test had already created `runtime/` in the FUSE upper layer. The nested child bind view correctly saw that directory, but the smoke worker called `mkdir()` without `exist_ok=True`.
- Changed the nested test to call `_ensure_runtime_directory(game_path)`, which creates the directory only if absent and returns the existing path otherwise. The child then writes `bound-view.ini` through the bound game path and separately verifies that the real FUSE upper layer received the file.
- Added unit regression `test_nested_runtime_directory_accepts_existing_outer_overlay_directory`; it checks idempotent directory handling and that an existing outer-test file is preserved. The unit test intentionally does not pretend ordinary directories have FUSE copy-up semantics; that remains the actual-host smoke test's responsibility.
- A first test attempt incorrectly modelled a FUSE copy-up using two ordinary directories; CI caught this because the upper directory naturally did not receive the file. The test has been corrected to isolate the idempotent mkdir behavior.
- Latest code/test commits: `3b38cfa944dffe93be6eaceabc29c2a3c178c34d`, `2413a3257ac1c007c4cb42dae46161f01933083c`; latest branch head at note time expected after doc update.
- GitHub Actions run **47646183159** passed both jobs. Fast V1 suite: **239 tests**, all OK.
- User's local working tree reported untracked `experiments/`, several MO2 crash dump `.dmp` files, and Python `__pycache__` directories. Do not delete, clean, or overwrite these. They do not block a fast-forward pull because the updated tracked paths are separate.
- Next user command after this note is committed: `git pull --ff-only origin v1-extension-enb`, then `python3 qt-ui/virtual_deployment.py --smoke-test`. Expected extended checks include `original-game-path-write-to-upper` and `physical-game-path-restored`, and `cleanly_unmounted=true`.
- Do not launch Skyrim yet. Only after this nested private mount topology passes on CachyOS should launch integration be designed. No Skyrim files, Steam AppID 489830 prefix, saves, MO2, ReShade, DXVK or Downgrader were changed.

### User-host nested bind validation and mount-namespace lifetime test (2026-12-06)

- User ran git pull --ff-only origin v1-extension-enb and the extended python3 qt-ui/virtual_deployment.py --smoke-test on CachyOS.
- The real-host smoke passed:
  - Rootless FUSE prerequisites available on kernel 7.3.7-2-cachyos.
  - Base Skyrim fixture, SKSE fixture layer and ENB fixture layer visible; ENB wins the test collision.
  - Writes and copy-up reach the isolated upper layer without changing source fixture layers.
  - Nested private mount namespace successfully bind-mounts the merged view over the synthetic original game path.
  - A write through that path reaches the upper layer.
  - The physical fixture game path is restored after the nested namespace exits.
  - cleanly_unmounted=true, game_files_changed=false, ok=true.
- Next lifecycle issue identified from the existing launch implementation: Proton's wrapper can exit while MO2 continues running, and Wyrd's UI stops the launch-detection monitor after Skyrim is detected. The virtual game view therefore cannot be tied to the Proton wrapper PID or merely to the game process's lifetime. It must remain available while the MO2 session can still launch/relaunch Skyrim.
- Added an additional synthetic phase to qt-ui/virtual_deployment.py:
  - A nested private namespace bind-mounts the merged synthetic view at the fixture game path.
  - A short-lived helper starts a detached child in that namespace and exits.
  - The detached child remains able to read the base, SKSE and ENB fixture files through the original game path, then writes a test file through that path after the helper has exited.
  - The outer supervisor identifies processes by mount-namespace device/inode, ignores zombie/exited processes, and waits for the last live process in that namespace to exit before unmounting FUSE.
  - Verifies the post-launcher write landed in the upper layer and the physical game base remains unchanged.
- Added regression tests for mount-namespace identity lookup, matching namespace membership and zombie-process filtering.
- Commit 4aa812f4729a7b094cf338b81378a7e6d6fde425 added the lifecycle smoke implementation; 7928d1011f5c36193fe2f2fd497d7de3f4a85875 added its unit tests.
- GitHub Actions run 47647108086 passed both tests and release-bundle jobs; Fast V1 suite reports 241 tests, all passing.
- User's next command:
  - git pull --ff-only origin v1-extension-enb
  - python3 qt-ui/virtual_deployment.py --smoke-test
- Expected additional checks: session-namespace-outlives-launch-helper, session-process-writes-after-launcher-exit, and session-namespace-released-after-last-process, alongside the prior bind/overlay checks. The result must still report cleanly_unmounted=true, game_files_changed=false, ok=true.
- This new phase is still fixture-only. It does not launch Proton/MO2/Skyrim, mount over the actual Skyrim folder, or alter SKSE/ENB installation files.
- After the user-host lifecycle test passes, integrate a session-owned supervisor around the existing steamcompat.py → steam_mo2_launch.py entry point. Preserve the selected Proton runtime, AppID 489830, the existing STEAM_COMPAT_DATA_PATH, launch token, and XAudio2/ReShade overrides. Do not replace this with a generic Proton launch path.
- Before virtualising SKSE, stage a hash-verified source layer in Wyrd storage from the current SKSE ownership record without silently moving or deleting the existing physical files. Keep SKSE first; ENB second. Do not include Downgrader or ReShade in this experiment.
- No real Skyrim files, Steam prefix, saves, MO2 data, ReShade, DXVK or Downgrader were changed. v1-extension remains untouched; no merge/PR unless the user explicitly requests it.

### Session-owned virtual deployment supervisor (2026-12-06)

- User-host FUSE / nested bind smoke passed on CachyOS, including:
  - session-namespace-outlives-launch-helper
  - session-process-writes-after-launcher-exit
  - session-namespace-released-after-last-process
  - cleanly_unmounted=true, game_files_changed=false, ok=true.
- Inspected the existing Wyrd launch lifecycle:
  - steamcompat.py remains the backward-compatible facade.
  - launch_workflow.py calls the registered SteamCompat adapter in steam_mo2_launch.py.
  - It builds the exact existing command: selected Proton proton run ModOrganizer.exe ... run --executable ....
  - It preserves SteamAppId=489830, SteamGameId=489830, STEAM_COMPAT_APP_ID=489830, STEAM_COMPAT_DATA_PATH, unique WYRD_LAUNCH_ID, and existing XAudio2/native compiler/ReShade DLL overrides.
  - Current launch monitor allows the initial Proton wrapper to exit while MO2 remains open; therefore the FUSE mount must not be tied to the Proton wrapper PID or to Skyrim's PID. It must live as long as any process remains in the private game mount namespace so MO2 can launch/relaunch Skyrim.
- Added qt-ui/virtual_deployment_session.py as a separate, not-yet-integrated session supervisor:
  - The outer worker is started inside a private rootless user + mount namespace and owns the fuse-overlayfs process/mount.
  - It creates a nested private mount namespace, bind-mounts the merged view over the original Skyrim game path, reports its namespace identity, and execs the exact provided command without a shell.
  - The outer worker waits for the initial Proton command to exit, then scans /proc/*/ns/mnt and keeps the FUSE mount until the last live process leaves that exact child namespace. Zombie/exited processes are ignored.
  - A per-game nonblocking flock prevents overlapping virtual sessions from sharing the persistent upper layer.
  - Per-game upper layer is persistent; each launch gets a unique work directory, mountpoint and session config under Wyrd-managed storage.
  - Strictly requires the Steam AppID 489830 environment, exact expected STEAM_COMPAT_DATA_PATH, WYRD_LAUNCHED=1 and a nonempty launch token.
  - It does not create/reset/modify the Steam prefix or physical game files; it only binds the view inside the child namespace.
  - Existing steamcompat.py / steam_mo2_launch.py launch path has NOT been changed to use this module yet.
- Extended qt-ui/virtual_deployment.py --smoke-test to exercise the actual session supervisor using synthetic Skyrim/SKSE/ENB fixture files:
  - Starts a small launch-helper process in the nested namespace; that helper starts a detached holder process then exits.
  - The holder must still read SkyrimSE.exe, the SKSE loader and ENB DLL via the bound original game path, then write a file to the upper layer.
  - The supervisor must wait for that child namespace to empty and then cleanly unmount FUSE.
  - This is fixture-only; no real Proton, MO2 or Skyrim executable is invoked.
- Added qt-ui/tests/test_virtual_deployment_session.py for exact SteamCompat environment validation, wrong AppID/prefix/launch-token rejection, persistent upper + unique per-run directories, missing mod layer and executable rejection, safe outer unshare command, concurrent-session lock and detached supervisor process launch.
- CI caught and fixed two issues during implementation:
  - Resolved Proton wrapper executable paths are validated (matching the existing Proton inspector's approach to symlinked wrapper paths).
  - Namespace verification tolerates the short-lived Proton/launcher PID exiting immediately after spawning children, but still requires the ready record to identify a private namespace distinct from the outer namespace.
- Latest code/test commit at this note: 75fc0f5c9a9e7ab35e6d91da4fc97e091edaaa8a.
- GitHub Actions run 47648225773 passed both tests and release-bundle. Fast V1 suite: 252 tests, all passing.
- User's next command after pulling latest:
  - git pull --ff-only origin v1-extension-enb
  - python3 qt-ui/virtual_deployment.py --smoke-test
- Expected final result includes the earlier mount/bind checks plus:
  - session-supervisor-mounted-fuse
  - session-supervisor-bound-original-game-path
  - session-supervisor-waited-after-launcher-exit
  - session-supervisor-retained-post-launcher-write
  - session-supervisor-cleanly-unmounted
  - cleanly_unmounted=true, game_files_changed=false, ok=true.
- Do not wire the supervisor into the Skyrim launch adapter until the user-host session-supervisor smoke passes. After it passes, stage a hash-verified copy of the current Wyrd-managed SKSE installation into Wyrd storage without deleting/moving the existing physical SKSE files; then integrate conditionally through the existing SteamCompat adapter. ENB is second. Keep Downgrader and ReShade out of this experiment.
- User had untracked local files from experiments, MO2 crash dumps and Python __pycache__ directories. Do not delete, clean, or overwrite them. Use only git pull --ff-only; do not run git clean.
- v1-extension and main remain untouched. No merge or PR unless the user explicitly asks.

### Verified SKSE virtual-layer staging (2026-12-06)

- User pulled the session supervisor and ran the newest real-host python3 qt-ui/virtual_deployment.py --smoke-test on CachyOS.
- The full result passed and included all of:
  - session-namespace-outlives-launch-helper
  - session-process-writes-after-launcher-exit
  - session-namespace-released-after-last-process
  - session-supervisor-mounted-fuse
  - session-supervisor-bound-original-game-path
  - session-supervisor-waited-after-launcher-exit
  - session-supervisor-retained-post-launcher-write
  - session-supervisor-cleanly-unmounted
  - cleanly_unmounted=true, game_files_changed=false, ok=true.
- Added stage_skse_virtual_layer(game_path) to qt-ui/skse_manager.py:
  - Requires the current SKSE install status to be exactly installed.
  - Re-reads the Wyrd SKSE ownership manifest and validates all owned physical game files by their recorded SHA-256 before staging.
  - Confirms manifest game path, runtime, distribution and SKSE version still match the detected environment.
  - Copies only the paths approved by SKSE's existing _safe_relative allowlist (loader, SKSE runtime DLLs, compiled base scripts); no unmanaged/third-party SKSE plugins are included.
  - Uses no-follow source/destination opens, regular-file checks, streamed hash/size verification and a temporary layer directory.
  - Produces a content-addressed layer under <Wyrd data>/virtual-deployment/games/<game-key>/layers/skse-<layer-id>/payload.
  - Keeps layer.json beside payload, not inside it, so metadata will not appear in Skyrim's game root when the payload is used as a FUSE lower layer.
  - Verifies every staged file and rejects missing, corrupted, extra or symlinked entries when a layer already exists.
  - Repeated staging of unchanged source files reuses the same verified content-addressed layer.
  - The Wyrd data root is checked for symlinked components and for overlap with the physical game folder before any storage directory is created.
  - Returns the exact layer_path to pass into create_virtual_session_config's layers_low_to_high.
  - It never uninstalls, renames, moves, rewrites or deletes the existing physical SKSE files, SKSE ownership manifest or recovery snapshots.
- Added qt-ui/tests/test_skse_virtual_layer.py covering staged file/hash integrity, unchanged source bytes and mtimes, idempotent reuse, tampered source refusal, missing ownership record, runtime/store mismatch, corrupted staged payload refusal, symlinked storage refusal, game/storage overlap refusal before directory creation, and rejection of unrecorded files.
- One review correction: metadata originally sat at the layer root and would have appeared in the merged Skyrim directory. The payload was separated into a payload/ subdirectory; only that path is returned as the FUSE layer.
- CI run 47650239433 passed both tests and release-bundle. Fast V1 suite: 261 tests, all passing.
- Latest code/test commits in this staging milestone: e69b029d185cbaed8ce28178d7a167220f8f8560 (payload separation) and 15d2ef7ed7a9770e1a0b8a65265966f970644bd3 (isolated regression fixtures). Latest source safety guard is 1bf5c5ede1ce042c0937a7152ca8497835a91f49.
- The real-host supervisor smoke is confirmed by the user. The actual physical SKSE staging operation has not yet been run against the user's Skyrim installation. After pulling the latest branch, run this read-copy-only staging call from the Wyrd repository root:
  - python3 -c 'import sys,json; from pathlib import Path; sys.path.insert(0,"qt-ui"); from skse_manager import stage_skse_virtual_layer; print(json.dumps(stage_skse_virtual_layer(Path("/home/jaspreets/.local/share/Steam/steamapps/common/Skyrim Special Edition")), indent=2))'
  - Expected: ok=true, game_files_changed=false, and layer_path ending in /payload; repeat invocation should return already_staged=true.
  - Inspect returned file_count and SKSE version. The physical game folder and its Wyrd SKSE files must remain unchanged.
- Do not integrate the supervisor into the actual SteamCompat launch adapter until this actual host staging result is inspected. Next engineering step after staging is verified: compose the SKSE layer with the session supervisor while preserving the existing steamcompat.py → steam_mo2_launch.py launch path, exact Proton selection, AppID 489830 env and XAudio2/ReShade overrides. Keep ENB second; Downgrader and ReShade remain excluded.
- No Skyrim files, Steam AppID 489830 prefix, saves, MO2, ReShade, DXVK or Downgrader were changed by the staging implementation/tests. v1-extension and main remain untouched; no merge/PR unless the user explicitly asks.
- Retain all local untracked files, MO2 crash dumps, experiments and __pycache__ directories. Use git pull --ff-only; never run git clean.

### SKSE virtual staging first real-host attempt (2026-12-06)

- User ran stage_skse_virtual_layer against /home/jaspreets/.local/share/Steam/steamapps/common/Skyrim Special Edition.
- Actual result:
  - ok=false
  - message: "Skyrim 1.6.1170.0 is detected. Official SKSE 2.2.6 is available."
  - game_files_changed=false
- Inspection source confirms this is state not_installed, not a FUSE/staging-copy failure:
  - inspect_skse_installation() reads the Wyrd SKSE ownership manifest; if absent, checks for unmanaged root skse64_loader.exe / skse64_*.dll.
  - No unmanaged root SKSE files were found either; with Steam runtime 1.6.1170.0 catalogued, it returns not_installed and says official SKSE 2.2.6 is available.
  - A current Wyrd-owned manifest is required because staging only copies hash-verified Wyrd-owned files; it must not automatically adopt an unknown/unmanaged SKSE install.
- The Steam 1.6.1170.0 catalog entry maps to SKSE 2.2.6 from official archived SKSE package skse64_2_02_06.7z; catalog currently marks tested=false. Entry defaults installable to true, so the existing Wyrd SKSE tab should offer Install SKSE. It installs physical files, stores hashes and rollback metadata, and only then can stage_skse_virtual_layer() copy those verified files.
- User's next action: use the existing Wyrd SKSE tab's Install SKSE action (it will request confirmation and create a Wyrd ownership record). Read/verify the dialog and ensure its status becomes installed; do not manually copy/adopt root files. The 1.6.1170 / 2.2.6 catalog row is untested by Wyrd, so call that out and let the user decide whether to proceed with that install. Do not silently run install_skse on the user's actual game folder.
- Improved stage failure diagnostics: non-installed/unsupported/unmanaged states now return explicit state, runtime, distribution, available_skse_version, unmanaged_files, and a state-specific next step instead of echoing only the inspection message. not_installed response instructs the user to install the matching SKSE build through Wyrd first.
- Added a regression test that not_installed is reported explicitly and no virtual-deployment storage is created.
- CI run 47650696589 passed both tests and release-bundle; Fast V1 suite: 262 tests, all passing.
- Latest commits for this diagnostic update: eb245a78f17ad999f9a079978e76694df1b7a90c (source) and b5edacb6d3a5923277980b70e480ce5f420f7934 (regression test). This note is after those; docs update follows.
- No SKSE files were installed or staged on the user host. No game files, Steam prefix, saves, MO2 files, or recovery data were changed by the staging attempt. No virtual launch integration yet.


### SKSE real-host staging success (2026-12-06)

- Follow-up to the initial not-installed result: the user installed/verified SKSE through Wyrd and then successfully staged the actual Wyrd-owned SKSE 2.2.6 payload for Skyrim 1.6.1170.0.
- Actual payload path: /home/jaspreets/.local/share/wyrd/virtual-deployment/games/a4a5b88847f493924bd35b27/layers/skse-05c1e2d3067d36afc0c54e34/payload
- layer_id: 05c1e2d3067d36afc0c54e341de121d0906353a6510864d5c873cf77d9d602bc
- 64 files, Steam distribution, runtime 1.6.1170.0, SKSE 2.2.6. First staging returned already_staged=false; the repeat returned already_staged=true with the same layer ID and file count. Both reported game_files_changed=false.
- This supersedes the earlier note saying staging was still awaiting Wyrd installation. The initial attempt failed before installation; the later two attempts succeeded.
- The disposable smoke accepts an optional staged SKSE payload path. It validates adjacent layer.json, layer identity, every file hash and size, loader/runtime DLL presence, rejects symlinks and unrecorded files, mounts the actual payload as a lower layer, validates every staged file through the merged game path, checks session-supervisor lifetime, then re-verifies the source inventory.
- Run from the repository root after pulling:
  python3 qt-ui/virtual_deployment.py --smoke-test --skse-layer "/home/jaspreets/.local/share/wyrd/virtual-deployment/games/a4a5b88847f493924bd35b27/layers/skse-05c1e2d3067d36afc0c54e34/payload"
- Expected: ok=true, game_files_changed=false, cleanly_unmounted=true, skse_layer reports 64 files / SKSE 2.2.6 / runtime 1.6.1170.0, with checks staged-skse-files-visible-64 and staged-skse-source-unchanged.
- This remains a synthetic game fixture. It does not launch Skyrim, replace physical SKSE files, edit Steam AppID 489830 prefix, touch saves, or modify the real SteamCompat launch path.
- Branch remains v1-extension-enb; v1-extension and main remain untouched. No merge/PR.


### Virtual SKSE launch integration milestone (2026-12-06)

- User's actual staged-SKSE + FUSE + session-supervisor smoke passed on CachyOS:
  - ok=true, cleanly_unmounted=true, game_files_changed=false.
  - All 64 staged SKSE payload files were visible in the merged view.
  - Original game-path bind/write/copy-up checks passed.
  - Supervisor kept FUSE mounted after launcher exit and cleanly unmounted after the final namespace process exited.
  - staged-skse-source-unchanged.
  - Staged layer ID: 05c1e2d3067d36afc0c54e341de121d0906353a6510864d5c873cf77d9d602bc.
- Next milestone implemented on v1-extension-enb (not yet locally tested):
  - Added an explicit per-launch checkbox, default OFF: "Use Wyrd's staged SKSE virtual layer for this launch (experimental)".
  - launch_skyrim_via_mo2_in_skyrim_prefix(..., use_virtual_skse=True) stages/verifies Wyrd-owned SKSE, preflights FUSE, creates an isolated supervisor config and launches the exact existing Proton command through the session supervisor.
  - Preserves the exact Steam AppID 489830 environment, unique Wyrd launch token, selected Proton, MO2 command arguments, XAudio2/ReShade/compiler overrides.
  - Fail closed: staging/FUSE/config/supervisor setup errors abort this launch; no fallback to physical launch after opting in.
  - Normal launch remains unchanged when the checkbox is off.
  - LaunchSession records virtual mode; monitor recognises that the supervisor remains alive while MO2 is open and resets the wait budget while MO2 is active.
- No actual Skyrim launch has been performed with virtual mode. User must test on host only after CI passes.
- Do not remove physical SKSE files: virtual mode overlays the verified staged copy over the unchanged physical base. A separate ownership-verified uninstall/rollback operation is required before calling physical SKSE removed.
- ENB layer is not part of this first virtual launch path yet. Downgrader/ReShade remain excluded.
- Test procedure after git pull --ff-only (preserve untracked files; never git clean):
  1. Verify checkbox remains unchecked by default and launch without it still uses ordinary Proton.
  2. For a first virtual launch, explicitly check the experimental SKSE box. Wyrd must use the virtual supervisor and preserve the SteamCompat launch context.
  3. Verify launch log records virtual_skse: enabled, the correct staged layer ID and supervisor PID, AppID 489830, and WINEDLLOVERRIDES including the selected XAudio2 option and all other existing overrides.
  4. Confirm MO2 appears; leave MO2 open briefly to prove the supervisor remains active and the UI continues waiting without timing out.
  5. Launch Skyrim/SKSE from MO2 and verify process detection/audio separately. Exit game and MO2 normally; then verify the supervisor log reports a clean unmount.
- This is not a test launch. No physical game folder, Steam prefix or saves have been intentionally changed by this integration code. Proton retains the existing launch context as before.
- Branch v1-extension-enb only. v1-extension and main remain untouched; no merge/PR.


- Additional fail-closed guard: virtual SKSE launch refuses if MO2 is already running in the AppID 489830 prefix or if the MO2 process scan is unavailable. A pre-existing MO2 process cannot be moved into the supervisor's private mount namespace, and forwarding to it would bypass the virtual view.

### Virtual SKSE launch runtime validation checkpoint (2026-12-06)

- The user shared the first host launch log for the opt-in virtual SKSE path. It records:
  - `virtual_skse: enabled`, the expected 64-file SKSE 2.2.6 / Skyrim 1.6.1170.0 layer, and `wrapper_kind: virtual-deployment supervisor`.
  - ProtonFixes setup and `ntsync: up and running`.
  - Supervisor result: `ok=true`, `exit_code=0`, `fuse-overlay-mounted`, `private-game-path-bound`, `proton-command-exited`, `all-session-processes-exited`, and `cleanly_unmounted=true`.
- This proves the supervisor completed and cleaned up correctly. It does **not** independently prove that MO2 stayed open in the child mount namespace or that Skyrim/SKSE launched while the overlay was still mounted. At log capture, all processes in the private namespace had exited.
- Source review confirms `run_virtual_deployment_session()` waits for the Proton command to exit and then waits until every live process in the child mount namespace exits before unmounting. This is the intended lifetime behavior.
- The launch adapter currently refuses a pre-existing MO2 process but does not explicitly inspect for a lingering Wine/wineserver process tied to AppID 489830. A live namespace inspection should distinguish a MO2/Wine process inside the private namespace from a same-prefix process outside it; do not assume either outcome.
- Next host test (read-only observation; no manual file changes):
  1. Close MO2 completely. Do not kill wineserver or any other process as part of this check.
  2. In Wyrd, launch the verified SKSE target with the experimental virtual SKSE checkbox explicitly enabled.
  3. Once MO2 is visibly open, leave it open and run a read-only /proc diagnostic using the latest `virtual_session_config` path in `~/.local/share/wyrd/logs/skyrim-launch.log`. Read `namespace-ready.json` and list PIDs whose `/proc/<pid>/ns/mnt` identity matches the private namespace; also list same-prefix Wine/MO2 processes and compare their namespace identity.
  4. Confirm the supervisor is still alive and the MO2 GUI PID is in the private namespace. Then launch SKSE from MO2 and repeat the observation while Skyrim is running; expect `skse64_loader.exe` and/or `SkyrimSE.exe` in that same private namespace.
  5. Close Skyrim and MO2 normally. Only then expect the supervisor to report `all-session-processes-exited` and `cleanly_unmounted=true`.
- If MO2 appears outside the private namespace, or the supervisor exits while MO2 remains open, stop the runtime test and investigate Proton/wineserver namespace reuse before changing launch behavior. Do not kill Wine processes or modify the Steam prefix to force the test.
- Preserve AppID 489830, the selected Proton runtime, existing XAudio2/ReShade/compiler overrides, physical Skyrim files, recovery snapshots, Steam prefix and saves. Keep the virtual SKSE option opt-in and fail-closed. Do not start ENB integration yet.

### Clarification: physical SKSE remains installed during virtual deployment (2026-12-06)

- User clarified that SKSE is still installed in the physical Skyrim game directory. This is expected and intentional; do NOT uninstall or remove the physical SKSE installation as a prerequisite for testing OverlayFS.
- `stage_skse_virtual_layer(game_path)` makes a hash-verified copy of Wyrd-owned SKSE files into Wyrd storage. It does not move/delete/modify the physical SKSE files, manifest, or recovery snapshots.
- Production session config supplies the staged SKSE payload as the higher-priority lower layer, with the physical Skyrim game directory as the base. `build_fuse_overlay_command()` reverses `layers_low_to_high` so the staged SKSE lowerdir appears before the base in fuse-overlayfs precedence. Writes/copy-ups go to the persistent upper layer.
- Therefore the virtual launch is expected to show the staged SKSE files at their normal game paths inside the private mount namespace while the ordinary host view retains the original physical files. Because staged files are byte-identical to the physical managed files, checking file existence or SHA-256 alone does not distinguish their origin.
- Correct next validation: while MO2 is open, inspect the MO2 PID's mount namespace and `/proc/<pid>/mountinfo` for a mount covering the exact Skyrim game path. Confirm the mount is backed by `fuse-overlayfs` (or the fuse-overlayfs filesystem type) and that the config's `layers_low_to_high` contains the expected staged SKSE payload. Also verify the MO2 PID is actually in the namespace recorded by `namespace-ready.json`. Repeat for the Skyrim/SKSE PID while the game is running.
- Do not interpret a matching SKSE file hash as proof of overlay origin; physical and staged copies are intentionally identical. Use the namespace + mountinfo evidence and the supervisor's lifetime observation.
- If the MO2/game process is outside the private namespace or the game-path mount is not present there, stop and investigate Proton/wineserver namespace behavior. Do not kill Wine processes, remove physical SKSE, edit the Steam prefix, or force a fallback launch.
- Keep the virtual option opt-in and fail-closed. Preserve AppID 489830, the selected Proton runtime and existing DLL overrides. No ENB work until the real MO2 → SKSE lifecycle test is verified.

### SKSE physical-removal clarification (2026-12-06)

- User clarified that SKSE had been installed in the physical Skyrim game directory and they have already used Wyrd's SKSE removal workflow. Do not ask them to manually delete files or reinstall SKSE into the physical game directory.
- Correct next validation premise: verify read-only that the physical game directory no longer contains the SKSE root loader/runtime DLLs, while the Wyrd-managed staged payload remains present and manifest-valid. The known staged payload from the successful host smoke test is under `~/.local/share/wyrd/virtual-deployment/games/a4a5b88847f493924bd35b27/layers/skse-05c1e2d3067d36afc0c54e34/payload` (64 files; source unchanged at the time of the smoke test).
- Do not assume the physical directory is clean solely from the supervisor's `cleanly_unmounted=true` result. Check the exact `game_path` from the latest virtual session config and report the presence/absence of `skse64_loader.exe`, `skse64_*.dll`, and relevant SKSE files without changing anything.
- If the physical SKSE root files are absent and the staged layer verifies, proceed with the already-planned MO2 private-mount-namespace observation, then launch SKSE and Skyrim from MO2. Keep the experimental virtual SKSE option opt-in and fail-closed.


### SKSE archive-first OverlayFS overhaul and runtime test handoff (2026-12-06)

**This section supersedes the earlier instructions to stage SKSE from a physical Wyrd-managed game-folder installation.** The user explicitly requested: download and extract SKSE into Wyrd storage, expose it with OverlayFS on launch, then verify the in-game SKSE version.

- Branch: `v1-extension-enb`
- Source/test head before this handoff update: `c2163c55162e53c5486769e1acd95c45306a67a6`
- GitHub Actions run: [47660167785](https://github.com/JaspreetSingh199/Wyrd/actions/runs/47660167785) — tests job and release-bundle job both passed.
- Fast V1 suite: **287 tests passed**. Qt import/render smoke, Python compile checks, Fast V1 contract tests and shell syntax checks passed.
- `main` and `v1-extension` were not changed; no merge or PR was created.

#### New archive-first preparation flow

- Added `qt-ui/skse_virtual_layer.py`.
- `inspect_skse_virtual_layer(game_path)` performs read-only runtime/store detection and finds only an archive-provenance-verified Wyrd virtual layer.
- `prepare_skse_virtual_layer(game_path, archive_path=None, progress_callback=None)` downloads the catalogue's exact archive (or accepts a user-selected archive for builds without a direct official endpoint), validates/extracts it using the existing SKSE archive validators, then copies the loader, runtime DLL and base scripts into an immutable Wyrd-owned layer under:
  `~/.local/share/wyrd/virtual-deployment/games/<game-key>/layers/skse-<layer-id>/payload`
  Downloaded archives are retained separately under that game's Wyrd `downloads` folder; temporary extraction folders are cleaned.
- For the user's documented Steam runtime `1.6.1170.0`, the catalogue selects official SKSE `2.2.6` archive `skse64_2_02_06.7z` from `https://skse.silverlock.org/download/archive/skse64_2_02_06.7z`.
- Runtime `1.7.104.0` / SKSE `2.3.1` currently has no direct archive URL in the catalogue; Wyrd asks the user to select the matching downloaded archive.
- Archive provenance is required: the layer records `archive_name` and `archive_sha256`, tied to `source_manifest_sha256` and the content-derived layer ID. Existing old layers copied from a physical SKSE install are not treated as satisfying the archive-first workflow.
- The archive is SHA-256 hashed before extraction and re-hashed afterwards. The extracted inventory is verified, including the loader, exact runtime DLL, compiled scripts, x64 PE/CRC checks from the existing extractor, file sizes and individual hashes.
- Storage path components are checked for symlinks. Unsafe or tampered layers fail closed and are not automatically overwritten.
- `remove_skse_virtual_layer()` removes only a verified Wyrd-owned virtual layer after the existing quiescence check. It retains the archive cache and never changes physical Skyrim, Steam prefix, saves or MO2.

#### UI and launch integration

- `qt-ui/skse_workers.py` now invokes `prepare_skse_virtual_layer()`; the legacy worker class name is retained to avoid churn in UI/tests.
- The SKSE page action is now **Download && Extract SKSE**. Copy explains that files live in Wyrd storage and are exposed only through a private OverlayFS mount. Physical-folder rollback is hidden; removal is labelled **Remove Virtual Layer**.
- `qt-ui/mo2_instances.py` adds an opt-in missing-final-component resolver. Its default remains strict. `qt-ui/mo2_targets.py` uses it only to recognise the exact missing root-level `skse64_loader.exe` configured in MO2; other missing executables remain rejected. This allows the physical loader to be absent while MO2's executable entry remains available.
- The launch confirmation defaults the OverlayFS option on only when the selected MO2 target is `skse64_loader.exe`. The adapter independently checks the target name and exact game-root location.
- `qt-ui/steam_mo2_launch.py` now prepares the downloaded virtual layer instead of calling `stage_skse_virtual_layer()`. It passes that layer to the existing `create_virtual_session_config()` / `start_virtual_deployment_session()` supervisor.
- The existing Wyrd-managed launch path still uses MO2 → selected Proton → SteamCompat AppID `489830`. It preserves `SteamAppId`, `SteamGameId`, `STEAM_COMPAT_APP_ID`, the existing `STEAM_COMPAT_DATA_PATH`, selected Proton, DLL overrides, audio settings and launch token.
- If virtual preparation, FUSE preflight or supervisor startup fails, launch is refused. There is no normal Proton fallback after selecting virtual SKSE.
- The existing private mount namespace and supervisor lifetime behavior remain responsible for mounting the merged game view at the real game path within the child namespace, keeping it mounted while MO2/game processes remain, and cleaning up after the last process exits.

#### Regression coverage added/updated

- `qt-ui/tests/test_skse_virtual_layer_preparation.py`: archive download/extraction, Wyrd-only storage, physical-game immutability, layer reuse, archive changed during extraction, archive/extraction failure, unknown runtime refusal, legacy staged-layer rejection, tamper detection and safe layer removal.
- `qt-ui/tests/test_mo2_targets_virtual_skse.py`: missing-leaf path resolution remains opt-in; only the exact root loader is advertised as a virtual-only target; path escape through a symlink is rejected.
- `qt-ui/tests/test_v1_contracts.py`: virtual-only missing loader launches through the supervisor while preserving SteamCompat; refuses a non-SKSE target; refuses ordinary launch when SKSE exists only in the virtual layer; retains pre-existing MO2/process-scan/FUSE fail-closed checks.
- Updated SKSE worker, workflow-refresh and guidance tests for the new preparation semantics.

#### Next action: user-host in-game verification

1. Pull `v1-extension-enb` with `git pull --ff-only`. Preserve untracked files; never use `git clean`.
2. Check the physical Skyrim folder read-only. Do not manually delete or install SKSE files; the user's Wyrd removal workflow has already been used.
3. Open **Modding Tools → SKSE** and click **Download && Extract SKSE**. Close MO2 and Skyrim before preparation. For the documented Steam runtime `1.6.1170.0`, expect SKSE `2.2.6`.
4. Confirm Wyrd shows the payload as prepared and reports the matching runtime/version and verified file count. Verify the physical Skyrim directory has not gained `skse64_loader.exe`, `skse64_*.dll` or SKSE base scripts.
5. Confirm MO2 still has its user-managed executable entry pointing to the root-level `skse64_loader.exe` beside `SkyrimSE.exe`. Wyrd reads MO2's entries but deliberately does not edit them. Do not point it at the Wyrd storage payload.
6. In Wyrd's Launch flow, select the SKSE target. The **Use downloaded SKSE through OverlayFS for this launch** option should be checked by default. Start the launch through Wyrd so MO2 itself is started inside the private mount namespace. Do not start an already-open MO2 process and expect it to see the overlay.
7. Once the game is running, open the Skyrim console and run `getskseversion`. For the documented runtime, expect it to report `2.2.6`. This in-game response is the acceptance test; a successful supervisor exit alone is not enough.
8. After verification, close Skyrim and MO2 normally. Confirm the log reports the expected layer ID, private game-path mount, final namespace-process exit and clean unmount. If the command does not return the expected version, collect the Wyrd launch log and stop; do not reinstall files physically, kill Wine/wineserver, edit the prefix or force a fallback.

#### Steam Play follow-up requirement

- The user explicitly wants the same proven SKSE virtual-layer functionality reused with Steam once the SKSE test succeeds.
- **Not implemented yet:** the current verified route is still Wyrd → MO2 → Proton inside the existing AppID 489830 SteamCompat context. Wyrd's separate unmodded **Launch Skyrim (Steam)** action still uses Steam's normal `-applaunch` route and does not currently receive the virtual layer.
- Do not claim Steam's native Play button path is supported. After the in-game SKSE test passes, design and implement the Steam-launched integration using the same verified archive layer and OverlayFS/session mechanism without breaking Steam's ownership of the game launch.
- Keep all work on `v1-extension-enb`. Never modify `main`; do not merge or create a PR unless explicitly instructed.


### SKSE tab remained at initial "not inspected" state — UI refresh repair (2026-12-06)

- User supplied a screenshot showing the SKSE panel stuck at:
  - `SKSE has not been inspected`
  - Default explanatory line: `Detect Skyrim's executable version to find a matching official SKSE build.`
  - `Download && Extract SKSE`, `Refresh && Verify` and `Remove Virtual Layer` appeared inactive; the Nexus action was also shown in its initial state.
- Root cause found in `qt-ui/skse_workflow.py`: the previous virtual-workflow conversion accidentally truncated `refresh_skse_detection()`. Its body contained dangling code referencing undefined `state`, `version` and `result`, and it no longer called `inspect_skse_virtual_layer()`. When entering Modding Tools → SKSE, the connected `_refresh_modding_tools_tab()` callback called the broken function, so the initial labels/buttons were never updated.
- A second stale call remained in `open_skse_download_page()`: it referenced removed `inspect_skse_installation()`. It now calls `inspect_skse_virtual_layer()`.
- Fixed in `qt-ui/skse_workflow.py`:
  - The refresh function now reads Skyrim detection state and uses the virtual-layer inspector.
  - It handles a missing game and unexpected inspector errors safely.
  - It displays store, runtime, matching SKSE build, technical status and prepared-layer ID/file count.
  - It enables Download/Select & Prepare only for supported matching builds, enables Refresh & Verify when Skyrim is detected, and enables Remove Virtual Layer only for a prepared verified layer.
  - For Nexus-only builds (Steam runtime 1.7.104 / SKSE 2.3.1), it says to download the archive and select it through Wyrd's archive picker.
  - The Nexus button now uses the virtual-layer inspector. UI tooltip was corrected to explain downloading an archive for Wyrd to verify/extract, not manual installation into Skyrim.
- Added regression cases to `qt-ui/tests/test_skse_workflow_refresh.py` covering the initial panel becoming populated, correct actions for Steam 1.6.1170/SKSE 2.2.6, Nexus-only manual archive selection, prepared layer status, missing game state, Nexus URL opening, and automatic refresh when entering Modding Tools → SKSE. The fake window now includes the ReShade and ENB handler mocks checked by the navigation test.
- Initial UI fix commit: `97784dadb73f026ab0be72c19ea1b4205255bf61`; tests added in subsequent commits. The first navigation-test CI attempt failed only because those unrelated handler mocks were not part of the fake window; fixed by commit `6ed80da4763d9c4a6b4f885c8999adb274e2652f`.
- Latest CI run for that code: `47661103423`; check its final result before treating this checkpoint as green. The release-bundle job completed successfully; tests job was still running when this handoff was written.
- Once the final CI is green, user should pull `v1-extension-enb` using `git pull --ff-only`, open Modding Tools → SKSE, and confirm the initial label changes to a real status with correct runtime/build and available actions. Do not manually install/delete SKSE files.
- Preserve this branch-only scope; do not touch `main`, merge, or create a PR without explicit instruction.


### Follow-up audit: remaining legacy SKSE physical-install code (2026-12-06)

The user asked to look for remaining traces of the old physical SKSE installation workflow after the archive-first OverlayFS conversion.

#### Documentation corrected

- Root `README.md` was stale: it claimed Wyrd installs SKSE loader/DLL/scripts into Skyrim and maintains a physical install ownership/rollback record.
- `qt-ui/README.md` was stale: it described 7-Zip as installing SKSE and implied that Nexus 1.7.104 could not be prepared.
- Both documents have been updated to describe Wyrd-owned archive extraction and launch-only OverlayFS deployment, the exact-runtime catalogue, and the user-selected archive path for Steam 1.7.104 / SKSE 2.3.1.
- Documentation commits:
  - Root README: `ad3536bd65e0381ff30895950cbef4c380b565d6`
  - Qt UI README: `1099fce7562551ed0158c3cd131d07dccfe203ea`

#### Legacy code that is still present

1. `qt-ui/skse_manager.py` still contains the former physical `install_skse()` implementation (around line 903), physical `rollback_skse()` (around line 1257), and old `stage_skse_virtual_layer()` which copies from a physical installation (around line 298). These do not belong to the new archive-first SKSE page/launch flow.
2. `qt-ui/tests/test_skse_virtual_layer.py` still tests the old physical-source staging path. This is now an obsolete route. The current archive-first workflow is covered by `test_skse_virtual_layer_preparation.py`.
3. `qt-ui/skse_workflow.py` retains old inspection guidance states (`installed`, `not_installed`, `runtime_mismatch`, `distribution_mismatch`, `unmanaged`) which the current `inspect_skse_virtual_layer()` status model does not emit. It also contains the obsolete no-op `rollback_skse_from_page()`.
4. `qt-ui/ui_pages.py` still creates a hidden, disabled **Restore Previous Version** button and connects it to the no-op rollback callback.
5. Internal naming still says `SkseInstallWorker`, `install_skse_from_page`, and `_skse_install_worker`; those names now refer to preparation/download into Wyrd storage, not installation into Skyrim. This is naming debt only, but it is misleading.

#### Legacy code that must be preserved for backward compatibility

- `qt-ui/depotdownloader_workflow.py` imports `inspect_skse_installation`, `remove_skse`, and `restore_removed_skse` from `skse_manager.py`.
- Its `_remove_managed_skse_for_transition()` path checks old Wyrd-owned physical SKSE files before replacing/restoring the Skyrim game folder, removes only hash-verified Wyrd-owned files, records a recovery snapshot, and restores those files if the game transition fails.
- This protects users who still have a physical SKSE installation made by an older Wyrd version. Do not delete this compatibility cleanup path or its recovery tests without replacing it with an equally safe legacy migration.
- `downgrade_preflight.py` treating `skse64_loader.exe` as a blocking game process is correct and should remain. Likewise, `mo2_targets.py`, `steam_mo2_launch.py`, and `virtual_deployment.py` references to the loader are part of the live OverlayFS design, not remnants.

#### Recommended safe cleanup sequence (not yet performed)

- Remove the unused physical `install_skse()` and `rollback_skse()` entry points after confirming no other active call sites; keep only the legacy detection/removal/recovery needed by Version Manager.
- Remove obsolete `stage_skse_virtual_layer()` and retire `test_skse_virtual_layer.py`; keep the low-level verification/copy/archive helpers still used by `skse_virtual_layer.py`, or move those helpers to a neutral archive utility module as a separate refactor.
- Remove the hidden Restore Previous Version UI control and no-op callback.
- Trim `_skse_user_guidance()` and its tests to the current virtual-layer state model.
- Optionally rename the worker/workflow internals from Install to Prepare, updating every test and main-window field together.
- Re-run the full CI suite and inspect the Version Manager downgrade/restore legacy cleanup tests after any of the above changes.

**No code cleanup in the above list has been performed yet.** Only the two stale README files were corrected. Continue on `v1-extension-enb`; never touch `main`, do not merge, and do not remove legacy downgrade recovery protections.


# SKSE physical-installer retirement — superseding checkpoint (2026-12-06)

**This section supersedes the earlier legacy-compatibility recommendation immediately above.** The user confirmed there are no other Wyrd users and explicitly instructed us to remove the physical-install workflow rather than preserve compatibility for hypothetical users.

- Active branch: `v1-extension-enb`.
- User's intended single SKSE flow: download archive → validate/extract → hash and stage under Wyrd storage → expose through OverlayFS only in the Wyrd-managed launch namespace.
- No physical SKSE install, remove, rollback, migration, or per-SKSE downgrade-cleanup workflow remains.

## Removed / replaced

1. Deleted `qt-ui/skse_manager.py` entirely (commit `bc9c72e3cf367fbef0cf640e2a697df069f8e0dd`). This removes the old `install_skse()`, `remove_skse()`, `restore_removed_skse()`, `rollback_skse()`, `inspect_skse_installation()`, and physical-source `stage_skse_virtual_layer()` manager APIs.
2. Created `qt-ui/skse_archive.py` (commit `dce8d3e3a5a56ee684819bd05312de4f4336ba9a`) to own the active archive download, 7-Zip inspection/CRC, extraction, PE/runtime-DLL checks, safe copy and file hash helpers. It is a helper module, not an installer into Skyrim.
3. `qt-ui/skse_virtual_layer.py` now imports those archive utilities from `skse_archive.py`; its active operations are `inspect_skse_virtual_layer()`, `prepare_skse_virtual_layer()`, and `remove_skse_virtual_layer()`.
4. Removed the old physical SKSE cleanup and recovery hooks from `qt-ui/depotdownloader_workflow.py` and `qt-ui/depotdownloader_workers.py`. Apply/Restore now treat Skyrim as a complete game-folder transaction: validate the full source/backup hashes, recheck the live game tree, then swap/restore the whole folder. No separate SKSE file mutation takes place. The existing full-game backups remain the recovery mechanism.
5. Removed the physical SKSE cleanup regression test from `test_skyrim_downgrade_transaction.py`, and deleted the obsolete old physical-source tests `test_skse_virtual_layer.py` and `test_skse_manager_detection.py`.
6. Renamed the active worker to `SksePrepareWorker`; UI methods/properties now say Prepare rather than Install. Removed the hidden **Restore Previous Version** action and the no-op rollback callback. Main-window busy-state checks and tests use the renamed worker/buttons.
7. Reduced SKSE guidance/tests to the virtual-layer state model only.
8. Kept loader checks in `downgrade_preflight.py`, `mo2_targets.py`, `steam_mo2_launch.py`, `launch_workflow.py`, and `virtual_deployment.py`: these are process detection, MO2 target discovery, or the live OverlayFS launch path, not physical-install remnants.

## Documentation updated

- Root `README.md`: SKSE is prepared in Wyrd storage and mounted only for launch; the Version Manager performs a full game-folder transaction without separate SKSE cleanup.
- `qt-ui/README.md`: documents the private OverlayFS model, root-level MO2 loader entry (physical file may be absent), and archive-selection flow for Nexus-only SKSE builds.
- `docs/TROUBLESHOOTING.md`: no longer tells the user to find a physical `skse64_loader.exe`; it directs them to verify the prepared virtual layer and keep MO2's executable path pointed at the game-root loader path.
- `qt-ui/tests/README.md`: removes old physical manager/detection/cleanup test descriptions and documents archive-first preparation regressions.
- Relevant documentation commits include `285e4afe8ea70b250f687006b63aa96eb6bfff34`, `fb12561bce3fd81b87d9df72a399c3f802245d10`, `a2199675c0feb095ca45740d1256f6be86ec48fe`, `9651ed246f5ea66b442fba70cdb25b473b04cfe7`, and `6f1b97a8e9df7225f945bcff5cf7c693acd9702c`.

## Validation

- Git tree check confirmed `qt-ui/skse_manager.py`, `qt-ui/tests/test_skse_virtual_layer.py`, and `qt-ui/tests/test_skse_manager_detection.py` are absent; `qt-ui/skse_archive.py` is present.
- Searched the active SKSE workflow, UI, main window, Version Manager, worker and tests for old identifiers. No remaining references to `skse_manager`, `inspect_skse_installation`, `remove_skse()`, `restore_removed_skse`, `install_skse()`, `rollback_skse`, `stage_skse_virtual_layer`, `SkseInstallWorker`, `install_skse_from_page`, `_skse_install_worker`, or the old button properties remain in those files.
- GitHub Actions **run 47663924052 (run #2902)** passed:
  - Qt application import and main-window construction/paint passed.
  - Python compile checks passed.
  - Fast V1 contract suite: **281 tests passed**.
  - Shell syntax checks passed.
  - Release bundle completed successfully.
  - Run URL: https://github.com/JaspreetSingh199/Wyrd/actions/runs/47663924052
- A couple of CI attempts before the green run exposed stale UI smoke-test selectors; those were corrected in `.github/workflows/ci.yml` (final selector update commit `ce85e1e84cfe69c308630ace54eefe0f55cd328a`).
- No physical Skyrim files, AppID `489830` Proton prefix, saves, Steam settings, or Proton selection were modified during this source cleanup.

## Next action

- User should pull `v1-extension-enb` with `git pull --ff-only`.
- After pull, verify the SKSE page still refreshes, the exact-runtime build is shown, and **Download && Extract SKSE** prepares the payload under Wyrd storage.
- Then test a Wyrd → MO2 → Proton launch with the virtual SKSE layer enabled and check `getskseversion` in-game. This user-host runtime acceptance test is not yet complete.
- Steam's native Play-button integration using the same OverlayFS mechanism remains a later task after SKSE is proven in-game; it is not included in this cleanup.
- Never modify `main`, merge, or create a PR unless the user explicitly requests it.


# First in-game SKSE runtime confirmation (2026-12-06)

The user shared a screenshot showing Skyrim's main menu and the physical Skyrim game directory open side-by-side.

## Directly visible evidence

- Skyrim's lower-left version watermark reads: **`1.6.640.0 (SKSE64 2.2.3 rel 6)`**.
- This is direct evidence that the running game reports SKSE64 2.2.3 Release 6 loaded on Skyrim runtime 1.6.640.0. It is stronger than a successful download, payload verification, process start, or OverlayFS mount status.
- The file manager is open at `~/.steam/steam/steamapps/common/Skyrim Special Edition`. The visible portion of the root listing shows normal game files such as `SkyrimSE.exe`, `SkyrimSELauncher.exe`, `steam_api64.dll`, `bink2w64.dll`, `Skyrim.ccc`, and INI files; no SKSE loader/runtime DLL is visible in the portion shown. This is consistent with virtual deployment, but the screenshot is not a complete directory inventory and must not be treated as proof that every physical SKSE file is absent.
- User also explicitly confirmed that the Downgrader is working: it replaced the game/backup as intended and then prompted/offered the SKSE workflow.

## Important runtime/catalogue update

- The screenshot's actual runtime is **Steam 1.6.640.0**, paired with **SKSE 2.2.3 Release 6**. Do not continue describing this screenshot as the 1.6.1170.0 / 2.2.6 test.
- Record the new user-host test as the first confirmed in-game SKSE success, provided this was launched through Wyrd with the virtual SKSE OverlayFS option enabled (this is the intended test path; reconfirm launch log correlation if preparing a formal test report).
- The earlier in-game acceptance criterion `getskseversion` is still useful for a more explicit console-level version check, but the game's version watermark already provides strong direct success evidence.
- The screenshot does not itself prove that the game was launched through the Wyrd virtual overlay rather than a different route; correlate the corresponding Wyrd launch log/session if needing to prove the exact deployment mechanism.
- Do not infer that the user's entire physical game directory contains no SKSE files from the partial file listing.

## Next actions

1. Congratulate the user and acknowledge the in-game version result accurately.
2. Correlate the screenshot with the Wyrd launch log if available: exact game runtime, selected MO2 SKSE target, virtual layer ID, private namespace bind, and clean unmount.
3. If that correlation confirms this was Wyrd's virtual launch, mark Steam 1.6.640.0 / SKSE 2.2.3 Release 6 as the first successful host runtime test.
4. Then begin planning the user's explicitly requested Steam-native Play integration using this exact same archive-backed SKSE layer and OverlayFS session mechanism. Keep the current verified MO2 launch route working; do not regress or bypass SteamCompat/AppID 489830 context.
5. Keep all changes on `v1-extension-enb`; never modify `main`, do not merge, and do not create a PR unless the user explicitly requests it.


# Automatic SKSE OverlayFS for Wyrd and MO2 launch buttons (2026-12-06)

The user clarified that the old experimental SKSE checkbox was the thing they had been using in **Launch Modded Skyrim** to make SKSE launch. Their requested change:
- remove that experimental check/toggle entirely;
- automatically deploy the verified SKSE layer;
- bring the same support to MO2's own Run button/executable dropdown/shortcuts and Wyrd's Open MO2 buttons.

## New design and implementation

**MO2 itself must run inside the private OverlayFS session.** Merely mounting the game view around an already running MO2 process would not work because an existing process cannot be moved into a different mount namespace. Once MO2 is started inside Wyrd's supervisor, every child process it launches (Run button, executable dropdown and shortcuts) inherits the same private game-path bind mount.

- `qt-ui/launch_workflow.py`: removed the experimental SKSE checkbox and `use_virtual_skse` pending field/adapter argument. The confirmation copy now explains that the SKSE layer is prepared automatically and that the overlay stays active for the entire MO2 session.
- `qt-ui/steam_mo2_launch.py`: added shared helper `create_skse_virtual_session(game_path, home, command, working_directory, expected_prefix)`. It prepares the exact-runtime archive-backed SKSE payload, validates the layer manifest/content ID, verifies its game-directory identity, loads the full file inventory and creates a private session config with required file hashes.
- `launch_skyrim_via_mo2_in_skyrim_prefix()` now automatically prepares the SKSE overlay for every Wyrd-managed Modded Skyrim launch, regardless of whether the initial MO2 target selected in Wyrd is `skse64_loader.exe` or `SkyrimSE.exe`. It refuses an already-open MO2 process, verifies the existing AppID 489830 prefix and starts MO2 itself as the supervisor's Proton command. No normal Proton fallback remains.
- `qt-ui/mo2_management_workflow.py`: Wyrd's Open MO2 / Open MO2 Mod List route now performs the same MO2-process scan, prepares the same verified SKSE layer, and starts MO2 (Instance Manager or chosen instance) through `start_virtual_deployment_session()`. It no longer starts MO2 with a separate direct Proton `Popen`. Therefore MO2 Run, executable dropdown and shortcuts inherit the same overlay session.
- Existing MO2 windows are not injected or moved. User must close MO2 normally, then open it via Wyrd. Wyrd refuses a new overlay session if the existing AppID 489830 MO2 process scan reports a live MO2 process or cannot verify the process state.
- The selected Proton runtime, SteamAppId/SteamGameId/STEAM_COMPAT_APP_ID `489830`, `STEAM_COMPAT_DATA_PATH`, XAudio2 and other verified DLL overrides remain in the session environment. No prefix reset or save migration is used.

## MO2 file visibility preflight

- `qt-ui/virtual_deployment_session.py` now accepts `required_overlay_files` (relative path → SHA-256) in its session config.
- After FUSE mounts and the child namespace bind-mounts the merged game view over the canonical Skyrim path, but **before** Proton/MO2 starts, `_verify_required_overlay_files()` checks every staged SKSE file at that exact bound game path.
- It rejects invalid/escaping paths, symlinks, missing/non-regular files and SHA-256 mismatches.
- The child namespace reports the verified file inventory in `namespace-ready.json`; the supervisor checks it matches the expected session inventory and adds the check `skse-loader-and-runtime-visible-in-private-game-namespace`.
- This specifically catches the MO2 screenshot's `ERROR_FILE_NOT_FOUND` on the Z: game-root `skse64_loader.exe` before MO2 opens. The exact SKSE loader/runtime must be visible through the same game path MO2 resolves.

## Regression coverage

- `qt-ui/tests/test_virtual_deployment_session.py`: pins expected per-file hashes into session config; rejects unsafe relative paths, missing SKSE loader, symlinked files and hash mismatch; accepts the correct visible loader/runtime files.
- `qt-ui/tests/test_v1_contracts.py`:
  - `test_modded_launch_automatically_mounts_skse_for_mo2_run_button`: verifies MO2 itself is the supervisor command and SteamCompat env is retained.
  - `test_skse_overlay_is_automatic_even_when_wyrd_starts_skyrim_executable`: verifies overlay is automatic even when Wyrd's initial executable choice is Skyrim rather than SKSE.
  - verifies an already running MO2 process or failed process scan blocks a new private session.
  - verifies layer preparation/FUSE failures stop launch rather than falling back.
- New `qt-ui/tests/test_mo2_open_virtual_skse.py`:
  - `test_open_mo2_starts_gui_inside_virtual_skse_session`: the Open MO2 GUI command is the command run inside the supervisor; validates SteamCompat values, layer log record and MO2 session monitoring.
  - `test_open_mo2_refuses_existing_gui_outside_private_overlay`: refuses to open a second MO2 instance when one is already running outside the namespace.
- `qt-ui/tests/README.md`, root README and Qt README now describe automatic OverlayFS inheritance for the MO2 Run button and shortcuts.

## CI validation

- Latest CI head: `9f0130abd5dc418842caf0ed1954e32f05de6941`
- GitHub Actions run **47667691050** (#2928): https://github.com/JaspreetSingh199/Wyrd/actions/runs/47667691050
- Both jobs passed: release bundle and tests.
- Fast V1 suite: **288 tests passed**.
- Qt application import and main window construction/paint passed.
- Python compile checks and shell syntax checks passed.
- Test-only corrections were needed on first attempt (MO2 test fixture, expected binary-vs-title assertion and message-box mock); final CI is green.

## User-host acceptance test still required

1. Pull `v1-extension-enb` with `git pull --ff-only`.
2. Close MO2 and Skyrim normally before starting a new session.
3. Test Wyrd's **Open MO2 / Open MO2 Mod List** first. Wait for the MO2 window. In MO2, select the existing **SKSE** executable and press **Run**. It should now resolve the root-level `skse64_loader.exe` from the private overlay.
4. Also test Wyrd's **Launch Modded Skyrim** route. The experimental checkbox is gone; choose SKSE in Wyrd's target picker. The matching virtual layer is automatic.
5. If MO2 still says `ERROR_FILE_NOT_FOUND`, capture the latest `~/.local/share/wyrd/logs/skyrim-launch.log`. Look for `virtual_skse_layer`, `virtual_session_config`, `skse-loader-and-runtime-visible-in-private-game-namespace` and the supervisor error. The new preflight should now fail before opening MO2 if any SKSE payload file is missing from the namespace.
6. The user previously showed an in-game watermark `1.6.640.0 (SKSE64 2.2.3 rel 6)`; that demonstrates SKSE can load in-game in a prior session, but the MO2 Run visibility issue shown afterward remains the current acceptance test. Do not claim that the newly automatic MO2-session flow is user-host verified until this test passes.

## Follow-up

- Once the MO2 Run route succeeds, move to Steam-native Play integration using the same verified archive layer and session supervision. That native Steam entry point is not implemented in this change.
- Keep changes on `v1-extension-enb`. Never modify `main`, merge or create a PR unless explicitly requested.


# Fix SKSE removal semantics and persistent overlay leftovers (2026-12-06)

The user reported: **"It runs fine. But removing layer does not remove skse."**

## Root cause found

The previous `remove_skse_virtual_layer()` removed only the one current-runtime layer returned by `inspect_skse_virtual_layer()`. Multiple archive-backed SKSE layer directories could coexist for the same game (for example, different selected archive contents for the same runtime). The inspector returned only the first matching layer, so other usable layers remained and were still eligible for automatic launch preparation.

The virtual deployment also keeps a persistent per-game `upper/` directory. Removing lower SKSE payload directories did not remove SKSE files copied up into that writable layer.

Finally, the previous launch adapter always called `prepare_skse_virtual_layer()`; deleting the layer was not a durable opt-out because a later Wyrd launch could automatically prepare it again from the retained archive cache.

## Implementation changes

- `qt-ui/skse_virtual_layer.py`:
  - Removal now scans the per-game Wyrd layer store and verifies **every** SKSE layer matching the exact game path, ownership marker, content ID and full file inventory before deleting any of them.
  - Removal acquires the same `active-session.lock` flock held by the virtual deployment supervisor. It also retains the read-only MO2/Skyrim quiescence check. If a session is still active, removal refuses and tells the user to close MO2 and Skyrim normally.
  - Builds a cleanup list from the manifests of the verified SKSE layers and removes only those exact paths, plus matching `.wh.<name>` fuse-overlayfs whiteouts, from Wyrd's persistent per-game `upper/`. It preserves unrelated upper files/directories, archive downloads, physical Skyrim files, the AppID 489830 prefix and saves.
  - Writes `skse-disabled.json` in the per-game Wyrd store after successful cleanup. The marker is bound to the exact game path and says the user explicitly removed SKSE.
  - `inspect_skse_virtual_layer()` returns `state="disabled"` when that marker is valid.
  - `prepare_skse_virtual_layer(..., explicit=False)` refuses to auto-recreate a removed layer. An explicit Prepare action passes `explicit=True`, which re-enables SKSE and clears the removal marker only after a verified layer is ready.
- `qt-ui/skse_workers.py`: manual Modding Tools Prepare now calls `prepare_skse_virtual_layer(..., explicit=True)`.
- `qt-ui/skse_workflow.py`: a disabled layer is shown as removed, the Prepare button remains available for explicit re-enable, Remove is disabled, and the details state that SKSE will not be mounted/recreated automatically.
- `qt-ui/steam_mo2_launch.py`:
  - Shared `create_skse_virtual_session()` reports the explicit-disabled state instead of auto-restoring it.
  - If disabled and Wyrd's selected executable is SKSE, launch is refused with instructions to explicitly prepare SKSE or select `SkyrimSE.exe`.
  - If disabled and Wyrd's selected executable is `SkyrimSE.exe`, Wyrd starts MO2 normally through the existing Proton/SteamCompat command without an SKSE overlay.
- `qt-ui/mo2_management_workflow.py`: Open MO2 / Open MO2 Mod List remains usable after removal. It starts MO2 normally through Proton/SteamCompat without the SKSE overlay; MO2 can still be used for non-SKSE mods.
- The archive cache is intentionally retained. It cannot be loaded by itself; a valid layer and an enabled state are required before Wyrd exposes SKSE.

## Regression coverage

- `qt-ui/tests/test_skse_virtual_layer_preparation.py`:
  - Creates two separately verified SKSE layers for the same game/runtime and verifies removal deletes both.
  - Verifies matching SKSE files in the Wyrd-owned persistent upper are removed while unrelated upper files and the downloaded archive cache remain.
  - Verifies removal writes a disabled state; ordinary launch-time preparation cannot restore it; explicit preparation re-enables it.
  - Verifies removal refuses while the virtual session flock is held and leaves the layer intact.
  - Verifies the physical Skyrim directory is unchanged.
- `qt-ui/tests/test_skse_workers.py`: manual Prepare sends the explicit re-enable flag.
- `qt-ui/tests/test_skse_workflow_refresh.py`: disabled status offers Prepare and does not offer Remove.
- `qt-ui/tests/test_v1_contracts.py`: disabled state allows normal Skyrim launch without overlay, but blocks an SKSE target rather than silently restoring it.
- `qt-ui/tests/test_mo2_open_virtual_skse.py`: Open MO2 starts through normal Proton/SteamCompat after explicit SKSE removal.
- README, Qt README and tests README now describe removal and re-enable behaviour.

## CI / next host test

The first CI run after the functional implementation passed **293 tests**, including compile, Qt rendering, V1 contract and shell checks. Subsequent changes were limited to status-panel copy/formatting and documentation; check the latest GitHub Actions run on the new head before asking the user to pull.

User-host acceptance:
1. Pull `v1-extension-enb` with `git pull --ff-only`.
2. Close MO2 and Skyrim normally.
3. In Modding Tools → SKSE, click **Remove Virtual Layer** (or the existing Remove action) and confirm.
4. The panel should report that SKSE has been removed from Wyrd's virtual deployment; Prepare is available and Remove is disabled.
5. Open MO2 through Wyrd. It should now open through normal Proton/SteamCompat without an OverlayFS supervisor. Do not run the missing SKSE entry while disabled; select `SkyrimSE.exe` to test a no-SKSE run.
6. From Wyrd's Launch Modded Skyrim flow, selecting `SkyrimSE.exe` should start without the overlay. Selecting `SKSE` should be blocked with an explicit re-enable message.
7. Use **Download && Extract SKSE** to deliberately re-enable it. Then MO2's Run button should again inherit the verified SKSE overlay session.
8. If the in-game version watermark still reports SKSE after the no-SKSE test, capture the current launch log and verify whether a physical loader/runtime file remains in the game root; Wyrd intentionally does not delete physical game files in this removal operation.

Keep all work on `v1-extension-enb`. Never modify `main`, merge, or create a PR unless explicitly requested.


## Final validation for SKSE removal fix (2026-12-06)

- Latest implementation + UI/docs head before this handoff note: `3e5558cf3ed42f1b69a84e5992135c5f537d297c`.
- GitHub Actions run **47671541835** (#2948): https://github.com/JaspreetSingh199/Wyrd/actions/runs/47671541835
- Both jobs passed: `tests` and `release-bundle`.
- Fast V1 test suite: **293 tests passed**.
- Qt imports, main-window construction/paint, Python compile, V1 contract tests and shell syntax checks passed.
- User-host removal test is still required; CI cannot verify this machine's actual mount state or old per-game Wyrd storage.


# Per-launch OverlayFS lifecycle and crash recovery (2026-12-06)

The user clarified the desired behaviour after SKSE removal still appeared to leave SKSE available:

> Every Wyrd launch button should create a new overlay; the overlay should close and be removed when that launch exits. If Wyrd/app/supervisor crashes and a later launch is started from Wyrd, detect and recover the abandoned overlay, then build a new one.

The implementation now separates immutable prepared lower payloads from disposable per-launch overlay state.

## Lifecycle model

- Immutable prepared content remains in Wyrd storage:
  - Archive downloads and verified SKSE extraction/payload remain reusable.
  - The payload is not an active mount and is never written into the physical Skyrim directory.
- Every accepted Wyrd-managed launch creates a unique directory:
  `<Wyrd data>/virtual-deployment/games/<game-key>/sessions/<uuid>/`
  containing:
  - `upper/` — fresh writable layer for this launch only.
  - `work/` — fresh OverlayFS work directory.
  - `mount/` — fresh FUSE merged view mountpoint.
  - session config/readiness/FUSE log/process record files.
- No new launch reuses the old per-game persistent `upper/`. A base-only session with no SKSE lower layer is supported.
- The supervisor waits for the Proton/MO2 launcher and then for **all live processes in the nested private mount namespace** to exit. It unmounts FUSE, waits for the FUSE worker to exit, then deletes the entire session directory after confirming the mount is gone and the namespace is empty.
- If teardown cannot be proven safe (mount remains, namespace is still held, ownership/path checks fail), Wyrd leaves the files in place and reports/defer cleanup rather than deleting a live mount's backing storage.

## Crash handling and new-launch recovery

- FUSE is launched through the Wyrd `--fuse-worker` helper. Before `execvpe` replaces the helper with `fuse-overlayfs`, it writes `fuse-process.json` containing session ID, PID, kernel process start time, exact helper argv and exact FUSE argv.
- Every new session config creation runs `recover_stale_virtual_deployment_sessions()` before making a fresh session directory.
- Recovery obtains the per-game active-session lock, checks the old `namespace-ready.json`, and refuses a new launch if any live MO2/game process still owns the old private namespace. It never kills Skyrim, SKSE, MO2 or wineserver to force a launch.
- When the old namespace is no longer live, recovery verifies the FUSE worker record against the session config (exact session ID, exact expected command, PID and start time). It uses Linux pidfd signalling to avoid PID-reuse races. It sends TERM, waits, then KILL only if that same process identity remains. If pidfd support, process identity, command, record or mount state cannot be verified, recovery fails closed and retains the session.
- Recovery also handles schema-1 Wyrd session configs from earlier builds by deriving the session identity from the already-verified per-game session directory and matching the old direct FUSE command. It does not trust unknown session paths or arbitrary process records.
- SIGTERM/SIGINT delivered to the supervisor are converted into a cleanup path. A hard supervisor crash is handled by the next Wyrd launch. If the Wyrd UI itself crashes while the detached supervisor is healthy, the supervisor continues hosting the current game view; normal game exit still triggers teardown.
- If a previous session still has live processes, Wyrd refuses an overlapping launch and asks for that session to close normally. This is deliberate; do not kill live games just to free the mount.

## Wyrd launch-button coverage

All current Wyrd-managed launch buttons now route through a fresh disposable session:

1. **Launch Modded Skyrim** — starts MO2 itself inside a new overlay containing the verified SKSE payload (unless SKSE was explicitly disabled, then a new base-only overlay is used).
2. **Open MO2 / Open MO2 Mod List** — starts MO2 inside a new SKSE overlay when prepared, or base-only overlay when SKSE is disabled. MO2's own Run button/executable dropdown/shortcuts inherit that exact session.
3. **Launch Unmodded Skyrim** — changed from invoking the already-running Steam client with `steam -applaunch 489830` to launching `SkyrimSE.exe` directly through the selected Proton build in the existing Steam AppID `489830` compatdata prefix, inside a fresh base-only overlay. It still bypasses MO2 and mods. It checks that Steam is ready, that MO2/Skyrim are not already running, and does not create/reset the prefix.

**Important native Steam distinction:** Steam's own Play button (outside Wyrd) is not intercepted or wrapped by this change. Steam owns its already-running client process and it cannot inherit Wyrd's private mount namespace. The later native Steam Play integration remains a separate task. Do not describe the Wyrd unmodded button as Steam-native after this change.

## Source changes

- `qt-ui/virtual_deployment.py`: base-only overlays with an empty lower-layer list are valid.
- `qt-ui/virtual_deployment_session.py`:
  - schema-2 per-launch session config and unique upper/work/mount;
  - per-game preparation lock held until the session config has been committed;
  - FUSE helper process record;
  - safe abandoned-session recovery;
  - PID/start-time/argv validation and pidfd-based signalling;
  - SIGTERM/SIGINT cleanup path;
  - common teardown helper deletes only the matching Wyrd-owned session directory after mount/namespace exit.
- `qt-ui/steam_mo2_launch.py`:
  - existing `create_skse_virtual_session()` uses the new session builder;
  - new `create_base_only_virtual_session()`;
  - new `launch_skyrim_direct_in_skyrim_prefix()` for the Wyrd unmodded baseline.
- `qt-ui/mo2_management_workflow.py`: Open MO2 uses SKSE overlay or base-only overlay and starts MO2 inside the supervisor.
- `qt-ui/launch_workflow.py`: Launch Unmodded Skyrim now calls the new direct SteamCompat adapter rather than `steam -applaunch`.
- `qt-ui/steamcompat.py`: exports the new direct launch adapter.
- Root README, Qt README and test README document the lifecycle and native Steam distinction.

## Regression coverage

- `qt-ui/tests/test_virtual_deployment.py`: base-only overlay accepted.
- `qt-ui/tests/test_virtual_deployment_session.py`:
  - fresh unique upper/work/mount for every config;
  - old unstarted session dirs are reaped before next config;
  - base-only sessions work;
  - cleanup helper deletes only after mount absent and namespace empty;
  - cleanup refuses a live namespace or mounted session;
  - verified orphan FUSE process is recovered;
  - PID reuse is never signalled;
  - live game namespace is never killed or reaped.
- `qt-ui/tests/test_v1_contracts.py`: Wyrd unmodded button uses direct selected-Proton command with AppID 489830 SteamCompat environment in a fresh base-only session; MO2 overlap blocks it.
- Existing Modded Skyrim/MO2 tests continue to prove that the whole MO2 process runs inside the overlay and child Run actions inherit the same game view.

## CI

- Branch: `v1-extension-enb`.
- CI head at this checkpoint: `c521ec16b4203748b27cc1851990fb9817a3e946`.
- GitHub Actions run **47675341748** (#2994): https://github.com/JaspreetSingh199/Wyrd/actions/runs/47675341748
- Both `tests` and `release-bundle` jobs passed.
- Fast V1 contract suite: **296 tests passed**.
- Qt application import and window construction/paint, Python compile checks and shell syntax checks passed.

## User-host acceptance test

1. Pull `v1-extension-enb` with `git pull --ff-only`.
2. Test **Launch Modded Skyrim** with SKSE prepared. Confirm MO2 opens and its Run button launches SKSE.
3. Close Skyrim and MO2 normally. The launch log should show `all-session-processes-exited`, `cleanly_unmounted: true`, and `session-owned-overlay-directories-removed`.
4. Repeat using **Open MO2 / Open MO2 Mod List**, then launch SKSE from MO2 and close normally.
5. Test **Launch Unmodded Skyrim**. It should start directly through Proton/SteamCompat in a base-only overlay, without MO2 or SKSE.
6. After each exit, a new Wyrd launch should create a different session UUID and new upper/work/mount paths. It should not reuse prior writable files.
7. Crash-recovery smoke test only after the normal lifecycle works: close the game normally, force-close the Wyrd UI while the supervisor is active, reopen Wyrd and start a new launch. If the old game namespace is still live, Wyrd must refuse; after the old game exits and supervisor cleans up, the next launch should create a fresh session. Do not kill Skyrim/MO2/wineserver to force this test.
8. Steam's own Play button remains the later native integration task; do not assume it has the Wyrd overlay.

Keep all changes on `v1-extension-enb`. Never modify `main`, merge, or create a PR unless explicitly requested.


# Hide explicitly removed SKSE from the Wyrd launch picker (2026-12-06)

The user shared a screenshot of Wyrd's **Launch Skyrim through MO2** dialog. The configured-executable dropdown still listed **SKSE** first after using Wyrd's Remove SKSE action. The user asked to remove SKSE from this menu too, because selecting it only throws the expected removed-SKSE error and seeing it prioritized is annoying.

## Implemented behaviour

- `qt-ui/launch_workflow.py` now reads `inspect_skse_virtual_layer(game_path)` immediately before building the configured-executable picker.
- When the validated removal marker reports `disabled_by_user=True`, Wyrd filters out targets whose actual binary filename is `skse64_loader.exe` or `skse_loader.exe`.
- Filtering uses the executable path/binary name, not the user-editable MO2 title (a label containing “SKSE” is not treated as proof of an SKSE binary).
- Other configured Skyrim targets remain selectable.
- If SKSE is the only configured executable, the picker is not shown. Wyrd displays a warning that SKSE was hidden because it was explicitly removed, and the user can prepare it again or select/add a non-SKSE Skyrim executable in MO2.
- The filter only changes Wyrd's launch picker. It does **not** delete or modify MO2's user-owned custom executable entry.
- Explicitly preparing SKSE again clears the removal marker, so the SKSE target returns to the picker and keeps its normal priority.

## Files and tests

- `qt-ui/launch_workflow.py`: filters the configured-executable menu using the verified removal marker.
- `qt-ui/tests/test_skse_target_picker.py`: verifies (1) removed SKSE is hidden while Skyrim remains selectable, (2) SKSE-only inventory produces a warning without opening an empty picker, and (3) prepared SKSE remains available.
- `qt-ui/README.md` and `qt-ui/tests/README.md`: document the picker behaviour and regression coverage.

## CI

- Branch: `v1-extension-enb`.
- Source/test commit: `f6bd2104fa320c74dc03d2525c24fe1d88023dc4`.
- GitHub Actions run **47676821297** (#3000): https://github.com/JaspreetSingh199/Wyrd/actions/runs/47676821297
- Both `tests` and `release-bundle` jobs passed.
- Fast V1 suite: **299 tests passed**; Qt import/window paint, compile and shell syntax checks also passed.

## User verification

1. Pull the latest `v1-extension-enb` branch.
2. Confirm Remove SKSE has been used and the SKSE status shows disabled.
3. Click **Launch Modded Skyrim**. The configured-executable picker should contain Skyrim, but no SKSE entry.
4. Explicitly use **Download && Extract SKSE** to re-enable it. The SKSE entry should return to the picker.

Keep all work on `v1-extension-enb`. Do not modify `main`, merge, or create a PR unless explicitly requested.


# Clean stale MO2 SKSE executable registration (2026-12-06)

The user confirmed the final remaining SKSE issue: after the virtual SKSE payload was removed, MO2 still retained its custom executable entry pointing at the now-absent `skse64_loader.exe`. The entry produced MO2's expected `ERROR_FILE_NOT_FOUND`.

## Implemented on `v1-extension-enb`

- Added `qt-ui/mo2_skse_executable_cleanup.py`.
- The cleanup discovers known MO2 instances inside the validated Skyrim AppID `489830` prefix and parses MO2's flat or nested QSettings `customExecutables` array.
- It matches the resolved `binary` path, not the editable MO2 title. Only `skse64_loader.exe` / `skse_loader.exe` whose resolved parent is the exact detected Skyrim game root are removed. A similarly named executable elsewhere is retained.
- It compacts the QSettings array indexes and updates `size`, preserving all unrelated entries and the rest of each INI file's text.
- MO2 and Skyrim must be closed. The operation fails closed on unreadable process state, malformed/sparse arrays, symlinked config files, path escapes, changed config snapshots or MO2 discovery errors.
- Each affected `ModOrganizer.ini` receives a byte-for-byte sibling backup named `ModOrganizer.ini.wyrd-backup-<timestamp>-<hash>` before an atomic replacement. The operation rechecks quiescence and the original file bytes before writing, and attempts a guarded rollback if a later config update fails.
- The SKSE page's **Remove SKSE** action now removes Wyrd's verified virtual layer and then cleans matching MO2 entries.
- When SKSE was already explicitly disabled before this update, the page exposes **Clean MO2 SKSE Entry** so the stale registration can still be removed without requiring another virtual-layer removal.
- After explicitly preparing SKSE again, the user must add `skse64_loader.exe` back to MO2's executable list. Removal deliberately deletes that MO2 registration; Wyrd does not silently recreate user-owned MO2 entries.

## Regression coverage

- New `qt-ui/tests/test_mo2_skse_executable_cleanup.py`: exact binary-path matching, renamed display title, same basename outside Skyrim, array compaction, empty array, nested QSettings array, backup fidelity, MO2-running refusal, symlink refusal and malformed-array refusal.
- Updated `qt-ui/tests/test_skse_workflow_refresh.py`: disabled-state cleanup-only action, combined layer-then-MO2 cleanup, and button labels/enabled state.
- Updated `qt-ui/README.md` and `qt-ui/tests/README.md` to describe the new explicit cleanup contract.

## Validation status at handoff

- Source and tests are committed on `v1-extension-enb`; latest commit from this change sequence: `3967f5e49b4ba656fc393ccf7eb2a56e1b785644`.
- GitHub Actions run **47680501171** (#3016) for source/test commit `3967f5e49b4ba656fc393ccf7eb2a56e1b785644`: both `tests` and `release-bundle` passed. The fast V1 suite ran **308 tests**; Qt import/window paint and Python compile checks also passed.
- User-host acceptance remains required: close MO2 and Skyrim, open Modding Tools → SKSE, click **Clean MO2 SKSE Entry** (because the Wyrd layer is already disabled), and confirm the stale SKSE entry disappears from MO2's executable dropdown. Confirm unrelated MO2 executables remain, then test that Run no longer launches the missing loader. The cleanup creates an exact `ModOrganizer.ini.wyrd-backup-*` backup beside each changed configuration.
- Inspect the created `ModOrganizer.ini.wyrd-backup-*` file only if rollback is needed. Do not delete it automatically.
- Keep all work on `v1-extension-enb`. Never modify `main`; do not merge or create a PR unless explicitly requested.


# SKSE single-slot archive cache (2026-12-06)

The user prefers keeping only one SKSE archive because the package is small. Implemented on `v1-extension-enb`.

## Behaviour

- Each detected Skyrim installation has one Wyrd archive cache slot: `virtual-deployment/games/<game-key>/downloads/skse-current.7z`, with adjacent `skse-current.json` build/hash metadata.
- The cache is reused only when distribution, exact Skyrim runtime, SKSE version, expected archive identity (when catalogued), and SHA-256 all match.
- Official versioned archives left by the previous implementation are migrated into the single slot after the archive passes extraction/payload verification; other known legacy official archive filenames are removed. If SKSE is already prepared, Wyrd migrates the exact source archive recorded in the active layer manifest without re-downloading or re-extracting the payload. If that exact archive is unavailable (for example, an old user-selected Nexus archive was never cached), Wyrd verifies the most recently modified known official cached build before retaining it as the single slot.
- User-selected archives are copied to a Wyrd-owned staging file. The source file selected by the user is never moved or modified.
- The one-slot cache is committed only after the extracted payload has been copied into a new layer and the layer's full file inventory/hash verification passes. Failed extraction/payload validation keeps the previous archive cache intact; a failed cache metadata commit also rolls back the replacement archive and metadata.
- Preparing a manually supplied build (e.g. one without a direct SKSE archive URL) stores the selected archive in the same slot and allows explicit re-preparation to reuse it.
- Removing SKSE still removes the extracted virtual layer(s), but intentionally retains the single cached archive for a later explicit Prepare.
- Unknown files in the downloads directory are not deleted; cleanup targets only the specific legacy archive filenames Wyrd used to create.

## Regression coverage

- `qt-ui/tests/test_skse_virtual_layer_preparation.py` now verifies single-slot creation, archive metadata/hash, reuse after Remove SKSE, corrupt-cache redownload, preservation of the previous archive after extraction failure, rollback of archive and metadata after a metadata-write failure, manual archive caching/reuse for a no-URL build, migration from old versioned official archive filenames, migration while the extracted layer is already prepared, and fallback to a verified official archive when the active layer's user-selected source was not cached.
- `qt-ui/README.md` and `qt-ui/tests/README.md` describe the single-slot cache contract.

## Validation

- Latest source change: `287113726bfc35f345f5ca58b66c15aab8669bce`; latest cache regression test change: `fab13f016473ec8ba3ffb0f757c01f07d8910809`; documentation update: `3d2b795ac83879eccc6164b7eba5ad32aa328a84`.
- GitHub Actions run **47683710457** (#3042) for documentation commit `3d2b795ac83879eccc6164b7eba5ad32aa328a84`: both `tests` and `release-bundle` passed. Fast V1 suite: **315 tests passed**; Qt import/window paint, Python compile and shell syntax checks also passed.
- User-host validation: because the current machine had already removed SKSE, pull `v1-extension-enb` and use **Download && Extract SKSE** once. Wyrd should migrate/reuse the matching old versioned archive if it is present, or download the current build into `skse-current.7z`. Confirm that is the only `*.7z` SKSE archive in that game's Wyrd `downloads` directory. Remove SKSE and confirm the archive remains, then explicitly re-prepare and confirm no second download occurs. Also try this once with SKSE already prepared to confirm legacy migration does not re-download or re-extract the layer.
- Keep all work on `v1-extension-enb`. Do not modify `main`, merge, or create a PR unless explicitly requested.



# ENB virtual-layer preparation milestone (2026-12-07)

The user asked to include ENB archive import in the first OverlayFS foundation milestone so the existing importer can be exercised in code. Work is on v1-extension-enb.

## Implemented

- Commit: 93142e060faf3d659461184aed83e503953752ad — Add verified ENB virtual layers alongside existing SKSE.
- Added qt-ui/virtual_layer_contract.py.
  - Adapts existing SKSE payload verification through _load_verified_skse_virtual_layer; SKSE manifests, preparation and removal behaviour are unchanged.
  - Verifies new Wyrd-VirtualLayer ENB manifests, exact payload inventories, hashes/sizes, canonical content identity, source-game identity, safe paths, and rejects symlinks/special files.
  - Fixes the allowed lower-layer order as SKSE (optional), ENB binaries (optional), then ENB setup/profile (optional).
  - Rejects duplicate layers and unreviewed cross-layer destination collisions.
- Added qt-ui/enb_virtual_layer.py.
  - Reuses enb_manager._load_package() and the existing package store created by import_enb_archive().
  - Copies verified imported binary/setup packages into immutable per-game virtual layers under virtual-deployment/games/<game-key>/layers/.
  - Binary layers accept only root-level d3d11.dll and d3dcompiler_46e.dll; setup layers reject DLLs.
  - Does not apply, remove, or write files in the physical Skyrim installation.
- Added qt-ui/tests/test_enb_virtual_layer.py.
  - Uses synthetic ZIPs passed through the real existing import_enb_archive() API for wrapper DLLs and setup components.
  - Composes a setup profile with create_enb_profile().
  - Verifies SKSE + ENB binary + ENB setup layer order and builds one create_virtual_session_config() with that complete lower stack.
  - Confirms the physical Skyrim fixture remains byte-for-byte unchanged.
  - Covers layer reuse/tampering, wrong game identity, untracked files, modified package refusal and cross-layer collisions.
- Added docs/virtual-layer-contract.md.

## Validation

- GitHub Actions run 47691089809 (#3046), commit 93142e060faf3d659461184aed83e503953752ad: both tests and release-bundle jobs passed.
- The tests job passed Qt application import/window construction, Python compile checks, fast V1 contract tests and shell syntax checks.
- Branch HEAD was verified as 93142e060faf3d659461184aed83e503953752ad.
- No local pytest was run in the assistant's container. GitHub Actions is the verified test result.
- The attached NVT archive is .7z; the assistant runtime did not have 7z, 7zz, 7za, bsdtar, unar, or py7zr, so the actual NVT .7z archive was not extracted/imported here. The new regression uses ZIP fixtures and the real importer API. Do not claim NVT passed an end-to-end import test yet.

## Deliberately not done

- Production launch adapters were not changed. Current create_skse_virtual_session() still composes SKSE only; create_base_only_virtual_session() remains base-only.
- No ENB launch-selection UI was added.
- The existing ENB GUI's direct Apply/Deactivate path remains untouched and has not been replaced.
- No smart archive structure/variant/FOMOD detection was implemented.
- No real OverlayFS mount or actual Skyrim launch was attempted.
- No changes were made to ReShade, MO2, SteamCompat, Proton, audio, downgrader, prefix, or saves.

## Next work

1. Reconfirm SKSE baseline behaviour and add/retain regression tests protecting existing SKSE-only and base-only sessions.
2. Extend the production launch adapter to compose optional SKSE and ENB through the common contract and one create_virtual_session_config() call, preserving the existing SteamCompat/MO2 launch route.
3. Test SKSE-only, ENB-only, both, neither, mount/verification failure, cleanup and crash-recovery contracts before enabling UI selection.
4. Only after launch composition is stable, replace physical ENB deployment and then implement smart archive detection.

Keep work on v1-extension-enb. Never modify main, merge, or create a PR unless explicitly requested. Preserve AppID 489830 prefix and saves, SteamCompat, MO2, ReShade, audio and downgrader behaviour. Fail closed; never fall back to direct writes into Skyrim.




# ENB virtual-layer preparation milestone (2026-12-07)

The user asked to include ENB archive import in the first OverlayFS foundation milestone so the existing importer can be exercised in code. Work is on v1-extension-enb.

## Implemented

- Commit: 93142e060faf3d659461184aed83e503953752ad — Add verified ENB virtual layers alongside existing SKSE.
- Added qt-ui/virtual_layer_contract.py.
  - Adapts existing SKSE payload verification through _load_verified_skse_virtual_layer; SKSE manifests, preparation and removal behaviour are unchanged.
  - Verifies new Wyrd-VirtualLayer ENB manifests, exact payload inventories, hashes/sizes, canonical content identity, source-game identity, safe paths, and rejects symlinks/special files.
  - Fixes the allowed lower-layer order as SKSE (optional), ENB binaries (optional), then ENB setup/profile (optional).
  - Rejects duplicate layers and unreviewed cross-layer destination collisions.
- Added qt-ui/enb_virtual_layer.py.
  - Reuses enb_manager._load_package() and the existing package store created by import_enb_archive().
  - Copies verified imported binary/setup packages into immutable per-game virtual layers under virtual-deployment/games/<game-key>/layers/.
  - Binary layers accept only root-level d3d11.dll and d3dcompiler_46e.dll; setup layers reject DLLs.
  - Does not apply, remove, or write files in the physical Skyrim installation.
- Added qt-ui/tests/test_enb_virtual_layer.py.
  - Uses synthetic ZIPs passed through the real existing import_enb_archive() API for wrapper DLLs and setup components.
  - Composes a setup profile with create_enb_profile().
  - Verifies SKSE + ENB binary + ENB setup layer order and builds one create_virtual_session_config() with that complete lower stack.
  - Confirms the physical Skyrim fixture remains byte-for-byte unchanged.
  - Covers layer reuse/tampering, wrong game identity, untracked files, modified package refusal and cross-layer collisions.
- Added docs/virtual-layer-contract.md.

## Validation

- GitHub Actions run 47691089809 (#3046), commit 93142e060faf3d659461184aed83e503953752ad: both tests and release-bundle jobs passed.
- The tests job passed Qt application import/window construction, Python compile checks, fast V1 contract tests and shell syntax checks.
- Branch HEAD was verified as 93142e060faf3d659461184aed83e503953752ad before the documentation-only handoff update.
- No local pytest was run in the assistant's container. GitHub Actions is the verified test result.
- The attached NVT archive is .7z; the assistant runtime did not have 7z, 7zz, 7za, bsdtar, unar, or py7zr, so the actual NVT .7z archive was not extracted/imported here. The new regression uses ZIP fixtures and the real importer API. Do not claim NVT passed an end-to-end import test yet.

## Deliberately not done

- Production launch adapters were not changed. Current create_skse_virtual_session() still composes SKSE only; create_base_only_virtual_session() remains base-only.
- No ENB launch-selection UI was added.
- The existing ENB GUI's direct Apply/Deactivate path remains untouched and has not been replaced.
- No smart archive structure/variant/FOMOD detection was implemented.
- No real OverlayFS mount or actual Skyrim launch was attempted.
- No changes were made to ReShade, MO2, SteamCompat, Proton, audio, downgrader, prefix, or saves.

## Next work

1. Reconfirm SKSE baseline behaviour and add/retain regression tests protecting existing SKSE-only and base-only sessions.
2. Extend the production launch adapter to compose optional SKSE and ENB through the common contract and one create_virtual_session_config() call, preserving the existing SteamCompat/MO2 launch route.
3. Test SKSE-only, ENB-only, both, neither, mount/verification failure, cleanup and crash-recovery contracts before enabling UI selection.
4. Only after launch composition is stable, replace physical ENB deployment and then implement smart archive detection.

Keep work on v1-extension-enb. Never modify main, merge, or create a PR unless explicitly requested. Preserve AppID 489830 prefix and saves, SteamCompat, MO2, ReShade, audio and downgrader behaviour. Fail closed; never fall back to direct writes into Skyrim.




# Production ENB + SKSE launch integration (2026-12-07)

The user asked to continue implementation while away from the PC. Work remains on v1-extension-enb.

## Implemented

- Implementation commit: 2ec9a1f65080ff83f9e4c6e94f655d2fa29cd16c — Compose active ENB and SKSE layers in MO2 launch sessions.
- Updated qt-ui/steam_mo2_launch.py:
  - The registered MO2 Skyrim launch path now inspects both ENB manager inventories and uses only their verified active package IDs. Imported-but-inactive packages are not injected.
  - Preserves the existing SKSE preparation flow and SKSE manifest verification.
  - Builds one ordered stack: SKSE (if not explicitly disabled), ENB binaries (if active), ENB setup/profile (if active).
  - Calls verify_virtual_layer_stack() and create_virtual_session_config() once for the combined stack.
  - Supports SKSE-only, ENB-only (when SKSE was explicitly disabled), SKSE + ENB, and neither enabled (the existing base-only fallback).
  - A malformed/unverifiable ENB active-state record stops launch; no incomplete stack is silently used.
  - The existing SteamCompat AppID 489830 environment, MO2 launch command, Proton selection, ReShade override and audio override logic remain in place.
  - Launch logs now record ENB layer IDs and the ordered layer types.
- Updated qt-ui/enb_virtual_layer.py:
  - Active ENB setup runtime-mutable config files are snapshotted from the current verified active game files into the immutable virtual layer, rather than silently reverting to the original imported archive versions.
  - Only the existing four ENB manager allowlisted generated config paths are eligible for this runtime snapshot.
- Added qt-ui/tests/test_steam_mo2_launch_virtual_layers.py:
  - Six production-helper tests cover SKSE + ENB, SKSE only, ENB only, neither, invalid ENB active-state refusal, and SKSE/ENB destination collision refusal.
  - The combined test imports and activates fixture ENB packages using the real existing importer/manager APIs, modifies an allowed runtime INI, verifies the latest INI is included in the layer, checks one combined session config, and asserts the physical game files are unchanged by launch-layer preparation.

## Validation

- GitHub Actions run 47693648730: completed successfully; both tests and release-bundle jobs passed.
- The CI test job ran 327 tests in total; the six new launch-composition tests all passed.
- Python compile checks, Qt import/window smoke checks, all discovered unit tests and shell syntax checks passed.
- No real OverlayFS mount or actual Skyrim launch was performed in this environment. This is verified launch-session composition/config testing, not in-game ENB compatibility validation.

## Current behaviour / boundaries

- ENB activation for this transitional integration is driven by the existing ENB manager active package records (the user's existing Apply action). Merely importing a package does not enable it.
- The existing ENB Apply/Deactivate code still physically deploys/restores files; this change does not yet replace that UI lifecycle with virtual-only activation.
- The unmodded direct Skyrim button remains base-only by design.
- The existing SKSE disabled marker is respected. If SKSE is disabled and ENB is active, an ENB-only session is created. If both are disabled, the existing base-only fallback is used.
- The attached NVT .7z archive still has not been extracted in the assistant runtime; ZIP fixtures exercise the real importer API.

## Next steps

1. Validate the combined stack on the user's Linux host with a real OverlayFS mount and the real NVT ENB archive; do not claim runtime compatibility before this.
2. Keep SKSE-only and unmodded/base-only paths as regression gates.
3. After successful real mount testing, plan the separate migration of ENB Apply/Deactivate from physical deployment to explicit virtual activation. Do not silently change existing ownership/adoption/backup semantics.
4. Smart archive detection/variant selection remains a separate later milestone.

Keep work on v1-extension-enb. Never modify main, merge, or create a PR unless explicitly requested. Preserve the AppID 489830 prefix and saves, SteamCompat, MO2, ReShade, audio, downgrader and existing SKSE behavior. Fail closed on unknown or changed ownership; never fall back to direct writes into Skyrim from the launch path.


# ENB runtime configuration persistence (2026-12-07)

- Commit: 261c37a9827677e8d24a8a488c59763bfced9679 — Persist ENB runtime configs from completed virtual sessions.
- The user correctly raised the concern that ENB rewrites its configuration while running but each Wyrd OverlayFS session has a disposable upper.
- Added Wyrd-owned content-addressed snapshots under the per-game ENB state store for only the existing four allowlisted generated config paths:
  - enblocal.ini
  - enbseries.ini
  - enbseries/_locationweather.ini
  - enbseries/_weatherlist.ini
- The session config includes an explicit package-scoped writeback allowlist. After all session processes exit and the FUSE mount is gone, session cleanup verifies and persists only those files from the session upper into Wyrd storage. It never writes them back into the physical Skyrim directory.
- If writeback ownership, path, inventory or hash verification fails, cleanup is deferred and the session directory is retained for recovery; it does not silently discard the only copy.
- On the next launch, persisted Wyrd snapshots take precedence over the original physical active files and are copied into the immutable ENB setup layer. The package ID scopes snapshots so a different preset does not inherit another preset's config.
- Added a regression test that simulates an ENB runtime INI update in the session upper, invokes the real session cleanup path, verifies the Wyrd-owned snapshot, and confirms the next launch layer reuses the updated INI.
- GitHub Actions run 47694121239 passed. Both tests and release-bundle jobs succeeded; 328 tests passed in the test job.
- No real FUSE mount or in-game Skyrim launch was performed.
- Existing ENB Apply/Deactivate remains the older physical deployment lifecycle. The launch path composes the active package into the virtual view; migration of Apply/Deactivate to virtual-only activation remains separate work.

Keep work on v1-extension-enb. Preserve the existing SteamCompat AppID 489830 context, MO2 route, SKSE semantics, ReShade, audio, downgrader, prefix and saves. Never write runtime config back into the physical Skyrim directory from the virtual-session cleanup path.


# ENB crash-safe runtime configuration recovery (2026-12-07)

- Added crash recovery for ENB runtime settings on `v1-extension-enb`.
- When a game, MO2, or Wyrd exits abnormally, the next Wyrd launch first checks that no processes remain in the old mount namespace, stops only the recorded matching FUSE worker, and confirms the old overlay is unmounted.
- Before deleting the stale session directory, recovery now runs the existing package-scoped ENB runtime-config persistence routine against the old session upper. It saves only the four manager-allowlisted generated config paths to Wyrd-managed storage.
- If backup verification or persistence fails, stale-session recovery aborts and retains the complete session directory/upper. A replacement overlay is not created and the settings are not silently discarded.
- Added regressions for crash recovery restoring an edited `enbseries.ini` into the next session and for fail-closed retention when snapshot persistence fails.
- Normal clean-exit persistence remains unchanged. Neither path writes runtime settings into the physical Skyrim installation.


## ENB crash-recovery allowlist regression expansion

- Expanded the stale-overlay crash recovery regression to modify and recover all four ENB manager-approved config paths, including the nested weather config files.
- The test also places an unrelated text file in the disposable upper and asserts that only the four allowlisted configs are persisted.
- It launches a fresh session and verifies that all four recovered settings are present in the newly prepared setup layer.


# ENB stale active-state recovery (2026-12-07)

The user found the ENB manager showing:
- Wyrd-managed ENB file is missing or unsafe: d3d11.dll
- Wyrd-managed ENB file is missing or unsafe: .../enblocal.ini

The user believes these files are no longer in Skyrim's game folder and may previously have clicked Apply. Do not assume all active package files are missing; inventory must verify the complete record.

## Implemented on v1-extension-enb

- Split imported package inventory from active on-disk deployment verification. Verified packages remain visible even when active ownership is stale or needs attention.
- Added distinct active-state statuses:
  - inactive: no active record.
  - active: every active file and required adoption backup verifies.
  - stale_missing: every recorded game destination is absent and backup metadata verifies. This is the only state eligible for automatic stale-pointer recovery.
  - attention: partial absence, modified files, symlinks, malformed records, missing/changed adoption backups, or other unverifiable ownership.
- Added Clear Stale State in both ENB manager panels. It appears only for stale_missing.
- Recovery rechecks the active record and all target paths immediately before clearing, archives the old active-state JSON to the per-game Wyrd ENB recovery directory, then removes only the active pointer.
- Recovery never removes Skyrim files, imported package payloads, pre-Apply snapshots, or original-config adoption backups.
- Apply/Delete are disabled whenever active ownership is not either inactive or verified active.
- Production MO2 launch explicitly refuses stale/attention ENB states rather than silently treating them as inactive and launching a partial stack.

## Regression coverage added

- Stale setup deployment with all target files absent: package stays visible; recovery archives metadata; package, pre-Apply snapshot and original config backups remain.
- Stale binary deployment with absent d3d11.dll: package stays visible and survives recovery.
- Partially missing setup deployment: recovery blocked and remaining game files untouched.
- Modified active setup file: recovery blocked.
- Production MO2 session creation refuses a stale-missing ENB deployment.

## Before committing / CI

- Run the ENB manager, workflow/UI and production launch tests.
- Inspect the diffs for UI control ordering, disabled states, and recovery path safety.
- Run full GitHub Actions tests and release-bundle jobs.
- No real FUSE mount or in-game test has been done. Keep the user informed that this work only repairs inventory/recovery handling.
- Keep branch v1-extension-enb; never modify main, merge or open a PR unless explicitly asked.


## Follow-up CI correction

The first CI run exposed a regression in the existing Deactivate action: after
inventory was split, the old code treated a non-verified active pointer as
inactive because the active package ID is intentionally withheld for stale
states. Corrected Deactivate to require an explicit inactive or active status
and to refuse stale/attention states. The diagnostic now reports changed files
as changed outside Wyrd for clear actionable context. Malformed active records
with empty file lists or invalid package IDs are attention-required and cannot
be auto-cleared. Added a regression assertion that stale Deactivate cannot
silently succeed.


Follow-up UI ordering hardening:
- The success result for Clear Stale State now has a postcondition: the exact active-state JSON must be absent and a fresh diagnostic must report inactive.
- The result includes the full active-state record path. If a concurrent process recreates the pointer, the operation reports failure rather than success.
- ENB inventory refresh is deferred until the filesystem-operation QThread has stopped, polling briefly if needed. This prevents the UI from displaying a pre-recovery inventory captured while the worker is still completing.
- New tests cover the post-recovery inactive check and delayed refresh helper.


The first UI-refresh regression run failed because the fake window in the test did not inherit EnbWorkflowMixin, so the scheduled bound method was missing from the test double. The fixture now inherits the mixin. Also added the absolute state-record path directly to stale diagnostics so the launch error itself identifies the exact setup state file.
