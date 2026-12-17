from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mo2_tool_integration as tools
from pandora_manager import enable_pandora_in_selected_profile, PANDORA_MOD_DIR


class Mo2ToolFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / "prefix"
        self.drive_c = self.prefix / "pfx/drive_c"
        self.users = self.drive_c / "users"
        self.dosdevices = self.prefix / "pfx/dosdevices"
        self.install = self.drive_c / "Modding/MO2"
        self.mods = self.install / "mods"
        self.profile = self.install / "profiles/Default"
        self.game = self.root / "Skyrim Special Edition"
        self.game_data = self.game / "Data"
        self.external_tools = self.root / "External Tools"
        self.prefix.mkdir(parents=True)
        self.users.mkdir(parents=True)
        self.dosdevices.mkdir(parents=True)
        self.install.mkdir(parents=True)
        self.mods.mkdir(parents=True)
        self.profile.mkdir(parents=True)
        self.game_data.mkdir(parents=True)
        self.external_tools.mkdir(parents=True)
        self.dosdevices.joinpath("c:").symlink_to(self.drive_c, target_is_directory=True)
        self.dosdevices.joinpath("z:").symlink_to(self.root, target_is_directory=True)
        (self.install / "ModOrganizer.exe").write_bytes(b"MO2 fixture")
        (self.game / "SkyrimSE.exe").write_bytes(b"Skyrim fixture")
        (self.profile / "modlist.txt").write_text(
            "+Pandora Behaviour Engine\n+Pandora Output\n+BodySlide and Outfit Studio\n", encoding="utf-8"
        )
        (self.profile / "settings.ini").write_text(
            "[custom_overwrites]\nPandora Behaviour Engine=Pandora Output\n", encoding="utf-8"
        )
        self.instance = {
            "name": "Portable",
            "path": str(self.install),
            "is_skyrim_se": True,
            "selected_profile": "Default",
            "selected_profile_path": str(self.profile),
            "selected_profile_status": "verified",
            "storage": {
                "mods": {"path": str(self.mods), "status": "available"},
            },
        }
        self.pandora_mod = self.mods / "Pandora Behaviour Engine"
        self.pandora_mod.mkdir()
        self.pandora_exe = self.pandora_mod / "Pandora Behaviour Engine.exe"
        self.pandora_exe.write_bytes(b"Pandora fixture")
        self.output_mod = self.mods / "Pandora Output"
        self.output_mod.mkdir()


    def test_pandora_install_enables_only_wyrd_mod_in_selected_profile(self):
        original = "+Pandora Behaviour Engine\n+BodySlide and Outfit Studio\n"
        modlist = self.profile / "modlist.txt"
        modlist.write_text(original, encoding="utf-8")
        result = enable_pandora_in_selected_profile(self.instance, self.prefix)
        self.assertTrue(result["ok"])
        self.assertTrue(result["changed"])
        updated = modlist.read_text(encoding="utf-8")
        self.assertIn("+" + PANDORA_MOD_DIR, updated)
        self.assertIn("+Pandora Behaviour Engine", updated)
        self.assertIn("+Pandora Output", updated)
        self.assertIn("+BodySlide and Outfit Studio", updated)
        self.assertEqual(Path(result["backup"]).read_text(encoding="utf-8"), original)

    def test_pandora_profile_activation_reenables_existing_disabled_entry(self):
        modlist = self.profile / "modlist.txt"
        modlist.write_text("-" + PANDORA_MOD_DIR + "\n+Other Mod\n", encoding="utf-8")
        result = enable_pandora_in_selected_profile(self.instance, self.prefix)
        self.assertTrue(result["changed"])
        self.assertEqual(modlist.read_text(encoding="utf-8"), "+" + PANDORA_MOD_DIR + "\n+Other Mod\n+Pandora Output\n")

    def test_pandora_profile_activation_refuses_unverified_or_external_profile(self):
        outside = self.root / "outside-profile"
        outside.mkdir()
        outside_modlist = outside / "modlist.txt"
        outside_modlist.write_text("+Other Mod\n", encoding="utf-8")
        instance = dict(self.instance, selected_profile_path=str(outside))
        with self.assertRaises(Exception):
            enable_pandora_in_selected_profile(instance, self.prefix)
        self.assertEqual(outside_modlist.read_text(encoding="utf-8"), "+Other Mod\n")
        unverified = dict(self.instance, selected_profile_status="unverified")
        with self.assertRaises(Exception):
            enable_pandora_in_selected_profile(unverified, self.prefix)

    def win(self, path: Path, drive: str | None = None) -> str:
        if drive is None:
            try:
                path.relative_to(self.drive_c)
                drive = "C"
            except ValueError:
                drive = "Z"
        root = self.drive_c if drive.upper() == "C" else self.root
        relative = path.relative_to(root)
        return drive.upper() + ":\\" + str(relative).replace("/", "\\")

    def pandora_entry(self) -> dict:
        return {
            "title": "Pandora Behaviour Engine",
            "binary": self.win(self.pandora_exe),
            "arguments": "",
            "working_directory": "",
        }

    def test_classifies_known_generators_and_generic_executables(self):
        self.assertEqual(tools._classify_tool("Pandora", "Pandora Behaviour Engine.exe"), "pandora")
        self.assertEqual(tools._classify_tool("BodySlide x64", "BodySlide x64.exe"), "bodyslide")
        self.assertEqual(tools._classify_tool("Outfit Studio", "OutfitStudio.exe"), "outfit_studio")
        self.assertEqual(tools._classify_tool("TexGen", "TexGenx64.exe"), "texgen")
        self.assertEqual(tools._classify_tool("DynDOLOD", "DynDOLODx64.exe"), "dyndolod")
        self.assertEqual(tools._classify_tool("Notepad", "notepad.exe"), "custom")
        self.assertEqual(tools._classify_tool("WyrdHi", "WyrdHi.exe"), "custom")
        self.assertEqual(tools._classify_tool("Pandora", "cmd.exe"), "custom")
        self.assertIsNone(tools._classify_tool("Readme", "readme.txt"))
        self.assertIsNone(tools._classify_tool("", "WyrdHi.exe"))

    def test_custom_executable_is_verified_with_common_profile_and_path_checks(self):
        custom_binary = self.external_tools / "WyrdHi.exe"
        custom_binary.write_bytes(b"WyrdHi fixture")
        entry = {
            "title": "WyrdHi",
            "binary": self.win(custom_binary, "Z"),
            "arguments": "",
            "working_directory": self.win(self.external_tools, "Z"),
        }
        verified = tools.verify_mo2_tool_entry(
            self.instance, entry, self.prefix, self.game
        )
        self.assertEqual(verified["tool_id"], "custom")
        self.assertEqual(verified["tool_name"], "Custom executable")
        self.assertTrue(verified["run_allowed"], verified["reason"])
        self.assertTrue(any("does not validate" in item for item in verified["warnings"]))

    def test_custom_executable_inside_selected_instance_directory_is_allowed(self):
        tools_dir = self.install / "explorer++"
        tools_dir.mkdir()
        custom_binary = tools_dir / "Explorer++.exe"
        custom_binary.write_bytes(b"Explorer++ fixture")
        entry = {
            "title": "Explore Virtual Folder",
            "binary": self.win(custom_binary, "C"),
            "arguments": "",
            "working_directory": self.win(tools_dir, "C"),
        }
        verified = tools.verify_mo2_tool_entry(
            self.instance, entry, self.prefix, self.game
        )
        self.assertTrue(verified["run_allowed"], verified["reason"])
        self.assertEqual(
            verified["source"], "External tool in selected MO2 instance directory"
        )

    def test_custom_executable_requires_verified_profile_and_blocks_game_launchers(self):
        custom_binary = self.external_tools / "WyrdHi.exe"
        custom_binary.write_bytes(b"WyrdHi fixture")
        entry = {"title": "WyrdHi", "binary": self.win(custom_binary, "Z")}
        unverified_instance = dict(self.instance, selected_profile_status="not-selected")
        blocked = tools.verify_mo2_tool_entry(
            unverified_instance, entry, self.prefix, self.game
        )
        self.assertFalse(blocked["run_allowed"])
        self.assertIn("profile is not verified", blocked["reason"])

        skyrim_entry = {"title": "Skyrim Special Edition", "binary": self.win(self.game / "SkyrimSE.exe", "Z")}
        blocked_game = tools.verify_mo2_tool_entry(
            self.instance, skyrim_entry, self.prefix, self.game
        )
        self.assertFalse(blocked_game["run_allowed"])
        self.assertIn("dedicated Skyrim launch controls", blocked_game["reason"])

    def test_inventory_includes_custom_executables_alongside_generators(self):
        custom_binary = self.external_tools / "WyrdHi.exe"
        custom_binary.write_bytes(b"WyrdHi fixture")
        custom_entry = {
            "title": "WyrdHi",
            "binary": self.win(custom_binary, "Z"),
            "arguments": "",
            "working_directory": "",
        }
        live_instance = dict(self.instance, executables=[custom_entry, self.pandora_entry()])
        with patch(
            "mo2_instances.inspect_mo2_instances",
            return_value={"ok": True, "skyrim_instances": [live_instance]},
        ):
            result = tools.inspect_mo2_tool_entries(
                self.instance, self.prefix, self.install, self.game
            )
        self.assertTrue(result["ok"], result.get("message"))
        self.assertEqual(
            {item["tool_id"] for item in result["entries"]},
            {"custom", "pandora"},
        )
        custom = next(item for item in result["entries"] if item["tool_id"] == "custom")
        self.assertTrue(custom["run_allowed"], custom["reason"])

    def test_pandora_requires_enabled_source_mod_and_dedicated_output_mod(self):
        verified = tools.verify_mo2_tool_entry(
            self.instance, self.pandora_entry(), self.prefix, self.game
        )
        self.assertTrue(verified["run_allowed"], verified["reason"])
        self.assertEqual(verified["source"], "Enabled MO2 mod: Pandora Behaviour Engine")

        (self.profile / "modlist.txt").write_text(
            "-Pandora Behaviour Engine\n+BodySlide and Outfit Studio\n", encoding="utf-8"
        )
        disabled = tools.verify_mo2_tool_entry(
            self.instance, self.pandora_entry(), self.prefix, self.game
        )
        self.assertFalse(disabled["run_allowed"])
        self.assertIn("not enabled", disabled["reason"])

        (self.profile / "modlist.txt").write_text(
            "+Pandora Behaviour Engine\n+Pandora Output\n", encoding="utf-8"
        )
        self.output_mod.rename(self.mods / "Pandora Output disabled")
        missing_output = tools.verify_mo2_tool_entry(
            self.instance, self.pandora_entry(), self.prefix, self.game
        )
        self.assertFalse(missing_output["run_allowed"])
        self.assertIn("Pandora Output mod is missing", missing_output["reason"])
        self.output_mod = self.mods / "Pandora Output disabled"
        self.output_mod.rename(self.mods / "Pandora Output")
        (self.profile / "modlist.txt").write_text(
            "+Pandora Behaviour Engine\n-Pandora Output\n", encoding="utf-8"
        )
        disabled_output = tools.verify_mo2_tool_entry(
            self.instance, self.pandora_entry(), self.prefix, self.game
        )
        self.assertFalse(disabled_output["run_allowed"])
        self.assertIn("Pandora Output mod is not enabled", disabled_output["reason"])

    def test_pandora_does_not_require_command_line_output_argument(self):
        verified = tools.verify_mo2_tool_entry(
            self.instance, self.pandora_entry(), self.prefix, self.game
        )
        self.assertTrue(verified["run_allowed"], verified["reason"])
        self.assertEqual(verified["arguments"], "")

    def test_body_slide_is_reported_with_tool_owned_output_warning(self):
        body_mod = self.mods / "BodySlide and Outfit Studio"
        body_mod.mkdir()
        binary = body_mod / "BodySlide x64.exe"
        binary.write_bytes(b"BodySlide fixture")
        entry = {
            "title": "BodySlide x64",
            "binary": self.win(binary),
            "arguments": "",
            "working_directory": "",
        }
        verified = tools.verify_mo2_tool_entry(
            self.instance, entry, self.prefix, self.game
        )
        self.assertTrue(verified["run_allowed"], verified["reason"])
        self.assertTrue(any("Output Path" in item for item in verified["warnings"]))

    def test_texgen_requires_sse_data_path_and_external_staging(self):
        texgen = self.external_tools / "TexGenx64.exe"
        texgen.write_bytes(b"TexGen fixture")
        staging = self.root / "TexGen Output"
        staging.mkdir()
        entry = {
            "title": "TexGen",
            "binary": self.win(texgen, "Z"),
            "arguments": (
                f'-sse -d:"{self.win(self.game_data, "Z")}" '
                f'-o:"{self.win(staging, "Z")}"'
            ),
            "working_directory": self.win(self.external_tools, "Z"),
        }
        verified = tools.verify_mo2_tool_entry(
            self.instance, entry, self.prefix, self.game
        )
        self.assertTrue(verified["run_allowed"], verified["reason"])
        self.assertIn("External executable", verified["source"])

        unsafe = dict(entry)
        unsafe["arguments"] = (
            f'-sse -d:"{self.win(self.game_data, "Z")}" '
            f'-o:"{self.win(self.game, "Z")}"'
        )
        blocked = tools.verify_mo2_tool_entry(
            self.instance, unsafe, self.prefix, self.game
        )
        self.assertFalse(blocked["run_allowed"])
        self.assertIn("outside Skyrim", blocked["reason"])

    def test_dyndolod_requires_sse_data_path_and_external_staging(self):
        dyndolod = self.external_tools / "DynDOLODx64.exe"
        dyndolod.write_bytes(b"DynDOLOD fixture")
        staging = self.root / "DynDOLOD Output"
        staging.mkdir()
        entry = {
            "title": "DynDOLOD",
            "binary": self.win(dyndolod, "Z"),
            "arguments": (
                f'-sse -d:"{self.win(self.game_data, "Z")}" '
                f'-o:"{self.win(staging, "Z")}"'
            ),
            "working_directory": self.win(self.external_tools, "Z"),
        }
        verified = tools.verify_mo2_tool_entry(
            self.instance, entry, self.prefix, self.game
        )
        self.assertEqual(verified["tool_id"], "dyndolod")
        self.assertTrue(verified["run_allowed"], verified["reason"])

        missing_sse = dict(entry, arguments=(
            f'-d:"{self.win(self.game_data, "Z")}" '
            f'-o:"{self.win(staging, "Z")}"'
        ))
        blocked_mode = tools.verify_mo2_tool_entry(
            self.instance, missing_sse, self.prefix, self.game
        )
        self.assertFalse(blocked_mode["run_allowed"])
        self.assertIn("-sse", blocked_mode["reason"])

        unsafe_output = dict(entry, arguments=(
            f'-sse -d:"{self.win(self.game_data, "Z")}" '
            f'-o:"{self.win(self.mods, "C")}"'
        ))
        blocked_output = tools.verify_mo2_tool_entry(
            self.instance, unsafe_output, self.prefix, self.game
        )
        self.assertFalse(blocked_output["run_allowed"])
        self.assertIn("outside Skyrim, the MO2 prefix and MO2 Mods", blocked_output["reason"])

    def test_missing_profile_blocks_external_tool(self):
        texgen = self.external_tools / "TexGenx64.exe"
        texgen.write_bytes(b"TexGen fixture")
        staging = self.root / "TexGen Output"
        staging.mkdir()
        entry = {
            "title": "TexGen",
            "binary": self.win(texgen, "Z"),
            "arguments": (
                f'-sse -d:"{self.win(self.game_data, "Z")}" '
                f'-o:"{self.win(staging, "Z")}"'
            ),
        }
        instance = dict(self.instance, selected_profile_status="not-selected")
        verified = tools.verify_mo2_tool_entry(instance, entry, self.prefix, self.game)
        self.assertFalse(verified["run_allowed"])
        self.assertIn("profile is not verified", verified["reason"])


