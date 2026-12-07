# Wyrd virtual deployment contract

## Production scope

Wyrd's registered Skyrim MO2 launch uses a fresh, private rootless FUSE OverlayFS session. The physical Skyrim installation is the immutable lower directory. The session owns its unique upper, work and mount paths; MO2 and its child processes run inside the private mount namespace.

The managed lower layers are ordered from low to high precedence:
- SKSE, when prepared and not explicitly disabled.
- ENB wrapper, when selected in Wyrd's per-game activation manifest.
- ENB preset, when selected. A preset requires a wrapper.

The direct unmodded Skyrim button remains base-only. If SKSE has been explicitly disabled and no ENB assets are selected, the managed MO2 launch uses the existing fresh base-only overlay. ENB-only sessions are allowed only when SKSE is explicitly disabled.

## Required-file verification

- SKSE's specialised manifest verifier checks its exact runtime payload, source game root, package identity and every file hash.
- ENB package manifests are re-read immediately before launch. Each active package's exact file inventory, sizes and SHA-256 values are verified.
- All SKSE and ENB required-file hashes are combined into the session config. The supervisor verifies every required path from inside the mounted view before launching MO2/Proton.
- ENB lower layers must not collide with SKSE destinations, each other, case-insensitive Windows path variants, symlinks or existing physical game files.
- An existing physical `dxgi.dll` proxy or active Wyrd ReShade proxy blocks an ENB session. ENB/ReShade chaining is not inferred or configured.
- ENB never shadows `dxgi.dll` or Wyrd's `d3dcompiler_47.dll`. Preset imports cannot contain executable files; wrapper imports contain exactly the two supported ENB wrapper DLLs.
- Wyrd-owned package payloads remain outside the physical Skyrim directory. A new MO2 session references immutable payload directories and creates its own disposable upper/work/mount paths.
- The ENB preset is immutable in V1. Runtime changes in the disposable upper are not persisted. `enblocal.ini` is excluded and remains user-managed.

## Session lifecycle and safety

- A fresh session is created for each managed launch.
- Required SKSE and ENB paths and hashes are pinned into the session configuration and verified from inside the private namespace before MO2/Proton starts.
- The session is not cleaned while its processes or mount namespace are live.
- Normal teardown removes the mount and namespace before deleting the complete session directory.
- Crash recovery verifies the recorded process identity, mount namespace and exact FUSE worker before reaping an abandoned session.
- Unrelated files in the base game, AppID 489830 prefix, Steam settings, MO2 instances, profiles and saves are not modified by OverlayFS cleanup.
- SteamCompat context, Proton environment, XAudio2 behavior, MO2 instance and profile handling remain unchanged. This feature does not create or reset the Steam prefix.

## ENB state boundary

The ENB manager stores immutable packages and a single per-game activation manifest under Wyrd's managed data directory. Importing, updating, selecting, disabling and removing packages never write to the physical Skyrim game folder. Reset ENB Selection archives a malformed activation manifest and clears only Wyrd's wrapper/preset pointers; it retains imported packages.
