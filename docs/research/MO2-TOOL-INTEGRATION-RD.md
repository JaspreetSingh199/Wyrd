# MO2 Tool Integration R&D

**Status:** Initial implementation committed; real Proton/USVFS acceptance testing pending  
**Branch:** v1-extension-mo2-tool-integration  
**Research date:** 2026-12-14  
**Scope:** Skyrim Special Edition through the user's existing MO2 instance and Proton prefix

## Executive decision

Pandora Behaviour Engine+, BodySlide/Outfit Studio, and DynDOLOD 3/TexGen should be **configured as MO2 executables and run by MO2**. Wyrd should not implement a second tool launcher or a second virtual filesystem for these utilities.

The division of responsibility should be:

- **MO2 owns** mod installation, enabled mods, profiles, load order, executable registrations, and the USVFS view presented to launched tools.
- **The tools own** their application-specific settings and generation behavior.
- **Wyrd owns** environment discovery, configuration guidance, read-only verification, safe output planning, prerequisite checks, process/session diagnostics, and recovery-oriented UX.

This is consistent with Wyrd's existing product boundary in docs/architecture/mo2-storage-architecture.md: Wyrd is an MO2 discovery and launch orchestrator, not a second mod manager.

### Why this is the right starting point

MO2's own documentation is explicit: launching a program through its Run button gives it the MO2 virtual filesystem; launching the same executable directly from Explorer does not expose the installed mods. The Executables editor already stores the binary, working directory ("Start in"), arguments and optional output behavior. See the [MO2 Executables window](https://github.com/ModOrganizer2/modorganizer/wiki/Executables-window).

The current MO2 upstream command-line implementation also has a run command that can select a configured executable by name (--executable / -e), invoke it using MO2's ProcessRunner, and declare that the command can be forwarded to the primary MO2 process. This is a promising way for Wyrd to request a run without building its own VFS, but it must be tested against the exact MO2 build and Proton prefix Wyrd supports before being treated as a production contract. See [MO2 commandline.cpp](https://github.com/ModOrganizer2/modorganizer/blob/master/src/commandline.cpp).

## Inspiration-tool comparison

