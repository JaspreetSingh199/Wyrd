# Wyrd V1 — installation and configuration

Wyrd is a Qt 6 Linux desktop application for configuring the Skyrim Special Edition + Steam Proton + Mod Organizer 2 environment and launching modded Skyrim through MO2.

## Before installing

- Linux x86_64 with a graphical desktop session.
- Steam for Linux installed for the current user.
- Skyrim Special Edition installed through Steam.
- Launch Skyrim once through Steam and allow Proton's first-run setup to finish. This creates/initializes the existing Steam AppID `489830` compatibility prefix required by Wyrd.
- A compatible Proton runtime installed through Steam.
- Network access for first-run Python dependencies and the official MO2/SKSE downloads.
- A system 7-Zip command (`7zz` or `7z`) to validate and extract SKSE `.7z` archives into Wyrd-managed storage.

Wyrd stores SKSE outside the physical Skyrim directory and exposes it through a private OverlayFS mount for Wyrd-managed launches. Its catalogue includes Steam Skyrim 1.5.97.0 / SKSE 2.0.20, Steam 1.6.640.0 / SKSE 2.2.3, Steam 1.6.1170.0 / SKSE 2.2.6, and GOG 1.6.1179.0 / SKSE 2.2.6. GOG package selection is catalogued but untested; Wyrd's broader discovery and launch workflow remains Steam-based. Steam 1.7.104 / SKSE 2.3.1 is hosted on Nexus, so download its matching archive yourself and select it in Wyrd using **Select && Prepare SKSE**.

See [Dependencies](../docs/DEPENDENCIES.md) for Python and Linux system-library requirements.

## Run from source

From the repository root:

```bash
bash qt-ui/run.sh
```

The launcher:
1. Creates the isolated `qt-ui/.venv` environment if it does not exist.
2. Installs `qt-ui/requirements.txt` when PySide6 is not already importable.
3. Starts `qt-ui/main.py`.

To install a desktop menu entry:

```bash
bash qt-ui/install-desktop-launcher.sh
```

The desktop entry runs the current checkout's `qt-ui/run.sh`. Do not move or delete the repository checkout while relying on that launcher. Re-run the installer after moving the checkout.

## First launch and environment setup

1. Start Wyrd and allow the initial read-only environment scan to finish.
2. Review the detected Skyrim Special Edition installation.
3. Review the discovered Proton runtimes and choose the runtime you intend to use. Wyrd remembers the selection while it remains available.
4. Complete the first-run MO2 setup when prompted. Wyrd downloads the official Mod Organizer 2 2.5.2 Windows installer and runs it inside Skyrim's existing Steam Proton prefix. The installer is interactive; complete its wizard.
5. Open the MO2 instance picker and select the Skyrim Special Edition instance you want Wyrd to use.
6. Confirm the instance has a profile and configured Skyrim/SKSE executable(s).
7. Use **Launch Modded Skyrim** and choose the configured executable. When SKSE has been explicitly removed, Wyrd hides its loader from the picker. The **Remove SKSE** action also removes MO2 custom-executable entries whose resolved binary points to an SKSE loader in this exact Skyrim installation; it backs up each affected `ModOrganizer.ini` first. After preparing SKSE again, add `skse64_loader.exe` back as an MO2 executable. Wyrd verifies the selected target and hands off through its SteamCompat integration.

MO2 remains the owner of profiles, mods, downloads, load order, and virtual filesystem behaviour. Configure mods and executables in MO2 itself. Keep the MO2 executable entry pointed at the root-level `skse64_loader.exe` beside `SkyrimSE.exe`; the physical loader may be absent because Wyrd supplies it through OverlayFS. Both **Launch Modded Skyrim** and **Open MO2** start MO2 inside a fresh SKSE overlay session while SKSE is prepared. MO2's own Run button, executable dropdown and shortcuts inherit that session. After removing and later re-preparing SKSE, add its custom executable back in MO2 because removal deliberately clears the stale registration. Each Wyrd launch gets a new `upper/`, `work/` and mount directory; when MO2/Skyrim and their child processes exit, Wyrd unmounts and deletes that whole session directory. The immutable SKSE payload/archive cache remains ready for the next launch. If a supervisor crashes, the next Wyrd launch safely checks the old process namespace and reaps only the exact recorded orphan FUSE worker; a live game session is never killed to force cleanup. **Remove SKSE** deletes every verified stored SKSE layer, clears any legacy SKSE files left in the old shared upper, removes only matching exact-game SKSE executable entries from MO2 after backing up each changed `ModOrganizer.ini`, and keeps SKSE disabled until you explicitly prepare it again. When SKSE is disabled, Open MO2 and non-SKSE launches still receive a fresh base-only overlay. Do not point MO2 at Wyrd's internal payload folder.

