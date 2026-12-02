# Skyrim Special Edition Downgrader — V1 design

## Scope

The first Wyrd downgrader targets the Steam edition of Skyrim Special Edition (AppID
489830). The initial full-downgrade targets are:

- 1.5.97.0
- 1.6.640.0
- 1.6.1170.0

This is a full depot downgrade. Best of Both Worlds patching is a separate operation
and is not included in this first implementation. Creation Kit downgrades and GOG
installations are out of scope.

## Ownership and authentication

- Steam owns the installed game, its registered library and its depot-download cache.
- The signed-in Steam desktop client downloads the requested depots through its
  built-in Console and `download_depot` command.
- Wyrd prepares the commands, opens the Steam Console, copies one command at a time,
  discovers and inspects the resulting depot folders, then orchestrates preflight,
  staging, backup, verified deployment and restore.
- MO2 continues to own profiles, mods, downloads, load order and virtual filesystem
  behaviour. A base-game downgrade is not an MO2 mod and must not be installed into
  an MO2 mod directory.

Wyrd must never ask for, store, log or transmit a Steam password or Steam Guard code.
Authentication stays entirely inside the user's already signed-in Steam client.

## Steam Client download workflow

1. Steam may already be running or closed. Wyrd starts it if needed and opens its
   Console automatically. MO2 and Skyrim must remain closed.
2. Before a new download session starts, Wyrd checks free space on the Skyrim
   library filesystem. It reserves the pinned estimate for the depot download
   (about 20 GB), a staging-copy proxy based on the current game-folder size,
   and a safety margin. Resuming a saved session skips this initial estimate
   because depot data may already have consumed the reserved space.
3. Wyrd displays all three pinned `download_depot 489830 <depot> <manifest>`
   commands as numbered rows, each with its own Copy and Mark complete actions.
4. Start / resume download opens Steam Console and copies depot 1 automatically.
   The exact commands remain visible so any eligible row can be copied again.
5. The user pastes and runs each command in Steam Console. Wyrd cannot read the
   Console output; the user waits for Steam's `Depot download complete` message,
   then marks that numbered row complete in Wyrd.
6. A later depot's Copy action remains locked until the previous depot is confirmed
   complete. Wyrd persists each row's copied and completed state independently,
   including across application restarts.
7. The Verify depots & stage action stays unavailable until all three rows are
   confirmed complete and Steam, MO2 and Skyrim are closed.
8. Wyrd locates the Steam Client content folders under the detected Steam library
   and common Linux Steam locations. The Console's completion message is the source
   of truth for the exact path if the user's setup uses a non-standard location.
   Wyrd fails closed if it cannot find one unambiguous content root or all three
   non-empty depot folders.
9. Wyrd does not delete, move, rename or clean Steam-owned depot directories. Old
   or partial cached depot folders are not silently modified by Wyrd.
10. Before writing the stage, Wyrd measures the unique relative-file payload across
    all three depots and checks free space on the target staging filesystem. It
    requires the measured staged payload plus a safety reserve. Symlinks and
    special files are rejected. The stage is created beside the game on the same
    filesystem so final deployment can use directory renames.
11. The files are copied into a separate Wyrd staging directory beside the game.
    Duplicate relative paths are accepted only when their contents are byte-identical.
12. Wyrd reads the staged `SkyrimSE.exe` version and requires an exact match for
    the selected target before any installed game file is changed.

The Steam Console's completion output is not programmatically available to Wyrd.
The workflow therefore combines the user's explicit completion confirmation,
read-only depot-folder checks, and the authoritative staged executable-version
check. Wyrd never interprets the presence of a folder alone as proof that a
downgrade succeeded.

## Read-only detection

The installed runtime is read from the PE VERSIONINFO resource in
`SkyrimSE.exe`. The Steam appmanifest is useful for identifying the install and
build ID, but it is not the authority for the executable runtime version.

Detection must not launch Proton or Wine, modify any files, or start an
authentication session.

## Planned downgrade transaction

1. Verify the detected game is the Steam AppID 489830 installation and the selected
   target has a known manifest set.
2. Require Steam, MO2 and Skyrim to be closed before staging, applying or restoring.
   Wyrd does not kill or restart these processes.
3. Before staging, measure the exact unique depot payload and require free space
   for that complete staged directory plus a safety reserve. Before download,
   the initial estimate reserves the approximate depot download size plus a
   staging-size proxy based on the installed game folder.
