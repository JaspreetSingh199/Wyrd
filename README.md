# Wyrd

Wyrd is a focused Qt 6 desktop application for Linux that helps configure and launch **The Elder Scrolls V: Skyrim Special Edition** through **Mod Organizer 2 (MO2)** and Steam **Proton**.

V1 focuses on one job: discover the installed Skyrim/Proton environment, verify the MO2 instance and executable, and launch modded Skyrim through the game's existing Steam AppID `489830` compatibility context.

## Where Wyrd came from

Wyrd started as a collection of personal scripts written to solve one person's Skyrim-on-Linux setup and launch problems. Those scripts gradually grew into a desktop application: AI tools were later used to help refine the scripts, work through implementation details, and build a graphical interface around them.

It was originally made for personal use, not conceived as a commercial product or a universal modding solution. It is being shared in case the approach and tools are useful to other Linux players with a similar Skyrim and MO2 setup. The project is still intentionally focused, and your setup may differ.

## What Wyrd does

- Detects Skyrim Special Edition from Steam libraries, including libraries registered in Steam's `libraryfolders.vdf`.
- Discovers compatible Proton runtimes and remembers the user's selected runtime.
- Installs the official MO2 Windows installer into Skyrim's existing Proton prefix.
- Discovers MO2 instances, profiles, and configured Skyrim/SKSE executables.
- Verifies paths and the MO2-to-Skyrim drive mapping before launch.
- Launches MO2 and modded Skyrim through the existing Steam AppID `489830` context.
- Offers a direct unmodded Wyrd launch through the selected Proton runtime in Skyrim's existing Steam AppID `489830` prefix, using a disposable base-only OverlayFS session.
- Downloads pinned full-depot Skyrim versions through SteamRE DepotDownloader, validates the separate depot outputs, stages the selected runtime, and provides explicit Apply/Restore actions with a retained backup.
- Downloads and extracts the exact-runtime SKSE64 archive into Wyrd-managed storage, verifies the archive and extracted file inventory, and exposes the loader, runtime DLL and base scripts through a private OverlayFS mount only for a Wyrd-managed launch. The physical Skyrim directory is not modified. Steam 1.5.97.0 / SKSE 2.0.20, 1.6.640.0 / 2.2.3, and 1.6.1170.0 / 2.2.6 have direct archive entries; Steam 1.7.104 / 2.3.1 requires the user to select a downloaded archive. GOG 1.6.1179.0 / 2.2.6 is catalogued but untested; full Wyrd discovery/launch remains Steam-based.
- Monitors launch/session state and provides application and launch diagnostics.

MO2 remains responsible for profiles, mods, downloads, load order, and its virtual filesystem. Wyrd is an environment and launch companion, not a replacement mod manager.

## Requirements

Wyrd targets **Linux x86_64**. A working desktop session is required.

- Python 3.10+ with `venv` and `pip` for the source launcher, or use the standalone release.
- Steam for Linux, with Skyrim Special Edition installed and launched through Steam at least once so AppID `489830` has an initialized Proton prefix.
- A compatible Steam Proton runtime.
- Network access for first-run Python dependency installation and the official MO2/SKSE downloads.
- 7-Zip (`7zz` or `7z`) to validate and extract optional SKSE `.7z` archives into Wyrd-managed storage.
- Compatible host graphics, display-server, and Qt system libraries.

See [Dependencies](docs/DEPENDENCIES.md) for distro package examples and the exact Python requirement.

## Install and run from source

Clone the repository, then run:

```bash
git clone https://github.com/JaspreetSingh199/Wyrd.git
cd Wyrd
bash qt-ui/run.sh
```

The launcher creates `qt-ui/.venv` and installs the Python requirements on first run. To add Wyrd to your desktop application menu:

```bash
bash qt-ui/install-desktop-launcher.sh
```

The desktop entry points to the checkout's `qt-ui/run.sh`; keep the repository in place after installing the launcher.

See [Installation and configuration](qt-ui/README.md) for first-run setup and operating instructions.

## Standalone release

The GitHub Actions workflow builds a standalone Linux x86_64 executable and packages it as `Wyrd-linux-x86_64.zip`.

- Download the ZIP from the repository's [Actions artifacts](https://github.com/JaspreetSingh199/Wyrd/actions) for a successful build, or from the Assets section of a versioned [GitHub Release](https://github.com/JaspreetSingh199/Wyrd/releases).
- Extract the ZIP.
- Run `./Wyrd` from the extracted `Wyrd-linux-x86_64` directory.

The standalone bundle includes Python, PySide6, and the Qt application runtime. It does **not** bundle Steam, Proton, Skyrim, MO2, or host graphics/display libraries.

## Safety boundaries

