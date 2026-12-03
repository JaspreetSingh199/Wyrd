# Skyrim Special Edition Downgrader

## Direction

The old Steam Client Console workflow has been retired. Wyrd will use the
official [SteamRE DepotDownloader](https://github.com/SteamRE/DepotDownloader)
as the download engine. Wyrd should orchestrate it, not reimplement Steam's
authentication, depot protocol, CDN transport, chunk verification or decryption.

The replacement integration is being rebuilt. Do not reintroduce the old
Copy command → paste into Steam Console → Mark complete workflow, Steam CEF
inspection, Steam startup automation, or manual Steam depot-cache discovery.

## Supported game and targets

- Steam AppID: `489830`
- Game depots: `489831`, `489832`, `489833`
- Full-downgrade targets: `1.5.97.0`, `1.6.640.0`, `1.6.1170.0`
- Manifest IDs remain pinned together in `qt-ui/skyrim_depot_catalog.py`.
- The target catalogue is data only. A manifest ID or successful downloader exit
  is not proof that a deployable Skyrim runtime was produced.

## DepotDownloader integration contract

The implementation should call the official DepotDownloader executable as an
external process. It must not implement the Steam network protocol itself.

The investigated command shape is one invocation for all three depots, with
matching ordered depot and manifest lists, Windows payload selection
(`-os windows`), and no shared `-dir`. The process working directory should
be a fresh Wyrd-owned workspace so DepotDownloader's normal per-depot output
layout remains separate. A shared output directory would hide conflicting
relative paths behind its overwrite behavior and is not acceptable.

Before integrating a release, verify its official provenance, pinned version
and distribution checksum. Confirm the exact output layout of that release
rather than assuming it. Treat all downloaded paths and files as untrusted:
reject symlinks, special files, traversal paths, unexpected metadata and
ambiguous depot roots. Do not write into Steam's own depot cache or the game
installation while downloading.

Authentication belongs to DepotDownloader and the user. Wyrd must never persist
or log Steam passwords, Steam Guard codes, QR/session secrets or authentication
tokens. Do not enable password remembering in the initial integration. Do not
put secrets in process arguments, settings or diagnostic logs. Authentication
prompts and interactive 2FA need a deliberate UI/terminal design before
shipping the feature.

## Wyrd-owned deployment transaction

The downloader and deployment are separate stages:

1. Detect the Skyrim game directory and read the installed
   `SkyrimSE.exe` runtime version.
2. Select one supported pinned target.
3. Run DepotDownloader in a unique Wyrd-owned workspace. Keep the three depot
   outputs separate and capture exit status plus sanitized diagnostics.
4. Validate all expected depot outputs and their filesystem types.
5. Pass only validated per-depot directories to
   `skyrim_downgrade_transaction.prepare_staging_directory()`.
6. Wyrd merges unique files into a separate sibling staging directory. Identical
   overlapping files are accepted; differing duplicates, symlinks and special
   files are rejected. The staged `SkyrimSE.exe` must report the exact selected
   runtime version before Apply is enabled.
7. Apply requires explicit confirmation and Steam, MO2 and Skyrim to be closed.
   The complete current game folder is retained as a sibling backup. The
   directory swap verifies the installed executable and attempts rollback if
   verification fails.
8. Restore remains an explicit operation and retains the currently installed
   game folder as well.

The stage/apply/backup/rollback/restore implementation in
`qt-ui/skyrim_downgrade_transaction.py` is retained. It is downloader-agnostic
and must remain isolated from the AppID 489830 Proton prefix, saves, MO2
instances, profiles and Steam settings.

## Proof gates before UI integration

1. Pin and verify an official DepotDownloader release and its checksum.
2. Confirm the selected binary/runtime works on the supported Linux environment.
3. Run a manifest-only request for one known Skyrim depot/manifest using
   Windows OS selection.
4. Download one target's three pinned depots in one invocation into a temporary
   Wyrd-owned workspace. Verify the exact per-depot folder layout and ensure
   authentication works for a licensed account.
5. Feed the verified output paths through Wyrd's existing staging transaction
   and confirm duplicate conflict detection plus exact executable-version
   verification.
6. Exercise cancellation, nonzero exit, auth denial, unavailable manifest,
   CDN timeout, interrupted/partial output, disk exhaustion, output mutation and
   unsafe filesystem entries. Fail closed in every case.

Do not bundle or auto-update DepotDownloader until its GPL-2.0 distribution and
update implications have been explicitly reviewed. Do not run tests or CI while
they remain paused by the user.
