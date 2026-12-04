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
and the ELF header confirmed a 64-bit little-endian x86-64 executable. It was
installed at `~/.local/share/wyrd/tools/depotdownloader/3.4.0/DepotDownloader`.
The host reported the .NET runtime as `9.0.0 on CachyOS`.

The official build workflow at the pinned tag publishes Linux x64 using
dotnet publish with PublishSingleFile=true, --self-contained and runtime
linux-x64. The Bessy run confirms this is the correct executable architecture
for the user's CachyOS host.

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

## DepotDownloader integration contract

The implemented workflow calls the official DepotDownloader executable as an
external process; it does not implement Steam's network protocol.

The command is one invocation for all three depots, with matching ordered depot
and manifest lists, Windows payload selection (`-os windows`), a fresh random
nonzero `-loginid`, and no shared `-dir`. The first login uses QR. The UI
offers an unchecked-by-default **Remember Steam login (-remember-password)**
checkbox: when selected, the first QR login requests a persistent session and
subsequent runs use `-username jasper180001 -remember-password`. If the
remembered-session run exits nonzero, Wyrd clears its own reuse marker and
the next checked attempt returns to QR. Unchecking the box also clears only
that Wyrd marker; it does not delete upstream account data.

The manifest-only proof completed on Bessy: all three pinned 1.5.97 manifests
were returned, separate default output roots were confirmed, and no payload
bytes were downloaded. A full payload download is the next proof gate.

Use the 3.4.0 Linux x64 release pin in qt-ui/depotdownloader_release.json.
The GitHub asset API publishes no digest and the tag/commit are unsigned; the
expected SHA-256 is corroborated by two downstream pins and checked by
tools/verify-depotdownloader.sh before extraction. The binary and manifest
proof passed on Bessy. Treat downloaded paths and files as untrusted:
reject symlinks, hard links, special files, traversal paths, partial artifacts
and ambiguous depot roots. DepotDownloader's own .DepotDownloader metadata is
validated separately and excluded from the deployed game tree. Do not write
into Steam's own depot cache or the game installation while downloading.

Authentication belongs to DepotDownloader and the user. Wyrd must never
persist, read, copy or log Steam passwords, Steam Guard codes, QR/session secrets
or authentication tokens. The UI's explicit Remember Steam login checkbox
controls whether Wyrd asks DepotDownloader for a persistent session and reuses
it on subsequent runs. DepotDownloader's own QR authentication currently
writes refresh-token/Guard data to its .NET per-user Isolated Storage even when
-remember-password is omitted; the flag requests a persistent auth session
and enables later token reuse. Treat the upstream account store as sensitive
even without the flag. Do not promise stateless QR login. See
“Authentication and Steam account storage” below.

## Where components and data live

Wyrd-owned paths use the XDG data directory. Wyrd resolves this as
$XDG_DATA_HOME/wyrd, defaulting to ~/.local/share/wyrd when XDG_DATA_HOME is
unset.

Implemented source layout (one unique job per download):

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
cleanup or application reset. The remembered-session option is an explicit opt-in with clear disclosure that
DepotDownloader stores revocable authentication material outside Wyrd's job
directory. The first QR login uses `-remember-password` only when the box is
checked. Later remembered attempts use the known account name and saved token;
unchecking the box clears Wyrd's “session ready” marker but never manipulates
the upstream Isolated Storage. Users can
revoke sessions through Steam's account security controls; Wyrd should provide
guidance rather than manipulating Steam's session store.

To keep the desktop Steam connection separate, use a distinct DepotDownloader
-loginid for each process. On Bessy, the user observed that the desktop Steam
client remained working after the QR-authenticated manifest probe. Recheck this
if the Steam client or DepotDownloader release changes; do not assume that
logging into the same account is automatically isolated.

