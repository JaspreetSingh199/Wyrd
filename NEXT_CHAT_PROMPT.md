# Wyrd MO2 Tool Integration — Handoff

Repository: https://github.com/JaspreetSingh199/Wyrd
Canonical working branch: `feature/pandora-output-registry-backups`
Latest user-validated code commit: `6b4336bcf6e0770fdf553af589cdbe17b845ea3c` (429/429 tests passed).
Current code HEAD before this handoff update: `1321c48f2fed72d8a4ab10ee9d673a35ebca8f49`.

Do not modify `main`. Keep all work on the canonical branch above. Do not
create or switch to other feature/work branches. Do not merge or open a PR
unless asked.

## Safety and product constraints

- Never reset, replace or modify the existing Steam AppID 489830 Proton prefix
  or saves.
- Never write generated output into the physical Skyrim game directory.
- Do not launch Skyrim or SKSE through the generic custom-executable route;
  those remain under Wyrd's dedicated launch controls and OverlayFS flow.
- MO2 remains authoritative for executable registrations, enabled mods and
  USVFS. Wyrd reads MO2's configuration; it does not edit the INI or modlist.
- Generic executable launches must invoke MO2's registered-executable CLI
  command through Proton. Never execute the registered binary directly.
- Fail closed when paths, profile state, process scans, open MO2 instance or
  process attribution cannot be verified.

## Current MO2 Tools behavior

The MO2 Tools tab contains:
- Selected Skyrim MO2 instance and selected profile.
- **Add / Edit EXEs in MO2**, which opens the selected MO2 instance. At this
  point registrations are still made through MO2; replacing this manual step
  with Wyrd-owned registration is the next requested feature.
- **Refresh & Verify**, which re-reads the selected instance and lists its
  registered named Windows `.exe` entries.
- A Registered Executables table with per-entry verification and Run actions.

Recognized tool types retain their dedicated validation:
- Pandora: executable source mod must be enabled; explicit `-o` must point to
  a dedicated top-level output mod inside this instance's MO2 Mods folder.
- BodySlide / Outfit Studio: enabled MO2 mod or verified external executable;
  warns that BodySlide's own game-data and output paths need review.
- TexGen / DynDOLOD: requires `-sse`, `-d` resolving exactly to detected
  Skyrim Data, and an existing external staging output outside Skyrim, prefix
  and MO2 Mods.

Other named MO2-registered executables appear as **Custom executable**:
- Requires a resolvable regular `.exe`, safe path and verified selected
  profile; an executable inside MO2 Mods additionally requires its source mod
  to be enabled.
- Refuses known Skyrim/SKSE launcher entries so they cannot bypass Wyrd's
  dedicated game-launch flow.
- Displays a warning that Wyrd does not validate application-specific
  arguments, output paths or generated files.
- Launches using MO2's `run --executable <title>` command through Proton.
- Process monitoring is separate from Skyrim's LaunchSession and does not
  infer application success from the wrapper exiting.

The central Backup Manager table has been moved from Version Manager to the
Maintenance page. The sidebar now has separate **Troubleshooting** and **Maintenance** pages.
Troubleshooting contains environment prechecks, ReShade repair, MO2 installation
diagnostics, Skyrim registry-path repair, and Proton/audio diagnostics.
Maintenance contains the central Backup Manager, MO2 removal, and Wyrd settings
reset. ReShade installation and preset management remain under Modding Tools.

The MO2 Tools work is implemented in:
- `qt-ui/mo2_tool_integration.py`
- `qt-ui/mo2_tool_workflow.py`
- `qt-ui/ui_pages.py`
- `qt-ui/tests/test_mo2_tool_integration.py`
- `docs/research/MO2-TOOL-INTEGRATION-RD.md`

## Latest requested UI and path-policy changes (2026-12-15)

- The sidebar page previously labelled Troubleshooting is now labelled
  **Maintenance**.
- The central Backup Manager table (inventory, Refresh, Open Folder, Restore,
  Delete) has been moved from Version Manager to Maintenance. Its workflow
  handlers remain the same. Version Manager retains version switching and
  version-specific backup creation/restore actions.
- Maintenance now contains the existing ReShade maintenance panel, MO2
  installation diagnostics/recovery, Skyrim registry-path repair,
  Proton/audio diagnostics, Wyrd settings recovery, and the central backup
  inventory.
- Standalone executables inside the selected portable MO2 instance directory
  are now accepted as an external-tool source, provided their paths are
  resolvable and non-symlinked. This covers a sibling folder such as
  `<MO2 instance>/explorer++/Explorer++.exe`. Arbitrary unrelated locations
  elsewhere inside the Proton prefix remain blocked. Physical Skyrim game
  paths remain blocked.
- Regression coverage was added for an executable inside the selected MO2
  instance directory. CI smoke assertions were updated so the backup table
  must be on Maintenance, not Version Manager.

The user also requested Wyrd-owned MO2 executable registration instead of
asking users to edit MO2's Executables list. This is **not implemented yet**.
Before implementing it, add byte-for-byte MO2 INI backups to the central
Backup Manager inventory and require the selected MO2 instance to be closed.
Existing SKSE cleanup already backs up affected `ModOrganizer.ini` files,
but those backups are not yet represented in the central inventory. Registration
must preserve existing entries, write only the selected instance's INI, re-read
and verify the result, and fail closed on ambiguity or a running MO2 process.
For custom EXEs, Wyrd should offer a file picker; for supported tool recipes,
Wyrd should populate the known binary, arguments and working directory itself.

## Immediate user-side validation

The user has a benign Windows GUI test program named `WyrdHi.exe` that displays
a "Hi" message box. It was generated separately from the repository.

1. Confirm the current branch head and its GitHub Actions result; the prior
   baseline CI run `49340066601` passed 347 tests on pre-custom-executable
   commit `bca1afffa22308b9875c014a80590ffecefe178b`. That result does not
   validate the new custom-executable commits.
2. Pull `v1-extension-mo2-tool-integration`.
3. Open Wyrd → Modding Tools → MO2 Tools and select the Skyrim MO2 instance.
4. Click **Add / Edit EXEs in MO2**. In that MO2 instance's Executables editor,
   register `WyrdHi.exe` with its actual Windows-visible path. Do not add it
   as Skyrim or SKSE.
5. Return to Wyrd and click **Refresh & Verify**. It should appear as
   **Custom executable** and be eligible to Run if its path/profile checks
   pass.
6. Run it. Confirm the "Hi" message box appears, then close it. Check Wyrd's
   process status/log and verify the tool session returns to idle/exited.
7. Report any path resolution, process attribution or MO2 forwarding issue.

This test proves only the MO2/Proton launch handoff. `WyrdHi.exe` does not
inspect an MO2-enabled marker file, so it does not prove that USVFS exposed
virtual files. A separate marker-reading probe is still required for that.

Before the test, ensure Skyrim/SKSE is not running and there is no ambiguous
second MO2 process in the selected prefix. Do not manually delete state, files,
or reset the prefix to recover from a failed test. Diagnose the log and keep
Wyrd's fail-closed behavior.

## Validation status

GitHub Actions run `49577717589` passed on feature-code commit
`ae1e5242383f072e9e7db558576c2bbb81ea5d90`:
- 350 unit tests passed.
- Qt application imports and main-window construction/paint smoke checks passed.
- Python compile checks and shell syntax checks passed.
- Source release bundle built successfully.

That run includes the custom-executable inventory, validation, MO2-native launch
path, regression tests and updated Qt smoke assertion. Subsequent handoff-only
documentation changes do not alter the tested application code. Real
CachyOS/Proton/MO2 2.5.2 runtime validation is still pending.

## Relevant existing foundation

The established Wyrd app uses Qt6, Proton, MO2 and private rootless FUSE
OverlayFS sessions for Skyrim extensions such as SKSE and ENB. Do not
restructure those launch flows as part of the generic executable work. Keep
this feature small and focused on launching MO2-registered helper tools.


## UI separation and backup inventory follow-up (2026-12-15)

- Added a dedicated Troubleshooting page and sidebar item; Maintenance is now
  focused on retained recovery data and maintenance actions.
- ReShade maintenance, MO2 diagnostics, Skyrim registry-path repair, and
  Proton/audio diagnostics are on Troubleshooting.
- Backup Manager, MO2 removal, and Wyrd settings reset remain on Maintenance.
- Version Manager retains its explicit Backup Current Skyrim control. If the
  exact staged source snapshot has no verified pre-Apply backup, Switch version
  now asks whether to start the verified backup workflow; the user must click
  Switch version again after the backup completes. The automatic atomic
  rollback directory created by Apply remains unchanged.
- The central backup inventory now lists Wyrd-created
  `ModOrganizer.ini.wyrd-backup-*` files found inside the existing Skyrim
  AppID 489830 prefix. SHA-256 prefixes are checked against the filename.
  These entries are deliberately protected (no restore/delete action) until a
  guarded MO2-closed restore workflow can verify that the live INI has not
  changed since the backup was made.

Validation note: these source edits were assembled through GitHub's Git data
API. Run the repository CI and the MO2/Proton runtime checks before treating
this revision as validated. No prefix, game files, saves, or `main` branch were
modified.


## Optional Version Manager backup behavior (2026-12-15)

- Declining the separate full-game backup after preparing the install folder
  now means continue without that optional backup. Apply no longer asks for
  it again or blocks solely because it is absent or does not match the staged
  snapshot.
- The Steam manifest-protection workflow is also optional when it was not
  enabled. If a protection record is active, however, its integrity checks
  remain mandatory and an invalid active record still blocks Apply.
- Apply's own immediate rollback copy remains part of the transaction and is
  not disabled by declining the optional pre-Apply backup.
- The user must still pass the existing Steam/MO2/Skyrim quiescence checks,
  stage validation, ContentCatalog checks/confirmations, and transaction
  verification. No AppID 489830 prefix or save data is modified by this
  change.
- Code commit: `50936f6ce1e4ec58a737117d5154c2a0877d205b`.
- CI and real CachyOS/Proton runtime validation are pending; do not claim this
  behavior is tested until the relevant workflow and runtime checks pass.


## Backup Manager category tabs and heading cleanup (2026-12-15)

- Corrected the Recovery panel title from the accidental doubled
  `RECOVERY && MAINTENANCE` to `RECOVERY & MAINTENANCE`.
- Replaced the single all-backups table with category tabs:
  - Skyrim: `game`
  - MO2: `mo2_ini`
  - Steam: `manifest`
  - ContentCatalog: `catalog` and `catalog_displaced`
  - ReShade: `compiler` and `compiler_orphan`
  - ENB: `enb_revision` and `enb_state`
- A single inventory scan populates all category tables. Selection and the
  existing Open Folder / Restore / Delete actions operate on the currently
  selected tab; the same ownership, integrity and protection checks remain.
- Changes are in `qt-ui/ui_pages.py` and `qt-ui/backup_workflow.py`.
- CI and visual runtime validation are pending.


## Backup Manager is available in both Maintenance and Version Manager (2026-12-15)

- Kept the category-tabbed Backup Manager in Maintenance and added the same
  inventory UI to Version Manager.
- Both views show the same categories and inventory records:
  Skyrim, MO2, Steam, ContentCatalog, ReShade and ENB.
- Either page can refresh the shared inventory and use Open Folder, Restore and
  Delete. The same guarded workflow methods and ownership/integrity checks are
  used; no separate backup copies or parallel restore implementation was added.
- While a scan runs, both page inventories are disabled and then repopulated
  together. Selection is tracked from the active page/tab.
- Commits: `a2c583a` (Version Manager UI),
  `d870888` and `c3f8449` (shared workflow/control sync).
- CI and Qt runtime validation are pending.


## Version Manager backup scope correction (2026-12-15)

- Version Manager intentionally shows only Skyrim installation-folder backups
  (the `game` inventory kind), with the existing Restore/Open Folder/Delete
  guarded actions.
- Its note explicitly directs users to Maintenance for MO2, Steam,
  ContentCatalog, ReShade and ENB recovery data.
- Maintenance remains the complete Backup Manager with all category tabs.
- Both views are populated by the same inventory scan and guarded action
  methods; Version Manager is a Skyrim-only view, not a second backup system.
- Commits: `e871555` (Version Manager UI) and `350ff4f` (inventory filtering).
- CI and Qt runtime validation are pending.


## UI copy, backup disclosure and grammar pass (2026-12-15)

- Reviewed the user-facing backup/recovery wording in Version Manager,
  Maintenance, the downgrade workflow, SKSE cleanup, ReShade install/repair
  and ENB package update flows.
- Version Manager now explicitly says Wyrd keeps full Skyrim installation
  folder backups for version switching and recovery, and directs users to
  Maintenance for other recovery categories.
- The optional pre-Apply backup prompt now spells out both choices:
  Yes creates the separate verified full-game backup; No continues without
  that optional copy. Apply still creates its immediate rollback folder
  before replacing the live game.
- ReShade add-on variant switching now explains that a verified temporary
  rollback copy is held until the new install record is saved and is removed
  after a successful switch.
- ENB wrapper update now explicitly says the current verified package is
  retained as an inactive rollback revision.
- Corrected visible `SAVED DOWNLOADS && STAGING` to
  `SAVED DOWNLOADS & STAGING`, rewrote the description to avoid a confusing
  `depots && stage` phrase, and corrected the hidden legacy
  `RECOVERY && RESTORE` heading to use a single ampersand.
- Qt button labels such as `Download && Prepare` intentionally retain
  doubled ampersands because Qt uses `&&` to display a literal `&`.
- Commits: `1781e17`, `ec6f9e9`, `611b88d`, `d437700`.
- This was a targeted UI-copy pass, not a complete professional copyedit of
  every string in every module. CI and visual validation remain pending.

- Follow-up copy fix: combined depot/staging cleanup button now reads
  `Delete both` instead of displaying an awkward ampersand label
  (commit `625270e`).


## Return to MO2 Tools and V1 closure (2026-12-15)

- User paused broad proofreading and wants focus returned to tools and wrapping up
  V1. Do not continue copyediting unless asked.
- Current work area is Modding Tools -> MO2 TOOLS on
  `v1-extension-mo2-tool-integration`.
- Existing MO2 Tools integration supports MO2-registered Pandora, BodySlide,
  Outfit Studio, TexGen, DynDOLOD and generic custom executables. It verifies
  the live registration, selected instance/profile, source mod and paths,
  validates generator arguments/output constraints, launches only through
  MO2's CLI/USVFS, and tracks the resulting process with fail-closed checks.
- Added explicit DynDOLOD validation coverage for `-sse`, the detected
  Skyrim Data path, and an external staging folder
  (commit `ce7886c`).
- CI failures on recent UI commits were traced to stale assertions in the
  inline Qt smoke test: it expected the old page layout and old Backup Manager
  placement, then used QTableWidget as the expected type for a QTabWidget.
  Updated the smoke test to match the six-page layout, full Backup Manager on
  Maintenance, and Skyrim-only backup table on Version Manager
  (commits `c4e0cc8`, `a54866e`).
- CI reruns are pending for the latest changes. Check the latest run before
  claiming success.
- Next: complete MO2 Tools V1 validation without adding broad scope. Check
  Pandora/BodySlide/Outfit Studio/TexGen/DynDOLOD and generic executable paths,
  process attribution/exit handling, and whether the current UI provides
  enough clear setup guidance. Then run the full Qt/contract suite and define
  the small remaining physical-PC acceptance checklist. Preserve the existing
  AppID 489830 prefix, saves and physical game files; never work on `main`.


## Wyrd-owned MO2 executable registration (2026-12-15)

The user approved replacing the Add / Edit EXEs in MO2 handoff with a Wyrd Add executable dialog. Registration is instance-specific: MO2 executable lists are stored in each instance's own ModOrganizer.ini; never assume entries are shared. If configuration location is ambiguous, fail closed.

Implemented on v1-extension-mo2-tool-integration:
- qt-ui/mo2_executable_registration.py adds one executable to the selected instance config path only. It verifies the config is inside the selected Proton prefix and directly inside the selected instance directory.
- It refuses to write if MO2 process scanning fails or detects a running MO2 process.
- It refuses symlinks, malformed executable entries, and duplicate titles.
- It creates a timestamped byte-for-byte backup, atomically updates the INI, then parses the written array entry back. On read-back mismatch it restores the backup.
- qt-ui/mo2_tool_workflow.py adds the Wyrd dialog: title, EXE picker, optional arguments and optional Start in directory. Linux paths are mapped to Windows paths only through verified Proton drive symlinks.
- qt-ui/ui_pages.py replaces the MO2 handoff button with Add executable.
- qt-ui/tests/test_mo2_executable_registration.py covers add, append, duplicate-title rejection, MO2-running refusal and wrong-instance refusal.
- .github/workflows/ci.yml smoke assertion updated to the new button label.

Recent commits: 1d3c132 initial registration module; abbd126 QSettings array serialization correction; dfbe480 Wyrd dialog and workflow; fa6c256 UI button and copy; 1146114 registration tests; df1504b Qt smoke assertion update; 4a139cb escaped-path read-back verification fix.

Latest known branch head: 4a139cb52ef035f66d05edbecebb86c34697ee74. GitHub Actions run 49593704397 is running; release-bundle job passed, test job had not completed at this handoff. Earlier runs caught and fixed a stale smoke assertion and a QSettings escaped-path read-back mismatch. Do not claim CI green until run 49593704397 completes successfully.

Important follow-up:
- Review QSettings serialization against a real MO2 2.5.2 instance on the user's CachyOS PC before relying on this writer. CI fixtures validate our supported INI array shape, not MO2's actual load/save behavior.
- First physical acceptance test: add WyrdHi.exe to the selected Portable instance, verify it appears in MO2's Executables list, then launch it through MO2 from Wyrd.
- Confirm selected instance config is directly inside instance path for supported portable/global layouts. If MO2 supports shared config paths, detect and refuse shared-config writes.
- No physical CachyOS/Proton/MO2 runtime test has been performed.
- No AppID 489830 prefix, game files, saves or main branch were modified.

## Tool-specific Start in suggestion (2026-12-15)

- After the user successfully registered and launched the benign `WyrdHi.exe`
  test program through MO2, they asked Wyrd to help determine working
  directories for registered tools.
- Added an editable default suggestion when the user selects an executable
  whose filename begins with `Pandora`: if the detected Skyrim `Data`
  directory exists and is not a symlink, Wyrd pre-fills **Start in** with that
  host path. The existing Proton-drive mapping validation converts it to the
  Windows path on save.
- Pandora's required `-o` output argument remains independent and unchanged.
- TexGen and DynDOLOD Start in remain blank; their explicit `-d` Data path and
  `-o` external staging path continue to be validated separately.
- User can edit or clear the suggestion. No global default is applied to
  arbitrary custom executables.
- Code commit: `8565238f6d5e4cfecda5637e0e01605769236947`.
- CI is pending; do not treat this code change as validated until the run
  completes. Physical Pandora working-directory behavior remains to be tested
  on the user's CachyOS/Proton/MO2 setup.


## Pandora managed install/remove — implementation in progress (2026-12-15)

User approved a simple Wyrd-owned Pandora lifecycle:
- Install/remove Pandora as a normal MO2 mod.
- Do not use OverlayFS for Pandora or generic helper tools.
- Launch remains through the existing MO2 CLI/USVFS tool workflow.
- Preserve the separate `Pandora Output` mod and all generated output when removing Pandora.
- Do not write to the physical Skyrim directory or modify AppID 489830 prefix/saves.

