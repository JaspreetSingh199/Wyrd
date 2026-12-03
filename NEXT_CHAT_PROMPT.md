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
- Omit shared `-dir`; run with cwd set to a unique Wyrd-owned workspace so
  default per-depot output directories remain separate.
- Avoid `-remember-password` in the initial prototype.
- Never pass a password or Steam Guard secret in process arguments or logs.

Important: verify the pinned release's exact output layout before implementation.
DepotDownloader's shared custom `-dir` behavior can coalesce files and obscure
same-path conflicts; preserve separate per-depot outputs for Wyrd's conflict
checker. A nonzero exit, partial output or successful exit alone must not unlock
Apply; the staged executable version remains authoritative.

## Next implementation sequence

1. Add a narrow DepotDownloader adapter that validates the configured executable,
   builds immutable arguments from `skyrim_depot_catalog.py`, runs in a fresh
   Wyrd-owned workspace, supports cancellation and returns exit status plus
   sanitized output metadata.
2. Prove the CLI independently before wiring a complex Qt flow: release
   provenance/checksum, runtime availability, one-depot manifest-only request,
   then all three depots in one invocation.
3. Inspect and validate output structure, including symlink/special-file/path
   traversal/metadata rejection, before passing per-depot paths to the retained
   staging transaction.
4. Only after the CLI proof works, build the new UI around a small state machine:
   target → authentication/download → output verification → stage → explicit
   apply → restore.
5. Design interactive password/Steam Guard/QR handling without persisting any
   credential or exposing secrets in logs. Do not assume a GUI can trivially
   support the CLI's interactive terminal prompts.

## Non-negotiable safety constraints

- Never touch the AppID 489830 Proton prefix or saves.
- Never migrate, copy, symlink or move saves.
- Never change Proton selection automatically.
- Never silently modify Steam appmanifest/localconfig or Steam-owned depot cache.
- Never write downloader output into the live game folder.
- Fail closed on ambiguity, unsafe paths, incomplete output, target mismatch,
  cancellation or rollback uncertainty.
- Steam, MO2 and Skyrim must be closed before stage/apply/restore. Wyrd must not
  terminate them.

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
Isolated Storage. This write occurs even when -remember-password is absent.
That flag requests a persistent auth session and makes the stored login token
available for reuse on subsequent runs. The store is protobuf-serialized and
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
- https://github.com/SteamRE/DepotDownloader/blob/master/DepotDownloader/Program.cs
- https://github.com/SteamRE/DepotDownloader/blob/master/DepotDownloader/AccountSettingsStore.cs
- https://github.com/SteamRE/DepotDownloader/blob/master/DepotDownloader/Steam3Session.cs
- https://github.com/SteamRE/DepotDownloader/blob/master/DepotDownloader/ContentDownloader.cs

Do not start integration until a specific release and checksum are pinned and
its output/authentication behaviours are rechecked.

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

**Current state:** release metadata and verifier are committed, but they have
not been executed on Bessy. The container session cannot reach the external
GitHub binary host (DNS/network blocked), so do not claim the binary hash or
manifest probe has passed here. Next, run the two helper commands on Bessy.
Only after --manifest-probe passes should the full three-depot payload test
begin. Full payload download, output validation and retained transaction
handoff are still unproven. Tests/CI remain paused.

## Latest checkpoint

Resolve the live branch HEAD from GitHub before each edit. Do not trust a
handover SHA as current after the cleanup commit lands.
