
# DepotDownloader Integration and Storage Plan

This document describes Wyrd's DepotDownloader integration for the Skyrim SE
full-depot downgrader. The pinned binary verifier, download worker, Wyrd job
workspace, payload validator, Remember Steam login checkbox, live output view,
in-page scannable QR image overlay, staging handoff and explicit Apply/Restore UI are implemented on
`v1-extension-downgrader`. The first binary and all-three-manifest proofs
passed on Bessy. A full multi-gigabyte payload download and staging handoff
have not yet been proven.

## 1. Responsibility split

**DepotDownloader owns:** Steam authentication, account licensing checks,
depot keys, manifest requests, CDN access, chunk transfer, decryption,
reconstruction, retry/validation and its own account/depot metadata.

**Wyrd owns:** pinned Skyrim target metadata, executable lifecycle, per-job
workspace, process cancellation/status, sanitized diagnostics, output
validation, staging, duplicate conflict checks, executable-version verification,
explicit game-folder swap, backup, rollback and restore.

Wyrd must not reimplement the Steam protocol or use Steam Console commands.
Official upstream project: https://github.com/SteamRE/DepotDownloader
License: GPL-2.0 (review distribution obligations before bundling).


## Pinned upstream release (checked 2026-12-03)

The latest official release returned by GitHub is DepotDownloader **3.4.0**,
published 2025-05-09. The pin for Wyrd is:

- Tag: DepotDownloader_3.4.0
- Tag object: 7464b4810d0f27e5fbd5ccbd50c7da266c55b3e5
- Source commit: c553ef4d60c00a4f5fd16c9fe017f569001589ff
- Asset: DepotDownloader-linux-x64.zip
- Official asset URL:
  https://github.com/SteamRE/DepotDownloader/releases/download/DepotDownloader_3.4.0/DepotDownloader-linux-x64.zip
- Official GitHub asset size: 33,442,357 bytes
- Target framework: .NET 9.0
- Build: self-contained linux-x64; Wyrd does not need to install system .NET
- License: GPL-2.0
- Release note: adds zstd-compressed chunk support.

### Integrity and provenance status

GitHub's release API currently reports the asset digest as null. The annotated
tag and source commit are also unsigned. Therefore there is no upstream-published
SHA-256 or signed tag/commit to claim as cryptographic provenance.

Two independent downstream projects pin the same SHA-256 for this exact asset:

- RimRef's package workflow:
  https://github.com/krafs/RimRef/blob/main/.github/workflows/make-and-upload-package.yml
- ZomboidForge's Docker build:
  https://git.security-command.org/Overlord/ZomboidForge/src/commit/607d5b2b32d7f95ab5fca1a7cb9a10e9bf9524cb/Dockerfile

Expected SHA-256:
a999dec66b4850fc961bd50366696d23c2d0fad7b18790e6a5647b2f19097a53

This is an independently corroborated downstream checksum, **not an official
SteamRE checksum**. Wyrd's verification script checks the downloaded archive's
exact size and SHA-256 before extraction or execution. On Bessy (2026-12-03),
the archive passed the pinned size and SHA-256 checks, the executable reported
DepotDownloader 3.4.0 at source commit c553ef4d60c00a4f5fd16c9fe017f569001589ff,
and the ELF header confirmed a 64-bit little-endian x86-64 Linux executable.
The verified binary was installed at
`~/.local/share/wyrd/tools/depotdownloader/3.4.0/DepotDownloader`.

The official build workflow at the pinned tag publishes Linux x64 using
dotnet publish with PublishSingleFile=true, --self-contained and runtime
linux-x64. The Bessy run confirms that this asset executes on the user's CachyOS
host; its `.NET` runtime description is `9.0.0 on CachyOS`.

## Pinned CLI contract

DepotDownloader 3.4.0 pairs the ordered -depot and -manifest lists. The counts
must match exactly; the first manifest belongs to the first depot, and so on.
For Skyrim the one-process command shape is:

    DepotDownloader
      -app 489830
      -depot 489831 489832 489833
      -manifest 7848722008564294070 8702665189575304780 2289561010626853674
      -os windows
      -loginid <random-uint32>
      -qr

For QR mode in this version, do **not** pass -username: the parser rejects
combining -qr and -username. Use a fresh random nonzero LoginID to avoid
colliding with the client's default Steam LogonID; Steam documents that two
connections sharing a LoginID can disconnect one another. The LoginID is not
a password or persistent account credential.

For the first proof run, add -manifest-only. This requests and saves the three
manifests but skips downloading the depot file payload. It is the safest way to
prove account access, pinned manifest availability, CLI parsing and the
separate default depot directory layout before attempting the multi-gigabyte
download.


