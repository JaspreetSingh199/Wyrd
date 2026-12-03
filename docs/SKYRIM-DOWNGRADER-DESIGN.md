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

Authentication belongs to DepotDownloader and the user. Wyrd must never
persist, read, copy or log Steam passwords, Steam Guard codes, QR/session secrets
or authentication tokens. DepotDownloader's own QR authentication currently
writes refresh-token/Guard data to its .NET per-user Isolated Storage even when
-remember-password is omitted; that flag requests a persistent auth session
and enables later token reuse. Treat the upstream account store as sensitive
even without the flag. Do not promise stateless QR login. See
“Authentication and Steam account storage” below.

## Where components and data live

Wyrd-owned paths use the XDG data directory. Wyrd resolves this as
$XDG_DATA_HOME/wyrd, defaulting to ~/.local/share/wyrd when XDG_DATA_HOME is
unset.

Proposed layout (the adapter and state format are not implemented yet):

    $XDG_DATA_HOME/wyrd/
      tools/
        depotdownloader/
          <pinned-release>/
            DepotDownloader
            release-manifest.json
      downgrader/
        jobs/
          <job-id>/
            job.json
            depots/
              <depot-id>/
                <app-build-id>/
                  ...downloaded game files...
                  .DepotDownloader/
                    staging/
            diagnostics.txt

- **Tool binary:** Wyrd-managed, version-pinned Linux release, installed once
  under tools/depotdownloader/<pinned-release>/. Verify official release
  provenance and checksum before use. Do not silently replace it with a newer
  release.
- **Job workspace:** Each download gets a new unique job directory. Set that
  directory as the process working directory and omit DepotDownloader's -dir
  option. This keeps each run isolated and preserves separate default output
  for each depot.
- **Depot files:** Current upstream source creates default output beneath
  depots/<depot-id>/<app-build-id>/. The final path component is the app build
  number, not necessarily the manifest ID. Verify this layout against the exact
  pinned release before relying on it.
- **DepotDownloader metadata:** The upstream tool creates .DepotDownloader
  metadata and staging directories alongside its output. It also maintains a
  depot.config in the default download root. These are tool-owned job artefacts;
  Wyrd must not parse or rewrite them as its own state.
- **Wyrd job record:** job.json should contain only non-secret metadata:
  schema version, job ID, AppID, target version, ordered depot/manifest pairs,
  pinned DepotDownloader version, workspace-relative output paths, timestamps,
  process exit code, sanitized failure reason and verification/staging status.
  Never store passwords, QR URLs, Steam Guard codes, refresh tokens, cookies or
  raw authentication transcripts in this file.
- **Diagnostics:** Keep only bounded, sanitized diagnostics for that job. Do
  not persist unfiltered stdout/stderr: interactive authentication output and
  account/session details must not become Wyrd logs.
- **Game stage and backup:** The verified stage and full backup remain siblings
  of the Skyrim installation on the same filesystem. They are not placed in
  the Steam library's depot cache or the Wyrd download workspace. The existing
  transaction owns their names, checks and rollback.

After staging and exact executable verification, the independent stage is
sufficient for Apply. Keep the source job workspace until Apply succeeds or the
user explicitly discards it, so a failed swap can be investigated or retried.
After a successful Apply, offer explicit cleanup of the large downloaded depot
payload; retain the small non-secret job summary. Never auto-delete a backup.

## Authentication and Steam account storage

DepotDownloader authenticates independently of the Steam desktop client. QR
login lets the user approve the same Steam account from the Steam mobile app;
it does **not** import or reuse the desktop client's logged-in session. The
account used must own the Skyrim licence and Steam may still deny access to
particular historical manifests.

The current upstream source was inspected at:

- Program.cs: loads account.config through AccountSettingsStore.LoadFromFile().
- AccountSettingsStore.cs: stores LoginTokens and GuardData in a .NET per-user,
  per-assembly Isolated Storage file named account.config. The location is
  controlled by the .NET runtime and OS; it is **not** the current working
  directory and is not the Wyrd job folder. The store is protobuf-serialized
  and compressed; the inspected store code does not itself add encryption.
  Do not assume this file is encrypted at rest.
- Steam3Session.cs: after successful QR authentication, saves the returned
  refresh token and any new Guard data to that account store.
- ContentDownloader.cs and DownloadConfig.cs: -remember-password requests a
  persistent Steam auth session and makes the saved login token available for
  later runs. The flag name is misleading: the stored login material is a
  refresh/login token, not the user's literal password.

**Important correction to the simple “QR means nothing is stored” assumption:**
the inspected upstream QR flow saves account settings after successful
authentication even when -remember-password is not supplied. Without that
flag, the tool does not request a persistent session and does not use the saved
token on subsequent normal runs, but a local account-settings write still
occurs. Wyrd must treat the upstream Isolated Storage as sensitive regardless.
Do not promise a stateless one-time login unless a pinned release is proven to
provide one.

Wyrd must never read, copy, move, log, expose, or independently back up this
Isolated Storage. The tool owns it. Wyrd should not delete it as part of job
cleanup or application reset. If a remembered session is offered later, it must
be an explicit opt-in with clear disclosure that DepotDownloader stores
revocable authentication material outside Wyrd's job directory. Users can
revoke sessions through Steam's account security controls; Wyrd should provide
guidance rather than manipulating Steam's session store.

To keep the desktop Steam connection separate, use a distinct DepotDownloader
-loginid when needed and verify concurrent-login behaviour on the target Steam
client version. Do not assume that logging DepotDownloader into the same
account is automatically isolated from the desktop connection.

## Intended end-to-end flow

1. Scan Skyrim and read the installed executable version. Do not change the
   selected Proton runtime or touch AppID 489830 compatdata.
2. Resolve one supported target from the pinned catalogue, including all three
   ordered depot/manifest pairs.
3. Verify the pinned DepotDownloader executable and create a fresh Wyrd job
   workspace with a free-space check.
4. Start the process directly (no shell interpolation) with AppID 489830, all
   three depot IDs and matching manifest IDs, -os windows, QR authentication
   and a distinct LoginID. Keep output paths separate by using the default
   layout; do not pass a shared -dir.
5. Present the QR/authentication interaction in a dedicated process console or
   terminal surface. Keep the Qt UI responsive, support cancellation, capture
   the exit code, and sanitize output before displaying or retaining it.
6. Independently validate the exact three output roots, expected files,
   directories and file types. Reject symlinks, special files, traversal paths,
   unexpected metadata, ambiguous roots and partial downloads. A successful
   process exit alone is not enough.
7. Pass only validated per-depot directories to the existing staging
   transaction. Verify duplicate paths and the staged SkyrimSE.exe version.
8. Require explicit confirmation and a closed Steam/MO2/Skyrim process state
   before the existing backup-preserving Apply. Keep Restore as a separate,
   explicit action.
9. Offer job-payload cleanup only after verified Apply; never silently delete
   the original game backup or touch Steam's own files.

This is a proposed integration/storage contract, not a claim that the adapter,
QR display, job manager, binary installer or new UI already exists.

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