Changes currently on `v1-extension-mo2-tool-integration`:
- `1af97a4ed62fc52c2be4e7eb102b9c1d9c1f0fcb`: added `qt-ui/pandora_manager.py`.
  - Pins official Pandora 5.0.0-beta release URL and SHA-256.
  - Streams and verifies download before extraction.
  - Rejects unsafe archive paths, duplicate/case-colliding paths, symlinks/special files, excessive file count and expanded size.
  - Finds exactly one Pandora-named executable dynamically rather than assuming its internal archive path.
  - Installs into a dedicated Wyrd-owned mod folder with an ownership/hash manifest.
  - Removal validates every managed file hash and refuses unexpected files; only deletes the owned Pandora mod folder.
- `71986226f93ece8f238b1aef4e887cea36e674b6`: added `remove_mo2_executable()` to `qt-ui/mo2_executable_registration.py`, using selected-instance path validation, MO2-closed checks, timestamped backup and atomic INI update.
- `ca7ea6c70863e9b21a0b057adaf60940d9080f2b`: corrected removal INI regex matching.

CI:
- Run `49604029751` passed for installer module commit `1af97a4`.
- Run `49604092135` passed for executable-registration removal commit `7198622`.
- Run `49604150462` was still in progress when this handoff was written for `ca7ea6c`; check it before claiming current CI green.

Important: this is NOT a complete user-facing Pandora workflow yet. The following work remains:
1. Wire Install Pandora / Remove Pandora buttons into the Pandora card in `qt-ui/ui_pages.py`.
2. Add workflow handlers in `qt-ui/mo2_tool_workflow.py`: install into selected instance's verified Mods folder, map binary and output path through existing Proton drive mappings, create/use separate `Pandora Output`, register exact title `Pandora Behaviour Engine` with explicit `-o`, and use detected Skyrim Data as editable/verified working directory where available.
3. Removal must remove only the exact title+binary registration and then remove only the verified Wyrd-owned Pandora mod. Preserve `Pandora Output`. If file removal fails after registration removal, restore the exact registration safely.
4. Add tests for pinned checksum, ZIP traversal/symlink/collision rejection, ownership marker, modified/unexpected-file refusal, safe removal, exact MO2 registration removal/reindexing, and rollback.
5. Inspect and fix any CI findings. Run full tests and Qt smoke checks.
6. Update this section with final commit, CI result and physical-PC validation checklist.

No local archive was downloaded or installed on the user's machine. No physical CachyOS/Proton/MO2 runtime validation has occurred. Do not claim Pandora is installed or that the UI workflow is complete. Never work on `main`.


## Pandora managed install/remove wiring (2026-12-15)

- Added **Install Pandora** and **Remove Pandora** actions to the Pandora card
  in MO2 Tools and wired them to the managed package workflow.
- Install checks the selected MO2 instance and requires the prefix's MO2
  process scan to prove MO2 is closed. It installs the pinned official package
  as the Wyrd-owned MO2 mod, creates `Pandora Output` only when absent,
  preserves an existing output folder, maps both executable and output through
  verified Proton drive mappings, and registers the exact MO2 executable with
  `-o` output arguments. The Skyrim Data working directory is used only
  when it can be mapped safely.
- If registration fails after package install, the managed package is rolled
  back. The output folder is never deleted by rollback.
- Remove checks the ownership marker and exact title+binary registration,
  removes the MO2 entry with a backup, then removes only the verified managed
  Pandora package. If package removal fails, it attempts to restore the exact
  registration and its existing arguments/working directory. Pandora Output
  and generated content are not touched.
- No OverlayFS, physical Skyrim writes, AppID 489830 prefix changes or save
  changes are part of this workflow.
- Implementation commits: `31f1e5fcc836abe09c242b71ab8bb528cea0859e` (UI/workflow wiring) and `082a3883df86ebec0d85fd510bb227840c9baaa0` (storage-path correction, fresh registration inspection, MO2 array-size reindex fix, tests and Qt smoke assertions).
- CI for `31f1e5f` started as run `49611392998`; check the run for the final commit and any follow-up fix before asking the user to test.
- Physical CachyOS/Proton/MO2 validation: pending.


Pandora wiring follow-up: install now requires the MO2 installation path as well as prefix and Skyrim paths before inspection/registration. Current code commit pending CI.


CI finding after Pandora wiring:
- Run `49611517222` reached the full contract suite (360 tests) and found
  one failure in the newly added removal test: the fixture used doubled
  literal separators in its Windows path. Corrected the fixture to use a
  normal Windows path. The removal reindex implementation is also covered
  for array size and subsequent entries. A rerun for the corrected fixture
  is pending; do not ask the user to test until it passes.


MO2 executable removal key-format correction:
- The first new removal regression exposed that the remover looked up
  QSettings array keys using two literal separators while Wyrd's writer and
  MO2 INI representation use one. Corrected exact title/binary lookup and
  post-removal verification to use the writer's actual key format.
- Code commit: `349727d212bdea32212859574bf7aa96e08dc586`.
- CI is running for the immediately preceding test-fixture commit and this
  code fix; verify the run for the latest branch head before user testing.


MO2 INI Windows-path serialization correction:
- Latest full suite on code commit `349727d` exposed that the shared scalar encoder doubled Windows path separators. MO2's executable array stores ordinary Windows paths with single separators, as asserted by the existing registration tests.
- Updated `_encode_qsettings_value` to preserve path separators while still escaping line breaks/control delimiters. This fixes registration read-back and exact remove matching.
- Code commit: `0c8ee42b67c1762c7fe0b31c059ee1af66204a43`.
- CI for this latest code is pending. Do not test until it passes.


Pandora install handler NameError fix (2026-12-15):
- Local smoke test found `install_pandora_from_page()` unpacked `_install` from `_mo2_tool_paths()` but checked the undefined name `install`, raising `NameError` before the confirmation dialog.
- Corrected the guard to check `_install`. No workflow behavior or paths changed.
- Fix commit: `742ab1ce6a88a7cbdc2fb39646ab4a4b76c3e777`.


## Pandora installer responsive progress UI (2026-12-15)

- Moved Pandora's network download, SHA-256 verification, ZIP validation and
  extraction/install into a dedicated Qt `QThread`; the main event loop no
  longer performs those blocking operations.
- Added a modal, non-cancellable progress dialog with meaningful stages:
  preparing staging, downloading (percentage when Content-Length is known),
  checksum verification, extracting/validating archive members, installing
  the verified MO2 mod, and registering the MO2 executable.
- Progress updates are emitted from the package manager and marshalled to
  the GUI thread through Qt signals. Failures are returned to the UI and the
  existing managed-package rollback is retained.
- Code commits:
  - `4b4b09c298122287749e0d99ff0b4c8cbbea70af` — package manager progress
    callbacks for download, verification and extraction.
  - `e994724e361b79340efdb5e0908ae39fa76e987d` — Qt worker and progress dialog.
- GitHub Actions: release-bundle passed for run `49614301515`; tests were
  still running at handoff. Check this run before asking the user to retry.
  Run: https://github.com/JaspreetSingh199/Wyrd/actions/runs/49614301515
- Earlier NameError fix `742ab1c` has a fully successful CI run
  `49613393079`.
- Physical CachyOS/Proton/MO2 install test remains pending. The UI change
  does not alter Pandora's MO2 mod layout, output preservation, Proton path
  mapping, or the AppID 489830 prefix/saves. Never work on `main`.


## Pandora archive launcher selection correction (2026-12-15)

- User tested the responsive installer and received: `Expected exactly one Pandora-named executable in the official archive; found 2.`
- Investigated the pinned v5.0.0-beta source. `Pandora.Engine/Pandora.Engine.csproj` explicitly declares `AssemblyName` as `Pandora Behaviour Engine+`; this is the application launcher. The archive may contain another Pandora-named executable, so substring-counting was incorrect.
- Updated `qt-ui/pandora_manager.py` to require exactly one `Pandora Behaviour Engine+.exe`, report discovered Pandora-named executable paths on mismatch, and register that exact launcher in MO2. No arbitrary first-match selection.
- Commits: `65c3abad7f2f6c130d4277de56ece051912bce38` (strict launcher identification), `b5a66314c6882bd9610f4544ce438c5a227e6e77` (use exact launcher for registration).
- CI pending for latest code. Verify the full test and release-bundle jobs before asking user to retry.
- Official release source confirms v5.0.0-beta release asset and SHA-256 remain pinned. No archive was extracted in this environment; launcher identity is grounded in upstream project metadata, with physical runtime verification still required.
- Preserve `Pandora Output`, AppID 489830 prefix/saves, and never work on `main`.


## Pandora MO2 path serialization and removal recovery (2026-12-16)

- User reports Pandora was added to MO2 but the executable path is corrupted (backslashes missing) and Wyrd removal fails. Screenshots show MO2 cannot find the binary; the custom executable title remains intact.
- Root cause: Wyrd wrote Windows path backslashes literally into an INI value. Qt QSettings treats backslashes as escapes, consuming sequences in paths and arguments. The earlier configparser-only tests did not model QSettings parsing.
- Fixed registration encoding to double backslashes in MO2 INI values, and MO2 instance discovery now decodes that escaping back to normal Windows paths before verification/launch.
- Added a safe legacy-removal recovery: when the Wyrd-owned Pandora marker is intact and exactly one `Pandora Behaviour Engine` title exists in the selected instance, remove that unique title even if its old binary path was mangled. Generic executable removal still requires binary matching when supplied. Preserve the INI backup and verify reindexing.
- Commits: `bb3ab14f21b7c1f91e3d9d958c744148792d7844` (QSettings escaping + title-only exact unique removal API); `57ef3e33b03349c9eb3a6c8ea955b6596ea9c8e7` (Pandora recovery workflow); `61ad6eff85c2853dbb8ee5ef516f91e5a6633833` (decode QSettings values in MO2 inventory); `fb5509f1a26fbf81310f0267c74ee6e7d42564cf` (tests).
- CI must be checked for latest branch head before asking user to pull. Physical MO2 verification still required. User may need the already-installed broken Pandora package left in place; Wyrd's Remove Pandora should now be able to remove its registration and managed mod if the marker is intact.
- Never touch `main`, AppID 489830 prefix/saves, or `Pandora Output` / generated output.

- Follow-up test correction: `51ceb156ca5c51ba2ae25b240800466b9506b856` fixes test fixture escaping; CI run `49616731189` is pending at this note.


## Version Manager saved downloads layout (2026-12-16)

- User asked to restore the earlier visual arrangement while Pandora testing continues; scope explicitly UI-only, no workflow/backup/staging behaviour changes.
- The Saved Downloads & Staging card was placed in the left cell of a two-column grid while the adjacent legacy Recovery & Restore card is hidden. This left unused space and made the card visually narrower than the Skyrim Backups section.
- UI-only fix: `secondary_panels.addWidget(jobs_panel, 0, 0, 1, 2)` so Saved Downloads & Staging spans both columns. The hidden legacy recovery widgets and all handlers remain unchanged.
- Commit: `943787a74aca13b155abfe73d19710356207db3b`. Verify CI, then user can pull and confirm the visual width. No backup or staging logic changed.


## Version Manager UI restored from v1-extension (2026-12-16)

- User explicitly selected `v1-extension` as the visual reference for Version Manager and asked for presentation only to change.
- Compared `qt-ui/ui_pages.py` between `v1-extension` and `v1-extension-mo2-tool-integration`.
- Restored the Version Manager secondary section verbatim from `v1-extension`: two-column Saved Downloads & Staging and Recovery & Restore cards. Removed the newer full-width saved-jobs layout and separate Skyrim Backups inventory table from this tab. Existing workflow handlers, storage, job cleanup, restore logic and maintenance backup manager are untouched.
- Commit: `a54bc5639971a1487330ec3973b9fc999b8de375` — Restore Version Manager layout from v1-extension.
- CI pending; verify tests and release bundle before asking user to pull. Never work on `main`.


## Pandora .NET Desktop Runtime prerequisite (2026-12-16)

- User tested Pandora launch and got the official .NET app-host prompt: x64, app host version 10.0.12, requiring the .NET Desktop Runtime.
- Integrated a prerequisite check/install into the existing Install Pandora button. It checks the selected Skyrim Proton prefix for `Microsoft.WindowsDesktop.App` >= 10.0.12; if missing, it downloads the official Microsoft Windows Desktop Runtime 10.0.12 x64 installer, verifies SHA-256, runs it quietly through the selected Proton runtime in that same AppID prefix, and verifies the runtime directory before proceeding with Pandora download/install/registration.
- No system-wide Linux runtime installation; no Skyrim game-directory or save changes. Runtime installation does intentionally add the Windows Desktop Runtime inside the selected Skyrim Proton prefix, at user's request. It runs in the background worker and contributes to the Pandora progress dialog.
- Installer URL: `https://download.microsoft.com/download/04376d86-d7a3-4e62-90d5-00c65aad3ed4/e9e20d44-09a7-4e6e-bc48-511cb8e740c3/windowsdesktop-runtime-10.0.12-win-x64.exe`; SHA-256 from Microsoft winget package manifest: `55a67d8476cde95a9cc43a95803b4f54446e7c9251ed22aa6421d4908174ae84`.
- Commits: `b780fe0f38d0fb350e633b71750ee213586c6a36` (runtime installer module), `8ca495664518856f757c5e1701ef5a60f799e80f` (checksum correction), `c4681ad2b7e3c2cfb358d36939382c703e42652b` (wire into Pandora install worker), `a954b1ad06b619b1b04e9ea0d409d2d804810eb9` (tests).
- CI must be checked for latest code commit before asking user to pull. Physical Proton install verification is still required. Preserve AppID 489830 prefix/saves outside this explicit runtime install, Pandora Output, and generated files. Never work on `main`.

- UI smoke test follow-up: restoring the legacy Version Manager cards made the previous smoke assertion (expecting `version_backup_inventory_table` inside Version Manager) obsolete. Updated `.github/workflows/ci.yml` to assert the v1-extension two-card layout and Maintenance-owned Backup Manager instead. Commit `c1b19187e1bda0bc1e9d13a027bb5c5be8dd9305`; CI run `49618616616` pending.


## Wyrd Wine appearance theme (2026-12-16)

- User confirmed that `PROTON_NO_WM_DECORATION=1` solved Pandora's title-bar clipping issue. The Wyrd-managed MO2 Proton session currently passes both `PROTON_NO_WM_DECORATION=1` and `WINE_NO_WM_DECORATION=1`; KWin decoration watcher was paused to isolate that experiment. Latest relevant commits before theme work: `fe99e796`, `963f63be`, `dd946201`, `d84058d1`. Check CI before treating the decoration-flag changes as validated.
- User asked for a Wine theme matching Wyrd. Added a custom Wine `.theme` color scheme at `qt-ui/assets/wine-themes/wyrd-nordic-brass.theme`, using Wyrd's cold Nordic iron / charcoal / parchment / aged-brass palette.
- Added `qt-ui/assets/wine-themes/README.md` with manual `winecfg → Desktop Integration → Install theme…` steps and caveats. Wine's built-in Light visual style may override system colors; select `(No Theme)` before importing, and choose WinRT theme Dark if the Wine build exposes it.
- Bundled both theme files in `qt-ui/Wyrd.spec` under `assets/wine-themes`.
- This is a Wine-supported `.theme` color scheme, **not** a compiled `.msstyles` visual-style package. It affects classic Windows controls that respect Wine system colors; it cannot force Qt apps such as MO2/Pandora to abandon their own Qt styling.
- No automatic theme installation or registry/prefix writes have been performed. User has not yet tested the theme in the AppID 489830 prefix. Preserve the existing prefix/saves and do not apply the theme automatically without explicit approval.
- Theme commits: `35683d6f` (theme file), `2ede2494` (theme README), `1f06ac6a` (PyInstaller packaging), `7009b6c2` (dark-theme install note).
- Latest known branch head after theme work: `7009b6c2f25e602ee7e8f2eb2ef3a7809954e3be`. GitHub Actions runs `49631788221` and `49631781699` were in progress when this note was written; check current branch head and CI.
- Next: check CI; then ask user to test the theme manually in a backed-up/selected prefix via winecfg. If the colors work and user wants a one-click workflow, add a guarded Wyrd theme install/restore feature with MO2-closed checks and byte-for-byte registry backups. Never overwrite/reset the prefix or touch Skyrim files/saves.


## Wyrd Wine Theme Troubleshooting controls (2026-12-16)

- User asked for separate Install Wyrd Theme and Set Wyrd Theme actions in Troubleshooting.
- Added qt-ui/wine_theme.py. Install validates the exact Skyrim AppID 489830 compatdata prefix, checks the bundled palette, copies it to pfx/drive_c/windows/resources/themes/Wyrd/wyrd-nordic-brass.theme, and verifies byte-for-byte. It refuses symlinked destinations and never overwrites a different existing file.
- Set requires the selected Proton runtime and existing pfx/user.reg; makes a timestamped byte-for-byte user.reg.wyrd-theme-backup-*, imports only the Wyrd colour values into HKCU\\Control Panel\\Colors using Proton regedit, then exports and verifies the live key.
- Added qt-ui/wine_theme_workflow.py with background worker actions. UI requires detected Skyrim/AppID 489830 prefix, selected Proton runtime, and a process scan proving Skyrim and MO2 are closed (Steam may remain open). Set requires explicit confirmation. It never resets the prefix or touches saves/game files/MO2 data.
- Added WINE THEME panel to Troubleshooting in qt-ui/ui_pages.py, wired through qt-ui/main.py. Added qt-ui/tests/test_wine_theme.py and Qt smoke assertions in .github/workflows/ci.yml.
- Updated qt-ui/assets/wine-themes/README.md to describe the Wyrd UI flow instead of manual winecfg import.
- Commits: 95c98a6 theme engine; b79c065 workflow; 0bf8ff1 Troubleshooting controls; 7091cfd MainWindow wiring; 3123c06 tests; 0ee994c theme README; a5864a9 Qt smoke assertion.
- CI must be checked at latest branch head. Earlier test runs before the new theme test was included had four known unrelated failures in MO2 executable registration and KWin window-manager tests; don't misattribute those to the theme work. Confirm the new test_wine_theme.py tests actually execute in the latest full contract run.
- Real Proton prefix install/apply validation remains pending. Do not apply automatically. Preserve AppID 489830 prefix/saves, never work on main.


## Wine theme controls follow-up (2026-12-16)

- Added a distinct Wine title-bar/frame colour subset action. It does not control native KWin/Linux decorations.
- Added registry revert: newest unused Wyrd backup is restored after making a separate current-registry safety copy; bytes are verified and backups are retained.
- Added Pandora Steam launch-options guidance for the optional PROTON_NO_WM_DECORATION=1 %command% workaround. Wyrd does not edit Steam options or overwrite existing options.
- CI still needs to validate these changes. Physical CachyOS/Proton validation remains pending.


## MO2-only Wine appearance update (2026-12-16)

