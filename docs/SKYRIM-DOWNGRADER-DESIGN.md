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

## Ownership

- Steam owns the installed game and its registered library.
- SteamCMD authenticates with Valve and downloads the requested depots.
- Wyrd orchestrates preflight, download staging, backup, verified deployment and
  restore.
- MO2 continues to own profiles, mods, downloads, load order and virtual filesystem
  behaviour. A base-game downgrade is not an MO2 mod and must not be installed into
  an MO2 mod directory.

Wyrd must never ask for, store, log or transmit a Steam password or Steam Guard code.
Authentication must be performed directly in SteamCMD's interactive session.

## Read-only detection

The installed runtime is read from the PE VERSIONINFO resource in
`SkyrimSE.exe`. The Steam appmanifest is useful for identifying the install and
build ID, but it is not the authority for the executable runtime version.

Detection must not start Proton, Wine, SteamCMD or modify any files.

## Planned downgrade transaction

1. Verify the detected game is the Steam AppID 489830 installation and the selected
   target has a known manifest set.
2. Require the user to close Steam, MO2 and Skyrim. Wyrd does not kill or restart
   these processes.
3. Check available space for SteamCMD depot downloads and a complete staged game
   directory. Check that the game directory and staging location are on the same
   filesystem for the final rename.
4. Download the target's complete set of depots using Valve SteamCMD. Keep downloads
   in Wyrd-owned storage and retain them after a failed operation for diagnosis or
   retry.
5. Assemble a clean staged game directory beside the installed game. Detect
   conflicting depot paths and fail closed if conflicting files are not identical.
6. Read the staged `SkyrimSE.exe` version and require an exact match for the
   selected target before changing the installed game.
7. Rename the current game directory to a unique, clearly named backup directory.
   Rename the verified staged directory into the original install path. If the
   second rename fails, attempt to put the original directory back immediately.
8. Verify the installed executable version again. Keep the full original backup
   until the user explicitly removes it or restores it.

The UI must show the source version, target version, game path, backup path, free
space estimate, files/depots to be applied, and the consequences before the user
confirms the deployment.

## Explicit non-goals and safety constraints

- Never reset, replace, initialize or write to Steam compatdata/AppID 489830.
- Never copy, move, migrate, symlink or otherwise alter saves.
- Never modify MO2 instances, profiles, mods, downloads, storage or load order.
- Never change the selected Proton runtime.
- Never edit Steam `localconfig.vdf`, appmanifest files or update policy silently.
  The user will receive instructions to prevent Steam from automatically replacing
  the downgraded game.
- Never delete the Proton `ContentCatalog.txt` or other prefix data.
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
