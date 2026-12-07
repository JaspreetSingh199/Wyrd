# ENB V1 — Rework Design

Status: implementation plan for `v1-extension-enb-rework`.

## Product boundary

Wyrd manages user-supplied ENB archives locally. It does not download, mirror,
host or bundle ENB distributions. It does not install ENB into the physical
Skyrim folder. Imported assets live in Wyrd's library and are exposed only
inside the existing Wyrd-managed MO2 OverlayFS launch session.

The feature is deliberately small: one active wrapper package and one active
preset package per detected Skyrim game. No profiles, ordered overlays, custom
composition graphs or automatic ENB version discovery in V1.

## User workflow

1. Import a wrapper archive.
2. Import a preset archive.
3. Review each imported package in one ENB Library.
4. Mark one wrapper and one preset as used by the next Wyrd-managed MO2 launch.
5. Launch through the existing MO2/Proton/SteamCompat route.
6. Disable either selected package without modifying Skyrim's physical files.

Importing, updating, activating, deactivating and removing packages are
library/state operations. They never copy to, delete from or rewrite the live
Skyrim installation.

## Manager UI

One `Modding Tools → ENB` page with a single coherent library:

- **Active ENB stack** summary: status, selected wrapper and selected preset.
- **Library table**: Type, Package, file count and state. A row represents one
  immutable imported wrapper or preset package.
- **Actions**: Import Wrapper Archive, Import Preset Archive, Update Selected,
  Use Selected / Disable Selected, Remove Selected, Open Library.
- The selected row determines which package the actions affect. Replacing the
  active package is explicit and confirmed.
- Status text describes whether assets are prepared for the next MO2 launch.
  It must not claim ENB is working until a real in-game test has demonstrated
  that.

There is no separate "Apply to Skyrim" button because nothing is deployed to
the physical game folder. "Use in MO2" changes Wyrd's active package pointer.

## Package types

### Wrapper

The initial supported Skyrim SE wrapper payload consists of exactly:

- `d3d11.dll`
- `d3dcompiler_46e.dll`

The importer locates these under the archive's `WrapperVersion` folder,
shows the exact source paths in a preview and stores only those two files.
Other wrapper/injector variants are out of scope. The original archive hash
and per-file hashes are recorded.

### Preset

A preset is an opaque collection of ENB data files, anchored by
`enbseries.ini` and optionally an `enbseries/` tree plus supported root
assets. V1 imports one archive as one preset package; it does not compose a
base plus optional overlays.

Preset archives cannot add DLLs, executables, scripts or other executable
payloads. Any such files must remain ordinary user-managed MO2 mods or be
handled by a future, separately reviewed feature.

`enblocal.ini` is excluded from preset activation. It contains machine- and
user-specific settings; the Step Modifications ENB guide recommends keeping it
as a user-maintained configuration rather than switching it with every preset.
Wyrd must show a clear note when it finds one in an archive and leave the
physical file untouched.

## Storage and state

- Immutable package payloads and manifests live under Wyrd's managed data
  directory, not under Skyrim.
- Package manifests record schema, type, archive identity, package identity,
  source game identity, exact relative paths, sizes and SHA-256 hashes.
- A single per-game Wyrd state manifest records the active wrapper package ID
  and active preset package ID.
- Activation is an atomic update of that Wyrd state manifest. There is no
  game-root active-state JSON and no stale physical ownership record to clear.
- Updates import and verify a new package into staging first. The old package
  and current selection remain intact until the new package has fully passed
  verification and the user confirms the switch.
- Removal of a selected package first requires explicit deactivation or an
  explicit combined Deactivate & Remove action. Package payloads and their
  metadata are removed only from Wyrd's library.

## Launch integration

- The existing SKSE OverlayFS session supervisor remains the launch boundary.
- The production MO2 adapter reads the per-game ENB state manifest and
  re-verifies every active package before building layers.
- Layer order is SKSE, ENB wrapper, then ENB preset.
- A preset package cannot provide DLLs, so it cannot replace the wrapper layer.
- Destination collisions with SKSE, case variants, symlinks, existing physical
  game files, dxgi.dll proxies and protected hooks fail closed before a
  session starts. Package hashes and exact payload inventories are reverified.
- If a physical dxgi.dll proxy or an enabled Wyrd ReShade proxy is detected,
  ENB launch is blocked. Wyrd does not guess ENB/ReShade chaining.
- The direct unmodded Skyrim launch remains base-only.
- SteamCompat AppID 489830, Proton environment, XAudio2 behavior, MO2 instance
  and profile handling remain unchanged.
- Wyrd never edits Steam launch options, the AppID prefix, saves, global
  Vulkan layers, DXVK files or the physical game directory.
