# Wyrd MO2 Tool Integration — Handoff

Repository: https://github.com/JaspreetSingh199/Wyrd
Working branch: `v1-extension-mo2-tool-integration`
Latest branch head before this handoff update:
`b6567781d6e8c1e5b4df555a08d964a77e540706`

Do not modify `main`. Keep all work on the branch above unless the user
explicitly directs otherwise. Do not merge or open a PR unless asked.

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
Maintenance page. The sidebar now labels this page **Maintenance** rather than
Troubleshooting. Maintenance retains the ReShade repair panel, MO2 diagnostics,
Skyrim registry repair, Proton/audio diagnostics and recovery controls.

The MO2 Tools work is implemented in:
- `qt-ui/mo2_tool_integration.py`
- `qt-ui/mo2_tool_workflow.py`
- `qt-ui/ui_pages.py`
- `qt-ui/tests/test_mo2_tool_integration.py`
- `docs/research/MO2-TOOL-INTEGRATION-RD.md`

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