## Normal operation

- **Environment:** inspect Skyrim, Proton, MO2 instance/profile and launch readiness; open MO2 folders/Mod List; launch modded Skyrim or an unmodded direct Proton/SteamCompat session in a fresh base-only overlay. Steam's own Play button remains a separate, later integration.
- **Skyrim Version Manager:** download one of the pinned full-depot Skyrim versions through the verified SteamRE DepotDownloader, approve Steam sign-in using the in-page QR image overlay, view per-depot download progress, verify and prepare an install-ready stage, create a separate verified backup of the current game, protect the Steam appmanifest on a best-effort basis, explicitly switch versions, and separately restore the game or original manifest. After a successful depot download, Wyrd can open the SKSE page for the selected target; the download prompt does not prepare SKSE.
- **Maintenance:** run environment checks, inspect MO2 installation, manage the Wyrd-managed MO2 program installation, reset Wyrd preferences, and inspect audio compatibility options.
- **Logs:** inspect application and launch diagnostics.

The Steam QR renderer targets the pinned DepotDownloader 3.4.0 / QRCoder 1.6.0 output, but successful QR display and scanning still require runtime confirmation on the target machine. The raw Unicode QR matrix is filtered out of the text console. During transfer, the progress bar shows the active depot's completed-payload percentage; it is per depot, not a weighted overall job percentage, and can pause while a large file is downloading. DepotDownloader 3.4.0 pins QRCoder 1.6.0, whose default QR output uses two characters for both dark (`██`) and light (`  `) modules. Wyrd preserves those spaces, expects one printed line per module row, and reconstructs the square matrix before rendering. The overlay × and **Cancel download** both use the same confirmation and stop only DepotDownloader; it is not a separate popup.

The Version Manager offers an unchecked-by-default **Remember Steam login (-remember-password)** checkbox. The first remembered login is approved with QR; later runs use `-username jasper180001 -remember-password`. Unchecking the box makes Wyrd use QR again and clears only Wyrd's session-reuse marker. DepotDownloader's own .NET Isolated Storage may still receive refresh-token/Guard data after QR authentication even when the box is unchecked. Wyrd never reads, copies, backs up or deletes that upstream store.

When a modded launch is requested, Wyrd ensures Steam is ready, verifies Skyrim's AppID `489830` manifest and existing prefix, rechecks MO2 instance/profile/target paths, and launches through the established SteamCompat path. If Steam is already ready and minimized, Wyrd avoids invoking Steam again so its window state is preserved.

## Data and safety