- Replaced the broad Wyrd Wine theme controls in Troubleshooting with **Apply MO2 Font + Title Bar** and **Revert**.
- New action is scoped to the existing Skyrim AppID 489830 Proton prefix. It backs up user.reg byte-for-byte, maps MS Shell Dlg / MS Shell Dlg 2 to Noto Sans, and sets compact CaptionHeight/CaptionWidth metrics.
- It does not modify KDE, other Wine prefixes, MO2 files, Skyrim files or saves.
- Wine visual-style rendering owns the minimize/maximize/close button glyph artwork. Caption metrics may affect sizing but do not replace glyphs. A custom button design requires a compatible .msstyles visual-style package and must be separately researched/tested.
- CI and runtime validation are pending. Confirm no UI smoke test still references removed full-theme controls.


## Wine FontSubstitutes registry hive correction (2026-12-16)

- User approved prefix-wide font substitution because the AppID 489830 prefix is used for Skyrim and MO2-related Windows applications.
- Corrected the Noto Sans FontSubstitutes import and export verification path to `HKEY_LOCAL_MACHINE\\Software\\Microsoft\\Windows NT\\CurrentVersion\\FontSubstitutes`. The previous HKCU path did not exist in the Wine registry and caused regedit to report that it could not open the key.
- CaptionHeight/CaptionWidth remain under HKCU\\Control Panel\\Desktop\\WindowMetrics.
- Updated the Troubleshooting copy to state clearly that font substitution affects Windows applications running inside this one Skyrim Proton prefix, including MO2 and Skyrim; it does not affect other prefixes or KDE.
- Added regression assertions for the HKLM path and rejection of the incorrect HKCU FontSubstitutes path.
- Commit and CI status: see latest branch head; verify full CI and real Proton regedit import/export before considering the feature validated. No registry was modified in the development environment; the user's existing prefix and saves remain untouched here.


## Wine registry export encoding fix (2026-12-16)

- User's diagnostic screenshot showed alternating NUL bytes throughout the exported registry data.
- Root cause: Wine `regedit /E` exports UTF-16 (normally UTF-16LE with BOM), while Wyrd decoded it as UTF-8. This made valid values fail string verification; it did not prove the import failed.
- Decode BOM-marked UTF-16 exports with Python's `utf-16` codec; retain UTF-8 fallback for non-BOM exports.
- Regression test now emulates a UTF-16 export.
- Verify CI after push. Ask user to retry Apply; preserve existing registry backups. No manual registry editing or prefix reset.


## Wine FontSubstitutes verification follow-up (2026-12-16)

- User retested and provided a decoded Wine registry export. It showed the machine-wide key exists and contains `"MS Shell Dlg"="Tahoma"` and `"MS Shell Dlg 2"="Noto Sans"`.
- Wine preserves the legacy MS Shell Dlg mapping as Tahoma while applying Noto Sans to MS Shell Dlg 2. Wyrd's previous verification incorrectly required both mappings to be Noto Sans, producing a false failure even though the modern dialog mapping was applied.
- Import now explicitly sets only `MS Shell Dlg 2=Noto Sans`, leaves the legacy Tahoma mapping intact, and verifies the modern mapping. Success message explains this behavior.
- CI on commit 7595816 had compile checks passing; fast contract tests failed due one new assertion incorrectly forbidding HKCU anywhere in the .reg file (the valid WindowMetrics section is HKCU) plus four existing failures in MO2 executable registration / KWin tests. Remove the incorrect assertion. Continue tracking unrelated failures separately.


## Wine decorations-only restoration (2026-12-16)

- User asked to restore Part 1 independently: Wine title-bar/frame decorations first; font action remains a separate later step.
- Re-exposed the existing `set_wyrd_theme(..., decoration_only=True)` operation as **Set Decorations Only**. It applies only Active/Inactive title, border, gradient, title text and WindowFrame colours in HKCU\\Control Panel\\Colors. It does not apply the full palette, font substitutions or KWin changes.
- Retained the existing safety behavior: verify AppID 489830 prefix, require Skyrim/MO2 closed, create byte-for-byte timestamped user.reg backup, import via selected Proton, export and verify exact selected colour values.
- Fixed exported registry decoding in `_read_exported_colors`: Wine regedit exports UTF-16 (often BOM-marked), so decode UTF-16 when BOM is present and keep UTF-8 fallback. This prevents false failures.
- Restored a dedicated UI button and safe enable/disable handling. Font action remains separate and is not run as part of Part 1.
- Added regression test for decoration-only import scope, UTF-16 export verification, backup integrity and unchanged source user.reg.
- Latest branch head after this work: update after commit. CI/runtime validation pending. Never touch main or reset AppID 489830 prefix/saves.


## Wine decorations export parser follow-up (2026-12-16)

- User tested Set Decorations Only; Proton regedit returned success but Wyrd reported all nine decoration keys missing. The title bar remained classic blue, so visual application is not yet confirmed.
- The previous parser required an exact HKCU section header and decoded UTF-16 only when a BOM was present. Wine may export the underlying HKCU key using a different root alias or UTF-16 without a BOM.
- Updated parser to detect BOM-marked or NUL-heavy UTF-16 exports and parse only known colour value names. This is safe because the caller exports the specific Control Panel\\Colors key. Failure diagnostics now include parsed names and a short raw-byte preview (no registry contents beyond that preview).
- CI's dedicated wine_theme tests passed in run 49776822538; overall fast V1 contract suite still has four unrelated failures in MO2 executable registration and KWin tests.
- Next validation: user retries Set Decorations Only with latest branch; inspect detailed diagnostics if export still fails. Do not claim title-bar visual success until screenshot confirms. Keep Part 2 font separate.


## Wine decoration import encoding fix (2026-12-16)

- User screenshot after Set Decorations Only showed a valid UTF-16LE export with no colour values parsed and no title-bar visual change.
- Root cause identified in import path: Wyrd wrote the .reg import file as UTF-8. Wine regedit may return success while not applying this encoding correctly.
- Changed decoration-only/full Wine palette import writer to emit BOM-marked UTF-16 via Python `encode("utf-16")`; export decoder remains tolerant of UTF-16 and UTF-8.
- Added regression coverage that inspects the actual import bytes for a UTF-16 BOM and decoded key path.
- This commit only addresses the Wine colour import operation. Font action remains separate. Must verify CI and user-side Proton application before claiming visual success.


## Wine decoration writes switched to native reg.exe (2026-12-16)

- User's latest Proton export showed the requested HKCU\\Control Panel\\Colors key exists but has no values after the prior UTF-16 .reg import. Therefore import was silently ineffective; do not keep tweaking encodings.
- Replaced the palette import step with individual Wine `reg.exe add HKCU\\Control Panel\\Colors /v <name> /t REG_SZ /d <RGB> /f` calls, one per selected colour. Wine's reg utility explicitly supports ADD and returns status; each call must succeed before export verification.
- Keep the exact AppID 489830 prefix environment, selected Proton launcher, pre-change byte-for-byte backup, export verification, and fail-closed error behavior.
- Added test that asserts one native reg.exe add invocation per decoration value. Existing export verification remains mandatory.
- User must retry only after pulling latest. Visual result is not yet verified. Part 2 font remains separate.


## Wine reg.exe prefix diagnostics (2026-12-16)

- Latest user test on commit 3297e7e1 still exports an empty HKCU\\Control Panel\\Colors key after native reg.exe add calls.
- This does not yet prove a missing Proton component. Need distinguish whether reg.exe writes to a different registry context/prefix or returns success without writing.
- Added an immediate `reg.exe query HKCU\\Control Panel\\Colors` after writes, before regedit export. On mismatch, report query exit code, missing expected values and captured output. This will isolate runtime/prefix context from regedit export behavior.
- Added mocked regression coverage for query verification. Preserve AppID 489830 backup and all fail-closed checks. Do not change WINEPREFIX, Proton runtime selection, or prefix initialization until diagnostic output identifies the issue.
- Part 1 still unverified visually; Part 2 remains separate.


## Critical Wine theme revert bug found and fixed (2026-12-16)

- User inspected AppID 489830 pfx files. The live `user.reg` contains only an ASCII timestamp, not a Wine registry. Two older backups are valid `WINE REGISTRY Version 2`; later backup-named files also contain only timestamps.
- Root cause: `revert_wyrd_theme` globbed `user.reg.wyrd-theme-backup-*` and accepted every regular file, including `.restored` marker files. It could then copy a timestamp marker into live `user.reg`. The marker file content matching the current user.reg timestamp corroborates this.
- Fixed candidate selection to exclude names ending `.restored` and validate exact Wine registry v2 header before selecting. Revalidates restored registry and keeps pre-revert safety copy. Invalid/no candidate fails without modifying live registry.
- Added regression tests: marker files never selected; invalid timestamp-only backups rejected; valid backup restored; all marker/backups retained.
- IMPORTANT: User's live registry is currently invalid. Do not launch MO2/Skyrim or run further Proton operations until recovery. Need inspect valid backup sizes/content and restore a known valid copy with explicit user command; preserve all existing backups. Do not auto-restore from latest timestamp.
- This is an urgent recovery issue. Part 1 appearance remains paused; Part 2 font remains separate.


## Proton helper invocation correction (2026-12-16)

- User restored a valid AppID 489830 user.reg from the 2026-12-15 backup. Skyrim launches normally when started directly through Steam; Wyrd's registry helper path has not yet been retested.
- Confirmed against Valve Proton's launcher source that `runinprefix` initializes the Proton session without prefix-update/game setup and executes the requested utility directly through Proton's own Wine binary. `run` is the game-launch path and is inappropriate for registry maintenance utilities.
- Changed decoration registry add/query/export calls and MO2 appearance regedit import/export calls from `proton run` to `proton runinprefix`.
- Added regression coverage asserting helper calls use runinprefix. Preserve existing env setup and AppID validation; no compatibility tool selection changes.
- Next: CI, then user can test Set Decorations Only once on recovered prefix. If Proton reports registry invalid again, stop immediately; do not attempt revert or repeat writes. Verify user.reg header after operation.


## MO2 Open Mod List game-path synchronization

- The per-instance Open MO2 Mod List action verifies the existing Proton drive mapping and synchronizes Skyrim SE General.gamePath before opening MO2.
- Synchronization covers global instances and the portable instance at the verified MO2 install root (and its instances/ child), using the existing safe INI updater.
- The launch is fail-closed if the drive mapping, Proton path, or INI synchronization cannot be verified. Other MO2 settings are preserved.


## MO2 window decoration guidance (2026-12-16)

- Added an informational note to the MO2 Launch page explaining that MO2's title bar and minimize/maximize/close controls are supplied by the desktop environment's window decoration through Wine/Proton, not Wyrd's application theme.
- The note directs users to desktop environment window-decoration settings and warns that changing them may affect other applications.
- Informational only: no decoration, Proton flags, Wine registry, Pandora watcher, or window-management behavior changed.


## MO2 font-fix controls cleanup (2026-12-16)

- Replaced the old Wine appearance panel with **MO2 FONT RENDERING**.
- Reused the existing actions as **Apply MO2 Font Fix** and **Revert MO2 Font Fix**; removed the decorations-only button.
- The apply action now writes only the Noto Sans modern Windows dialog-font alias; CaptionHeight/CaptionWidth writes were removed.
- Revert now selects only valid, unused `user.reg.wyrd-mo2-appearance-backup-*` backups, creates a separate safety copy, verifies the restored registry, and marks the selected backup as used.
- Updated UI copy and progress labels. Pandora and window-manager code are untouched.


## Wine title-bar colours and winecfg controls (2026-12-16)

- Restored **Set Title Bar Colours** using the existing verified Wine colour writer restricted to active/inactive title, gradient, border and frame values. This does not replace minimize/maximize/close glyphs or modify KDE/KWin decorations.
- Added **Revert Title Bar Colours** using the guarded Wine-registry restore path and its valid unused Wyrd theme backups; the path retains a byte-for-byte pre-revert safety copy.
- Added **Open Wine Configuration**, launching `winecfg` through the selected Proton runtime's `runinprefix` in the verified existing Skyrim AppID 489830 compatdata prefix (not system Wine and not a new prefix).
- Retained the separate MO2 Font Fix and Revert MO2 Font Fix actions.
- Registry changes and winecfg require Skyrim and MO2 closed; Steam may remain open. Verify CI and UI wiring before user pull.

## Proton winecfg import fix (2026-12-16)

- Fixed startup ImportError: `wine_theme_workflow.py` imported `open_proton_winecfg`, but the helper was absent from `wine_theme.py`.
- Restored the helper. It validates the exact existing Skyrim AppID 489830 compatdata prefix and selected Proton launcher, then starts `proton runinprefix winecfg` with the existing prefix environment. It does not create/reset a prefix or modify registry values itself.
- Added regression tests for the Proton command/environment and rejection of a non-Skyrim prefix.
- Check CI for this head before asking the user to pull. User reported the startup ImportError on the previous head.

## Wine troubleshooting button re-enable fix (2026-12-16)

- User reported **Revert Title Bar Colours** and **Open Wine Configuration** remained disabled after applying title-bar colours.
- Root cause: `_run_wine_theme_action` disabled five controls, while `_on_wine_theme_completed` re-enabled only three.
- Fixed the completion handler to re-enable all five controls after every worker completion, whether the operation succeeds or fails.
- Verify CI for the new branch head. User should pull and retry; no Wine registry or prefix changes are part of this UI-only fix.

## Wine revert validation and confirmation fix (2026-12-16)

- User reported the MO2 font-fix revert confirmation incorrectly said **Revert Wine Colours?**, then the operation failed with **Selected backup failed Wine registry header validation**.
- Root cause: both revert functions performed a redundant header check against a byte literal containing a literal backslash-n sequence, while the shared validator correctly checks the first registry header line. Removed the incorrect check and retained the shared strict validator before restore.
- Confirmation copy now distinguishes **Revert MO2 Font Fix?** from **Revert Title Bar Colours?**, with accurate scope text.
- Added tests for valid/invalid MO2 font backup restoration, preserving live registry on invalid backups, and restored-marker behavior. Existing title-colour revert tests remain.
- CI must be checked for this head. Do not ask user to retry revert until tests pass; no user prefix was changed by this code fix.

## MO2 Qt scaling test replaces Wine font fix (2026-12-16)

- User asked to try Qt's `QT_SCALE_FACTOR` first because it is a launch-environment override, and explicitly requested replacing the old font button.
- Replaced **Apply MO2 Font Fix** / **Revert MO2 Font Fix** UI with **Test MO2 Qt Scale (1.25×)**. Panel now explains this is a one-session test.
- Button opens MO2 through the existing Steam readiness, Skyrim game-path verification, AppID 489830 Proton and virtual-session launch flow, adding only `QT_SCALE_FACTOR=1.25` to that MO2 process environment.
- Normal MO2 launches do not receive the override. No Wine registry writes, prefix edits, KDE settings, Skyrim changes, or persistent MO2 configuration changes are made by this test.
- The old registry helper functions remain in code for backup compatibility/tests but are no longer exposed as font-fix UI actions.
- Check CI and review the exact head before asking user to pull. User should compare the test MO2 window with a normal launch.


## MO2 appearance simplification (2026-12-16)

- Removed the unsuccessful Qt scale test and all `QT_SCALE_FACTOR` launch plumbing. Normal MO2 launch behavior is unchanged.
- The Troubleshooting appearance panel now asks users to try changing MO2's Style under Settings → Theme when text or controls are difficult to read.
- Retained Set Title Bar Colours, Revert Title Bar Colours, and Open Wine Configuration controls. No title-bar behavior or registry implementation was changed by this UI cleanup.
- GitHub Actions are paused by the user's zero-usage budget until 2027-01-01. Validate with local tests only; do not rerun or rely on hosted CI during this pause.


## Pandora output routing and Registry Backup Manager work (2026-12-17)

Work is isolated on `feature/pandora-output-registry-backups`, based on integration HEAD `b2ddc8c2e48ec43290984232a1b8148d967fbac8`. Do not merge to `main`; user will run local tests.

- Pandora output routing is **profile-specific** in MO2. Confirmed from MO2 source: `EditExecutablesDialog` persists `custom_overwrites/<executable title>=<mod name>` through the selected Profile settings object. Do not put these fields in the `customExecutables` array in ModOrganizer.ini.
- Added `qt-ui/mo2_profile_output.py` to read/write the selected profile's `settings.ini` `[custom_overwrites]` mapping, verify the selected profile is inside the active prefix, require MO2 closed, verify the output mod exists, back up settings.ini, write atomically, and read back the setting.
- Pandora installation now registers the executable then sets the active profile mapping to `Pandora Output`; if that setting fails, it attempts to remove the just-created executable registration. Pandora launch verification blocks when the selected profile does not route Pandora to `Pandora Output`.
- The earlier experimental executable-level `createFilesInMod` / `outputMod` fields were reverted. They are not the correct MO2 storage mechanism.
- Added `qt-ui/registry_backup.py`: SHA-256 verified snapshots of existing `user.reg`, `system.reg`, and `userdef.reg` from only the existing Steam AppID 489830 prefix, stored under Wyrd's managed data root. Restore is explicit, revalidates ownership/hashes/prefix identity, and creates a pre-restore safety snapshot first.
- Backup Manager now has a Registry category and a Back up Registry action. Registry backups are restorable but not deletable from this initial UI.
- Added tests: `test_registry_backup.py`, `test_mo2_profile_output.py`, plus registry inventory/workflow and Pandora profile-output fixture updates.
- Tests have NOT been run in the remote editing environment. User intends to run local tests. GitHub Actions are paused; do not trigger CI.
- Runtime MO2 validation remains essential: after installing Pandora, inspect MO2 Executables for the checkbox and selected output mod, then run Pandora and confirm generated files land in `Pandora Output`, not Overwrite. The selected profile must have `settings.ini`; the helper safely creates the profile settings file if it does not yet exist.
- Verify settings.ini key serialization against the user's installed MO2 2.5.2 before merging. MO2 source evidence is the `custom_overwrites` profile setting, but Linux/Proton QSettings serialization still needs user-side confirmation.
- Registry backup/restore should be tested against a disposable copy first. Never reset the AppID 489830 prefix or touch saves. Keep Steam, MO2 and Skyrim closed for snapshot/restore.

