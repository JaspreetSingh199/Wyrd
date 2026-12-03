# Wyrd — Next Chat Handover

Repository: https://github.com/JaspreetSingh199/Wyrd
Branch: `v1-extension-downgrader`

**Never work on `main`.** Keep this work limited to the Skyrim downgrader.
The MO2 implementation is accepted; do not refactor it.

## Current user direction

The Steam Client Console approach failed and is being removed completely.
Do not reintroduce:
- Copy/paste `download_depot` commands and manual “Mark complete” steps.
- Steam CEF/CDP bridge inspection or spew listeners.
- Starting Steam or opening its Console for downloads.
- Manual discovery of Steam-owned depot-cache folders.

Use the official SteamRE DepotDownloader as the download engine instead of
reimplementing Steam networking, authentication or CDN handling. Wyrd should be
an orchestrator around the upstream tool, not a second downloader.

## Cleanup in this branch

The cleanup removes the old workflow/UI:
- `qt-ui/downgrader_workflow.py`
- `qt-ui/steam_client_downloader.py`
- `qt-ui/steam_client_launcher.py`
- `qt-ui/tests/test_steam_client_downloader.py`
- `qt-ui/tests/test_steam_client_launcher.py`
- The Modding Tools sidebar page and Steam Console controls from `ui_pages.py`.
- The `DowngraderWorkflowMixin` integration and worker-close guard from `main.py`.

The old session file on a user's machine is not deleted by a source-code cleanup.
The new workflow should ignore it and create a new provider-specific state format.
Do not migrate old manual-command progress.

## Retained implementation

- `qt-ui/skyrim_depot_catalog.py`: pinned target metadata and all three depot /
  manifest pairs per version.
- `qt-ui/skyrim_downgrade_transaction.py`: filesystem-safe staging, exact stage
  payload checks, duplicate-path conflict detection, staged executable
  verification, full game-folder backup, apply/rollback and restore.
- `qt-ui/skyrim_version.py`: reads the executable runtime version.
- `qt-ui/downgrade_preflight.py`: read-only process checks for safe game-folder
  operations.
- `qt-ui/tests/test_skyrim_depot_catalog.py` and
  `qt-ui/tests/test_skyrim_downgrade_transaction.py`.

The Steam-specific pre-download space estimate and Steam content-root discovery
were removed from the transaction layer. The new downloader workspace needs its
own space and path preflight. Do not write downloaded files into Steam's depot
cache or Skyrim's installed game directory.

## DepotDownloader research findings

Official project: https://github.com/SteamRE/DepotDownloader
License: GPL-2.0.

It is a cross-platform .NET console application using SteamKit2. It handles
Steam login, depot key/request-code acquisition, manifest retrieval, CDN chunk
downloads, decryption/reconstruction and file validation. Wyrd should invoke the
upstream CLI; it should not implement those protocols.

Recommended initial invocation shape:
- One process for all three target depots.
- Match the ordered `-depot` list with the ordered `-manifest` list.
- Use `-os windows` for Skyrim's Windows game payload on Linux.
- Omit shared `-dir`; run with cwd set to a unique Wyrd-owned workspace so
  default per-depot output directories remain separate.
- Avoid `-remember-password` in the initial prototype.
- Never pass a password or Steam Guard secret in process arguments or logs.

Important: verify the pinned release's exact output layout before implementation.
DepotDownloader's shared custom `-dir` behavior can coalesce files and obscure
same-path conflicts; preserve separate per-depot outputs for Wyrd's conflict
checker. A nonzero exit, partial output or successful exit alone must not unlock
Apply; the staged executable version remains authoritative.

## Next implementation sequence

1. Add a narrow DepotDownloader adapter that validates the configured executable,
   builds immutable arguments from `skyrim_depot_catalog.py`, runs in a fresh
   Wyrd-owned workspace, supports cancellation and returns exit status plus
   sanitized output metadata.
2. Prove the CLI independently before wiring a complex Qt flow: release
   provenance/checksum, runtime availability, one-depot manifest-only request,
   then all three depots in one invocation.
3. Inspect and validate output structure, including symlink/special-file/path
   traversal/metadata rejection, before passing per-depot paths to the retained
   staging transaction.
4. Only after the CLI proof works, build the new UI around a small state machine:
   target → authentication/download → output verification → stage → explicit
   apply → restore.
5. Design interactive password/Steam Guard/QR handling without persisting any
   credential or exposing secrets in logs. Do not assume a GUI can trivially
   support the CLI's interactive terminal prompts.

## Non-negotiable safety constraints

- Never touch the AppID 489830 Proton prefix or saves.
- Never migrate, copy, symlink or move saves.
- Never change Proton selection automatically.
- Never silently modify Steam appmanifest/localconfig or Steam-owned depot cache.
- Never write downloader output into the live game folder.
- Fail closed on ambiguity, unsafe paths, incomplete output, target mismatch,
  cancellation or rollback uncertainty.
- Steam, MO2 and Skyrim must be closed before stage/apply/restore. Wyrd must not
  terminate them.

## Tests and CI

Tests and CI remain paused by user request. Do not run them unless explicitly
asked. Do not report tests as passing. Before any future tests, update/remove
Steam Console-specific coverage and add focused DepotDownloader adapter tests.

## Latest checkpoint

Resolve the live branch HEAD from GitHub before each edit. Do not trust a
handover SHA as current after the cleanup commit lands.
