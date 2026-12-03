# Wyrd — Next Chat Handover

Repository: https://github.com/JaspreetSingh199/Wyrd
Branch: `v1-extension-downgrader`

**Never work on `main`.** Keep this work limited to the Skyrim downgrader.
The MO2 implementation is accepted; do not refactor it.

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