- ReShade's `dxgi.dll` and Wyrd's `d3dcompiler_47.dll` remain protected.
  Wyrd does not claim ENB/DXVK compatibility without a separate in-game test.

## Configuration persistence

`enblocal.ini` is never imported or overlaid by default.

The initial runtime layer should treat preset payloads as immutable. Before
adding runtime writeback for `enbseries.ini` or generated weather files, first
prove that the simple wrapper + preset layer launches correctly. Any later
writeback must be package-scoped, content-hashed, atomic, and recoverable from
both normal exit and abandoned-session cleanup. It must never write into the
physical Skyrim directory.

## Archive handling

- Supported inputs: ZIP, 7z and RAR, using the existing local archive tooling
  policy; 7z/RAR require a local 7-Zip executable.
- No extraction directly into Skyrim or MO2.
- Reject traversal, absolute/drive-qualified paths, Windows-reserved names,
  case-insensitive collisions, symlinks, special files, encrypted entries,
  malformed archives and extraction-limit violations.
- Preview the selected archive root and exact destination paths before import.
- Stage under Wyrd's package library, stream extraction with declared and actual
  size limits, verify archive integrity and file hashes, then atomically
  publish the package.
- A failed import/update leaves existing packages and activation unchanged.

## V1 exclusions

- ENB downloads, update checks or distribution mirrors.
- Profile composer, optional overlay ordering and package merging.
- ENB INI editor or automatic tuning.
- Automatic modification of `enblocal.ini`.
- Physical Apply/Deactivate/restore transactions in the Skyrim folder.
- ENBInjector support, alternate proxy DLL names or arbitrary DLL injection.
- Automatic DXVK/ReShade compatibility or chaining configuration.

## Acceptance gates

1. Import a user-supplied wrapper archive and preset archive safely.
2. Verify both packages and the active state without writing to the Skyrim folder.
3. Enable/disable each package and verify the active Wyrd manifest.
4. Launch MO2 with SKSE only, ENB only when SKSE is explicitly disabled,
   SKSE + ENB, and neither enabled.
5. Verify the exact overlay layer order and collision refusal.
6. Verify SteamCompat/AppID 489830, audio and existing SKSE behavior remain
   unchanged.
7. Perform a real FUSE mount and in-game ENB test on the user's system before
   describing ENB as compatible.

## Research references

- Step Modifications, ENBSeries guide — wrapper binaries, preset files and the
  warning that `enblocal.ini` should be user-maintained:
  https://stepmodifications.org/wiki/Guide:ENBlocal_INI
- Nolvus Skyrim SE guide — WrapperVersion file selection:
  https://www.nolvus.net/guide/natl/enb
- Mod Organizer 2 Root Builder — reference for managing game-root files as
  launch-scoped assets, with automatic build/clear lifecycle:
  https://github.com/Kezyma/ModOrganizer-Plugins/blob/main/docs/rootbuilder.md


## Implementation and validation status

The clean branch contains the consolidated ENB Manager page, immutable
wrapper/preset package library, per-game activation manifest, safe archive
inspection and extraction, explicit activation reset, and production MO2
OverlayFS composition with SKSE.

GitHub Actions has passed the full 300-test suite, Qt import/window
construction-and-paint smoke checks, Python compile checks, shell syntax
checks, and source release-bundle build on the current handoff commit.

Not yet validated on the user's machine:
- A real rootless FUSE mount containing the selected wrapper and preset.
- Actual ENB loading in Skyrim with the user's archive and Proton runtime.
- Audio and SKSE regression behavior in that real combined launch.

V1 intentionally does not persist runtime edits made inside the disposable
preset overlay. enblocal.ini is excluded and remains user-managed. Do not add
runtime writeback until the basic in-game launch has passed and writeback has
its own atomicity and crash-recovery design.


## Launch integration implementation

The production MO2 adapter now resolves selected packages through `prepare_enb_virtual_layers` and composes them in the existing private session:

1. SKSE (when prepared and not explicitly disabled)
2. ENB wrapper (when selected)
3. ENB preset (when selected)

The layers are passed together to the same `create_virtual_session_config` call. Every SKSE and ENB file hash is pinned in `required_overlay_files` and verified inside the mounted session before MO2/Proton begins. ENB-only is supported only after the user has explicitly disabled SKSE. If neither SKSE nor ENB is selected, the existing base-only session path remains unchanged.

The launch builder also refuses an ENB stack that would shadow any existing physical game-root file or collide with an SKSE destination. An existing physical `dxgi.dll` proxy blocks ENB launch because chaining is not verified. No physical Skyrim files are created, copied, removed or rewritten.