4. Assemble a clean staged game directory from all three verified depot folders.
   Detect conflicting depot paths and fail closed if conflicting files are not
   identical.
5. Read the staged `SkyrimSE.exe` version and require an exact match for the
   selected target before changing the installed game.
6. The Apply confirmation shows the source and target versions, installed game
   path, verified stage path, staged payload size and file count, recorded free
   space values from the staging preflight, and the exact sibling backup destination.
7. Rename the current game directory to that backup directory. Rename the verified
   staged directory into the original install path. If the second rename fails,
   attempt to put the original directory back immediately.
8. Verify the installed executable version again. Keep the full original backup
   until the user explicitly removes it or restores it.

The deployment is a same-filesystem directory rename: the original game directory
is retained as a full backup without making an additional copy at apply time. The
confirmation explains that the original backup remains on disk until the user
explicitly removes or restores it, and warns that Steam may later update the game.

## Explicit non-goals and safety constraints

- Never reset, replace, initialize or write to Steam compatdata/AppID 489830.
- Never copy, move, migrate, symlink or otherwise alter saves.
- Never modify MO2 instances, profiles, mods, downloads, storage or load order.
- Never change the selected Proton runtime.
- Never edit Steam `localconfig.vdf`, appmanifest files or update policy silently.
  The user will receive instructions to prevent Steam from automatically replacing
  the downgraded game.
- Never delete the Proton `ContentCatalog.txt` or other prefix data.
- Never delete or mutate Steam Client depot-cache directories.
- Never run a partial downgrade after a failed download, failed verification,
  ambiguous path, symlink, active game process or insufficient disk space.
- A downgrade changes the Steam game directory. Root-level third-party files in the
  original folder remain in the full backup; they are not silently copied into the
  clean downgraded installation.

## Manifest source

The initial manifest catalogue is based on the Skyrim SE Steam depot definitions in
Jackify Game Downgrader v0.2.7 (GPL-3.0), released 2026-11-30:

https://github.com/Omni-guides/JackifyGameDowngrader/tree/v0.2.7/games/skyrim_se.json

Manifest IDs are time-sensitive Steam metadata. They must be treated as a versioned
catalogue, validated by downloaded executable version, and updated deliberately.
The catalogue must never be trusted as proof that a downgrade succeeded.


## Steam CEF capability investigation

Wyrd includes an optional, read-only inspection path for an already-enabled Steam
CEF remote-debugging endpoint.

- Candidate HTTP endpoints are restricted to loopback and the configured candidate
  ports (8080, 1337 and 9222).
- Wyrd looks for a `SharedJSContext` target in the CEF target listing.
- If found, Wyrd validates that the supplied WebSocket debugger URL uses the
  same loopback host and port and the expected `/devtools/` path.
- The bridge inspection uses one fixed Chrome DevTools Protocol
  `Runtime.evaluate` request containing `typeof` checks for
  `SteamClient.Console`, `ExecCommand` and `RegisterForSpewOutput`.
- A separate 15-second passive test uses Chrome DevTools Protocol
  `Runtime.enable` and `Runtime.addBinding`, then registers a temporary
  `RegisterForSpewOutput` callback which forwards only the event category into
  the CDP binding. The CDP client counts `Runtime.bindingCalled` backend events
  separately from `Runtime.consoleAPICalled` CEF Console events.
- The callback type definition describes callback values as
  `{ spew, spew_type }` and the return value as an object exposing
  `unregister()`. Wyrd never forwards or stores the `spew` field or Console
  argument text; it retains only bounded event counts by category.
- The passive test explicitly calls `unregister()` and has a Steam-side expiry
  timer as a fallback if the CDP connection drops. The callback is bounded and
  temporary; no listener is intended to persist after the test.
- Neither the bridge inspection nor the passive listener calls
  `ExecCommand`, executes caller-supplied JavaScript, modifies Steam files,
  enables debugging, or restarts Steam.
- These are experimental compatibility checks. The Steam CEF JavaScript API is
  undocumented and version-dependent; observing spew events does not yet prove
  that a depot command can be executed or that download completion can be parsed reliably.
- The regular numbered Copy / Mark complete workflow remains the supported
  fallback. No automatic depot execution is enabled by this probe.

The CDP endpoint exposes a powerful Steam UI context. Any future execution
prototype must remain explicitly opt-in, loopback-only, constrained to the
pinned Wyrd-generated depot commands, and must verify backend completion before
advancing. Wyrd must not patch Steam's web-helper launcher or silently enable
remote debugging.
