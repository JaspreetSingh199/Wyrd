
# DepotDownloader Integration and Storage Plan

This document specifies how Wyrd will use SteamRE DepotDownloader for the
Skyrim SE full-depot downgrader. It describes the intended design; it does not
mean the adapter, installer, QR surface or replacement UI has been implemented.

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

The current upstream source was inspected:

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
6. Provide a dedicated console/terminal surface for QR approval and tool output.
   Keep Qt responsive, allow cancellation, capture the exit code and sanitize
   all output before it reaches the UI/logs.
7. Check the three expected output roots, file types, symlinks, special files,
   path traversal, unexpected metadata, duplicate paths and partial files. A
   successful exit code alone is not proof of complete usable content.
8. Pass only validated per-depot roots to prepare_staging_directory(). Verify
   identical duplicate paths and exact staged SkyrimSE.exe target version.
9. Require Steam, MO2 and Skyrim closed before explicit Apply. The existing
   transaction preserves the full original game folder and rolls back if
   installed-version verification fails.
10. Keep the job workspace if download, staging or Apply fails. After a
    successful Apply, offer explicit cleanup of large depot payloads while
    retaining a small non-secret job summary. Never auto-delete the game backup.

## 7. Stage, backup and restore locations

The existing transaction builds the verified stage as a temporary sibling of
the Skyrim game folder so Apply can use same-filesystem directory renames. The
original entire game folder is retained as a timestamped sibling Wyrd backup.
Restore moves the backup back into place while retaining the currently installed
folder. These locations remain outside the AppID 489830 Proton prefix and never
include saves, MO2 instances or profiles.

## 8. Proof gates

Before wiring the new UI:
1. Pin an official release, Linux asset and checksum.
2. Verify the binary version/runtime on CachyOS.
3. Run one manifest-only query for a pinned Skyrim depot.
4. Run all three pinned depot/manifest pairs in one isolated job workspace.
5. Confirm exact per-depot output paths and account-store behaviour.
6. Confirm QR auth does not disconnect the desktop Steam session when using
   the selected LoginID.
7. Exercise auth denial, unavailable manifests, cancellation, timeout, partial
   output, disk exhaustion, output mutation and unsafe filesystem entries.
8. Feed valid outputs through the retained staging transaction.

Tests and CI remain paused by user request. Do not run them without permission.