- Wyrd uses Skyrim's existing Steam AppID `489830` compatdata prefix for MO2 integration; it does not create or reset that Steam prefix.
- Wyrd does not migrate, copy, or symlink saves.
- Wyrd does not silently change the selected Proton runtime.
- MO2 discovery is read-only. Wyrd verifies the selected instance and launch target again at the launch boundary.
- Destructive MO2 removal is restricted to a verified Wyrd-managed MO2 program directory; MO2 instances and user data are preserved.
- Wyrd settings reset does not uninstall MO2 or touch Skyrim/Steam data.
- SKSE archives are downloaded, extracted and verified under Wyrd's data directory as immutable reusable lower-layer payloads. Every Wyrd-managed launch (Launch Modded Skyrim, Open MO2, Open MO2 Mod List and the unmodded baseline) receives a fresh private OverlayFS session with its own upper/work/mount directories. The supervisor keeps that session alive while MO2/Skyrim and their child processes use it, then unmounts and deletes the entire session directory on exit. Open MO2 starts MO2 inside the session, so its Run button, executable dropdown and shortcuts inherit the same view. The direct unmodded button uses a base-only overlay with no SKSE layer. If Wyrd or a supervisor crashes, the next Wyrd launch first reaps an abandoned FUSE worker only after verifying its session record, PID/start time and exact command; it refuses a new session while any old MO2/game process still owns the namespace. Steam's own native Play button is not wrapped by Wyrd yet. Remove SKSE deletes every verified stored layer and records an explicit opt-out; later launches do not silently prepare SKSE again. Use Download && Extract SKSE to re-enable it. The archive cache remains available. No SKSE or overlay operation writes to the physical Skyrim directory, Steam prefix or saves. Third-party SKSE plugins and Address Library remain ordinary MO2 mods. The Version Manager treats Skyrim as a complete game-folder transaction and retains full backups; it does not perform a separate SKSE install or cleanup step.
- The Version Manager stores downloads in Wyrd-owned job folders. It does not write to Steam's depot cache or the installed Skyrim folder while downloading. After a successful depot download, Wyrd can offer to open the SKSE page for that target; preparation remains a separate user action.
- The optional remember-login checkbox requests DepotDownloader's persistent Steam auth session. The upstream tool may write refresh-token/Guard data to its own .NET Isolated Storage after any successful QR login; Wyrd never accesses or manages that store.
- Game Apply/Restore are separate, explicit actions. They retain full game-folder backups and do not reset the AppID 489830 Proton prefix or touch saves.

## Future nice-to-haves (not V1 requirements)

Wyrd intentionally stays focused on launching modded Skyrim. The following conveniences may be considered later if real user demand justifies the extra complexity; they are not promises or prerequisites for V1.

- **Smoother adoption of existing MO2 installations:** make it easier to select and validate MO2 installations that were set up independently of Wyrd, while reusing the same discovery and launch workflow. MO2 should remain responsible for its own instances and data.
- **Moving an MO2 setup into another installation (user-managed workaround):** this may be possible without a Wyrd migration feature. A user can create a new instance of the same type in the destination MO2 installation, close MO2, back up the original instance and its associated data, then move/copy the relevant MO2 instance files and data into the newly created instance and update configuration entries that still point to the old locations. Reopen MO2 and check the instance, profiles, mods, downloads, and executable paths before using it. The exact files and paths depend on the source instance type and storage configuration, so this is a manual, case-by-case workaround—not a guaranteed or officially supported migration. Keep the original backup until the new instance has been tested successfully. Wyrd does not perform this transfer.
- **Broader multi-library and secondary-drive edge-case handling:** Wyrd already discovers Skyrim using Steam's registered library metadata. Future work could improve resilience for unusual library layouts, mount points, or Proton access to secondary drives. This does not mean turning Wyrd into a general Steam library or multi-game manager; Skyrim SE remains the supported game.

## Known limitations and troubleshooting

See [Known limitations and troubleshooting](docs/TROUBLESHOOTING.md). In particular, Wyrd depends on Steam's local library metadata, a usable Proton runtime, and a correctly configured MO2 Skyrim instance.

## Development and verification

The Qt application is in `qt-ui/`. The source test/validation workflow is `.github/workflows/ci.yml`; the standalone build and release workflow is `.github/workflows/standalone.yml`.

Run the local validation suite from the repository root:

```bash
python3 -m pip install -r qt-ui/requirements.txt
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -v -s qt-ui/tests -p 'test_*.py'
python3 -m compileall -q qt-ui
bash -n qt-ui/run.sh
bash -n qt-ui/install-desktop-launcher.sh
```

## License

See [LICENSE](LICENSE).


### ENB manager (V1)

ENB wrapper binaries and preset archives are imported into separate Wyrd-managed libraries. Use **Use for Launch** to select one package from either library for future Wyrd-managed MO2 sessions, or **Disable ENB** to clear both selections. The files are mounted through Wyrd's private OverlayFS session; Wyrd does not copy them into Skyrim's physical folder. Direct Steam Play is not covered by this integration. ZIP is supported natively; 7z/RAR require a local 7-Zip executable. Wyrd does not download or bundle ENB archives.