## Implemented end-to-end flow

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
5. Present the QR/authentication interaction as an image overlay over the login
   controls. DepotDownloader 3.4.0 pins QRCoder 1.6.0, which uses two characters
   for both dark modules (`██`) and light modules (`  `). Preserve whitespace,
   parse one printed line per module row, render a scannable image and suppress
   raw QR text in the console.
   The overlay × and Cancel download actions share the same confirmation and
   stop only the DepotDownloader child. Keep the Qt UI responsive, capture the
   exit code, and do not persist the raw authentication transcript.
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

The source integration, job manager, download worker, validation adapter,
in-page QR image overlay and Downgrader UI are implemented on `v1-extension-downgrader`. The pinned binary
and all-three-manifest probe passed on Bessy. The actual three-depot payload
download, validation of real payload trees and staging handoff remain unproven.
Tests and CI remain paused.

## Wyrd-owned deployment transaction

The download, staging, backup, manifest protection and game swap are separate,
explicit steps:

1. Detect the Skyrim game directory and read the installed
   `SkyrimSE.exe` runtime version.
2. Select one supported pinned target.
3. Run DepotDownloader in a unique Wyrd-owned workspace. Keep the three depot
   outputs separate and capture exit status plus sanitized diagnostics.
4. Validate all expected depot outputs and their filesystem types.
5. **Prepare Install Folder** revalidates the depot trees, checks
   space beside the game, and combines unique files into a separate sibling
   staging directory. Identical overlaps are accepted; differing duplicates,
   symlinks and special files are rejected. The staged `SkyrimSE.exe` must
   report the exact selected runtime version. Steam may remain open for this
   step; MO2 and Skyrim must be closed.
6. **Backup Current Skyrim** creates an additional full copy of the currently
   installed game beside it. Wyrd hashes the source and copied tree, compares
   file counts/bytes/digests, and checks the backup executable version. This
   separate copy costs approximately one additional game-folder worth of free
   space. Steam may remain open; MO2 and Skyrim must be closed. The copy hashes
   the source before and after and verifies the copied tree, refusing a moving
   or inconsistent source. Apply will also keep its own immediate atomic rollback
   folder.
7. **Protect Steam Manifest** backs up the original
   `appmanifest_489830.acf`, updates its build/depot metadata to the current
   public branch metadata, sets `AutoUpdateBehavior=1`, and makes the patched
   ACF read-only. This is an unofficial best-effort workaround, not a
   guaranteed update lock. It requires Steam, MO2 and Skyrim closed. The
   patcher refuses if a Steam download/temp workspace or pending-update byte
   counters exist, or if the appmanifest includes depots outside the three
   standard English depots.
8. **Apply downgrade** requires explicit confirmation and Steam, MO2 and Skyrim
   closed. The complete current game folder is moved to a separate sibling
   rollback folder; the staged folder is swapped into place and its executable
   version is verified. If verification fails, Wyrd attempts to restore the
   original folder.
9. **Restore game backup** restores the separately created game copy while
   retaining the currently installed folder. **Restore original manifest**
   restores the exact original ACF bytes and original file mode. Restoring the
   original manifest may allow Steam to detect and schedule an update.

The pre-Apply backup hashes regular files, directories and symlinks as distinct
entry types. It copies symlinks without following their targets, including
dangling links. It continues to reject sockets, devices, FIFOs and hard-linked
regular files. This preserves the full filesystem tree without reading through
a link into an external path.

The stage/apply/backup/rollback/restore implementation in
`qt-ui/skyrim_downgrade_transaction.py` is downloader-agnostic and must remain
isolated from the AppID 489830 Proton prefix, saves, MO2 instances and profiles.

### Creation Club preservation and source-snapshot binding

The stage is no longer a depot-only copy. Before staging, Wyrd inventories the
installed game directory and computes a full-tree SHA-256 snapshot plus a
separate Creation Club inventory fingerprint. The CC inventory includes
regular files under `Data/` whose relative path has a component beginning
with `cc` (case-insensitive), and the root `Skyrim.ccc` registration file.
Symlinks, special entries in CC paths, unsafe `.ccc` entries and malformed
UTF-8 are rejected. Wyrd does not follow CC symlinks.