| Project | Relevant pattern | What Wyrd should learn | What Wyrd should not copy |
|---|---|---|---|
| [Kalium](https://github.com/bobbycomet/Kalium) | Manages the Linux/Steam/Proton/MO2 environment and configures supporting tools, while explicitly leaving mods, load order, profiles and VFS operation to MO2. | Keep Wyrd's environment responsibilities separate from the mod manager's responsibilities. Tool recipes and environment checks can live in Wyrd. | Do not expand Wyrd into a second owner of mod installation or load order. |
| [SteamTinkerLaunch](https://github.com/sonic2kk/steamtinkerlaunch) | Launches MO2 and exposes MO2's configured executable workflow. | Reuse MO2's registered executable names and launch boundary rather than launching each tool binary directly. | Do not infer that STL has dedicated Pandora/BodySlide/DynDOLOD automation just because it launches MO2. |
| [Amethyst](https://github.com/Counterpart21/Amethyst-Mod-Manager) | Its own Linux manager has supporting-app recipes and generates tool arguments for Pandora, DynDOLOD and TexGen; it documents BodySlide as a mod-installed tool. | Keep per-tool recipes declarative: executable, arguments, prerequisites, output policy and verification. | Amethyst is a different mod-manager architecture; its staging and deployment behavior is not a drop-in MO2 implementation. |
| [Eidos](https://github.com/Project-Colony/Eidos) | Uses its own FUSE/namespace merged view for tools and promotes generated files from Overwrite into named output mods. | Separate generated outputs and make them reviewable/activatable as mods. | Eidos is an MO2/USVFS alternative. Wyrd should not build a second merged view over MO2. |
| [Linux Mod Organizer](https://www.nexusmods.com/site/mods/2002) | Its "Find tools in my mods" feature identifies tool executables inside enabled mod content so it selects the copy that can see the merged Data view. | Tool discovery must respect the active MO2 profile and choose the executable copy that participates in its VFS. | Do not recursively scan arbitrary drives or trust a same-named executable found outside the selected instance's approved roots. |

Kalium's stated boundary is especially close to Wyrd's existing intent: it manages Proton, prefixes and MO2 environment settings, while MO2 manages modding tools and the modded game environment. See the [Kalium README](https://github.com/bobbycomet/Kalium). Amethyst and Eidos are useful implementation references, but their execution/deployment architectures differ from Wyrd's chosen MO2-first model. See [Amethyst](https://github.com/Counterpart21/Amethyst-Mod-Manager) and [Eidos](https://github.com/Project-Colony/Eidos).

## Tool-specific research

### 1. Pandora Behaviour Engine+

**Recommended installation:** install Pandora as an enabled MO2 mod (or a deliberately selected external tool location), then register the executable in the Skyrim MO2 instance.

**MO2 registration recipe:**
- Title: Pandora Behaviour Engine.
- Binary: Pandora's executable from the enabled Pandora mod, selected from MO2's Data view.
- Start in: the tool's own executable directory unless the installed Pandora version's documentation requires otherwise.
- Arguments: explicit output path using -o "…".
- When the game root differs from the registry-discovered location or there are multiple installs, use --tesv "…" pointing at the game root containing SkyrimSE.exe, not the Data directory.

Create an empty output mod in MO2, for example Pandora Output, and point Pandora's own -o argument at that mod's absolute path. Pandora's maintainer recommends its explicit output argument rather than MO2's generic "Create files in mod instead of overwrite" setting: the README warns that Pandora output through the VFS can otherwise overwrite source files at their origin in another mod. This is an important safety requirement, not just a UI preference. See the [Pandora Behaviour Engine Plus README](https://github.com/Monitor221hz/Pandora-Behaviour-Engine-Plus).

**Wyrd should verify:**
- The selected instance has a Pandora executable registered.
- The executable resolves to an approved path (an enabled MO2 mod or a separately approved external tool directory).
- The output path resolves to the intended dedicated output mod.
- The selected profile has the Pandora mod and output mod enabled before running.

**Do not** direct Pandora output into Skyrim's physical Data directory, the source Pandora mod, or an ambiguous shared Overwrite directory.

### 2. BodySlide and Outfit Studio

**Recommended installation:** install the BodySlide archive as an MO2 mod and enable it, alongside the body/outfit mods whose SliderSets and assets it needs.

**MO2 registration recipe:**
- Add BodySlide x64.exe from MO2's Data tab; add OutfitStudio.exe similarly if needed.
- Set Start in to the game's real Data-side BodySlide directory (for Skyrim, the documented location is Data/CalienteTools/BodySlide), not the MO2 mods folder.
- Keep the executable itself sourced from the mod-managed BodySlide installation so MO2's VFS can expose the other enabled mods' SliderSets and assets.

**BodySlide's own settings:**
- Target Game: Skyrim Special Edition.
- Game Data Path: the active game's Data path.
- Output Path: a dedicated MO2 mod folder such as BodySlide Output.

BodySlide documents Game Data Path as the active game's Data folder and Output Path as an optional separate destination for built files. Its MO2 installation guidance says to install BodySlide through the mod manager, add the executable from the Data tab, and install body/outfit add-ons through MO2 as well. See [BodySlide Installation and Settings](https://github.com/ousnius/BodySlide-and-Outfit-Studio/wiki/Installation-and-Settings).

**Wyrd should verify:**
- BodySlide and Outfit Studio entries exist in the selected instance.
- Their binary paths resolve to the expected enabled mod.
- The selected profile has the required body/outfit mods enabled.
- A dedicated output mod exists and is enabled after generation.

BodySlide's Output Path is an application setting, not just an MO2 executable argument. Initial implementation should guide the user to set it inside BodySlide and verify the resulting output location; Wyrd should not edit BodySlide's private settings file until its schema and path behavior have been tested under Proton.

### 3. DynDOLOD 3 and TexGen

**Recommended installation:** keep the DynDOLOD Standalone tool folder outside the Skyrim game directory, MO2 program directory and mod folders. Register both TexGenx64.exe and DynDOLODx64.exe as MO2 executables. They still need to run through MO2 so they see the active modded Data view.

**Shared arguments for Skyrim Special Edition:**
- -sse selects Skyrim Special Edition mode. "Anniversary Edition" content does not change this game-mode identifier; it is still SSE.
- -d:"<Data folder path>" supplies the active Data directory / mod-manager equivalent.
- -o:"<staging output path>" selects the dedicated generation output folder.

The official DynDOLOD command-line page documents -sse, -d and -o; its path syntax uses a colon immediately followed by a quoted path, backslash separators, and a trailing backslash for directory paths. See [DynDOLOD Command Line Argument](https://dyndolod.info/Help/Command-Line-Argument) and [Game Mode](https://dyndolod.info/Help/Game-Mode).

**Important output-path constraint:** TexGen/DynDOLOD explicitly reject or warn against output folders inside special OS folders (including Program Files, User, Documents, Desktop and Downloads), SteamApps, the game directory, or any mod-manager folder. The output must be a separate staging location. After generation, the output folder or archive is installed as a normal mod and kept enabled. See [TexGen official help](https://dyndolod.info/Help/TexGen).

**Required order:**
1. Deactivate/remove older TexGen and DynDOLOD output mods before regenerating.
2. Run TexGen through MO2.
3. Install TexGen output as an MO2 mod and keep it enabled.
4. Run DynDOLOD through MO2.
5. Install DynDOLOD output as a separate MO2 mod and keep it enabled.

TexGen and DynDOLOD must not write directly into physical Skyrim Data or into MO2's mod directory during generation. The staging path must be chosen and validated separately. Do not assume ~/.local/share/wyrd, /tmp, or an arbitrary home-directory path satisfies DynDOLOD's Windows-path restrictions when seen through Proton. Path mapping and the official tool's rejection checks need a real Proton test.

## Existing Wyrd implementation baseline

The new branch starts from the ENB rework head and contains the following reusable foundations:

| Wyrd module | Existing behavior | Gap for tool integration |
|---|---|---|
| qt-ui/mo2_instances.py | Read-only MO2 instance discovery. Parses the QSettings customExecutables array, including title, binary, arguments and working directory. Reports MO2 storage roots. | No writer for MO2 executable entries; doesn't yet expose a complete validated tool inventory with profile-enabled-mod context. |
| qt-ui/mo2_targets.py | Resolves and verifies Skyrim/SKSE launch entries. Restricts candidates to Skyrim game binaries and root-level virtual SKSE. | This game-specific filter must remain strict. Add a separate generic tool resolver; do not loosen Skyrim/SKSE validation. |
| qt-ui/mo2_launch.py | Launches MO2 through Proton and invokes a configured MO2 executable using the existing command-line handoff pattern. Supports different handling for global vs portable instances. | Tool launching needs exact verification of current MO2 CLI behavior, portable-instance semantics, process attribution and long-running tool completion. |
| qt-ui/registered_executable_workflow.py | Contains a registered-executable launch workflow that revalidates an MO2 entry and starts it through Proton/MO2. | Treat as a candidate foundation, not as proven tool support. Its LaunchSession/process-monitor behavior is game-oriented; when AppID 489830 is set, the monitor takes a Skyrim-specific detection path. |
| qt-ui/process_workflow.py | Tracks a launched target binary and process tree for current game/custom-executable handoffs. | Tool sessions need correct attribution and completion semantics without confusing tool processes with Skyrim/SKSE or blocking the next launch. |
| docs/architecture/mo2-storage-architecture.md | Defines Wyrd as read-only MO2 discovery and launch orchestration; existing MO2/user storage is not Wyrd-owned. | Tool configuration must respect this contract. |

### Architectural constraint: do not write MO2's INI in the first iteration

MO2's executable list is a QSettings array. Wyrd currently parses it read-only. A general INI rewrite risks losing unknown settings, array structure, profile-specific fields or unrelated user entries. The Executables documentation also says some settings—including "Create files in mod instead of overwrite" and "Force load libraries"—are profile-specific. See the [MO2 Executables window](https://github.com/ModOrganizer2/modorganizer/wiki/Executables-window).

**First iteration:** Wyrd provides a per-tool configuration guide and a "Refresh / Verify MO2 entries" action. The user adds or edits entries using MO2's Executables editor; Wyrd then reads and validates the entries. Any future automated writer must be an explicitly scoped opt-in, run only with MO2 closed, create and verify a backup, preserve unknown keys and array ordering, and update only the selected instance's executable array. That is a separate design decision.

### Important process-launch uncertainty

MO2's current upstream source marks RunCommand::canForwardToPrimary() as true, so a CLI request may be forwarded to an already-running primary MO2 process. That is promising for a "run this configured tool" button when MO2 is already open, but Wyrd must validate it under the exact packaged MO2 build and Proton runtime. It must not assume the short-lived CLI wrapper's exit means the tool finished. See the [MO2 commandline.cpp source](https://github.com/ModOrganizer2/modorganizer/blob/master/src/commandline.cpp).

A second MO2 instance must not be launched blindly just to run a tool. The existing Wyrd MO2 workflow already refuses to start a second MO2 process in the Skyrim prefix because it cannot move an already-running MO2 process into a newly-created private mount namespace. The tool integration must respect that boundary and prove the primary-process forwarding path before using it.

## Proposed Wyrd integration model

### Layer 1 — MO2 instance and profile context (read-only)

- Use the selected Skyrim MO2 instance and profile as the only source of mod enablement and load order.
- Read the instance's existing registered executable entries.
- Add a separate profile-aware tool inventory; preserve the existing Skyrim/SKSE resolver unchanged.
- Resolve each binary against explicit trusted roots: an enabled MO2 mod directory, the selected MO2 instance directory (for portable standalone tools such as Explorer++), or a separately approved external tools directory. Do not accept an arbitrary executable from the physical game directory or unrelated prefix paths.
- Verify mod enablement using the selected profile's own MO2 metadata. The precise modlist.txt format, separators, special entries and case behavior need fixture coverage and validation against the installed MO2 version before implementation.

### Layer 2 — Declarative tool recipes

Each recipe should define:
- Stable tool ID and display name.
- Executable title(s) expected in MO2.
- Supported installation mode (MO2 mod, external standalone folder, or either).
- Required files and version checks.
- Required MO2 profile mods.
- Recommended binary, Start in and arguments.
- Tool-owned settings that cannot be validated by reading MO2's executable list.
- Output type and destination policy.
- Required order/dependencies with other generation stages.
- Known Proton/runtime prerequisites, if confirmed for the supported release.

Wyrd should store recipe metadata, not make itself authoritative for the user's executable list or load order.

### Layer 3 — Configuration guidance and read-only validation

Initial UI flow:
1. User selects the MO2 instance and profile.
2. Wyrd detects the tool mod / standalone folder and displays a configuration recipe.
3. User opens MO2's Executables editor and creates/edits the registration there.
4. User returns to Wyrd and clicks Refresh / Verify.
5. Wyrd validates the title, binary, working directory, arguments and tool-specific output policy.
6. Wyrd reports missing, ambiguous, stale or unsafe fields without silently changing the MO2 configuration.

No background discovery across arbitrary drives. Use the selected instance's verified storage roots and explicit user-selected external paths.

### Layer 4 — MO2-native execution

- Launch by configured executable title through MO2's own command-line run operation or a verified primary-process forwarding mechanism.
- Never run the tool binary directly through Proton from Wyrd; that bypasses MO2's VFS.
- Separate tool-run tracking from Skyrim game-launch tracking if current LaunchSession semantics do not safely cover AppID 489830 tool processes.
- Capture command, instance, profile, tool title, binary, args, working directory, launch PID/identity, output path and logs.
- Do not make "tool completed" claims based only on the MO2 command wrapper exiting.

### Layer 5 — Output review and activation

- Pandora and BodySlide: generate into named, dedicated MO2 output mods; after generation, refresh MO2 and confirm files are in the expected output mod. The user controls its enablement and priority in MO2.
- TexGen and DynDOLOD: generate into separate external staging folders, package/import them as separate MO2 mods, then enable them in MO2.
- Never auto-deploy generated files into physical Skyrim Data.
- Wyrd may later assist in creating or installing output mods, but only through a validated MO2-supported API/workflow; no direct writes into the game directory.

## R&D validation plan (before production code)

### Stage 0 — Confirm the exact supported MO2 command contract

1. Identify the exact MO2 version Wyrd has installed (current Wyrd notes refer to MO2 2.5.2).
2. Inspect the corresponding upstream release/tag source for the run command and primary-process forwarding; do not rely on master alone.
3. From the selected Skyrim Proton prefix, test a registered benign executable by title while MO2 is closed:
   ModOrganizer.exe --instance <global-instance> run --executable <registered-title>.
4. Test the equivalent with MO2 already open. Confirm whether the request forwards to the primary process, whether the launched tool sees the same USVFS view, and how Wyrd can identify tool start and exit.
5. Test portable MO2 separately. Do not assume the global --instance syntax applies; reuse the validated portable picker/start path.

### Stage 1 — Prove VFS inheritance and process attribution

- Use a harmless probe executable and a marker file supplied by an enabled MO2 test mod.
- Run the probe through MO2 and verify that it can read the marker from the merged Data view.
- Run the same probe directly through Proton and verify the marker is not visible; this is the control case.
- Repeat with MO2 already open and through the CLI forwarding path.
- Record process tree, launch tokens, wrapper lifetime, child PID, tool completion and log behavior.
- Confirm launching tools does not replace the active Skyrim/SKSE launch session or make Wyrd wait for Skyrim.

### Stage 2 — Pandora pilot

- Add Pandora as an enabled MO2 mod and register its executable inside MO2.
- Create a dedicated Pandora Output mod.
- Configure the explicit -o path; optionally set --tesv only when the detected game root needs to override the tool's registry path.
- Run only through MO2.
- Verify generated files land only in Pandora Output; compare source mod contents and physical Skyrim Data before/after.
- Confirm output is reviewable and enabled/disabled through MO2.

### Stage 3 — BodySlide

- Install BodySlide as an enabled MO2 mod, alongside a known body/outfit/SliderSet fixture.
- Register BodySlide and optionally Outfit Studio from MO2's Data view.
- Verify Start in and BodySlide Target Game / Game Data Path.
- Set BodySlide Output Path to a dedicated MO2 output mod.
- Run a controlled build and verify source mods and physical Skyrim Data are unchanged.

### Stage 4 — TexGen and DynDOLOD

- Select an external staging path and confirm the Windows path as seen by the tool passes its own output-folder restrictions under Proton.
- Register TexGen and DynDOLOD separately in MO2 with -sse, the active Data path and their respective -o staging paths.
- Run TexGen, install/enable its output mod, then run DynDOLOD and install/enable its output mod.
- Verify no generated files are written to physical game Data, SteamApps, the MO2 program folder or MO2 mod storage during generation.

## Initial implementation status (2026-12-14)

The first implementation is now present on `v1-extension-mo2-tool-integration`:

- `qt-ui/mo2_tool_integration.py` performs read-only live MO2 executable inspection, supported-tool classification, selected-profile/source-mod checks, safe output validation, MO2-native command launch and process attribution.
- `qt-ui/mo2_tool_workflow.py` provides the separate UI/session workflow. Tool processes do not reuse Skyrim's `LaunchSession`.
- `qt-ui/ui_pages.py` exposes instance/profile selection, Refresh & Verify, a registered-executable table and Run controls in the MO2 TOOLS tab.
- The central Backup Manager inventory is presented on the Maintenance page, alongside ReShade maintenance, MO2 recovery and diagnostics; Version Manager is focused on version operations.
- MO2's INI is never written by this feature. Users create/edit registrations with MO2's own Executables editor.
- Runs invoke `ModOrganizer.exe --instance <name> run --executable <title>` through Proton. Wyrd does not execute the generator binary directly.
- Process inspection failures, multiple MO2 processes, a mismatched open instance, active Skyrim/SKSE or an already-running generator block launch.
- Pandora requires an explicit `-o` output path to a dedicated top-level output mod. TexGen/DynDOLOD require `-sse`, a validated Skyrim `-d` path, and an existing external `-o` staging folder. BodySlide's own Game Data Path and Output Path settings remain user-managed.

CI evidence for source commit `bca1afffa22308b9875c014a80590ffecefe178b`:
- GitHub Actions run `49340066601` passed.
- Qt application import/construction/paint, Python compile checks, 347 unit tests, shell syntax checks and source release bundle all passed.

This does **not** prove real MO2 CLI forwarding, USVFS inheritance, tool runtime compatibility or successful generator output. Those still require a real CachyOS/Proton test. In particular, the process ancestry strategy for the already-open MO2 case must be confirmed on the user's actual MO2 2.5.2 build.
## Custom executable support (2026-12-15)

The MO2 Tools page now inventories every named MO2-registered Windows `.exe`, not
only the five recognized generator families.

- Known tools retain their dedicated rules: Pandora output must be a dedicated
  MO2 output mod; TexGen/DynDOLOD require `-sse`, the detected Skyrim Data path
  and an external staging directory; BodySlide retains its settings reminder.
- Other entries are shown as **Custom executable**. They receive the common
  checks for a resolvable regular executable, safe path, verified selected
  profile (or enabled source mod when the binary is inside MO2 Mods), and
  unsafe Start in symlinks.
- The generic route refuses known Skyrim/SKSE launch entries so they cannot
  bypass Wyrd's dedicated game-launch flow.
- Generic entries are intentionally not treated as generators: Wyrd does not
  understand their private arguments, output locations or success conditions.
  The UI displays this limitation as a verification warning.
- The **Add / Edit EXEs in MO2** button opens the selected instance. The user
  adds the registration in MO2's Executables editor, returns to Wyrd and clicks
  **Refresh & Verify**. Wyrd continues to read MO2 configuration only; it does
  not edit the INI or write executable registrations.
- Every custom launch still invokes MO2's registered-executable command
  through Proton. Wyrd never launches the custom binary directly.

Regression coverage now includes custom classification, external executable
verification, missing-profile refusal, Skyrim/SKSE refusal, mixed inventory
discovery and a generic executable launch that asserts the command targets MO2
rather than the registered binary.

Pending real-system validation: register `WyrdHi.exe` in the selected MO2
instance, refresh this page, confirm it appears as Custom executable, then run
it and verify the Hi message appears. This checks the launch handoff only; it
does not yet prove USVFS marker visibility. Do not claim real Proton/USVFS
validation until that is separately tested.

## Open questions / explicit non-goals

- Exact MO2 release-tag behavior for run --executable and forwarding to an already-open primary.
- How to identify the newly launched tool process when the request is forwarded to the existing MO2 process.
- How MO2 stores every relevant executable field and profile-specific output behavior in the user's current INI.
- Whether an enabled mod's executable path can be validated reliably against the selected profile's modlist.txt without reproducing MO2's full VFS logic.
- Correct Windows path representation for Pandora, BodySlide, TexGen and DynDOLOD under the selected Proton prefix.
- A supported way to import generated output folders/archives into MO2 without writing into instance internals.
- Runtime dependencies for each exact tool release under the user's Proton build.

Not in this R&D scope:
- Replacing MO2 or USVFS.
- Building a Wyrd-owned virtual filesystem for generators.
- Automatically editing MO2's executable list in the first implementation.
- Automatically changing profile enablement or mod priority.
- Writing generated files into physical Skyrim Data.
- Installing dependencies or modifying the AppID 489830 prefix until each dependency and rollback scope is separately validated.

## Sources

- [MO2 Executables window](https://github.com/ModOrganizer2/modorganizer/wiki/Executables-window)
- [MO2 command-line implementation](https://github.com/ModOrganizer2/modorganizer/blob/master/src/commandline.cpp)
- [Pandora Behaviour Engine Plus README](https://github.com/Monitor221hz/Pandora-Behaviour-Engine-Plus)
- [BodySlide Installation and Settings](https://github.com/ousnius/BodySlide-and-Outfit-Studio/wiki/Installation-and-Settings)
- [DynDOLOD Command Line Arguments](https://dyndolod.info/Help/Command-Line-Argument)
- [DynDOLOD Game Mode](https://dyndolod.info/Help/Game-Mode)
- [TexGen output path and output installation](https://dyndolod.info/Help/TexGen)
- [Kalium](https://github.com/bobbycomet/Kalium)
- [SteamTinkerLaunch](https://github.com/sonic2kk/steamtinkerlaunch)
- [Amethyst Mod Manager](https://github.com/Counterpart21/Amethyst-Mod-Manager)
- [Eidos](https://github.com/Project-Colony/Eidos)
- [Linux Mod Organizer](https://www.nexusmods.com/site/mods/2002)

---
This document records the research, initial implementation and remaining validation. It does not claim that any of these generators have been run successfully under Wyrd's current MO2/Proton environment.