class Mo2ToolProcessTests(unittest.TestCase):
    def _write_process(self, proc_root: Path, pid: int, parent: int, start_time: int,
                       binary: Path, prefix: Path, token: str | None = None):
        process = proc_root / str(pid)
        process.mkdir()
        (process / "cmdline").write_bytes(
            (str(binary) + "\0").encode()
        )
        (process / "comm").write_text(binary.name, encoding="utf-8")
        (process / "exe").symlink_to(binary)
        fields = ["S", str(parent)] + ["0"] * 17 + [str(start_time)]
        (process / "stat").write_text(
            f"{pid} ({binary.name}) " + " ".join(fields), encoding="utf-8"
        )
        env = [f"STEAM_COMPAT_DATA_PATH={prefix}"]
        if token:
            env.extend(["WYRD_LAUNCHED=1", f"WYRD_LAUNCH_ID={token}"])
        (process / "environ").write_bytes(
            ("\0".join(env) + "\0").encode()
        )
        return process

    def test_process_detection_requires_exact_launch_token_or_mo2_ancestry(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            proc_root = root / "proc"
            proc_root.mkdir()
            prefix = root / "prefix"
            prefix.mkdir()
            binary = root / "Pandora.exe"
            binary.write_bytes(b"tool")
            token = "launch-token"
            self._write_process(proc_root, 100, 1, 1000, binary, prefix, token)
            match = tools.detect_mo2_tool_processes(
                binary, prefix, launch_token=token, proc_root=proc_root
            )
            self.assertEqual([item["pid"] for item in match["processes"]], [100])
            mismatch = tools.detect_mo2_tool_processes(
                binary, prefix, launch_token="different", proc_root=proc_root
            )
            self.assertEqual(mismatch["processes"], [])

    def test_process_detection_can_attribute_child_of_verified_mo2_process(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            proc_root = root / "proc"
            proc_root.mkdir()
            prefix = root / "prefix"
            prefix.mkdir()
            binary = root / "TexGenx64.exe"
            binary.write_bytes(b"tool")
            parent_binary = root / "ModOrganizer.exe"
            parent_binary.write_bytes(b"mo2")
            parent = proc_root / "200"
            parent.mkdir()
            (parent / "stat").write_text(
                "200 (ModOrganizer.exe) " + " ".join(["S", "1"] + ["0"] * 17 + ["900"]),
                encoding="utf-8",
            )
            (parent / "cmdline").write_bytes(b"ModOrganizer.exe\0")
            (parent / "comm").write_text("ModOrganizer.exe", encoding="utf-8")
            self._write_process(proc_root, 201, 200, 1100, binary, prefix)
            match = tools.detect_mo2_tool_processes(
                binary, prefix, ancestor_pid=200, ancestor_start_time=900,
                min_start_time=1000, proc_root=proc_root,
            )
            self.assertEqual([item["pid"] for item in match["processes"]], [201])


class Mo2ToolLaunchTests(unittest.TestCase):
    def test_launch_invokes_mo2_cli_not_the_registered_tool_binary(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = root / "prefix"
            (prefix / "pfx/drive_c/users").mkdir(parents=True)
            install = root / "MO2"
            install.mkdir()
            mo2_exe = install / "ModOrganizer.exe"
            mo2_exe.write_bytes(b"MO2")
            game = root / "Skyrim"
            game.mkdir()
            proton = root / "Proton"
            proton.mkdir()
            (proton / "proton").write_text("#!/bin/sh\n", encoding="utf-8")
            steam = root / "Steam"
            steam.mkdir()
            tool_binary = root / "WyrdHi.exe"
            tool_binary.write_bytes(b"WyrdHi")
            instance = {"name": "Portable", "path": str(install)}
            expected = {
                "title": "WyrdHi",
                "binary": str(tool_binary),
                "tool_name": "Custom executable",
                "tool_id": "custom",
                "run_allowed": True,
                "source": "External executable registered in MO2",
            }
            live = {"ok": True, "instance": instance, "entries": [expected]}
            with (
                patch.object(tools, "inspect_proton_build", return_value={"ok": True}),
                patch.object(tools, "inspect_mo2_tool_entries", return_value=live),
                patch.object(tools, "detect_skyrim_processes", return_value={"ok": True, "processes": []}),
                patch.object(tools, "detect_mo2_processes", return_value={"ok": True, "processes": []}),
                patch.object(tools, "detect_mo2_tool_processes", return_value={"ok": True, "processes": []}),
                patch.object(tools, "_runtime_environment", return_value={}),
                patch.object(tools, "managed_paths", return_value={"root": root / "Wyrd"}),
                patch.object(tools, "_proc_start_time", return_value=123),
                patch("mo2_tool_integration.subprocess.Popen") as popen,
            ):
                popen.return_value.pid = 9876
                result = tools.launch_mo2_tool(
                    instance, expected, prefix, install, game, proton, steam_root_path=steam
                )
            self.assertTrue(result["ok"], result.get("message"))
            command = popen.call_args.args[0]
            self.assertEqual(command[0], str(proton / "proton"))
            self.assertIn(str(mo2_exe), command)
            self.assertIn("--executable", command)
            self.assertEqual(command[-1], expected["title"])
            self.assertNotIn(str(tool_binary), command)
            self.assertTrue(popen.call_args.kwargs["env"]["WYRD_LAUNCH_ID"])
            self.assertEqual(result["wrapper_pid"], 9876)

    def test_launch_fails_closed_when_process_scans_are_unavailable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = root / "prefix"
            (prefix / "pfx/drive_c/users").mkdir(parents=True)
            install = root / "MO2"
            install.mkdir()
            (install / "ModOrganizer.exe").write_bytes(b"MO2")
            game = root / "Skyrim"
            game.mkdir()
            proton = root / "Proton"
            proton.mkdir()
            (proton / "proton").write_text("#!/bin/sh\\n", encoding="utf-8")
            steam = root / "Steam"
            steam.mkdir()
            binary = root / "Pandora.exe"
            binary.write_bytes(b"Pandora")
            instance = {"name": "Portable", "path": str(install)}
            expected = {
                "title": "Pandora Behaviour Engine", "binary": str(binary),
                "tool_name": "Pandora", "tool_id": "pandora", "run_allowed": True,
            }
            live = {"ok": True, "instance": instance, "entries": [expected]}

            scan_failures = (
                ("detect_skyrim_processes", {"ok": False, "processes": []}, "could not verify whether Skyrim"),
                ("detect_mo2_processes", {"ok": False, "processes": []}, "refusing to risk starting a second MO2"),
                ("detect_mo2_tool_processes", {"ok": False, "processes": []}, "could not verify whether this generator"),
            )
            for scanner, failure, message in scan_failures:
                with self.subTest(scanner=scanner):
                    scan_results = {
                        "detect_skyrim_processes": {"ok": True, "processes": []},
                        "detect_mo2_processes": {"ok": True, "processes": []},
                        "detect_mo2_tool_processes": {"ok": True, "processes": []},
                    }
                    scan_results[scanner] = failure
                    with (
                        patch.object(tools, "inspect_proton_build", return_value={"ok": True}),
                        patch.object(tools, "inspect_mo2_tool_entries", return_value=live),
                        patch.object(tools, "detect_skyrim_processes", return_value=scan_results["detect_skyrim_processes"]),
                        patch.object(tools, "detect_mo2_processes", return_value=scan_results["detect_mo2_processes"]),
                        patch.object(tools, "detect_mo2_tool_processes", return_value=scan_results["detect_mo2_tool_processes"]),
                        patch("mo2_tool_integration.subprocess.Popen") as popen,
                    ):
                        result = tools.launch_mo2_tool(
                            instance, expected, prefix, install, game, proton, steam_root_path=steam
                        )
                    self.assertFalse(result["ok"])
                    self.assertIn(message, result["message"])
                    popen.assert_not_called()

    def test_launch_refuses_when_a_different_mo2_instance_is_open(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = root / "prefix"
            (prefix / "pfx/drive_c/users").mkdir(parents=True)
            install = root / "MO2"
            install.mkdir()
            (install / "ModOrganizer.exe").write_bytes(b"MO2")
            game = root / "Skyrim"
            game.mkdir()
            proton = root / "Proton"
            proton.mkdir()
            (proton / "proton").write_text("#!/bin/sh\\n", encoding="utf-8")
            steam = root / "Steam"
            steam.mkdir()
            binary = root / "Pandora.exe"
            binary.write_bytes(b"Pandora")
            instance = {"name": "Portable", "path": str(install)}
            expected = {
                "title": "Pandora Behaviour Engine", "binary": str(binary),
                "tool_name": "Pandora", "tool_id": "pandora", "run_allowed": True,
            }
            live = {"ok": True, "instance": instance, "entries": [expected]}
            with (
                patch.object(tools, "inspect_proton_build", return_value={"ok": True}),
                patch.object(tools, "inspect_mo2_tool_entries", return_value=live),
                patch.object(tools, "detect_skyrim_processes", return_value={"ok": True, "processes": []}),
                patch.object(tools, "detect_mo2_processes", return_value={
                    "ok": True, "processes": [{"pid": 99, "start_time": 999, "command": ["ModOrganizer.exe", "--instance", "Other"]}]
                }),
                patch.object(tools, "detect_mo2_tool_processes", return_value={"ok": True, "processes": []}),
                patch("mo2_tool_integration.subprocess.Popen") as popen,
            ):
                result = tools.launch_mo2_tool(
                    instance, expected, prefix, install, game, proton, steam_root_path=steam
                )
            self.assertFalse(result["ok"])
            self.assertIn("cannot prove it is the selected instance", result["message"])
            popen.assert_not_called()

    def test_launch_refuses_if_the_same_tool_is_already_running(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = root / "prefix"
            (prefix / "pfx/drive_c/users").mkdir(parents=True)
            install = root / "MO2"
            install.mkdir()
            (install / "ModOrganizer.exe").write_bytes(b"MO2")
            game = root / "Skyrim"
            game.mkdir()
            proton = root / "Proton"
            proton.mkdir()
            (proton / "proton").write_text("#!/bin/sh\n", encoding="utf-8")
            steam = root / "Steam"
            steam.mkdir()
            binary = root / "Pandora.exe"
            binary.write_bytes(b"Pandora")
            instance = {"name": "Portable", "path": str(install)}
            expected = {
                "title": "Pandora Behaviour Engine", "binary": str(binary),
                "tool_name": "Pandora", "tool_id": "pandora",
                "run_allowed": True,
            }
            live = {"ok": True, "instance": instance, "entries": [expected]}
            with (
                patch.object(tools, "inspect_proton_build", return_value={"ok": True}),
                patch.object(tools, "inspect_mo2_tool_entries", return_value=live),
                patch.object(tools, "detect_skyrim_processes", return_value={"ok": True, "processes": []}),
                patch.object(tools, "detect_mo2_processes", return_value={"ok": True, "processes": []}),
                patch.object(tools, "detect_mo2_tool_processes", return_value={"ok": True, "processes": [{"pid": 42}]}),
                patch("mo2_tool_integration.subprocess.Popen") as popen,
            ):
                result = tools.launch_mo2_tool(
                    instance, expected, prefix, install, game, proton, steam_root_path=steam
                )
            self.assertFalse(result["ok"])
            self.assertIn("already running", result["message"])
            popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