Staging still copies and verifies all three historical depot payloads. It then
copies the installed CC-prefixed files and `Skyrim.ccc` into the stage. If a
CC-prefixed path exists in both the historical depot payload and the installed
game with different hashes, the installed CC copy wins to preserve the user's
existing content. Wyrd records the exact conflicting paths and presents an
explicit warning before Apply. This is a preservation choice, **not a runtime
compatibility check**; the user must acknowledge the warning. Every plugin
entry in `Skyrim.ccc` must exist in the staged `Data` tree or staging fails.

The stage result records:
- the original executable version and full-game tree SHA-256;
- the CC inventory SHA-256, file count, plugin registration count and size;
- exact depot/CC same-path conflict list.

The full-game snapshot is recalculated after staging. If the installed game or
CC inventory changes while staging, the stage is discarded. The separate
pre-Apply backup must match the exact same source tree and CC inventory. Apply
re-hashes the backup and live game, rechecks the executable version and CC
inventory, and refuses to swap if Steam has replaced/repaired the game or any
other source file has changed since staging. This specifically prevents a
completed stage from being applied against a different full Steam installation.

Only the identified CC payload and `Skyrim.ccc` are copied into the new stage.
Unknown files and manually installed non-CC files are retained in the full
rollback/pre-Apply backups, but are not automatically merged into the active
stage. This avoids blindly carrying arbitrary files into an older runtime.
MO2-managed mods should remain in their MO2 instance; Wyrd does not migrate
them into the game directory.

The transaction boundary itself requires the source full-tree hash, CC
inventory fingerprint, source executable version and recorded depot-conflict
list. Calls that omit any of these fields are refused, even if a caller bypasses
the Qt workflow. A non-empty conflict list also requires an explicit
acknowledgement flag; the UI confirmation is not the only enforcement layer.

### ContentCatalog handling (read-only)

The AppID 489830 Proton prefix remains outside Wyrd's write scope. Wyrd now
locates `ContentCatalog.txt` under the existing
`steamapps/compatdata/489830/pfx/drive_c/users/*/AppData/Local/Skyrim Special Edition/`
tree and inspects the post-1.7 `AchievementSafe` marker. If that marker is
present, Apply asks the user to stop and acknowledge the compatibility risk.
The transaction checks the catalog again immediately before the directory
swap. Wyrd does **not** rename, delete, back up, move or otherwise modify the
catalog or Proton prefix. The user must handle this file manually outside Wyrd
if required, preserving the original. This keeps the prior no-touch-prefix
constraint intact.

### Rebuilding a stage from an existing download

A job that is already staged or was previously applied can rebuild its install
stage from the same validated depot payload without downloading again. This is
important when Steam has replaced/repaired the live game or when a job was
created by the older depot-only stage implementation. Rebuilding takes a fresh
full-game and CC snapshot from the currently detected installation. The
existing stage is retained until a replacement stage has been successfully
recorded. Any old pre-Apply backup must be recreated if its source SHA does not
match the new stage snapshot. A previously applied job must not be treated as
already applied once the user explicitly starts this new staging cycle; the
job returns to the staged state and must pass all current backup, manifest and
conflict acknowledgements again.

### Stronger Apply-time Steam checks

Apply no longer trusts only the UI's cached "read-only" state. The background
worker reopens and parses the live `appmanifest_489830.acf` and verifies:
- its exact path and SHA-256 fingerprint recorded at protection time;
- AppID, install directory, fully-installed state, public build and target build;
- the three expected current public depots and manifest IDs/sizes;
- read-only mode and no pending update workspaces/counters;
- the original ACF backup's location, metadata and SHA-256.