- MO2 upstream source inspection confirmed the profile settings file is `settings.ini` (Profile constructs QSettings from the selected profile directory's settings.ini), not `profile.ini`. The implementation was corrected accordingly; do not regress this.
## Local test-failure follow-up (2026-12-17)

- User's venv run was `403 tests`, with 13 failures and 3 errors. The raw log is in the conversation upload `Pasted text(3).txt`.
- Correct invocation remains `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -v`. Do not use system Python; PySide6 is only in the project venv.
- Fixed a real MO2 executable-registration defect: `_encode_qsettings_value` no longer doubles literal Windows path separators in INI values. QSettings array keys still use the single `index\field` separator. Regression assertions/fixtures were adjusted for raw Windows path values.
- Corrected the KWin test double to recognize the full D-Bus method name containing `loadScript`.
- Corrected registry-backup inventory fixture mocks to patch the names imported by `registry_backup` itself, rather than the source modules.
- Added missing game/proton state and mocked the verified game-path mapping in the MO2 workflow test fixture.
- Updated Wine theme test doubles for the current native `reg.exe add` + `reg.exe query` + export-verification flow. The old UTF-16 import test was replaced with UTF-16 export verification. The parser fixture now uses real line breaks and a valid HKU alias.
- These are source/test edits only. No local execution environment was available to rerun the test suite from this editing session. Do not report the suite as passing. User must rerun the full venv command and share the new complete output.
- Latest known branch commit from the final file update: `8cf8f5398283fe84739137b469cbb4d477925158`. Confirm live branch HEAD before further edits.
- Keep GitHub Actions disabled until 2027-01-01. Never weaken prefix/library ownership checks to make fixtures pass. Do not touch AppID 489830 prefix or saves.
### Second local test rerun (2026-12-17)

- Latest user run: 403 tests, 6 failures, 1 error (down from 13 failures, 3 errors). MO2 executable registration and registry snapshot inventory now pass.
- Remaining test output was reviewed from `Pasted text(4).txt`.
- Fixed MO2 INI inventory fixture to patch `proton_runtime._steam_root_for_game` and `steam_prefix.steam_compat_prefix` (the inventory imports those functions inside its helper). Registry snapshot test still patches `registry_backup` imports separately.
- Fixed KWin assertion to check `/Scripting/Script17` within the DBus object path string.
- Fixed Wine theme query mocks to emit actual newline-separated `reg.exe query` output and valid single-separator registry paths.
- Wrapped revert tests in the canonical prefix mock, as their fixture's Steam directory is intentionally not a real Steam installation.
- Updated MO2 appearance test to assert the current implementation's WindowMetrics CaptionHeight/CaptionWidth values rather than asserting those values are absent.
- These latest changes are not yet locally tested. Rerun `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -v`; no GitHub Actions.

### Third local test rerun (2026-12-17)

- User's latest venv run: 403 tests, 2 failures; all other 401 tests pass.
- Both failures were in `qt-ui/tests/test_wine_theme.py` revert-backup tests. Production correctly rejected the test backup candidates because their fixture bytes used a literal backslash+n sequence after the Wine header (`b"WINE REGISTRY Version 2\\\\n..."`), not an actual newline. The strict header validator reads the first line and must remain strict.
- Corrected only those three fixture byte strings (theme valid backup, MO2 pre-font backup, MO2 live post-font registry) to use actual newline escapes in Python source. No production registry validation or restore logic was weakened.
- Commit: `7d9fa1c8d59a6f6a9df5b2a93663f6258b13222d`.
- Not yet rerun locally. User should pull and run `./.venv/bin/python -m unittest discover -s tests -v` from `qt-ui`, then share the result.
- GitHub Actions remain paused until 2027-01-01. Do not run CI. Never touch `main`, AppID 489830 prefix, or saves.


### Fourth local test rerun and fixture correction (2026-12-17)

- User's latest local venv run: 403 tests, 1 failure (402 pass).
- The remaining failure was `test_revert_ignores_restored_marker_files_and_rejects_invalid_registry`.
- The fixture attached a `.restored` sidecar to the valid backup and then expected that same backup to be selected. Production correctly excludes any backup with a `.restored` sidecar, because it has already been consumed. Do not weaken this safety rule.
- Corrected the test fixture only: its standalone `.restored` marker now has no corresponding backup file, while the valid older Wine registry backup remains unmarked and eligible. The newer timestamp-only invalid backup remains present and must still be rejected.
- Production restore/validation code is unchanged. This is a test-only correction; it has NOT been rerun locally in this editing session.
- Rerun from `qt-ui`: `./.venv/bin/python -m unittest discover -s tests -v`. Do not run GitHub Actions before 2027-01-01.
- Preserve AppID 489830 prefix and saves; do not perform Proton operations as part of this test rerun.


## Wine theme workflow status-label crash (2026-12-17)

- User reported a crash when invoking Set Title Bar Colours: `MainWindow` has no `wine_theme_status` attribute. The workflow unconditionally updated that label before starting the worker and again on completion.
- The current UI no longer creates that status widget. Made status-label updates optional via `getattr(self, "wine_theme_status", None)`; the operation's logging and QMessageBox feedback remain.
- Commit: `d4862a14f4ffdcf0e4f7be08f79d970220e04d98`.
- This is a UI crash fix only. Not locally tested in this editing session. Pull and rerun the action with Skyrim/MO2 closed; inspect backup creation and registry verification before considering title-bar colors applied.
- Answer to user: yes, **Set Title Bar Colours changes Wine's user-colour registry values** (active/inactive title, borders, gradients and frame) inside the existing Skyrim AppID 489830 Proton prefix. It takes a pre-change `user.reg` backup and verifies the exported values. It does not change KDE/KWin desktop decorations, fonts, Skyrim files or saves.
- GitHub Actions remain paused until 2027-01-01. Never touch `main`, AppID 489830 prefix or saves without explicit approval.


## Wine registry backups in Backup Manager (2026-12-17)

- Added discovery of verified Wine registry backups created by title-bar colour, decoration, and MO2 appearance workflows. Discovery is bounded to the existing AppID 489830 Proton prefix and accepts only regular files with a valid `WINE REGISTRY Version 2` header; symlinks, invalid files, and backups already marked `.restored` are excluded.
- These Wine backups now appear in both the first **Skyrim** tab and the **Registry** tab. They remain protected from deletion.
- Restore is routed through the matching guarded Wine workflow (title-bar/theme, decorations, or MO2 appearance), which creates its own safety copy and verifies restoration. It is distinct from the separate managed registry snapshot archive restore path.
- Added inventory coverage for valid, invalid, and already-restored Wine registry backup files. Code changes have not been run locally in this session.
- After pulling, run from `qt-ui`: `./.venv/bin/python -m unittest discover -s tests -v`. Do not run GitHub Actions before 2027-01-01. Never modify AppID 489830 prefix or saves without explicit user approval.


- Follow-up safety refinement: Backup Manager passes the exact selected Wine backup path into the restore functions. They validate that it is a regular valid registry file of the expected backup family, in the validated prefix, and not already marked restored; they no longer silently restore the newest backup when the user selected a different row.

- Restore workflow passes the actual resolved `steam_compat_prefix(steam_root)` as `prefix_root` to Wine restore APIs; do not substitute the Skyrim game install directory.
- Latest implementation commits: inventory `28334572faf196a9ed7cd250c510a2970a34ebdf`; UI tabs `1cfef6dc99b2e7465723cd14cdc6085cf796a657`; inventory test `3c3d7e029fbce2a4454580ae30e5e1b8236aa79`; exact selected restore API `58917369578c86b25d83355c354e532ac75d702b`; restore workflow `c1df50c5e8b03f9f6e7f7dd2b9d7df3d2f84d276`; validated prefix callsite `c62881e9ee7cbaca2196ba6e9005098a2fcffaff`.
- Latest handoff update follows the implementation; run local venv unit suite after pulling. No CI.


### Wine registry inventory test fixture correction (2026-12-17)

- User's local run: 404 tests, 1 error; `test_wine_theme_registry_backups_are_inventoried` raised StopIteration because no theme registry entry was discovered.
- Root cause: test fixture wrote the literal two-character sequence `\\n` after the Wine registry header instead of a newline. The production validator correctly requires the exact first line `WINE REGISTRY Version 2`.
- Corrected the test fixture byte strings to contain actual newline escapes. Production validation and inventory behavior are unchanged.
- Commit: `eb160e5927f4987746f84ea20153cf824afd2bd3`.
- Pull and rerun locally: `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -v`. No GitHub Actions.


## Wine registry backup deletion support (2026-12-17)

- User reported Delete disabled for all Wine title-bar/decorations/MO2 appearance backups in Backup Manager.
- Enabled deletion only for verified, unused Wine registry backups in the validated existing Skyrim AppID 489830 prefix. Discovery still excludes invalid files, symlinks and backups already marked restored.
- Added guarded deletion that revalidates exact parent directory, AppID, WINE REGISTRY Version 2 header and recognized Wyrd filename family immediately before unlinking. It deletes only the selected backup file; live user.reg, prefix configuration, game files and saves are untouched. The UI asks for explicit confirmation and explains rollback is lost.
- Added a unit test proving the backup is removed while live user.reg remains.
- Not locally tested in this editing session. Run venv unit suite after pull; no GitHub Actions.


## Backup Manager delete coverage follow-up (2026-12-17)

- User reiterated that all backup types should be deletable from Backup Manager.
- Added UI dispatch and confirmation handlers for `mo2_ini` and managed `registry` backups; their deletion helpers already validate the exact selected file/directory and ownership/integrity before removal.
- MO2 deletion is limited to Wyrd-named backup files inside the existing AppID 489830 prefix and requires the filename SHA-256 prefix to match file contents. Live ModOrganizer.ini and profiles are untouched.
- Managed registry deletion reuses `discover_registry_backups` for metadata, AppID, prefix binding and per-hive SHA-256/size verification, then removes only the selected Wyrd-managed snapshot directory. UI requires Steam, MO2 and Skyrim closed.
- Added a unit test for MO2 backup deletion preserving the live INI.
- Remaining deliberate protections: active Steam manifest protection, active ContentCatalog recovery transactions, active ReShade compiler rollback, staged Skyrim pre-Apply backups, and active ENB revisions. These cannot be safely deleted while their owning operation still depends on them; their workflow must be explicitly deactivated/released before deletion. Do not weaken those protections casually.
- Latest commits: MO2/registry helpers `4cc25859c0085e1d9b00e20795a8eece54431c12`, managed registry helper `3d30142822911ee4c3fbae8f0fad559c80c8681d`, UI wiring `1e9e9fa44e01a4b94c5daa892e0a327c888b937e`, MO2 deletion test `e546839ef3eaaff0a435fa6bbfaec518fb8d38a9`.
- Not locally tested. Run `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -v`. No GitHub Actions before 2027-01-01.


### Backup Manager deletion test corrections (2026-12-17)

- User's local run: 406 tests, one Wine registry deletion error and one MO2 inventory expectation failure.
- Wine deletion failure was caused by the fixture writing a literal `\\n` sequence instead of an actual newline in the Wine registry header. Corrected fixture bytes; production header validation remains strict.
- MO2 test still expected `can_delete=False` from the earlier protected policy. Updated it to expect deletion for a verified filename/hash-matching MO2 INI backup. Hash-mismatched backups remain non-deletable.
- Wine registry inventory now advertises `can_delete=True` for validated, unused backup files; the delete helper revalidates AppID 489830, exact prefix parent, regular-file status, valid Wine header, recognized filename family and restored marker before unlinking.
- Commits: Wine inventory delete flag `aff4cd54da7a2f96814f9cd1174b898996b084c4`; test fixture/expectation `3c95c3118be8b493fa88aa18dc054c8be1ce0585`.
- Not locally tested here. Pull and rerun venv suite. No GitHub Actions.


### Stale Wine inventory assertion (2026-12-17)

- User's latest local run: 406 tests, one failure in `test_wine_theme_registry_backups_are_inventoried`.
- The fixture still asserted `can_delete=False`, from the earlier inventory-only policy. Updated it to assert `can_delete=True` for a valid, unused Wine registry backup, matching the implemented guarded deletion behavior.
- Production code unchanged.
- Commit: `4251fdf4fb5a9818d01a3a6d9916aaade31d8ab1`.
- Pull and rerun local venv unit suite. No GitHub Actions.


## Backup Manager tab classification correction (2026-12-17)

- User clarified that the Skyrim tab is exclusively for Skyrim game backups. Wine registry backups belong only in Registry; MO2 INI backups belong only in MO2.
- Changed `_BACKUP_TAB_KINDS["game"]` to contain only `game`. Registry still contains managed registry plus Wine theme/decorations/MO2 appearance registry backups. No discovery, deletion, restore or ownership logic changed.
- Commit: `61ee891221e78abe974fd631ab7fd674077892bd`.
- Next project priority: resume Pandora MO2 integration. Existing groundwork: pinned/verified Pandora installer, ownership manifest, MO2 executable registration, dedicated Pandora Output, loader workflow. Connect Pandora as a managed mod and executable for a selected MO2 instance; preserve per-instance isolation and user files.


## Pandora MO2 path corruption — direct repair UI (2026-12-17)

- User confirmed local checkout: branch `feature/pandora-output-registry-backups`, HEAD `5d681fe`; local prompt showed dirty marker `*`. Remote branch HEAD matched `5d681fefd50162a212d6035a14e8befb467bae46`. Preserve local uncommitted changes; updates below were committed remotely on the same branch.
- Root cause: `mo2_executable_registration._encode_qsettings_value()` wrote Windows path backslashes directly into QSettings INI values. Qt consumes backslash escape sequences (e.g. `\\t`, `\\u`), mangling Binary, workingDirectory and `-o` argument paths.
- Fixed encoder to normalize all scalar values' backslashes to forward slashes before INI serialization. Win32/Wine accepts these paths. Updated registration unit test to assert normalized Binary, arguments and workingDirectory values after ConfigParser read-back.
- Added a persistent **Repair Pandora registration** button directly to the Pandora panel (next to Install/Remove), not conditionally in the tool inventory row. It remains visible even if malformed paths prevent Pandora from being classified.
- Repair action requires MO2 closed, validates Wyrd ownership marker and its relative executable path, validates dedicated Pandora Output directory, derives Binary/Start in/-o from actual Linux paths via verified Proton drive mappings, asks for explicit confirmation, removes only the unique reserved Pandora title, writes the replacement registration and re-applies MO2's profile output routing. It reports the INI backup path.
- No local tests were run here. User's checkout is dirty; do not pull blindly or overwrite local modifications. User should inspect/reconcile commits, then run local venv tests. Do not run GitHub Actions (quota pause through 2027-01-01).
- Commits on this branch:
  - `8e37ccb0f6ab18627424555f540f57151ee9b93d` — normalize QSettings path values
  - `08e8d5489c6af8881959dae029ed8eddb9596730` — repair workflow
  - `68ae9fd3212554cf5f226abcb88edbae6ab98fef` — persistent Pandora panel button
  - `b2ad778143bd2c748b3e719ca2b661ae9ea459cb` — update path serialization test
- Next: verify all four commits are in user's checkout (local HEAD was 5d681fe at report time), preserve uncommitted work, run `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -v`. If failures occur, fix locally/branch-side only after reviewing exact output. Then manually verify the INI path values and Pandora launch in MO2.


### Follow-up: remaining path serialization test expectation (2026-12-17)

- User ran 406 tests after the QSettings forward-slash normalization and reported one failure: `test_adds_executable_to_selected_instance_and_creates_backup` expected the old backslash form `Z:\\Tools\\WyrdHi.exe`.
- Production behavior is intentional: registration now stores `Z:/Tools/WyrdHi.exe` to prevent Qt QSettings escape corruption.
- Updated that test's read-back assertion to expect the normalized forward-slash path.
- Commit: `f9d5f06747885a218b6ea0a2abcccdcf0b2081dd`.
- User should pull/reconcile this commit and rerun the local venv suite. No tests run here; GitHub Actions remain paused.


### Pandora repair backup-name collision (2026-12-17)

- User screenshot shows repair removed the old Pandora executable entry, then failed while adding replacement because remove and register both generated `ModOrganizer.ini.wyrd-backup-20261217T083812Z` at second precision.
- The original INI is preserved at the backup path shown in the user's screenshot. The broken/old Pandora entry was removed; replacement was not written. User can retry repair after pulling the following changes.
- Changed both MO2 executable register/remove backup timestamps to microsecond precision (`%Y%m%dT%H%M%S%fZ`) to prevent same-second collisions.
- Repair workflow now tolerates the exact "not found uniquely" result from removal and proceeds to create the registration. This covers the current state where the prior attempt already removed the old entry. Ambiguous/other errors still abort.
- Commits: `99a18fbaeb1321f26982558d3961a3ee4742e511` (timestamp collision), `ee328a611abbcc9ede0d0943fd5f71bf7730fc39` (repair retry).
- Not locally tested. No GitHub Actions.


## Pandora MO2 mod activation follow-up (2026-12-17)

- User confirmed Pandora launches and animations work; requested Wyrd's Pandora installation also be checked/enabled in MO2.
- The current feature branch still had a manual instruction to enable `Wyrd - Pandora Behaviour Engine`; previous selected-profile auto-enable work had landed on a different branch and was not present here.
- Added `enable_pandora_in_selected_profile(instance, prefix_root)` in `qt-ui/pandora_manager.py`. It requires a verified selected profile, ensures the profile remains inside the Skyrim Proton prefix, rejects symlinks/missing or invalid modlists, changes only the exact `Wyrd - Pandora Behaviour Engine` entry to enabled (or appends it), preserves all other mods, and creates a microsecond timestamped profile modlist backup before atomic replacement.
- Install workflow invokes activation only after Pandora is installed, executable registration succeeds and MO2 output routing is configured. Success message now explicitly confirms the Wyrd Pandora mod is enabled. Pandora Output remains separate and is not auto-enabled.
- Added tests for appending/enabling only Wyrd's mod, preserving similarly named/other mods, re-enabling a disabled exact entry, backup creation, and refusing unverified/external profiles.
- Commits: helper `1c4226e5f83f9c34743028347c351b548a35253b`; workflow `9a0c8dc89d279bcf8e70b3698052467d2b05fce1`; tests `407ff9f3e4c627f2845cba6e092d61f8bdd4a180`.
- Not locally tested. User should pull/reconcile branch and run local venv suite. No GitHub Actions (quota pause).


## Pandora Output reuse + Backup Manager follow-up (2026-12-17)

- User asked what happens when `Pandora Output` already exists, and requested that future backup-producing functions be integrated into Backup Manager.
- Current install workflow behavior: resolve the selected MO2 instance's Mods directory; reject `Pandora Output` if it is a symlink or a non-directory; if it is already a real directory, reuse it without clearing, replacing, renaming or deleting any contents; only create it when absent. This preserves previously generated behaviours. The existing confirmation text already promises preservation.
- Keep this behavior. Add/retain an explicit test with a pre-populated existing Pandora Output directory proving its contents survive install/setup and that no second output directory is created.
- **Backup Manager backlog (important):** Pandora profile activation now creates `modlist.txt.wyrd-pandora-backup-<timestamp>` beside the selected profile's `modlist.txt`. This backup is currently not inventoried/deletable through Backup Manager. Add a MO2/Profile category (or suitable MO2 tab) to Backup Manager to discover, display, validate, restore/delete profile modlist backups. Reuse a shared safe backup helper from Backup Manager for new backup creation instead of adding bespoke backup writers in feature workflows. Migrate Pandora's profile backup creation to that helper when implemented. Do not put profile backups under Skyrim game backups; the Skyrim tab is for game backups only.
- Any future feature that creates persistent recovery copies must update Backup Manager inventory/action support in the same change, or explicitly document the missing integration.


## Persistent verified Pandora release cache (2026-12-17)

- User asked whether the Pandora download is retained and requested that Wyrd keep and reuse it.
- Previous behavior: `install_pandora()` downloaded to a temporary file in the selected MO2 Mods directory and deleted the archive after extraction. So it was NOT retained.
- New behavior: `_cached_verified_archive()` stores the pinned archive under `managed_paths()["root"]/downloads/pandora/Pandora_Behaviour_Engine_<version>.zip`.
- On every install, Wyrd checks the cache path for symlinks/non-regular files, enforces the archive size limit, computes SHA-256 against the pinned release digest, and reuses only an exact checksum match. Missing/corrupt regular cache entries are downloaded again to a unique temporary file, verified by existing streaming downloader, then atomically moved into cache. Cache symlink/unsafe path is refused. The cached archive is no longer deleted after extraction.
- Installer result includes `archive` and `archive_reused`; workflow logs whether it downloaded and saved or reused the verified local archive.
- Added `qt-ui/tests/test_pandora_manager.py` tests for first download then reuse, corrupt-cache replacement, and symlink refusal.
- Commits: cache implementation `f664804d75a077c6735f675dc040d269eb0ee7e4`; tests `7e39cd4683ab25ddd33ae5a856c850cd60c8c013`; workflow logging `4a76de75a0f0f3a35a1eb1877bf0cfc7d5f29560`.
- Backup Manager policy remains: profile modlist backups created by Pandora must be inventoried under MO2/Profile (not Skyrim). This is still a follow-up; do not create additional persistent backup writers without wiring them into Backup Manager.
- Tests not run in this editing session. GitHub Actions remain paused through 2027-01-01.


### Pandora release upgrade cache test (2026-12-17)

- Added `test_updated_release_uses_new_versioned_cache_and_preserves_old_archive` in `qt-ui/tests/test_pandora_manager.py`.
- Simulates a pinned upgrade from the current release to 5.1.0 with a new SHA-256. Verifies the new version gets a distinct versioned cache filename and is downloaded, while the old verified release archive remains intact for reuse/rollback.
- Cache behavior already keys archive names by `PANDORA_VERSION` and verifies content against `PANDORA_SHA256`; an upgrade must update `PANDORA_VERSION`, `PANDORA_URL` and `PANDORA_SHA256` together. Do not silently accept a changed archive under an old version key.
- Commit: `a5cb8883837a9b318096dca36cc28cf5a9209c69`.
- Tests not run here; user should run local venv suite. No GitHub Actions.


### Pandora installer syntax regression (2026-12-17)

- User's local test run reported two import errors, both caused by a SyntaxError at `pandora_manager.py:322`: an orphan nested `try:` remained after removing temporary archive cleanup when introducing the persistent cache.
- Removed the orphan `try:` and corrected indentation; the outer staging-directory `try/finally` remains responsible for cleanup. Persistent cached archive is retained.
- Fix commit: `2e0e08cce7c8d8c4780474e471d3f3f9c930a0db`.
- The reported 391 other tests ran, but two test modules could not import. Must rerun full local venv suite after pulling this fix. No local test execution here and no GitHub Actions.


## Per-instance Pandora health detection (2026-12-17)

- Added `qt-ui/pandora_health.py`, a read-only detector that independently
  checks each discovered Skyrim MO2 instance:
  - Wyrd ownership marker and every managed Pandora file's size/SHA-256.
  - Exact inventory match (detects missing or unexpected files).
  - Pandora enabled exactly once in the selected verified profile.
  - Exactly one valid MO2 Pandora executable registration, including its
    arguments, working directory, and profile-specific Pandora Output routing.
- MO2 instance cards now show a small green dot when all Pandora checks pass
  and a red dot otherwise. Hovering the dot shows each check and its reason.
  This is separate from the existing Skyrim launch-readiness badge.
- Added `qt-ui/tests/test_pandora_health.py` for healthy state, missing
  executable registration, disabled profile entry, and modified package file.
- Commits:
  - `46c25ee` — read-only Pandora health detector.
  - `d354aaf` — per-instance green/red health indicators.
  - `420bc7b` — detector regression tests.
- **Follow-up still required:** add a per-instance repair/reinstall action.
  Do not automatically delete or overwrite an unhealthy mod folder. Reinstall
  must first prove Wyrd ownership and preserve any ambiguous/modified content
  through a safe recovery path. Existing Pandora Output data must never be
  cleared, replaced, or deleted. Do not report reinstall as implemented yet.
- Tests have not been run in this environment. GitHub Actions were not
  triggered; user has paused CI to conserve quota.


## MO2 instance troubleshooter and unmodded indicator polish (2026-12-17)

- Nudged the Steam/unmodded launch dot upward by 3 px; retained the compact
  icon-to-label spacing from the preceding UI adjustment.
- Added a Windows-style **Repair** action immediately after **Open Folder** on
  every MO2 instance card.
- Repair opens a per-instance MO2 Troubleshooter report. It checks the instance
  root and the standard `mods`, `profiles`, `downloads`, and `overwrite`
  directories.
- Current safe repair scope is intentionally conservative: if
  `ModOrganizer.ini` proves the instance root and standard storage directories
  are missing, the user can explicitly create only those missing directories.
  Symlinks, conflicting files, missing/unsafe roots and non-standard layouts
  are not followed, overwritten or auto-repaired.
- It does not currently rewrite MO2 INI values, touch user profiles/modlists,
  modify executable registrations, repair game paths, or change game files.
  Expand repair coverage only with separate verified checks, backups and
  explicit per-fix confirmation. Keep it instance-scoped.
- Commits:
  - `be1bbcb` — add MO2 troubleshooter and safe missing-folder repair.
  - `a5b2791` — nudge unmodded Steam indicator upward.
- Tests were not run here. GitHub Actions were not triggered; user has paused
  CI to conserve quota.

## Canonical development branch (2026-12-17)

- **The sole active Wyrd development branch is** `feature/pandora-output-registry-backups`:
  https://github.com/JaspreetSingh199/Wyrd/tree/feature/pandora-output-registry-backups
- Treat this branch as the canonical working branch for all future Wyrd changes.
- Do not create or switch to other feature/work branches. Do not work on `main`.
- Make all feature commits and handoff updates directly on `feature/pandora-output-registry-backups`.
- The other development branches are being retired; do not rely on them as active sources of truth. Their remaining differences were audited separately and any explicitly outstanding integration must be resolved on this canonical branch.
- Preserve the existing Steam AppID 489830 Proton prefix, saves, physical Skyrim game files and local MO2 data. Do not run GitHub Actions while the user's CI quota is being conserved; use local tests.
- Keep this file current after each substantial development push, including the latest commit, completed work, outstanding work, test results and whether DeepSeek is needed.

## Pandora profile backups in Backup Manager (2026-12-17)

- Added a dedicated **MO2 Profile** category to the central Backup Manager; it is separate from the MO2 INI category and Skyrim game backups.
- Added shared `create_mo2_profile_modlist_backup()` in `qt-ui/backup_manager.py`. Pandora profile activation now uses this helper instead of writing its own backup file. New profile backups include a SHA-256 prefix in the filename and are created exclusively with restrictive permissions after re-reading the current modlist and verifying the profile is inside the existing Skyrim AppID 489830 Proton prefix.
- Added read-only discovery of Wyrd Pandora profile modlist backups under that existing prefix. New hash-verified backups can be restored or deleted. Older timestamp-only backups remain visible but protected because they do not carry an embedded digest.
- Restore requires Steam, MO2 and Skyrim to be closed. It first creates another verified Backup Manager safety copy of the current modlist, then atomically replaces only the selected profile's `modlist.txt`. Other profiles, the live game directory, prefix registry and saves are not changed.
- Delete requires Steam, MO2 and Skyrim to be closed and revalidates the selected backup's filename, prefix containment and SHA-256 before unlinking only that file.
- Added unit coverage for inventory, hash verification, restore with safety backup, deletion, stale modlist rejection and refusing profiles outside the prefix; added workflow wiring coverage.
- Commits:
  - `92ede6f` shared profile backup/inventory/restore/delete helpers.
  - `6f4fa77`, `5400101`, `2925221` helper import, filename validation and legacy-backup protection corrections.
  - `1a03d9c` migrate Pandora activation to shared backup helper.
  - `e358776` wire guarded restore/delete actions into Backup Manager.
  - `1d354ba` add MO2 Profile tab.
  - `468c514` add backup manager unit tests.
  - `54bcf28` add workflow wiring test.
- **Validation pending:** no local test suite was run in this editing session. Do not trigger GitHub Actions while CI quota is paused. User should run `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -v` locally and report failures. Review the new profile path checks and run a manual MO2-closed restore/delete test before treating this feature as accepted.
- The canonical development branch remains `feature/pandora-output-registry-backups`; do not create feature branches or modify `main`.

## MO2 Profile backup integrity hardening (2026-12-17)

- Audited the new MO2 Profile Backup Manager path against its stated policy:
  hash-verified new backups are restorable/deletable; legacy timestamp-only
  backups must remain visible but protected.
- Found a direct-call gap: inventory correctly set `can_restore=False` and
  `can_delete=False` for legacy timestamp-only backups, but the underlying
  restore/delete functions accepted those files when invoked directly because
  the embedded digest was optional in the filename parser.
- Hardened both `restore_mo2_profile_modlist_backup()` and
  `delete_mo2_profile_modlist_backup()` to reject backups without an embedded
  SHA-256 before touching the profile or deleting the file.
- Added regression coverage proving direct restore and delete attempts against
  a legacy backup are refused, the current modlist remains byte-for-byte
  unchanged, and the legacy backup remains present.
- Commits:
  - `9f069a6` — fail closed on legacy MO2 profile backups.
  - `56e7348` — test protection for legacy MO2 profile backups.
- No local test execution was available in this editing session. Run the full
  project venv suite before relying on this change:
  `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -v`.
- GitHub Actions remain paused until 2027-01-01. No prefix, saves, game files,
  or `main` were modified. DeepSeek is not needed; this is deterministic
  validation and safety hardening, not reverse engineering.
- Next: run the local suite; then audit MO2 Profile restore atomicity/read-back
  verification and manually test Backup Manager restore/delete with Steam,
  MO2 and Skyrim closed. Preserve legacy backups as protected inventory items.

### MO2 Profile restore read-back and rollback hardening (2026-12-17)

- Continued the Backup Manager audit after the legacy-backup guard.
- Shared profile backup creation now re-reads the newly written backup and
  requires byte-for-byte equality before reporting success; a failed write or
  verification removes the incomplete backup and raises.
- MO2 Profile restore now verifies the live `modlist.txt` byte-for-byte after
  atomic replacement. If the replacement or verification fails, it writes
  the pre-restore safety snapshot to a second same-directory temporary file,
  atomically restores it, and verifies the rollback. The safety backup is
  retained in either case.
- Added a regression test that simulates corruption immediately after the
  first atomic replace and asserts the previous modlist is restored, the
  safety copy remains, and temporary files are cleaned up.
- Commits:
  - `269c6d2` — verify MO2 profile backups and rollback restores.
  - `104c397` — test MO2 profile restore rollback verification.
- Validation is still pending; no local test suite was run. Run the complete
  venv suite before relying on these changes. Keep GitHub Actions paused until
  2027-01-01.


## Local full-suite validation — 2026-12-17

- User pulled `feature/pandora-output-registry-backups` from
  `5beb8e8` to `a91b11b` (fast-forward; 9 files changed).
- User ran:
  `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -v`
- Result: **423 tests passed; 0 failures/errors** (`Ran 423 tests in 0.834s`,
  `OK`). This includes the MO2 Profile legacy-backup protection, verified
  backup creation, restore read-back/rollback tests, and Wine theme revert
  regression test.
- This supersedes the earlier pending-local-suite notes above. The MO2 Profile
  backup implementation is now locally unit-test validated. Manual
  Backup Manager restore/delete with Steam, MO2 and Skyrim closed is still
  outstanding; do not treat that physical workflow as accepted yet.
- GitHub Actions remain paused until 2027-01-01. Do not trigger CI.
- Next development priority remains safe per-instance Pandora repair/reinstall.
  Current installer refuses to overwrite an existing Pandora mod folder and
  removal refuses modified/unexpected contents. Design repair so it never
  overwrites or deletes ambiguous/modified content; preserve the separate
  `Pandora Output` mod and all generated data. Existing per-instance health
  checks are read-only; repair/reinstall is not implemented.
- DeepSeek is not needed for this deterministic Qt/Python workflow. No
  AppID 489830 prefix, saves, physical Skyrim files, or `main` were touched.


## Repeated local validation and Pandora release identity check (2026-12-17)

- User pulled the handoff update from `a91b11b` to `54bad9c` successfully.
- User reran the full local venv suite:
  `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -v`
- Result: **423 tests passed, 0 failures/errors** (`Ran 423 tests in 0.931s`,
  `OK`). This independently repeats the earlier 423/423 result.
- Continued the Pandora health audit and found that the read-only detector
  verified package file hashes but did not compare the ownership marker's
  release version and archive digest against Wyrd's currently pinned release.
  A stale/foreign release marker could therefore appear healthy if its file
  inventory matched itself.
- Updated `pandora_health.py` to require both `version == PANDORA_VERSION`
  and `archive_sha256 == PANDORA_SHA256`; added a regression test for a
  marker with a mismatched release digest.
- Commits:
  - `c0a304a` — verify Pandora health against pinned release.
  - `6d9fc1c` — test stale Pandora release manifests.
- **New tests have not yet been run locally.** Run the Pandora-specific tests
  first, then the full suite. Do not trigger GitHub Actions while quota is
  paused.
- Next audit target: transactional rollback if Pandora package installation
  succeeds but later MO2 registration/output routing/profile activation fails.
  The current completion handler removes the package on failure, but must be
  checked for dangling executable registration or profile output settings.
  Any repair must preserve the user's existing `Pandora Output` directory
  and its generated contents. Do not overwrite ambiguous package contents.
- Manual MO2-closed Backup Manager restore/delete validation remains
  outstanding. DeepSeek is not needed. Never touch `main`, the AppID 489830
  prefix/saves, or physical Skyrim files.



## Pandora health validation — 2026-12-17

- User pulled the pinned-release health check and regression test through
  commit `dd3fffe`.
- The first targeted test command,
  `python -m unittest test_pandora_health -v`, was run from `qt-ui/`
  and failed at test discovery because the test module is under `tests/`.
  This is a command-path issue, not a test failure.
- Correct targeted invocation:
  `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -p 'test_pandora_health.py' -v`.
- The full suite completed successfully immediately afterward:
  **424 tests passed, 0 failures/errors** (`Ran 424 tests in 0.895s`, `OK`).
  This includes the new mismatched pinned-release manifest regression test.
- Continue from the canonical branch
  `feature/pandora-output-registry-backups`; never work on `main`.
- Pandora transaction audit confirmed a remaining compensation gap:
  after package installation and successful MO2 executable registration/output
  routing, failure while enabling Pandora in the selected profile can leave
  the executable registration and profile output mapping behind. The outer
  exception handler currently removes the Wyrd-owned package but does not
  compensate those earlier MO2 changes.
- Next development task: implement a narrowly scoped, fail-closed rollback
  transaction for this install sequence. Track which stages actually changed
  state; restore only the exact selected profile's pre-install settings and
  modlist using verified backups/atomic read-back; remove only the exact
  Pandora executable registration; and remove only the verified Wyrd-owned
  Pandora package. If any compensation fails, retain recovery backups and
  report every remaining artifact clearly. Do not overwrite concurrent/user
  edits, do not restore a whole stale INI blindly, and never touch
  `Pandora Output` or its generated contents.
- Existing MO2 Profile backup helper is now available in Backup Manager;
  use/reuse it for persistent profile recovery copies rather than introducing
  an untracked backup family. Check helper semantics before wiring rollback.
- Manual Backup Manager restore/delete with Steam, MO2 and Skyrim closed
  remains outstanding.
- GitHub Actions remain paused until 2027-01-01; do not trigger CI.
  DeepSeek is not needed for this deterministic Python/Qt transaction work.
  Preserve the existing AppID 489830 prefix, saves and physical Skyrim files.


## Pandora install transaction rollback implementation (2026-12-17)

- Implemented staged compensation for failures after Pandora package extraction
  and during MO2 integration.
- `mo2_profile_output.py` now returns an in-memory before/after byte snapshot
  when it changes the selected profile's `settings.ini`. The new
  `rollback_executable_output_mod()` restores original bytes atomically only
  if the live file still exactly matches Wyrd's written bytes; if the settings
  file did not exist before install, it removes only the file Wyrd created.
  It refuses to overwrite later user edits and verifies restoration.
- `pandora_manager.py` now verifies selected-profile modlist activation
  byte-for-byte. If its atomic write fails after landing, it attempts guarded
  rollback to the original bytes while retaining the verified Backup Manager
  recovery copy. The new `rollback_pandora_profile_activation()` validates
  prefix containment, backup filename/hash, and the live modlist SHA-256
  before restoring.
- `mo2_tool_workflow.py` tracks which install stages actually changed state
  and compensates in reverse order: profile modlist, profile output setting,
  exact Pandora executable registration, then the verified Wyrd-owned
  package. Each stage is independently attempted. If rollback fails, the
  package and newly-created output folder are retained to avoid leaving
  known-broken MO2 references pointing at deleted content.
- Existing `Pandora Output` directories are never cleared, overwritten or
  deleted. A folder created by this transaction is removed only if it remains
  empty. No Skyrim game files are involved.
- Regression tests added:
  - Output rollback restores exact original bytes.
  - Output rollback refuses to overwrite a later user edit.
  - Rollback removes only a `settings.ini` created by this transaction.
  - Profile activation can be restored from its verified Backup Manager
    backup.
  - Profile rollback refuses to overwrite a later modlist edit.
- Commits:
  - `6cfb6b0` — guarded output-setting rollback.
  - `3b7eab4` — guarded profile-modlist rollback.
  - `7791383` — transactional workflow compensation.
  - `982118a` — output rollback regression tests.
  - `3ac0901` — profile rollback regression tests.
  - `08481df` — retain package when rollback is incomplete.
  - `ee6a04b` — verify profile activation inside rollback guard.
  - `2c23fea`, `785efe2` — make output rollback fail closed and return
    validation errors without aborting subsequent compensation.
- **Validation pending:** user previously ran 424/424 tests before these
  five new regression tests and subsequent rollback refinements. Expected
  suite count is now 429, but this has NOT been run locally. Run targeted
  tests first:
  `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -p 'test_mo2_profile_output.py' -v`
  and
  `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -p 'test_pandora_manager.py' -v`,
  then the full suite:
  `cd qt-ui && ./.venv/bin/python -m unittest discover -s tests -v`.
- Follow-up audit: existing `settings.ini.wyrd-output-backup-*` files are
  created by the output-mapping writer but are not yet inventoried in Backup
  Manager. Add a dedicated MO2 Profile settings backup inventory/restore
  policy or consolidate these backups with the central manager before
  treating backup management as complete.
- Manual Backup Manager restore/delete with Steam, MO2 and Skyrim closed
  remains outstanding. GitHub Actions remain paused until 2027-01-01; do not
  trigger CI. DeepSeek is not needed. Never modify `main`, the existing
  AppID 489830 prefix/saves, physical Skyrim files, or pre-existing Pandora
  Output data.


## Pandora transaction validation and profile-settings backup inventory (2026-12-17)

### User validation received

The user ran the targeted rollback suites and full test suite on the previous
transactional rollback revision:
- `test_mo2_profile_output.py`: 5/5 passed.
- `test_pandora_manager.py`: 6/6 passed.
- Full suite: **429/429 passed**, 0 failures, 0 errors, 0.896 seconds.

This validates the code at `6b4336bcf6e0770fdf553af589cdbe17b845ea3c`,
not the subsequent profile-settings inventory changes listed below.

### New work after that validation

- `mo2_profile_output.py` now creates `settings.ini.wyrd-output-backup-<UTC timestamp>-<SHA256 prefix>` backups with exclusive creation, no-follow protection where supported, fsync, regular-file validation and byte-for-byte readback.
- Existing timestamp-only `settings.ini.wyrd-output-backup-<timestamp>` files remain recognized as legacy inventory entries.
- `backup_manager.py` now inventories those profile-scoped settings backups only under the existing AppID 489830 prefix, requires a regular profile `modlist.txt`, skips symlinks, checks the embedded SHA-256 prefix, and reports verified / legacy / mismatched states.
- These settings backups are included in the existing MO2 Profile Backup Manager tab, but **restore and delete remain disabled** until a dedicated MO2-closed guarded restore workflow exists. Do not bypass this protection.
- Tests added for verified inventory, legacy and hash-mismatch protection, and hashed backup creation. Workflow tab membership assertion updated.
- Commits after the 429-test validation:
  - `718c1a2` — verified hashed output settings backup creation.
  - `a9fe697` — inventory protected Pandora profile settings backups.
  - `8bef253` — show them in the MO2 Profile inventory tab.
  - `8b7c47b` — inventory regression tests.
  - `0e91c82` — tab membership regression test.
  - `fe056f0` — import digest helper.
  - `86fa5d4`, `6b67a13` — initial regression fixture correction commits (superseded by the clean fixture-only follow-up below).
  - `e859bcf`, `e78055c` — preserve all pre-existing test fixtures and retain only the new backup-inventory / hashed-backup assertions.
- Current code head after those changes: `e78055cb40c69c130f62abf635ba5da99caf8442`.

### Pandora transaction failure-injection coverage

- Added `qt-ui/tests/test_mo2_pandora_transaction.py` with two focused
  workflow-level failure-injection tests:
  - If selected-profile activation fails after executable registration and
    output mapping, Wyrd compensates output settings, removes the exact
    registration, removes the verified managed package, and removes only the
    empty output folder created by that transaction.
  - If output-setting rollback refuses because later user changes exist,
    Wyrd still attempts registration compensation but retains the managed
    package and preserves existing Pandora Output contents.
- The test uses mocked MO2/Proton operations and does not launch Steam, MO2,
  Skyrim or Pandora.
- Commits: `80ba484` (failure-injection tests), `4fc4912` (isolate exceptions from each compensation step), and `a133181`, `1321c48` (assert exceptions do not stop later compensation and are reported).
- No tests have been run on this new revision yet.

### Required local validation now

The previous 429-pass logs do not validate these newest changes. Expected full
suite count is **433** (two new Backup Manager tests and two new Pandora
transaction failure-injection tests). Run:

```bash
cd ~/Desktop/HW/Wyrd
git pull
cd qt-ui

./.venv/bin/python -m unittest discover -s tests -p 'test_mo2_profile_output.py' -v
./.venv/bin/python -m unittest discover -s tests -p 'test_backup_manager.py' -v
./.venv/bin/python -m unittest discover -s tests -p 'test_backup_workflow.py' -v
./.venv/bin/python -m unittest discover -s tests -p 'test_mo2_pandora_transaction.py' -v
./.venv/bin/python -m unittest discover -s tests -v
```

If the worktree is dirty, preserve local edits before pulling. Do not run GitHub
Actions; the user paused Actions until 2027-01-01. DeepSeek is not needed.
Manual Backup Manager restore/delete validation with Steam, MO2 and Skyrim
closed remains outstanding. The profile-settings entries currently have no
restore/delete action by design.


## MO2 executable-registration INI backup inventory audit (2026-12-17)

- Found that `register_mo2_executable()` and `remove_mo2_executable()`
  created timestamp-only `ModOrganizer.ini.wyrd-backup-<timestamp>` files,
  while the central MO2 INI inventory recognized only hash-suffixed names.
  This left normal registration/removal recovery copies undiscoverable.
- Updated both creation paths to append the first 10 hex characters of the
  original INI SHA-256 to the filename, verify the copied backup against the
  full original digest before modifying the live INI, and refuse to proceed
  if the backup does not verify.
- Expanded inventory recognition to include legacy timestamp-only backups.
  Legacy entries remain visible but have restore/delete disabled. Hash-mismatched
  new-format entries also remain protected. Only a hash-verified backup may
  expose the existing delete action; restore remains disabled pending a
  dedicated guarded MO2-closed restore workflow.
- Added regression assertions for hash-bearing backups created by registration,
  plus tests for legacy visibility/protection and hash-mismatch protection.
- **Validation pending:** expected full suite is now 435 tests (two new
  Backup Manager tests). Run the focused MO2 executable registration and
  Backup Manager suites, then the full venv suite. Do not trigger GitHub
  Actions while CI quota is paused.
- DeepSeek is not needed. No local Proton prefix, MO2 configuration, Skyrim
  files or saves were accessed or modified during this repository-only change.


### Follow-up implementation corrections

- The first generated MO2 INI inventory regex and its registration test assertion
  contained over-escaped backslashes. Corrected both to match literal filename
  separators/dots and the timestamp/hash format.
- Correction commits:
  - `ce3a815` — correct MO2 INI inventory pattern.
  - `c674c7b` — correct registration backup filename assertion.
- Final source inspection confirms the inventory regex accepts both the
  timestamp-only legacy format and the new timestamp-plus-10-hex-digest format.
- Latest code head after these corrections:
  `c674c7b87fa47574ec9ce58b6624c86c1a4beef4`.
- Latest branch HEAD including this handoff update:
  `efa27ba2943e9a81603b995a8f25b4ec550a8201`.
- Local validation is still pending. Expected full suite: **435 tests**.

## MO2 INI backup destination hardening (2026-12-17)

- Follow-up security audit found that `Path.exists()` returns false for a dangling
  symlink. The old `shutil.copy2()` backup path could follow such a pre-planted
  symlink and create the backup payload at its external target.
- Added a shared `_create_verified_backup()` helper used by both MO2 executable
  registration and removal:
  - Creates the backup with `O_CREAT | O_EXCL` and `O_NOFOLLOW` where supported.
  - Uses the exact original INI bytes read before parsing/modification.
  - Writes and fsyncs the backup, then verifies its full SHA-256 before allowing
    the live INI update.
  - A pre-existing file or symlink (including a dangling symlink) is a hard
    collision; it is never followed or overwritten.
- Added a regression test that plants a dangling backup symlink to a path outside
  the MO2 instance and verifies that neither the outside target nor live INI is
  modified.
- Commits:
  - `4756b698886665fb6b48bbd869d614ff85901394` — exclusive no-follow MO2 INI backups.
  - `945e830a1fc5f8ec0aae27a235353c2e7f103cd4` — dangling-symlink regression test.
- **Local validation pending:** previous user run passed 435/435 before this
  follow-up. Expected full suite is now **436 tests**. Run:
  ```bash
  cd ~/Desktop/HW/Wyrd
  git pull
  cd qt-ui
  ./.venv/bin/python -m unittest discover -s tests -p 'test_mo2_executable_registration.py' -v
  ./.venv/bin/python -m unittest discover -s tests -v
  ```
- Do not run GitHub Actions; CI quota remains paused until 2027-01-01.
  DeepSeek is not needed. Never modify `main`, AppID 489830 prefix/saves,
  physical Skyrim files, or pre-existing Pandora Output data.

- Follow-up source review caught and corrected a missed second call-site conversion:
  `remove_mo2_executable()` now also reads `original_bytes` before parsing and
  passes those exact bytes to the shared helper. This prevents an undefined local
  and ensures both registration and removal use the same exclusive backup path.
- Correction commit: `5b3f457b5324a9d8402b1b2fe3b29b3684d44a3c`.

## MO2 INI backup deletion ownership audit (2026-12-17)

- Audited `delete_mo2_ini_backup()` as a direct API, not just through the UI.
- It already revalidates the existing AppID 489830 prefix, rejects symlink/non-regular
  backup leaves, requires the Wyrd hash-suffixed filename, and verifies the embedded
  SHA-256 prefix immediately before deletion.
- Added an additional ownership boundary: a candidate backup must sit beside a
  regular, non-symlink `ModOrganizer.ini` that resolves inside the same existing
  Skyrim prefix. A correctly named/hash-matching file elsewhere in the prefix is
  no longer enough to authorize deletion.
- Corrected the inventory docstring: these backups are produced by Wyrd's MO2
  workflows, not only SKSE cleanup. Restore remains disabled.
- Added regression test proving a validly named and hashed file in an unrelated
  prefix directory is refused and preserved.
- Commits:
  - `88449e711a54f8acfd50366f196c584bb2d28ea5` — require sibling MO2 config ownership.
  - `cd3ec015ff1af4c7ed1debd683e1c3076c32f9a5` — test direct deletion ownership boundary.
- Local validation pending. Previous revision passed **436/436**. Expected full
  suite is now **437 tests**. Run focused Backup Manager tests and then full suite:
  ```bash
  cd ~/Desktop/HW/Wyrd
  git status --short
  git pull
  cd qt-ui
  ./.venv/bin/python -m unittest discover -s tests -p 'test_backup_manager.py' -v
  ./.venv/bin/python -m unittest discover -s tests -v
  ```
- Keep untracked experiments, crash dumps, and caches untouched; do not run
  `git clean`, reset, or destructive cleanup. GitHub Actions remains paused.
  DeepSeek is not needed. Do not modify `main`, AppID 489830 prefix/saves,
  physical Skyrim files, or Pandora Output user data.

## Backend MO2 backup quiescence enforcement (2026-12-17)

- Restore/delete UI already required Steam, MO2 and Skyrim to be closed, but
  direct calls to the underlying backup functions could bypass that UI check.
- Added `_require_mo2_backup_quiescence()` in `backup_manager.py`, using the
  existing read-only `inspect_downgrade_quiescence()` process scan. It fails
  closed if the process table cannot be inspected or any protected process runs.
- Enforced the backend guard before MO2 profile modlist restore, MO2 profile
  backup deletion, and MO2 INI backup deletion. Inventory remains read-only;
  no UI layout change.
- Added three direct-call regression tests for Steam/MO2/Skyrim blockers.
- Commits:
  - `082b56768c726d651f2610583a4770bf28b3a09e` — backend quiescence guard.
  - `cd20a3ade79de5f143d232d29bffb043a9c325d8` — guard regression tests.
- Local validation pending. Previous revision passed **437/437**; expected
  total is now **440 tests**. Run:
  ```bash
  cd ~/Desktop/HW/Wyrd
  git status --short
  git pull
  cd qt-ui
  ./.venv/bin/python -m unittest discover -s tests -p 'test_backup_manager.py' -v
  ./.venv/bin/python -m unittest discover -s tests -v
  ```
- Keep untracked `experiments/`, MO2 `.dmp` files and `__pycache__` untouched.
  No `git clean`, reset, or destructive cleanup. GitHub Actions remains paused.
  DeepSeek not needed. Do not modify `main`, AppID 489830 prefix/saves, physical
  Skyrim files, or Pandora Output user data.

## MO2 backup quiescence test-isolation correction (2026-12-17)

- First validation of backend guards exposed five failures because unit tests
  were consulting the host /proc table and the desktop Steam client was running.
- Moved quiescence checks after all non-mutating path, ownership and hash
  validation, immediately before the first filesystem mutation. This preserves
  useful specific errors for legacy/invalid backup files while still refusing
  real restore/delete mutations if Steam, MO2 or Skyrim is running.
- `test_backup_manager.py` now patches the process scan to a safe closed
  state for each test. Dedicated blocker tests override that fixture and still
  verify fail-closed behavior. This makes tests deterministic and host-independent.
- Commits:
  - `a94212a840c4ca1aad6ca4ef972850dc3abe290c` — validate ownership before quiescence.
  - `4d2d16ac65ac0724ce5222fd244cbc8fc299525e` — isolate unit tests from host processes.
- Validation pending; expected total remains 440 tests. Run focused and full suite.
- Keep local untracked experiments, MO2 crash dumps and caches untouched. No CI.
  DeepSeek not needed.

## MO2 backup quiescence test isolation — follow-up correction (2026-12-17)

- The 13:23 user logs showed the previous isolation patch was ineffective:
  ordinary Backup Manager tests still reached the live host process scan, and
  three negative tests supplied invalid game paths so they failed before
  reaching the quiescence guard.
- Corrected the test boundary: ordinary `BackupManagerTests` now patch
  `backup_manager._require_mo2_backup_quiescence` directly, guaranteeing
  host-independent tests without relying on a separately imported module's
  function binding.
- Reworked the three negative tests to call the real guard helper directly
  while mocking `downgrade_preflight.inspect_downgrade_quiescence` for
  Steam/MO2/Skyrim blocker results. These now test the guard itself rather than
  being short-circuited by deliberately missing game/backup fixtures.
- Production validation order is unchanged: each mutation API still validates
  game, prefix, backup ownership and hashes before invoking the guard directly
  before its first filesystem mutation. No production safety check was weakened.
- Expected focused suite: 27 tests, with the former 3 process-scan failures and
  2 errors removed; expected full suite: 440 tests, with the 3 fixture-order
  failures removed. These are expectations only until the user runs locally.
- Validate with:
  ```bash
cd ~/Desktop/HW/Wyrd
git status --short
git pull
cd qt-ui
./.venv/bin/python -m unittest discover -s tests -p 'test_backup_manager.py' -v
./.venv/bin/python -m unittest discover -s tests -v
```
- Preserve all untracked experiments, MO2 crash dumps and caches. No
  `git clean`, reset, or destructive cleanup. GitHub Actions remain
  paused until 2027-01-01. DeepSeek is not needed. Do not touch `main`,
  AppID 489830 prefix/saves, physical Skyrim files, or Pandora Output data.

## MO2 backup quiescence guard-test fixture correction (2026-12-17)

- User reran the focused and full suites after the prior correction. Ordinary
  mutation-path tests now pass and no longer inspect the live host process table.
- Exactly three tests still failed: the shared `setUp` fixture mocked
  `backup_manager._require_mo2_backup_quiescence`, so the new direct
  guard tests accidentally invoked that mock instead of the real helper. Their
  mocked process-inspection responses were therefore never consumed.
- Corrected the fixture to retain the original guard method before applying the
  ordinary-test patch. The three blocker tests now invoke that saved real method
  while mocking `downgrade_preflight.inspect_downgrade_quiescence`.
  This preserves deterministic ordinary tests and exercises the production guard.
- Production code and its fail-closed mutation ordering are unchanged.
- User log confirms the other 24 focused tests passed; the full suite had only
  these same 3 failures (437 other tests passed). Expected focused result: 27/27;
  expected full result: 440/440. Await fresh local validation; do not claim passed.
- Commands:
  ```bash
cd ~/Desktop/HW/Wyrd
git status --short
git pull
cd qt-ui
./.venv/bin/python -m unittest discover -s tests -p 'test_backup_manager.py' -v
./.venv/bin/python -m unittest discover -s tests -v
```
- Preserve untracked experiments, MO2 crash dumps and caches. No destructive
  cleanup. GitHub Actions remain paused until 2027-01-01; DeepSeek not needed.
  Never modify `main`, AppID 489830 prefix/saves, physical Skyrim files,
  or Pandora Output data.


## MO2 profile settings backup restore/delete integration (2026-12-17)

- Completed the guarded restore/delete path for Pandora profile `settings.ini` backups in the central Backup Manager.
- Verified hash-suffixed `settings.ini.wyrd-output-backup-*` entries in the MO2 Profile tab now expose Restore and Delete. Legacy timestamp-only and hash-mismatched files remain visible but protected.
- Added direct backend validation for the exact existing Steam AppID 489830 `compatdata` prefix, profile containment, symlink-free profile path, sibling regular `modlist.txt`, regular settings file, recognized backup name and embedded SHA-256.
- Restore requires Steam, MO2 and Skyrim to be closed. It snapshots the current `settings.ini` through the existing verified backup writer when one exists, rechecks source and live bytes after quiescence, atomically replaces only the selected profile's `settings.ini`, and verifies byte-for-byte readback. Failed writes restore only when the live file still matches Wyrd's attempted bytes; concurrent user changes are preserved.
- Delete revalidates the exact selected backup and SHA-256 after quiescence, then removes only that backup file. It never changes the live settings, modlist, other profiles, Pandora Output or generated files.
- Added `qt-ui/tests/test_mo2_profile_settings_backup.py` with seven direct tests: verified restore + safety snapshot, restore when no current settings file exists, selected-backup deletion, hash mismatch rejection, legacy backup rejection, outside-prefix rejection, and concurrent-change preservation.
- Extended Backup Manager workflow source assertions to require the new restore/delete handlers.
- Commits on `feature/pandora-output-registry-backups`: `b5216d9`, `e1b9847`, `ffd43fb`, `d50c0ad`, `0219995`, `fe83e3d`, `0ed0497`, `8b7680a`; latest UI-copy follow-up is recorded in this handoff commit.
- Validation: not run in this editing session. Previous user-validated suite was 440/440. New module contains 7 tests, so expected full suite is **447 tests**. Run:
  ```bash
  cd ~/Desktop/HW/Wyrd
  git status --short
  git pull
  cd qt-ui
  ./.venv/bin/python -m unittest discover -s tests -p 'test_mo2_profile_settings_backup.py' -v
  ./.venv/bin/python -m unittest discover -s tests -p 'test_backup_workflow.py' -v
  ./.venv/bin/python -m unittest discover -s tests -v
  ```
- Keep untracked experiments, MO2 crash dumps and caches untouched; no `git clean`, reset or destructive cleanup. GitHub Actions remain paused until 2027-01-01. DeepSeek is not needed. Never modify `main`, AppID 489830 prefix/saves, physical Skyrim files, or existing Pandora Output data.
- Remaining physical acceptance: with Steam/MO2/Skyrim closed, test restore/delete against a disposable MO2 profile settings backup first; confirm the selected profile's `custom_overwrites` mapping is restored exactly and the newly created safety backup appears in the MO2 Profile tab. Do not use the real active profile for the first destructive test.


### Profile output-setting read-back rollback hardening (2026-12-17)

- Follow-up audit found that `configure_executable_output_mod()` restored a failed MO2 `custom_overwrites` read-back with `shutil.copy2`, without atomic replacement or byte-for-byte verification.
- It now uses the same guarded transaction rollback helper as Pandora install compensation. The helper restores only while the live `settings.ini` still exactly matches Wyrd's attempted bytes; concurrent edits are preserved.
- Added a second live-file comparison after the MO2 process scan and before writing, so a settings change during preflight aborts instead of being overwritten.
- Added `test_readback_failure_rolls_back_exact_original_settings_bytes` to `test_mo2_profile_output.py`.
- Also tightened profile settings backup validation to require the exact `compatdata/489830` prefix path and reject symlinked profile path components; fixed the new test fixture to model that exact layout.
- Latest code commits: `05e422c` (output mapping rollback), `9f122e1` (read-back rollback test), `bf34225` (prefix/path validation wording), `061e308` (exact prefix test fixture).
- The previous handoff's expected full suite count of 447 is now **448 tests** after the added output rollback test. No local tests were run here; run the three commands listed in the preceding section. GitHub Actions remain paused; DeepSeek not needed.

- Final follow-up: read-back parsing errors (not only a mismatched returned value) now also enter the same byte-guarded rollback path. Commit `6b2a8f6`; the existing read-back failure test covers the rollback branch.


## Local validation follow-up: profile settings backup test fixes (2026-12-17)

- User ran all three focused suites and the full suite after pulling `4ab0916`.
- Results: `test_mo2_profile_output.py` **6/6 passed**; `test_backup_workflow.py` **4/4 passed**. Full suite ran **448 tests**, with 7 errors and 1 failure isolated to two stale test fixtures/expectations.
- Fixed the new settings-backup test fixture to create the complete `steam/steamapps/compatdata/489830` parent chain (`mkdir(parents=True)`); all seven setup errors had the same missing-parent cause.
- Updated the existing inventory test: verified SHA-256 profile settings backups are now intentionally `can_restore=True` and `can_delete=True`, because the guarded restore/delete actions are implemented. Legacy and hash-mismatched backups remain protected and have their own assertions.
- Production behavior unchanged; only tests updated. User's untracked experiments, MO2 crash dumps and caches remain untouched.
- Latest code commits are recorded by GitHub after these changes. Validation still pending: run the two affected focused suites and the complete suite. Expected total remains **448 tests** (no new tests added). Do not claim green until user supplies the rerun output.
- GitHub Actions remain paused until 2027-01-01; DeepSeek not needed. Preserve all safety boundaries: never modify `main`, AppID 489830 prefix/saves, physical Skyrim files or existing Pandora Output contents.


## Local validation confirmed: MO2 profile settings backup (2026-12-17)

- User pulled the branch updates and reran the focused and complete local test suites.
- `test_mo2_profile_settings_backup.py`: **7/7 passed**.
- `test_backup_manager.py`: **27/27 passed**.
- Full `unittest discover -s tests -v`: **448/448 passed**, zero failures/errors (0.884 seconds).
- This confirms the fixture parent-directory correction and the updated inventory expectations for verified profile settings backups. Production code was not changed by those two corrections.
- User's local `git status --short` showed untracked `experiments/`, six MO2 crash dumps, and Python cache directories. Preserve them; do not run `git clean`, reset, or broad cleanup.
- Next: continue the Pandora lifecycle/safety audit and identify the next bounded improvement. Prioritize preserving pre-existing Pandora Output and generated contents through install, repair, remove, and profile-switch paths. Add focused regression tests for any discovered gap.
- Validation here is the user's local report, not a CI result. GitHub Actions remain paused until 2027-01-01; do not trigger workflows. DeepSeek is not needed for deterministic code/test work.
- Physical CachyOS/Proton/MO2 acceptance remains separate and pending. For destructive restore/delete acceptance, use a disposable MO2 profile first.
- Never modify `main`, the existing AppID 489830 prefix/saves, physical Skyrim game files, or existing Pandora Output/generated user data.


## Pandora removal complete-tree ownership check (2026-12-17)

- Follow-up lifecycle audit found that `remove_pandora()` compared only regular-file/symlink paths against the ownership manifest. Unexpected empty directories and special filesystem entries were not represented in that comparison, so `shutil.rmtree()` could remove entries Wyrd had not installed.
- Hardened removal to derive the exact expected parent-directory set from the verified file manifest, enumerate every descendant, reject symlinks and unsupported special entries, and require the complete actual tree to equal the manifest-owned files plus their required parent directories before deletion.
- Added two focused tests: an unexpected empty user directory causes removal to refuse while preserving the directory/package; an exact verified package tree remains removable.
- Commits: `b707913ac6be372b16f6a53a5c2358364246c3a4` (implementation), `b911eb03f87beedc413e8d789970c67099096083` (tests). Latest branch head after this change: `b911eb03f87beedc413e8d789970c67099096083`.
- Validation pending: user should pull and run `test_pandora_manager.py`, `test_mo2_pandora_transaction.py`, then the full suite. Expected total is **450 tests** (448 prior + 2 new); this is an expected count, not a test result. Do not trigger GitHub Actions.
- The user's previous local validation passed **448/448** before this change. Preserve untracked experiments, MO2 crash dumps and caches. DeepSeek not needed.
- Preserve Pandora Output and generated files, AppID 489830 prefix/saves, physical Skyrim files, and `main`. Physical CachyOS/Proton/MO2 acceptance remains pending.


## Pandora complete-tree removal validation confirmed (2026-12-17)

- User pulled through commit `fb23a49812abe53ff06f038cc9288fcae17fe31d` via fast-forward; no tracked local edits were reported. Existing untracked `experiments/`, six MO2 crash dumps and Python cache directories remain and must be preserved.
- `test_pandora_manager.py`: **8/8 passed**.
- `test_mo2_pandora_transaction.py`: **2/2 passed**.
- Full local suite: **450/450 passed**, zero failures/errors, 0.934 seconds.
- This validates complete-tree ownership checking: unexpected empty directories block removal and are preserved; exact verified package trees remain removable.
- This is user-reported local validation, not CI. GitHub Actions remain paused until 2027-01-01; do not trigger. DeepSeek not needed.
- Continue bounded Pandora lifecycle audit. Next inspect install transaction and UI worker/refresh/error paths for partial install states, stale profile selection, output registration rollback, and recovery discoverability. Do not perform physical/destructive testing against the user's real profile; disposable profile only after explicit readiness.
- Keep Pandora Output/generated files, AppID 489830 prefix/saves, physical Skyrim game files and `main` untouched. Physical Proton/MO2 acceptance remains pending.

## Pandora Repair Troubleshooter and package-integrity completion pass (2026-12-17)

- Added `verify_pandora_package()` in `qt-ui/pandora_manager.py` as the shared read-only integrity gate. It validates Wyrd ownership, pinned Pandora version/archive SHA-256, manifest structure, portable/safe relative paths, duplicate and case-colliding paths, file sizes and SHA-256 values, the declared launcher, and the complete filesystem tree (including unexpected empty directories, symlinks and special entries).
- `remove_pandora()` now uses the same strict verifier before deleting the managed package. It still removes only the managed Pandora mod directory; sibling `Pandora Output` and generated files are not traversed or modified.
- Pandora health checks now use the shared verifier, so the Troubleshooting result, registration repair and removal agree on what constitutes an intact package.
- `repair_pandora_registration_from_page()` now refuses to rewrite MO2 unless the entire package passes integrity verification. It no longer trusts only the ownership marker and an executable that happens to exist.
- Added the **Troubleshoot / Repair** action to MO2 Tools. The guided flow requires MO2 closed; verifies the package; detects/creates only a missing dedicated Pandora Output directory after confirmation; reports healthy state; can enable only the Wyrd Pandora mod in a verified selected profile after confirmation (using the existing byte-for-byte profile backup); and offers the reserved registration repair only after package/profile checks. Damaged packages are not auto-deleted or overwritten.
- Regression tests added:
  - Exact valid package accepted.
  - Modified/missing payload rejected.
  - Unexpected empty directory rejected and preserved.
  - Wrong pinned release and unsafe launcher manifest rejected.
  - Case-colliding manifest paths rejected.
  - Removal preserves sibling Pandora Output and generated bytes.
  - Health catches unexpected package directories and launcher manifest mismatch.
  - Troubleshooter UI wiring, guarded diagnosis flow and repair integrity gate have source-contract tests.
- Code/test commits in this pass: `cabd1f5`, `ffa0196`, `c26d691`, `c77b61f`, `dea45fc`, `e6064d6`, `4e0c0b4`, `88d7b97`, `4148096`, `124b4bc`, `423b5c1`, `24d42a3`, `b922d43`, `02a429f` (the last is the new source-contract test; latest branch head should be checked before pulling).
- Previous user-reported local baseline: **450/450**. This pass adds 12 tests, so expected full suite is **462 tests**. This is not a test result; no local runtime or test suite was executed in this editing session. Run focused Pandora manager/health/troubleshooter/transaction suites, then the full suite.
- GitHub Actions remain paused until 2027-01-01; do not trigger. DeepSeek not needed.
- Physical CachyOS/Proton/MO2 acceptance remains pending. Preserve existing Pandora Output/generated data, all user-owned unexpected files/directories in the managed package (the verifier blocks removal if found), AppID 489830 prefix/saves, physical Skyrim game files, untracked experiments/crash dumps/caches, and `main`.

## Launch-page tool health and repair shortcuts (2026-12-17)

- Added a compact **TOOL HEALTH** panel to the main Launch page, below the MO2 installation card.
- After each environment scan, Wyrd performs read-only inspection of the first discovered Skyrim MO2 instance's registered executable tools. It shows a green dot for verified-ready tools and a red dot when verification fails or Pandora health checks report a problem.
- A small 🔧 shortcut appears only beside failed/unverified rows. Pandora routes directly to the existing guarded Pandora Repair Troubleshooter; it does not create a second repair implementation. Other registered MO2 tools route to the Modding Tools page for review rather than performing generic destructive repair.
- Health refresh is read-only and does not alter MO2 configuration, packages, profiles or generated output. No registered tools produces an informational healthy row; missing environment/instance context is reported without guessing.
- Files changed:
  - `qt-ui/ui_pages.py` — Launch-page health panel.
  - `qt-ui/mo2_tool_workflow.py` — read-only tool-health rows, red/green indicators, conditional spanner and repair routing.
  - `qt-ui/environment_workflow.py` — refresh health panel after environment scan.
  - `qt-ui/tests/test_pandora_troubleshooter_contract.py` — source-contract coverage for UI, routing and read-only checks.
- Commits:
  - `50912ff` — main-page tool health panel.
  - `44eb8d8` — guarded repair shortcuts and read-only health inspection.
  - `39e8f49` — refresh health after scans.
  - `f960518` — regression contract tests.
- Validation has not been run in this editing session. Expected test count increases by 2 from the previously expected 462 to **464**, pending local run. GitHub Actions remain paused until 2027-01-01; do not trigger CI. DeepSeek is not needed.
- Current scope: registered MO2 tools (Pandora, BodySlide/Outfit Studio, TexGen/DynDOLOD and custom executables). Pandora gets its full package/profile/registration/output health check and existing guarded troubleshooter. Other MO2 tool rows use existing executable verification and route to Modding Tools; they do not claim an automated repair exists. ReShade/SKSE/ENB are not yet included in this panel because their managers have separate inventories and need dedicated health adapters before showing accurate dots.
- Safety: never modify `main`, AppID 489830 prefix/saves, physical Skyrim files, or Pandora Output/generated data. Preserve all untracked experiments, crash dumps and caches. No `git clean`, reset, or destructive cleanup.


- Follow-up routing fix: the Launch-page Pandora spanner now explicitly populates the Modding Tools instance picker and selects the same first discovered Skyrim MO2 instance used by the health summary before invoking the troubleshooter. This avoids opening the troubleshooter with an empty instance selector when the Modding Tools page has never been visited. Commit: `e6ef90b`.
- The implementation is **not yet locally validated**. The two new source-contract tests bring the expected suite from 462 to **464**. Run the focused contract test and full suite after pulling; do not trigger GitHub Actions.


## Launch-page tool-health panel removed; Pandora repair moved inline (2026-12-17)

- User clarified the intended placement after reviewing the UI: remove the large full-width TOOL HEALTH panel entirely. The repair spanner belongs in each MO2 instance identity row, directly between the red/green Pandora health dot and the diamond instance-type marker.
- Removed the Launch-page TOOL HEALTH card, its row widgets, its environment-scan refresh hook, and the obsolete first-instance-only health summary/routing methods.
- Added a compact 🔧 QToolButton beside the Pandora status dot in each affected MO2 instance row. It is visible only when that instance's Pandora health check fails. Healthy rows retain only the status dot and diamond marker.
- The spanner routes to the existing guarded Pandora troubleshooter and selects the exact MO2 instance represented by the clicked row; it does not silently target the first discovered instance.
- Added source-contract coverage for panel removal, inline ordering, conditional visibility and exact-instance routing.
- Previous user-validated baseline: **464/464 tests passed**. This UI correction adds/updates two source-contract tests; expected full suite remains **464 tests**. Await the user's local rerun before claiming the new revision passes.
- GitHub Actions remain paused until 2027-01-01; do not trigger CI. DeepSeek not needed. Preserve untracked experiments, crash dumps and caches. Never modify `main`, AppID 489830 prefix/saves, physical Skyrim files, or Pandora Output/generated data.


## Home-page recovery hub and Pandora routing correction (2026-12-17)

- User reported that clicking the Pandora spanner navigated away from Launch and produced a dead-end missing-directory error. Corrected the instance-specific Pandora route to stay on the Launch page while opening the existing guarded troubleshooter.
- The Pandora troubleshooter now distinguishes a missing managed package from a registration-only fault. It explicitly says the registration may be stale and that registration must not be rebuilt until the package has been reinstalled and verified. It does not create, delete, or overwrite the package or Pandora Output.
- Added a collapsed TROUBLESHOOTING & RECOVERY section directly on the Launch page with existing supported actions: read-only environment refresh, verified Skyrim Bethesda Installed Path repair, and selected MO2 instance repair routing. Actions reuse existing guarded workflows; no new broad filesystem repair behavior is introduced.
- Added contract assertions for Launch-page placement, Skyrim path repair availability, and no navigation to Modding Tools from the Pandora spanner.
- Validation pending. Do not trigger GitHub Actions; DeepSeek not needed. Preserve main, AppID 489830 prefix/saves, physical Skyrim files, Pandora Output/generated files and untracked local data.


## Unified spanner repair flow includes Skyrim game-path repair (2026-12-17)

- User clarified that the instance-row spanner's repairer must also cover Skyrim's Bethesda Installed Path, not leave that as a separate homepage repair button.
- Removed the entire Launch-page TROUBLESHOOTING & RECOVERY strip and its three redundant controls/handlers. The instance-row spanner remains the entry point.
- The Pandora spanner now invokes the existing guarded `repair_skyrim_registry(on_success=...)` workflow first. It validates the detected game, exact AppID 489830 prefix, selected Proton runtime and dynamically verified Windows drive mapping. If the registry path is already correct, it proceeds directly to Pandora diagnostics; if not, the existing explicit confirmation and asynchronous repair run, and Pandora troubleshooting resumes only after successful persisted-value verification.
- A failed/cancelled Skyrim path repair does not proceed to Pandora writes. The existing registry workflow preserves the prefix, saves, MO2 data and game files.
- Updated source-contract tests for removal of the extra panel and sequencing of game-path repair before Pandora troubleshooting.
- This is an incremental step: the Pandora package/registration/output repair transaction still needs the robust missing-package and MO2 INI-layout repair improvements discussed with the user. Do not claim those are solved by this change.
- GitHub Actions remain paused until 2027-01-01; do not trigger CI. DeepSeek not needed. Preserve `main`, AppID 489830 prefix/saves, physical Skyrim files, Pandora Output/generated files, and all untracked local data.


## Instance-row spanner automatically hands missing Pandora package to installer (2026-12-17)

- User clarified that the second MO2 instance must be handled by the row spanner directly: when Pandora is missing, trigger the existing Install Pandora flow instead of showing instructions to navigate to MO2 Tools.
- The row handler already resolves the exact clicked instance path into the MO2 Tools instance picker before invoking the repair sequence. The missing-package branch now hands off to `install_pandora_from_page()`, which consumes that selected instance and runs the established guarded download/.NET/install/registration/profile/output workflow.
- Symlinked Pandora package paths remain a hard stop. Existing Pandora Output is preserved; the installer creates it only when absent.
- Added source-contract coverage for the missing-package-to-installer handoff.
- Important remaining issue: if a stale reserved Pandora executable entry already exists in the selected instance's MO2 INI, the standard installer currently refuses a duplicate title. The separate MO2 INI unsupported-layout removal/repair defect must be fixed before automatic reinstall can recover that case. Do not bypass its safeguards or edit unrelated entries.
- GitHub Actions remain paused until 2027-01-01; do not trigger CI. DeepSeek not needed. Preserve main, AppID 489830 prefix/saves, physical Skyrim files, Pandora Output/generated files and untracked local data.


## Pandora component reconciliation and MO2 INI removal hardening (2026-12-17)

- User reported the first and second MO2 instances can retain a Pandora executable registration after the Pandora mod folder or executable has been deleted. A registration is not proof that the package exists.
- Pandora install now treats the unique reserved executable entry as independently replaceable: after verifying the selected instance, MO2 is closed, and the MO2 executable inventory is readable, it removes only the unique reserved Pandora title before installing/re-registering from the verified package. Multiple reserved entries remain a hard stop rather than guessing.
- Hardened raw INI section discovery to tolerate leading whitespace and trailing comments. Removal tolerates QSettings array key escaping/spacing and verifies that fields for the identified entry were actually removed before writing. Other entries are reindexed and preserved.
- Added tests for indented/commented section headers and stale reserved registration reconciliation.
- Important: this is not a complete independent component repair transaction yet. Package, output mod, profile activation, executable registration and profile output mapping still need explicit per-component reconciliation/read-back and rollback boundaries. In particular, if later install/registration steps fail after stale registration removal, the verified INI backup must be used for recovery. Validate locally before relying on this.
- GitHub Actions remain paused until 2027-01-01; do not trigger CI. DeepSeek not needed. Preserve main, AppID 489830 prefix/saves, physical Skyrim files, Pandora Output/generated files and all untracked local data.


### Follow-up: registration writer uses the same tolerant INI section locator

- Applied the same whitespace/comment-tolerant raw section-boundary logic to executable registration, not just removal. This is required because repair removes and recreates the reserved entry; fixing only removal would still fail on the recreate step for a non-canonical section header.


## Fix follow-up from local executable registration tests (2026-12-17)

- User ran 11 MO2 executable registration tests: 8 passed, 3 removal tests failed. Pandora troubleshooter contract tests passed 8/8.
- Root causes: the raw QSettings array-key regex required at least two backslashes, while normal MO2 keys use one; additionally, ConfigParser did not recognize an indented/commented section header even though the raw section locator did.
- Removal now normalizes only the customExecutables section header in a parser-only copy, preserving the original text for the surgical edit, and the array-key matcher accepts one or more backslashes.
- Re-run the focused tests before any runtime repair. No GitHub Actions; DeepSeek not needed.


### Follow-up: normalize the MO2 INI read-back verifier

- The remaining indented-header regression was caused by the post-write verifier parsing the raw customExecutables header without applying the same whitespace/comment normalization used by the initial read. It falsely reported the section missing and restored the backup.
- The removal verifier now normalizes only that section header in its parser copy before read-back; the actual INI text remains unchanged apart from the intended entry removal/reindexing.
- Added a regression test that removes Pandora from an indented/commented section containing a second unrelated executable, then verifies the unrelated entry survives and the array size is correct.


### Follow-up: correct the original indented-header regression test

- User's latest run shows the production removal and read-back now succeed; the remaining ERROR is in the test's own assertion. It reparses the intentionally preserved indented INI header with raw ConfigParser, which rejects that formatting, instead of using the same parser-only normalization as the production code and the adjacent regression test.
- Updated the test to normalize the section header in a temporary parser string, while asserting the original indentation/comment is still preserved in the actual INI.


## MO2 CRLF executable-registration regression fix (2026-12-17)

- User reported Pandora installation and registration repair both failing with:
  `MO2 customExecutables section was parsed but its raw header could not be located safely.`
- Root cause identified in the shared raw-section header regex: it accepted LF section lines but did not consume the carriage return in Windows-style CRLF lines. Python ConfigParser could parse the section, while the raw locator failed, producing the contradictory fail-closed error shown in both dialogs.
- Updated all four raw-header/normalization matchers in `qt-ui/mo2_executable_registration.py` (register, remove, and both read-back paths) to accept CRLF while retaining strict section-name matching and optional trailing comments.
- Added two regression tests in `qt-ui/tests/test_mo2_executable_registration.py`: registration against a CRLF INI and removal of a stale Pandora registration from a CRLF INI. The fixtures use QSettings' single-backslash array keys.
- Commits:
  - `9a781c9` initial no-op file update (no source change; ignore).
  - `9127c09` intermediate matcher edit superseded immediately.
  - `73d7f38` corrected CRLF-aware matcher.
  - `7a4ac11` CRLF regression tests.
  - `bdba584` test escaping adjustment (superseded by final fixture correction).
  - Latest branch HEAD: `a539830d0ead78637aa93bb7c1b0d51a97ef78e2`.
- Validation has NOT been run in this editing session. Ask user to pull and run `./.venv/bin/python -m unittest tests.test_mo2_executable_registration -v` from `qt-ui` (or `./.venv/bin/python -m unittest discover -s tests -p 'test_mo2_executable_registration.py' -v`), then the full suite. Latest user-reported full-suite baseline was 469/469; with two new tests, expected count is 471, pending actual run.
- If the CRLF tests pass but the user's actual INI still fails, request only the exact `[customExecutables]` section including its raw line endings/nearby header, with personal paths redacted. Do not weaken the safety gate further without inspecting the real layout.
- Do not trigger GitHub Actions (paused until 2027-01-01). DeepSeek not needed. Preserve Pandora Output/generated data, AppID 489830 prefix/saves, physical Skyrim files, `main`, and all untracked local data.

- Final matcher review retained the existing leading-space/tab indentation tolerance as well as the new CRLF support. Final code commit: `61ed12df4609f87b3aa6d5bf44a77b235f3710e4`. Documentation already records the investigation and test plan; this line supersedes the earlier intermediate code-head reference.


## User validation result — MO2 CRLF registration fix (2026-12-17)

- User pulled the branch successfully: `96660d5..26e1201` fast-forward.
- Focused command: `./.venv/bin/python -m unittest discover -s tests -p 'test_mo2_executable_registration.py' -v`
  - **14 tests passed**, 0 failures/errors, 0.015s.
  - Both new CRLF tests passed: registration and stale-registration removal.
  - Existing indented/commented section tests also passed.
- Full command: `./.venv/bin/python -m unittest discover -s tests -v`
  - **471 tests passed**, 0 failures/errors, 0.932s.
- This validates the INI matching fix and all current automated tests on the user's CachyOS environment.
- Still not validated: actual Pandora installation and repair against the user's live MO2 instance(s). Next action: retry Pandora installation once, then exercise the inline repair action if needed. Confirm the stale-registration error is gone. If a new error appears, capture the complete dialog and relevant Wyrd log. Do not repeatedly reinstall or alter Pandora Output data.
- No CI was run. GitHub Actions remains paused until 2027-01-01. DeepSeek not required.


## Pandora output handling adjustment (2026-12-17)

- User explicitly requested removing Pandora's -o command-line argument and adding a health/verification error whenever the dedicated Pandora Output MO2 mod is missing or unchecked.
- Removed Pandora-specific -o validation and stopped adding -o to Pandora executable registration during install and registration repair. Other tools' argument validation is unchanged.
- Pandora executable verification now requires the exact selected instance's Pandora Output directory to exist safely and requires +Pandora Output in that instance's verified selected profile. It retains the existing MO2 profile output-mod mapping check.
- Pandora health reports a distinct Pandora Output mod check, with actionable errors for missing, duplicate, disabled, or unverified-profile states.
- Profile activation now enables both Pandora Behaviour Engine and Pandora Output, preserving unrelated modlist entries and creating the existing byte-for-byte backup. Troubleshooter treats either source/output activation failure as a profile repair case.
- Installer and registration repair otherwise retain their existing workflows. No output data is removed or overwritten.
- Added/updated regression coverage for no -o, missing output folder, and unchecked output mod. Tests not run in this editing session; run focused Pandora/MO2 tests and then the full suite locally. GitHub Actions remain paused until 2027-01-01. DeepSeek not needed.


- Follow-up audit removed the remaining -o dependency from the dedicated missing-output-folder repair helper and Pandora registration-repair dialog. The repair helper now targets only the fixed `Pandora Output` folder under the selected instance's verified Mods directory. The manual executable-add comment no longer recommends a Pandora -o argument. Regression test also asserts that profile activation enables Pandora Output.


## Pandora Output test-fixture correction (2026-12-17)

- User pulled `ba4dd92` and ran the full local suite: **469 passed, 2 failed** (471 total).
- Both failures were stale fixtures/assertions introduced by the new required-output contract, not evidence that the production checks should be weakened:
  - `test_pandora_profile_activation_reenables_existing_disabled_entry` expected only the Pandora source mod to be enabled, but the approved behavior also enables `Pandora Output`.
  - `test_reports_healthy_only_when_package_profile_and_registration_pass` built a healthy fixture without a `Pandora Output` directory or enabled profile entry, so the new health check correctly marked it unhealthy.
- Updated `qt-ui/tests/test_mo2_tool_integration.py` to expect both managed profile entries while preserving unrelated entries.
- Updated `qt-ui/tests/test_pandora_health.py` healthy fixture to create the dedicated output directory and enable it; the healthy result now expects four checks and asserts the output check passes.
- Added explicit health regressions for a missing output directory and a disabled `Pandora Output` profile entry.
- Commits made on the canonical branch only:
  - `96df0740d8b77044d2410cc3970fd8d3596ae0ff` — update profile activation expectation.
  - `c0e8bd5b49d35020e61fd0f628efd15ef087369f` — correct healthy Pandora health fixture.
  - `4d37e69671b6d9ec8fcbae910be4efd60025a484` — add missing/disabled output health tests.
  - `9bbead12d0df3c8120a715bc004dcdef050ddfd1` — correct newline escaping in the disabled-output test fixture.
- **Validation pending:** expected full suite is now **473 tests**. Run focused Pandora tests and then the full suite locally. Do not claim these commits pass until the user reports the run.
- GitHub Actions remain paused until 2027-01-01; do not trigger. DeepSeek is not needed.
- Preserve all Pandora Output/generated data, AppID 489830 prefix/saves, physical Skyrim files, `main`, and untracked local experiments/crash dumps/caches. No destructive cleanup or live-instance repair has been performed in this pass.


## Local Pandora Output validation passed (2026-12-17)

- User pulled the updated branch and ran all requested focused suites plus the complete test suite on CachyOS.
- Results:
  - `test_mo2_tool_integration.py`: **20 passed**.
  - `test_pandora_health.py`: **9 passed**.
  - `test_pandora_troubleshooter_contract.py`: **8 passed**.
  - `test_mo2_pandora_transaction.py`: **2 passed**.
  - Full suite: **473 passed, 0 failures, 0 errors** in 0.864s.
- This validates the profile activation expectation, required Pandora Output health gate, missing/disabled output regressions, troubleshooter contract, and transaction tests in the local automated suite.
- Next phase is real application acceptance, not more fixture edits:
  1. Refresh/reopen Wyrd after each troubleshooting session so displayed status is not stale.
  2. Open the exact intended MO2 instance and verify both `Pandora Behaviour Engine` and `Pandora Output` are enabled in the selected profile.
  3. Verify the selected profile's MO2 Output setting routes to the dedicated `Pandora Output` mod.
  4. Verify Pandora's registered executable has no `-o` argument.
  5. Launch Pandora once; confirm Wyrd shows a live progress/loader state rather than a frozen "Not Responding" UI.
  6. After completion, inspect generated files in `Pandora Output`; do not clean, replace, or overwrite existing output.
  7. If any step fails, capture the complete dialog and relevant Wyrd log, then troubleshoot the specific failure. Refresh Wyrd after each troubleshooting session.
- Do not repeatedly reinstall Pandora. Do not run GitHub Actions (paused until 2027-01-01). DeepSeek not needed.
- Preserve Pandora Output/generated data, AppID 489830 prefix/saves, physical Skyrim files, `main`, and all untracked local work.


## 2026-12-17 — MO2 2.5.2 URL-encoded Pandora output mapping diagnosis

User supplied three profile `settings.ini` files after the Pandora health indicator remained red following refresh.

- First profile contains:
  `[custom_overwrites]`
  `Pandora%20Behaviour%20Engine=Pandora Output`
- The other two supplied profile settings files contain no `[custom_overwrites]` section.
- Root cause confirmed for the first instance: MO2 stores the executable-title key URL-encoded (`%20` for spaces), while Wyrd previously looked up the literal title `Pandora Behaviour Engine`. This caused a false output-routing failure even though MO2's UI showed Pandora Output.
- Fixed `qt-ui/mo2_profile_output.py` to URL-decode keys while reading and matching; writes now URL-encode the title consistently, including when creating a new section. Existing encoded entries are recognized and updated without creating duplicate logical keys.
- Added regression test `test_reads_mo2_url_encoded_executable_title_key` in `qt-ui/tests/test_mo2_profile_output.py`.
- Commits:
  - `74b5cf0a8639cdef60205e2cf03eac6b2e9012d5` decode MO2 executable output mapping keys.
  - `ff56ce272f44ea10e6aa412ed2d07ef8c52924c8` encode newly written mapping keys.
  - `79afe51b7b3fc2c456ae3647406ed6d2ac60f680` add URL-encoded mapping regression test.
- Tests have NOT yet been run locally after these commits. Do not claim they pass until the user runs them or a local test environment is available.
- Separate known UX/health issue: third MO2 instance has no Pandora installation, but Wyrd paints its Pandora status red and lists missing package/profile/registration as errors. Desired behavior: an instance without Pandora installed should be neutral `Not installed`, not `Needs attention`. Do not install Pandora into that instance. Audit the per-instance health/UI aggregation and add tests for this neutral state.
- User's first instance is the only instance being tested for Pandora runtime. Do not ask them to reinstall, modify unrelated profiles, or launch Pandora until the updated reader is pulled and the first-instance status is rechecked.
- Preserve all existing output data, MO2 profile settings and backups. No GitHub Actions; user paused Actions until 2027-01-01. DeepSeek is not needed.


## 2026-12-17 — Optional Pandora state for other MO2 instances

User confirmed the URL-encoded output-routing fix appears to work. Next requested behavior: other MO2 instances where Pandora was never installed, or where Wyrd-managed Pandora was completely removed, must not show red health errors.

Implemented on `feature/pandora-output-registry-backups`:
- `qt-ui/pandora_health.py`: when the Pandora package folder is genuinely absent and MO2 executable inventory is readable with no Pandora registration, return `ok=True`, `status="not_installed"`, empty checks, and a neutral explanatory tooltip. If a stale Pandora executable registration remains or inventory cannot be verified, normal attention checks continue; do not misclassify partial installs as absent.
- `qt-ui/tests/test_pandora_health.py`: added tests for absent package + no registration (neutral) and absent package + stale registration (still needs attention).
- `qt-ui/mo2_tool_workflow.py`: Pandora tool card now says `Not installed in this MO2 instance` when no Pandora executable is registered, rather than a generic zero-registration warning.
- Commits:
  - `dd22a716973c3c9d0cf804d66d417965c0c89b12` health optional state.
  - `f6398cc8c47030323c2d9c7617203599313ae05e` regression tests.
  - `fd827f7bdf51d20c6c02ab3d81be65db6a639951` neutral card label.
- These tests have NOT been run locally yet. Ask user to pull and run `python -m unittest tests.test_pandora_health` from `qt-ui` (or their normal project test command) before claiming validation.
- Verify UI for (a) instance never had Pandora, (b) instance after Wyrd Remove Pandora, (c) partially removed package with stale registration. Expected: (a)/(b) neutral Not installed; (c) Needs attention.
- Do not install Pandora into other instances. Preserve Pandora Output and generated files. No CI until 2027-01-01; DeepSeek not needed.


## 2026-12-17 — Full environment refresh after Pandora mutations

User confirmed Pandora removal from the second MO2 instance works and its status becomes green, but identified that install/remove operations do not visibly refresh all related UI state. Existing handlers called only `refresh_mo2_tool_inventory()`, which updates the executable table but does not guarantee a full environment/instance rescan.

- Added `_refresh_pandora_environment()` in `qt-ui/mo2_tool_workflow.py`.
- It calls the established `self.refresh_all()` flow (same pattern already used by SKSE environment refresh), logs refresh exceptions without masking the completed Pandora operation, then refreshes the MO2 instance picker and executable inventory.
- Pandora workflow's prior inventory-only refresh calls now use this full refresh helper, covering install success/failure, remove success/failure, registration repair, output-folder repair, troubleshooting completion, and tool process completion paths.
- Commits:
  - `51d8aeba47ee6ec900d53763d0d0d4cb775e9911` initial full refresh wiring.
  - `45d68d2f14fb0a7f1cb0d5083fe420c673d5eaf6` fix refresh dispatch to avoid recursive refresh calls.
- Verify no recursion: `_refresh_mo2_tool_instance_picker()` must continue to call `refresh_mo2_tool_inventory()`; `_refresh_pandora_environment()` calls `refresh_all()`, then picker, then inventory.
- Local tests have NOT yet been run after these refresh changes. Run the relevant Pandora/MO2 tests and manually confirm install/remove refresh the instance status without a manual refresh click.
- Preserve Pandora Output and generated data. No GitHub Actions until 2027-01-01; DeepSeek not needed.

## 2026-12-17 — Pandora UI polish and backup inventory verification

Active branch remains \`feature/pandora-output-registry-backups\`. Do not touch \`main\`.

### User-verified Pandora state
- Pandora health error handling is behaving correctly.
- Pandora troubleshooting/repair works as expected.
- Pandora removal from a second MO2 instance correctly returns its indicator to neutral/green.
- Targeted local suites passed after correcting a malformed test fixture:
  - \`python -m unittest tests.test_mo2_profile_output\`: 7/7 passed.
  - \`python -m unittest tests.test_pandora_health\`: 11/11 passed.
- Earlier full discovery ran 369 tests but could not import 18 Qt-dependent test modules because the invoked system Python lacked PySide6. It also exposed the fixture issue above, now fixed. Do not treat those PySide6 import errors as production failures.
- Automatic full environment refresh after Pandora install/remove was wired in commits \`51d8aeb\`, \`45d68d2\`; user still needs to validate this behavior in the running UI.

### UI changes in this session
- Removed the duplicate generic per-instance MO2 Repair button and its now-unused folder-repair dialog code: \`7e4d66c\`.
- Pandora page now displays only one of Install Pandora / Remove Pandora based on the selected instance's executable inventory:
  - No Pandora executable registered: show Install, hide Remove.
  - Pandora executable registered: show Remove, hide Install.
  - Remove defaults hidden before the first inventory refresh.
- Updated stale Pandora description: output routing is through MO2 profile output routing; do not add a Pandora \`-o\` argument.
- Commits: \`fdedd2d\`, \`7cf69e0\`, \`05e476a\`.

### Backup Manager audit
- Pandora profile \`settings.ini.wyrd-output-backup-<timestamp>-<sha256-prefix>\` files are already discovered by \`backup_manager._mo2_profile_output_backup_inventory()\`.
- They are surfaced as \`MO2 profile settings\` entries in the central Backup Manager via \`discover_wyrd_backups()\`.
- Valid hash-suffixed backups are restorable/deletable after process-quiescence checks; legacy timestamp-only or hash-mismatched copies remain protected.
- Restore preserves the current \`settings.ini\` as a safety backup before replacing it, and verifies bytes. Existing tests cover this workflow.
- Added explicit inventory regression test: \`test_settings_ini_output_backup_is_in_central_backup_inventory\`, commit \`6ff4d7f\`.
- Other MO2 recovery families already counted include profile modlist backups and MO2 configuration INI backups. Registry hive backups, Wine appearance/decorations snapshots, Skyrim installation backups, Steam manifest backups, ContentCatalog recovery, ENB state backups and compiler backups are also part of the central inventory where applicable.
- Do not create another backup family or duplicate settings.ini backup mechanism; existing coverage is present.

### Next validation
Run from \`qt-ui/\` using the project's configured Python environment:
\`\`\`bash
python -m unittest tests.test_mo2_profile_settings_backup
python -m unittest tests.test_mo2_profile_output
python -m unittest tests.test_pandora_health
\`\`\`
Then launch Wyrd and confirm:
1. An instance without Pandora shows Install only.
2. An instance with Pandora shows Remove only.
3. Troubleshoot / Repair and Repair Pandora registration remain available and functional.
4. Pandora install/remove still triggers a full environment refresh.
5. Backup Manager lists the Pandora profile settings.ini recovery copies.

Do not run GitHub Actions until 2027-01-01. DeepSeek is not needed for this UI/backup verification. Preserve all existing safety rules: never touch Skyrim AppID 489830 prefix or saves without explicit approval, never alter physical Skyrim game files, preserve generated Pandora Output data, and do not reinstall Pandora just for testing.

## 2026-12-17 — Simplified Pandora actions (latest)

User clarified the desired scope: no broader UI polish now. Only make the Pandora actions unambiguous.

- Install / Remove is now based on actual Pandora package presence in the currently selected MO2 instance's Mods directory, not merely whether an executable is registered.
  - Package absent: show Install Pandora only.
  - Package present (even if registration is broken): show Remove Pandora only.
  - This prevents an installed-but-unregistered package from incorrectly showing Install.
- Removed the separate "Repair Pandora registration" button from the Pandora page. Keep the single "Troubleshoot / Repair" action as the repair entry point.
- The MO2 home/instance card now has a clearly labelled "Troubleshoot" button when Pandora health needs attention; it opens the existing per-instance troubleshooter flow.
- No Pandora installation/removal logic was rewritten. The existing safe troubleshooting/repair workflow remains the implementation.
- Commits:
  - \`2c2ebac\` — determine install/remove visibility from package presence.
  - \`2c80940\` — remove duplicate registration-repair button.
  - \`298c181\` — make home instance-card troubleshooting action explicit.
- Validate with the local Python environment:
  \`\`\`bash
  python -m unittest tests.test_pandora_health
  python -m unittest tests.test_mo2_profile_output
  python -m unittest tests.test_mo2_profile_settings_backup
  \`\`\`
- UI checks: selected instance without package shows Install only; selected instance with package shows Remove only, including broken registration; a health warning on the home instance card exposes Troubleshoot; Pandora page has only one Troubleshoot / Repair action.

### 2026-12-17 — Final small Pandora UI correction
- Home instance-card Pandora Troubleshoot button now displays a spanner icon (\`🔧\`) instead of the word label; its tooltip and accessible name retain the Troubleshoot meaning.
- Fixed the Pandora health tooltip separator: source had a double-escaped \`\\n\\n\`, which displayed literal backslash-n characters. It now uses real Python newline escapes (\`"\n\n"\`) so the detail begins on a new paragraph.
- User confirmed Pandora install and removal both work correctly. Do not reopen or refactor those workflows.
- Commit: \`841c9a7\`.

## V2 backlog — Pandora updater
- Add a dedicated **Update Pandora** capability in V2.
- It should check the currently installed Pandora version against the latest supported/release version, show the proposed version and release notes, and require explicit user confirmation before updating.
- Preserve the existing Pandora Output mod and all generated files. Preserve the current MO2 profile's output routing and executable registration where valid; verify them after update.
- Back up any MO2 profile/configuration files that the update workflow must change, using the existing Backup Manager ownership/hash conventions.
- Require MO2 to be closed, use a staged download and package verification, and fail safely without replacing the working installation if validation fails.
- Do not implement this during the current V1 cleanup. Pandora install/remove and troubleshooting are already working; leave them stable.
