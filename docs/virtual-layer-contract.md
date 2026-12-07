# Wyrd virtual layer contract

## Supported layer order

The physical Skyrim directory is the base lower directory supplied by the
session builder. Optional immutable Wyrd layers are ordered:

1. SKSE, when its layer is prepared and not explicitly disabled.
2. ENB binaries, when a verified ENB binary package is active.
3. ENB setup/profile, when a verified ENB setup package is active.

The existing SKSE manifest and specialised verifier remain unchanged.
virtual_layer_contract.py adapts that verified SKSE result to the common layer
description and verifies ENB layers using the Wyrd-VirtualLayer manifest.

## Reusing the existing ENB importer

enb_virtual_layer.py reuses enb_manager's existing package library. It does not
duplicate archive inspection, ZIP/7z/RAR extraction, DLL allowlisting, package
ownership, or package hash verification.

After an ENB package has been imported, prepare_enb_virtual_layers() copies
the verified package payload into an immutable, separately hashed virtual
layer. Binary packages and setup/profile packages remain separate. Setup
packages cannot introduce DLLs; binary packages accept only d3d11.dll and
d3dcompiler_46e.dll.

The physical Skyrim directory is never used as the import or layer destination.
A layer is accepted only when its manifest, exact file inventory, file hashes,
package identity, and source game path all verify.

## Production MO2 launch integration

The registered MO2 Skyrim launch adapter now inspects both ENB manager active
records. Only packages explicitly active in the existing ENB manager are
included; merely imported packages remain inactive. The adapter verifies the
complete ordered stack and creates one OverlayFS session configuration for
SKSE + ENB binaries + ENB setup/profile.

The existing ENB manager permits ENBSeries to rewrite four generated
configuration files: enblocal.ini, enbseries.ini,
enbseries/_locationweather.ini, and enbseries/_weatherlist.ini. For an active
setup package, launch preparation first loads any verified Wyrd-owned runtime
snapshots, falling back to the current verified physical active files only when
no snapshot exists. Those files are included in the immutable setup layer so
the virtual view starts with the user's latest known settings.

After all processes leave the private mount namespace and the FUSE mount is
removed, session cleanup copies only those four explicitly allowlisted paths
from the disposable upper into a content-addressed Wyrd-managed runtime config
store, scoped to the exact setup package ID. The next launch reuses those
snapshots. It never writes them back into the physical Skyrim directory. If
writeback ownership or integrity checks fail, cleanup is deferred and the
session directory is retained for recovery rather than discarding the data.

The supported combinations are SKSE only, ENB only (when SKSE has been
explicitly disabled), SKSE + ENB, and neither enabled (the existing base-only
fallback). Invalid active ENB state, modified package contents, unexpected
layer collisions, or unavailable OverlayFS prerequisites fail closed.

The established SteamCompat AppID 489830 context and MO2/Proton launch command
are retained. The unmodded direct Skyrim button remains base-only.

## Tests and remaining boundary

tests/test_enb_virtual_layer.py exercises the existing importer, profile
composition, immutable ENB layer preparation, and a combined session config.
tests/test_steam_mo2_launch_virtual_layers.py exercises the production
session-building helper for all four layer combinations, runtime config
preservation, active-state failure, and cross-layer collision refusal.

CI verifies session configuration and tests, but no real OverlayFS mount or
in-game Skyrim/ENB compatibility test has been performed yet. The existing ENB
Apply/Deactivate UI still uses the old physical deployment lifecycle; moving
that lifecycle to virtual-only activation is a separate migration and must
preserve the current ownership, adoption, backup, and rollback guarantees.
Smart archive detection/variant selection is also still separate work.


## Crash recovery for ENB runtime configuration

A game, MO2, or Wyrd crash can bypass normal session shutdown. Before a new
launch reaps an abandoned session, recovery first proves that no process still
uses the recorded mount namespace, stops only the matching Wyrd FUSE worker,
and confirms that the session overlay is unmounted. It then runs the same
package-scoped, allowlisted ENB runtime-config snapshot routine used by normal
cleanup. Only after the snapshot succeeds may the disposable session directory
be deleted and recreated.

If snapshot validation or persistence fails, recovery fails closed and retains
the complete old session directory (including its upper layer) for diagnosis
or another recovery attempt. A new overlay is not created over the top of
unrecovered settings. This applies only to the four ENB-generated config paths
already allowed by the manager; it does not copy arbitrary upper-layer files
or write settings into the physical Skyrim directory.


Crash-recovery regression coverage explicitly exercises all four allowlisted
paths, including both nested weather settings, and confirms that unrelated
upper-layer files are not persisted.


## ENB inventory and stale active-state recovery

Package-library verification is now independent from the active deployment check.
A missing or modified file in the Skyrim folder no longer hides otherwise
verified imported ENB packages from the manager.

The active deployment is reported separately as inactive, active, stale-missing,
or attention-required. A stale-missing state is recoverable only when every
recorded destination file is absent and the original-config adoption backups
still verify. If even one managed file remains, is modified, is unsafe, or
cannot be inspected, automatic clearing is blocked.

The Clear Stale State action archives the old Wyrd active-state record under
Wyrd's per-game ENB recovery storage and clears only the active pointer. It
does not delete or overwrite Skyrim files, imported package payloads, pre-Apply
snapshots, or original-config backups. The package becomes inactive. Apply and
Delete remain disabled while active ownership needs attention.

Production MO2 launch still fails closed on stale or attention-required ENB
ownership; it does not silently omit a previously active ENB package and
continue as if no ENB had been selected.


Deactivation also checks the explicit active-state status. A stale or
attention-required record is never interpreted as an inactive package merely
because its active package ID cannot be trusted; Deactivate fails closed until
the user resolves the state.


After stale-state recovery, Wyrd verifies that the active-state JSON is absent
and that a fresh inventory reports the manager as inactive. The recovery
result includes the exact state-record path for diagnosis. The GUI waits for
the recovery worker to stop before refreshing package and active-state
inventory, avoiding a refresh against an in-flight filesystem transaction.