A missing fingerprint, changed manifest, pending Steam work or invalid original
backup blocks Apply. The pre-existing caveat still applies: Steam runs as the
same user and may override unofficial file permissions later; this check is
not a permanent update lock.

### Steam manifest update protection

The patcher is `qt-ui/steam_manifest_patcher.py`. Its current public metadata
was checked against SteamDB on 2026-12-03: [Skyrim SE public branch and depot
catalogue](https://steamdb.info/app/489830/depots/), [depot 489831](https://steamdb.info/depot/489831/),
[depot 489832](https://steamdb.info/depot/489832/) and
[depot 489833](https://steamdb.info/depot/489833/). The public build ID is
`24914197`; the three standard English depot manifest IDs are
`4940892828028256588`, `5728778377666085157` and
`4886117324142477814`.

The patcher keeps a timestamped exact-byte ACF backup and metadata under
`$XDG_DATA_HOME/wyrd/downgrader/manifest-backups/`. It does not modify
`localconfig.vdf`, Steam depot cache, game payload, compatdata or saves. It
fails closed if Steam/MO2/Skyrim are running, a `downloading/489830` or
`temp/489830` workspace exists, pending-update byte counters are nonzero,
the manifest is not fully installed, or extra/missing depots are present.

The patched ACF is made read-only, but this is not a security boundary: Steam
runs as the same user and may override it. Steam's official documentation says
the supported “Only update this game when I launch it” setting temporarily
defers updates and that launching the game can force the update
([Steam Support](https://help.steampowered.com/en/faqs/view/71AB-698D-57EB-178C)).
Do not claim that the patcher can permanently block all future updates. Never
launch Skyrim through Steam or use Verify Integrity while relying on this
best-effort protection without first considering that Steam may update it.

## Proof gates after source implementation

Completed on Bessy (2026-12-03):
1. Pinned release integrity, executable version and Linux x86-64 checks.
2. QR-authenticated requests for all three pinned 1.5.97 manifests in one
   manifest-only invocation. Steam enumerated 798 licences, AppInfo for AppID
   489830 on `public`, and `OK` keys for all three Skyrim depots. Each manifest
   was returned, separate default output roots were confirmed, and payload
   bytes downloaded were zero.
3. The user confirmed the desktop Steam client remained working after the
   independent DepotDownloader login.
4. The source Downgrader page, job/workspace manager, remember-login checkbox,
   process worker, payload validator and staging/apply/restore integration have
   been added to this branch. The standalone spec now includes the verifier
   script and release pin.

Remaining proof gates:
5. Run a full three-depot 1.5.97 payload download on Bessy. The catalogue
   estimates about 20 GB; the user reported 184 GiB free on the download
   filesystem. The Wyrd UI repeats a free-space check and requires a 25% reserve.
6. Validate the actual payload output and run the real depot trees through the
   retained staging transaction. Confirm duplicate-path handling and exact
   staged `SkyrimSE.exe` version `1.5.97.0`.
7. Exercise cancellation, nonzero exit, auth denial, unavailable manifest,
   CDN timeout, interrupted/partial output, disk exhaustion, output mutation and
   unsafe filesystem entries. Fail closed in every case.

Tests and CI remain paused by user request.

Do not bundle or auto-update DepotDownloader until its GPL-2.0 distribution and
update implications have been explicitly reviewed. Do not run tests or CI while
they remain paused by the user.


## Bessy release verification

Run the committed helper from the repository root (the user uses fish, so
invoke it explicitly through bash):

    bash tools/verify-depotdownloader.sh --binary
    bash tools/verify-depotdownloader.sh --manifest-probe

The first step was completed on Bessy: the pinned archive integrity, binary
version and ELF architecture checks passed, and the executable was installed.
The second step was also completed: the three pinned 1.5.97 manifests were
returned, the three per-depot output roots were confirmed, and the tool reported
zero payload bytes. The helper removed its temporary authentication profile and
workspace. The full payload download and staging handoff remain the next gates.