- Wyrd uses the existing `steamapps/compatdata/489830` prefix. It does not create, reset, or replace it.
- Wyrd does not copy, move, or symlink saves.
- Wyrd does not silently change Proton selection.
- The downgrader writes all downloaded depots to a unique Wyrd job workspace, never Steam's depot cache or the live Skyrim folder. DepotDownloader's own account store remains outside Wyrd job/settings storage and is never manipulated by Wyrd.
- Prepare Install Folder writes a separate stage beside Skyrim; Steam may remain open, but MO2 and Skyrim must be closed.
- Backup Current Skyrim creates an additional verified full copy beside the game. Steam may remain open; MO2 and Skyrim must be closed. Wyrd checks source hashes before/after copying and verifies the copied tree, rejecting a copy if the source changes. Symbolic links, including dangling ones, are copied and hashed as link metadata without following targets; special files and hard-linked regular files remain rejected. Apply retains its own immediate rollback folder too.
- Protect Steam Manifest requires Steam, MO2 and Skyrim closed. It backs up the original `appmanifest_489830.acf`, patches current public build/depot metadata, and makes the ACF read-only. This is an unofficial best-effort workaround, not a guaranteed update lock; Steam may still update when the game is launched or verified ([Steam Support](https://help.steampowered.com/en/faqs/view/71AB-698D-57EB-178C)).
- Apply and both Restore actions require Steam, MO2 and Skyrim to be closed. The AppID 489830 prefix and saves are not changed.
- MO2 instance discovery is rebuilt from the live filesystem inventory; no Wyrd registration is required for normal discovery.
- Removing Wyrd-managed MO2 removes only the verified MO2 program directory. MO2 instances, profiles, mods, downloads, custom storage, Skyrim files, Steam configuration, and saves are not the removal target.
- Wyrd keeps **one SKSE archive per Skyrim installation** under Wyrd's `virtual-deployment/games/<game-key>/downloads/` storage as `skse-current.7z`, alongside build/hash metadata. A matching cached archive is re-used; a different archive replaces it only after its payload has been extracted, verified and staged successfully. Older Wyrd-managed official archive filenames are consolidated into the single slot, including when the extracted layer is already prepared (without re-downloading or re-extracting SKSE). Wyrd prefers the exact archive recorded by the active layer; if that archive is unavailable, it verifies and retains at most one of the known official cached builds. Unrelated files are not touched. Each launch mounts the immutable extracted payload in a unique private OverlayFS session and removes its upper/work/mount/session directory after the final MO2/game process exits. The physical Skyrim directory, AppID `489830` prefix and saves are not modified. Remove waits for the active-session lock, deletes all verified stored layers and old shared-upper SKSE copies, but retains the single archive cache for later re-preparation, and persists a disabled state until an explicit Prepare action.
- Resetting Wyrd settings resets Wyrd preferences. It does not uninstall MO2 or remove Skyrim/Steam data. First-run setup is deferred until the next application launch.

## Standalone release

Download `Wyrd-linux-x86_64.zip` from a successful [GitHub Actions build](https://github.com/JaspreetSingh199/Wyrd/actions) or a [GitHub Release](https://github.com/JaspreetSingh199/Wyrd/releases).

Extract it and run:

```bash
cd Wyrd-linux-x86_64
chmod +x Wyrd
./Wyrd
```

The standalone bundle includes Python, PySide6, and Qt application runtime. Steam, Proton, Skyrim, MO2, and compatible host graphics/display/system libraries remain external requirements.

## More help

- [Dependencies](../docs/DEPENDENCIES.md)
- [Known limitations and troubleshooting](../docs/TROUBLESHOOTING.md)
- [V1 scope](../docs/WYRD-V1-SCOPE.md)
- [V1 completion checklist](../docs/WYRD-V1-COMPLETION-CHECKLIST.md)


## Skyrim registry diagnostics

When Bethesda's **Installed Path** repair fails, run the read-only diagnostic from the repository root:

```bash
python3 qt-ui/diagnose_skyrim_registry.py
```

It follows Wyrd's saved Skyrim and Proton selections, verifies the owning Steam library and existing AppID `489830` prefix, records the current Bethesda registry section, and runs a live Proton `regedit /E` export of that one key. Skyrim must be closed; Steam and MO2 may remain open. The probe does not import or write registry values.

To capture the complete import-and-export sequence while running the existing repair:

```bash
python3 qt-ui/diagnose_skyrim_registry.py --repair
```

The script requires you to type `REPAIR` before it proceeds. It records the import file, exact commands, selected compatibility environment variables, exit codes, timings, stdout/stderr, and exported registry file. It changes only the same Bethesda Installed Path value as Wyrd's GUI repair; it does not reset the prefix or touch saves, MO2 data, or Skyrim game files.

The JSON trace is saved under `~/.local/share/wyrd/diagnostics/` by default. It contains local paths and the exported Bethesda key, so review it before sharing.
