# Wyrd virtual deployment contract

## Production scope

Wyrd's registered Skyrim MO2 launch uses a fresh, private rootless FUSE
OverlayFS session. The physical Skyrim installation is the immutable lower
directory. The session owns its unique upper, work and mount paths; MO2 and
its child processes run inside the private mount namespace.

The current managed lower layer is SKSE. Its specialised manifest verifier
checks the exact runtime payload and game-root identity before the common
virtual-layer contract accepts the layer. When SKSE is explicitly disabled,
the modded MO2 flow uses a base-only session rather than silently restoring
SKSE. The direct unmodded Skyrim button also uses a base-only session.

## Session lifecycle and safety

- A fresh session is created for each managed launch.
- Required SKSE paths and hashes are pinned into the session configuration
  and verified from inside the private namespace before MO2/Proton starts.
- The session is not cleaned while its processes or mount namespace are live.
- Normal teardown removes the mount and namespace before deleting the complete
  session directory.
- Crash recovery verifies the recorded process identity, mount namespace and
  exact FUSE worker before reaping an abandoned session.
- Unrelated files in the base game, AppID 489830 prefix, Steam settings,
  MO2 instances, profiles and saves are not modified by OverlayFS cleanup.
- The SteamCompat launch context and existing Proton/DLL environment are
  preserved; this feature does not create or reset the Steam prefix.

## Future ENB extension boundary

The virtual-layer composition contract is retained as the extension point for
ENB, but the previous ENB manager, package state and launch integration have
been removed from the rework branch. The new manager must build immutable
Wyrd-owned wrapper and preset payloads and add them only at this existing
launch boundary after their package manifests and destination ownership are
verified.

ENB import, activation and deactivation must not write to the physical Skyrim
directory. A future ENB runtime layer must not alter the SKSE verifier,
session lifecycle, SteamCompat context, ReShade files or existing game files.
