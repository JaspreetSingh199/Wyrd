# Wyrd virtual layer contract

## First milestone

The first reusable layer implementation retains the existing SKSE manifest and
its specialised verifier. virtual_layer_contract.py adapts that verified
SKSE result to a common description and verifies ENB layers using the new
Wyrd-VirtualLayer manifest.

The current supported order is:

1. Physical Skyrim base (provided by the session builder, not a stored layer).
2. SKSE, when enabled.
3. ENB binaries, when enabled.
4. ENB setup/profile, when enabled.

The session still owns one fresh OverlayFS upper, work directory, and merged
mount. SKSE and ENB are ordered lower layers in that same mount. The existing
SKSE launch adapter is not changed by this first milestone.

## Reusing the existing ENB importer

enb_virtual_layer.py deliberately reuses enb_manager's existing package
library. It does not duplicate archive inspection, ZIP/7z/RAR extraction,
DLL allowlisting, package ownership, or package hash verification.

After an ENB package has been imported, prepare_enb_virtual_layers() copies
the verified package payload into an immutable, separately hashed virtual
layer. Binary packages and setup/profile packages remain separate so the
intended precedence is explicit. Setup packages cannot introduce DLLs;
binary packages accept only d3d11.dll and d3dcompiler_46e.dll.

The physical Skyrim directory is never used as the import or layer destination.
A layer is accepted only when its manifest, exact file inventory, file hashes,
package identity, and source game path all verify.

## Composition and tests

verify_virtual_layer_stack() adapts existing SKSE layers and new ENB layers
to one ordered list. It rejects duplicate layers, wrong ordering, path
collisions, unrecorded files, symlinks, and tampered payloads.

tests/test_enb_virtual_layer.py imports synthetic wrapper and setup archives
through the existing ENB importer, creates a composed setup profile, prepares
binary and setup layers, verifies a combined SKSE + ENB stack, and asks the
existing session builder to produce one OverlayFS command from those layers.

This first milestone validates import, layer creation, verification, and
single-session composition. It does not yet change the production launch
adapter or enable ENB in the running game. That remains a later integration
step after the common contract and SKSE regressions pass.