### Open upstream reports relevant to the proof plan

The latest GitHub issues list has several open reports on 3.4.0. These are
not proof that Skyrim will fail, but they reinforce why Wyrd must validate a
real run rather than treat the CLI as infallible:

- [#742 — Remembered login randomly fails with AccessDenied after QR
  authentication](https://github.com/SteamRE/DepotDownloader/issues/742):
  reproduces on 3.4.0. After QR auth, a sequence of remembered-login runs can
  eventually receive AccessDenied. Wyrd's initial design does not use
  -remember-password or reuse saved tokens; QR must be performed explicitly
  for the proof. Do not add a “remember device” toggle until this is resolved
  or a newer pinned release proves reliable.
- [#706 — ServiceUnavailable for multiple chunks, on repeat](https://github.com/SteamRE/DepotDownloader/issues/706):
  reports chunk CDN failures during a large depot download. Wyrd must capture
  downloader errors, preserve incomplete workspaces, and validate every
  expected file before staging. Never trust a displayed 99% or exit status
  alone.
- [#714 — Unable to download older manifests for any branch other than
  default](https://github.com/SteamRE/DepotDownloader/issues/714):
  historical manifests may be blocked or behave differently by branch. The
  Skyrim catalogue uses pinned public-branch manifest IDs, but only the
  manifest-only probe can show whether Steam currently returns request codes
  to the user's account.
- [#740 — Fail to recognize parent app licenses for Steam tools](https://github.com/SteamRE/DepotDownloader/issues/740):
  a report for a Steam Tool app whose licence is inherited from a parent app.
  Skyrim SE is a normal game app, so this is not currently a direct match, but
  an account-access denial must remain a hard failure rather than being
  bypassed.

The upstream default branch is newer than the latest published release. On
2026-12-03 its HEAD was d4a47ed109ac9ecbaac6d225492254761f67bb76 (signed), with
dependency updates including protobuf-net 3.4.51 and SteamKit2 4.0.0-Beta.2.
That is not the published 3.4.0 Linux release and should not be silently used
as a binary substitute. Re-evaluate a newer official release when one appears;
do not switch Wyrd to an untagged master build without a separate review.

## 2. Tool installation location

Use the existing Wyrd data root resolved from XDG:

- Default: ~/.local/share/wyrd
- Override: $XDG_DATA_HOME/wyrd

Proposed location:

    $XDG_DATA_HOME/wyrd/tools/depotdownloader/<pinned-release>/
      DepotDownloader
      release-manifest.json

The release manifest records the upstream release/tag, asset name, target
architecture, expected checksum and verification result. Verify the downloaded
asset against official release metadata before extraction/use. Do not execute
an unverified archive, silently self-update, or replace a pinned release in
place. The executable is a self-contained Linux build where available; verify
the selected build/runtime on the supported CachyOS environment.

## 3. Per-download workspace

Each attempt uses a newly allocated, unique job directory:

    $XDG_DATA_HOME/wyrd/downgrader/jobs/<job-id>/
      job.json
      depots/
        489831/<app-build-id>/
        489832/<app-build-id>/
        489833/<app-build-id>/
      diagnostics.txt

Set the job directory as DepotDownloader's process working directory. Omit
-dir so the upstream tool creates separate per-depot roots. Do not run multiple
targets or jobs in the same workspace. Do not write into Steam's own depot
cache or the installed Skyrim directory.

In the current upstream source, default output is
depots/<depot-id>/<app-build-id>/. Note that the final path component is the
Steam app build number, not the manifest ID. The tool also creates
.DepotDownloader metadata and staging directories with the output, and a
root-level depots/.DepotDownloader/depot.config. Reconfirm the details for
the release Wyrd pins.

A shared -dir is prohibited for this workflow: the upstream implementation
uses a shared output directory for all selected depots, which can overwrite
same-relative-path files and hide conflicts that Wyrd's staging logic must
detect. Separate default output directories let Wyrd compare overlaps.

## 4. Non-secret Wyrd job record

The proposed job.json is Wyrd-owned and should include:
- schema version and unique job ID;
- AppID, selected target and exact ordered depot/manifest pairs;
- DepotDownloader release/version and verified executable path;
- workspace-relative output roots (never arbitrary external paths);
- start/end timestamps, process exit code and cancellation state;
- per-depot output validation and staged executable version;
- sanitized failure reason and stage/apply/restore state.

It must not include a Steam password, QR URL, Steam Guard code, refresh token,
cookie, session ID or unfiltered authentication output. Wyrd application
settings remain separate in $XDG_CONFIG_HOME/wyrd/settings.json; no account
credentials belong there.

## 5. QR authentication: what is actually stored

DepotDownloader logs into Steam independently. A QR login is approved through
the Steam mobile app and can authenticate the same Steam account that is
currently signed in to desktop Steam. It does **not** reuse the desktop client's
existing session or copy its credential files. The account must own the game;
historical manifests may still be denied by Steam.

The pinned 3.4.0 upstream source was inspected:

- Program.cs loads account.config using AccountSettingsStore.LoadFromFile().
- AccountSettingsStore.cs uses IsolatedStorageFile.GetUserStoreForAssembly().
  It stores LoginTokens and GuardData in a per-user, per-assembly .NET
  Isolated Storage file named account.config. Its physical Linux path is
  runtime/assembly dependent, not the Wyrd workspace or current working
  directory.
- The store serializes the values with protobuf and Deflate compression. The
  inspected store code does not itself add encryption, so do not assume it is
  encrypted at rest.
- Steam3Session.cs saves the refresh token returned by QR authentication and
  any new Guard data into this store.
- -remember-password controls whether DepotDownloader requests a persistent
  auth session and whether it reuses the stored login token on later runs.
  Despite the flag's name, the stored login material is a refresh/login token,
  not the literal account password.

**Security correction:** successful QR auth writes account settings even when
-remember-password is omitted. The flag affects server-side persistence and
subsequent reuse; it does not guarantee no local write. Wyrd must treat the
upstream isolated store as sensitive in either case. Do not claim “QR means
nothing is stored,” and do not offer stateless one-time login unless a pinned
release is verified to support it.

Wyrd must not read, copy, move, log, expose or independently delete this
Isolated Storage. It belongs to DepotDownloader. Wyrd's job cleanup or settings
reset must never touch it. Before QR login, disclose that DepotDownloader
writes account/session material to its own per-user store. Keep
-remember-password off unless the user explicitly opts into persistent session
reuse. Provide Steam account-security guidance for revocation rather than
manipulating the local account store.

Use a distinct -loginid where necessary to prevent a LoginID collision with
another Steam connection. Verify that the desktop Steam session remains
connected on the target environment; do not assume this without testing.

## 6. Download sequence

1. Detect Skyrim SE and read the installed SkyrimSE.exe runtime version.
2. Select a supported target from skyrim_depot_catalog.py.
3. Resolve its three depot/manifest pairs in fixed order.
4. Verify the pinned DepotDownloader release and allocate a fresh job workspace.
5. Run one process for the three depots using AppID 489830, matching ordered
   -depot and -manifest lists, -os windows, QR login and a distinct -loginid.
   Do not pass a shared -dir.
6. Show the Steam QR as an image overlay over the login controls. DepotDownloader
   3.4.0 pins QRCoder 1.6.0: dark modules are `██` and light modules are two
   spaces. Preserve both tokens, parse one output line per module row, and keep
   raw QR rows out of the text console. Runtime QR scanning still needs
   confirmation on the target machine. The worker also parses DepotDownloader's
   per-file completion percentages and displays progress for the active depot;
   this is not a weighted overall percentage and can pause during large files.
   The overlay × and Cancel download both use the same confirmation and stop
   only the DepotDownloader child. Capture the exit code and never persist the
   raw authentication transcript.
7. Check the three expected output roots, file types, symlinks, special files,
   path traversal, unexpected metadata, duplicate paths and partial files. A
   successful exit code alone is not proof of complete usable content.
8. **Verify Downloads & Prepare Install** revalidates all three depots and builds
   a separate sibling stage. Steam may remain open; MO2 and Skyrim must be
   closed.
9. **Backup Current Skyrim** creates an additional full copy beside the game,
   re-hashes the source and copy, and verifies file counts, size and executable
   version. This costs another game-folder worth of free space. Steam may remain
   open; MO2 and Skyrim must be closed. Source hashes before/after and a copied
   tree hash reject changes during the copy. Apply retains its own immediate
   rollback folder too.
10. **Protect Steam Manifest** creates an exact-byte backup of
    `appmanifest_489830.acf`, applies the current public build/depot metadata,
    sets `AutoUpdateBehavior=1`, and makes the patched ACF read-only. This is
    best-effort, not a guaranteed update lock. Steam, MO2 and Skyrim must be
    closed. Refuse to patch if pending update counters/workspaces or extra
    depots are present. The current public build metadata (checked 2026-12-03)
    is build `24914197`; source: [SteamDB app depots](https://steamdb.info/app/489830/depots/).
11. **Apply downgrade** still requires Steam, MO2 and Skyrim closed. The full
    original game folder is moved to an immediate rollback sibling and the
    staged game is installed and version-verified. The extra pre-Apply backup
    remains separate.
12. Provide separate **Restore game backup** and **Restore original manifest**
    actions. Restoring the ACF restores its exact original bytes and file mode;
    Steam may then detect a mismatch and schedule an update. Never auto-delete
    game or manifest backups.

## 7. Stage, backup and restore locations

The verified stage is a temporary sibling of the Skyrim game folder so Apply
can use same-filesystem directory renames. The separate pre-Apply backup
preserves symlinks as link text without following them; dangling Wyrd marker
links can therefore be backed up without trying to access their missing targets.
Special files and hard-linked regular files are still rejected. The explicit pre-Apply backup is a
separate full copy named `Skyrim Special Edition (Wyrd pre-Apply backup ...)`;
Apply retains the original game directory as its own immediate rollback folder
named `Skyrim Special Edition (Wyrd backup ...)`. The restore picker labels
these separately as **Pre-Apply snapshot** and **Apply rollback backup**.
The Steam manifest backup lives under
`$XDG_DATA_HOME/wyrd/downgrader/manifest-backups/`, not the Steam library.
Restore game backup and Restore original manifest are distinct operations.
Neither path includes or touches the AppID 489830 Proton prefix, saves, MO2
instances or profiles.

## 8. Proof gates

Completed on Bessy (2026-12-03):
- The pinned 3.4.0 Linux x64 asset passed its size/SHA-256, executable-version
  and ELF architecture checks and was installed under Wyrd's data directory.
- One QR-authenticated `-manifest-only` invocation returned the three pinned
  1.5.97 manifests and confirmed separate default output roots without
  downloading payload bytes.
- A full 1.6.1170 run downloaded and validated all three depots: 46 files,
  14.99 GiB total. The subsequent Verify Downloads & Prepare Install step
  produced a verified staging directory containing 46 unique files
  (14.99 GiB). This was confirmed by the user's Wyrd UI screenshots on
  2026-12-03.

Remaining proof gates:
1. The last observed QR runtime attempt displayed "QR unavailable". The parser
   was corrected to the pinned QRCoder 1.6.0 output, but a visible/scannable QR
   after that correction has not yet been confirmed.
2. Exercise the new separate game-backup action, including its copy/hash/version
   verification and cleanup on failure.
3. Exercise Steam manifest protection and exact ACF restoration against a real
   copied/test Steam library manifest before relying on it on the live library.
   Never test patch/restore while Steam, MO2 or Skyrim is running.
4. Exercise Apply and game-backup Restore, including injected swap/rollback
   failures. Confirm the manifest patch remains recoverable.
5. Exercise auth denial, unavailable manifests, cancellation, timeout, partial
   output, disk exhaustion, output mutation and unsafe filesystem entries.
6. Verify the standalone PyInstaller build contains the new manifest patcher
   module and existing verifier/release-pin resources when a standalone build
   is next performed.

Tests and CI remain paused by user request.

Tests and CI remain paused by user request. Do not run them without permission.

## Local verification on Bessy

The repository contains `tools/verify-depotdownloader.sh`, and both modes
were executed successfully on Bessy on 2026-12-03:

- `bash tools/verify-depotdownloader.sh --binary` downloaded the pinned Linux
  x64 release, checked exact byte size and SHA-256, validated ZIP paths/CRC,
  extracted only the executable, verified version `3.4.0` and its ELF x86-64
  architecture, and installed it under
  `$XDG_DATA_HOME/wyrd/tools/depotdownloader/3.4.0/`.
- `bash tools/verify-depotdownloader.sh --manifest-probe` authenticated via QR
  in a throwaway HOME. Steam returned 798 licences, AppInfo for AppID 489830
  on `public`, all three depot keys, and all three pinned 1.5.97 manifests.
  The helper confirmed the separate default output roots and zero payload bytes,
  then removed the temporary HOME and probe workspace. It did not touch Skyrim,
  Steam's desktop client data, compatdata or saves.

The manifest probe intentionally omitted `-remember-password` and ran under a
throwaway HOME, which the helper removed at exit. The refresh-token/Guard data
written by that probe was therefore confined to the temporary profile.

The implemented Wyrd checkbox is unchecked by default. When checked, the first
authentication uses `-qr -remember-password`; after Wyrd sees successful
AppInfo for AppID 489830, subsequent jobs use
`-username jasper180001 -remember-password`. When unchecked, Wyrd uses
`-qr` and clears only its own “session ready” preference. It never reads,
copies, exposes, backs up or deletes DepotDownloader's Isolated Storage.
A remembered-session run that exits nonzero clears Wyrd's reuse marker so the
next checked attempt returns to QR. The upstream remembered-login issue remains a
reason to keep this an explicit opt-in.

The executable and manifest-access proofs are complete. The full depot payload,
payload validation against real downloaded trees and staging-transaction
handoff remain unproven. Tests and CI were not run.
