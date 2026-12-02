import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from steam_client_downloader import (
    initial_steam_depot_progress,
    inspect_steam_cef_console_bridge,
    inspect_steam_cef_shared_context,
    capture_steam_cef_spew,
    inspect_steam_client_depots,
    probe_steam_cef_console,
    steam_client_content_root_candidates,
    steam_client_content_root_volumes,
    steam_library_roots,
    steam_console_commands,
    validate_steam_depot_progress,
)
from skyrim_depot_catalog import STEAM_DEPOT_IDS, get_downgrade_target


class SteamClientDownloaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.library = self.home / ".local" / "share" / "Steam"
        self.game = self.library / "steamapps" / "common" / "Skyrim Special Edition"
        self.game.mkdir(parents=True)
        # Content-root discovery requires a registered Steam library fixture.
        self._write_libraryfolders(self.library)

    def tearDown(self):
        self.temp.cleanup()

    def test_commands_match_the_pinned_target_manifests_in_depot_order(self):
        target = get_downgrade_target("1.6.1170")
        commands = steam_console_commands("1.6.1170")
        self.assertEqual([item["depot_id"] for item in commands], list(STEAM_DEPOT_IDS))
        self.assertEqual(
            [item["manifest_id"] for item in commands],
            [manifest for _, manifest in target.manifests],
        )
        self.assertEqual(
            commands[0]["command"],
            f"download_depot 489830 489831 {target.manifests[0][1]}",
        )
        self.assertEqual(len(commands), 3)

    def test_finds_standard_linux_steam_content_root(self):
        expected = self.library / "steamapps" / "content" / "app_489830"
        candidates = steam_client_content_root_candidates(self.game, self.home)
        self.assertIn(expected, candidates)

    def test_finds_ubuntu32_nested_steam_content_root(self):
        expected = self.library / "ubuntu12_32" / "steamapps" / "content" / "app_489830"
        candidates = steam_client_content_root_candidates(self.game, self.home)
        self.assertIn(expected, candidates)

    def _write_libraryfolders(self, *libraries):
        lines = ['"libraryfolders"', "{"]
        for index, library in enumerate(libraries):
            lines.extend([
                f'    "{index}"',
                "    {",
                f'        "path" "{Path(library)}"',
                "    }",
            ])
        lines.append("}")
        config = self.library / "steamapps" / "libraryfolders.vdf"
        config.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return config

    def test_reads_multiple_registered_linux_steam_libraries(self):
        second = self.root / "SteamLibraryTwo"
        (second / "steamapps").mkdir(parents=True)
        self._write_libraryfolders(self.library, second)

        roots = steam_library_roots(self.game, self.home)

        self.assertEqual(set(roots), {self.library.resolve(), second.resolve()})

    def test_libraryfolders_without_path_entries_fail_closed(self):
        config = self.library / "steamapps" / "libraryfolders.vdf"
        config.write_text('"libraryfolders" { "0" { "apps" {} } }', encoding="utf-8")

        with self.assertRaisesRegex(RuntimeError, "no readable registered library paths"):
            steam_library_roots(self.game, self.home)

    def test_registered_symlink_library_is_rejected(self):
        outside = self.root / "outside-library"
        (outside / "steamapps").mkdir(parents=True)
        link = self.root / "linked-library"
        link.symlink_to(outside, target_is_directory=True)
        self._write_libraryfolders(self.library, link)

        with self.assertRaisesRegex(RuntimeError, "is a symlink"):
            steam_library_roots(self.game, self.home)

    def test_download_volume_falls_back_to_detected_game_library(self):
        self._write_libraryfolders(self.library)

        volumes = steam_client_content_root_volumes(self.game, self.home)

        self.assertEqual(volumes, (self.library.resolve(),))

    def test_existing_content_root_selects_its_registered_library_volume(self):
        second = self.root / "SteamLibraryTwo"
        (second / "steamapps").mkdir(parents=True)
        self._write_libraryfolders(self.library, second)
        content = second / "steamapps" / "content" / "app_489830"
        content.mkdir(parents=True)

        volumes = steam_client_content_root_volumes(self.game, self.home)

        self.assertEqual(volumes, (content.resolve(),))

    def test_multiple_existing_registered_content_roots_are_ambiguous(self):
        second = self.root / "SteamLibraryTwo"
        (second / "steamapps").mkdir(parents=True)
        self._write_libraryfolders(self.library, second)
        (self.library / "steamapps" / "content" / "app_489830").mkdir(parents=True)
        (second / "steamapps" / "content" / "app_489830").mkdir(parents=True)

        with self.assertRaisesRegex(RuntimeError, "multiple registered libraries"):
            steam_client_content_root_volumes(self.game, self.home)

    def _make_depots(self, root, depot_ids=STEAM_DEPOT_IDS):
        for depot_id in depot_ids:
            depot = root / f"depot_{depot_id}"
            depot.mkdir(parents=True, exist_ok=True)
            (depot / "payload.bin").write_bytes(depot_id.encode())

    def test_inspection_requires_all_three_nonempty_depots(self):
        content = self.library / "steamapps" / "content" / "app_489830"
        self._make_depots(content, STEAM_DEPOT_IDS[:2])
        result = inspect_steam_client_depots(self.game, "1.6.1170", self.home / "unused")
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "missing")

        result = inspect_steam_client_depots(self.game, "1.6.1170", content)
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "incomplete")
        self.assertEqual(result["missing_depots"], ["489833"])

    def test_inspection_accepts_complete_depots_without_writing_to_them(self):
        content = self.library / "ubuntu12_32" / "steamapps" / "content" / "app_489830"
        self._make_depots(content)
        before = {
            path: path.read_bytes()
            for path in content.rglob("payload.bin")
        }
        result = inspect_steam_client_depots(self.game, "1.6.640", content)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(set(result["depot_directories"]), set(STEAM_DEPOT_IDS))
        self.assertEqual(before, {path: path.read_bytes() for path in before})

    def test_inspection_rejects_symlinked_depot_directory(self):
        content = self.library / "steamapps" / "content" / "app_489830"
        content.mkdir(parents=True)
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "payload.bin").write_bytes(b"unsafe")
        (content / "depot_489831").symlink_to(outside, target_is_directory=True)
        result = inspect_steam_client_depots(self.game, "1.6.1170", content)
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "failed")


    def test_initial_progress_marks_only_the_first_command_as_copied(self):
        progress = initial_steam_depot_progress(
            "1.6.1170", first_command_copied=True
        )
        self.assertEqual(
            progress,
            {
                "489831": {"copied": True, "complete": False},
                "489832": {"copied": False, "complete": False},
                "489833": {"copied": False, "complete": False},
            },
        )

    def test_legacy_command_counter_migrates_to_confirmed_per_depot_state(self):
        progress = validate_steam_depot_progress(
            "1.6.1170", legacy_commands_copied=2
        )
        self.assertEqual(progress["489831"], {"copied": True, "complete": True})
        self.assertEqual(progress["489832"], {"copied": True, "complete": False})
        self.assertEqual(progress["489833"], {"copied": False, "complete": False})

    def test_progress_rejects_copying_later_depot_before_previous_is_complete(self):
        progress = initial_steam_depot_progress(
            "1.6.1170", first_command_copied=True
        )
        progress["489832"]["copied"] = True
        with self.assertRaisesRegex(ValueError, "previous depot is confirmed complete"):
            validate_steam_depot_progress("1.6.1170", progress)

    def test_progress_accepts_ordered_copy_and_completion_of_all_three_depots(self):
        progress = initial_steam_depot_progress(
            "1.6.1170", first_command_copied=True
        )
        for depot_id in STEAM_DEPOT_IDS:
            progress[depot_id]["complete"] = True
            next_index = STEAM_DEPOT_IDS.index(depot_id) + 1
            if next_index < len(STEAM_DEPOT_IDS):
                progress[STEAM_DEPOT_IDS[next_index]]["copied"] = True

        validated = validate_steam_depot_progress("1.6.1170", progress)
        self.assertEqual(tuple(validated), STEAM_DEPOT_IDS)
        self.assertTrue(all(item["copied"] and item["complete"] for item in validated.values()))

    def test_progress_rejects_completion_without_copying(self):
        progress = initial_steam_depot_progress("1.6.1170")
        progress["489831"]["complete"] = True
        with self.assertRaisesRegex(ValueError, "before its command is copied"):
            validate_steam_depot_progress("1.6.1170", progress)

    def test_progress_requires_exact_depot_ids_and_boolean_state(self):
        with self.assertRaisesRegex(ValueError, "does not match the selected target"):
            validate_steam_depot_progress("1.6.1170", {"489831": {}})
        progress = initial_steam_depot_progress("1.6.1170")
        progress["489831"]["copied"] = 1
        with self.assertRaisesRegex(ValueError, "is invalid"):
            validate_steam_depot_progress("1.6.1170", progress)

    def test_inspection_rejects_multiple_candidate_roots(self):
        standard = self.library / "steamapps" / "content" / "app_489830"
        nested = self.library / "ubuntu12_32" / "steamapps" / "content" / "app_489830"
        self._make_depots(standard)
        self._make_depots(nested)
        result = inspect_steam_client_depots(self.game, "1.6.1170")
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "ambiguous")


if __name__ == "__main__":
    unittest.main()


class SteamCefProbeTests(unittest.TestCase):
    def test_refuses_non_loopback_hosts(self):
        result = probe_steam_cef_console(host="192.168.1.20")
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "refused")

    def test_rejects_invalid_ports_and_timeout(self):
        self.assertEqual(probe_steam_cef_console(ports=(0,))["state"], "invalid")
        self.assertEqual(probe_steam_cef_console(timeout=10)["state"], "invalid")

    def test_reports_missing_debug_endpoint(self):
        with patch("urllib.request.urlopen", side_effect=OSError("connection refused")) as open_url:
            result = probe_steam_cef_console(ports=(1,), timeout=0.1)
        open_url.assert_called_once()
        self.assertEqual(result["state"], "not-enabled")

    def test_finds_shared_js_context(self):
        import json
        body = [{
            "type": "service_worker",
            "title": "SharedJSContext",
            "url": "steam://shared",
            "webSocketDebuggerUrl": "ws://127.0.0.1:8080/devtools/page/1",
        }]
        class FakeResponse:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size): return json.dumps(body).encode()
        with patch("urllib.request.urlopen", return_value=FakeResponse()):
            result = probe_steam_cef_console(ports=(8080,))
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "endpoint-found")

    def test_does_not_treat_other_cef_targets_as_shared_context(self):
        import json
        body = [{
            "type": "page",
            "title": "Steam Store",
            "url": "https://store.steampowered.com",
            "webSocketDebuggerUrl": "ws://127.0.0.1:8080/devtools/page/1",
        }]
        class FakeResponse:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size): return json.dumps(body).encode()
        with patch("urllib.request.urlopen", return_value=FakeResponse()):
            result = probe_steam_cef_console(ports=(8080,))
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "targets-found")

    def test_bridge_report_requires_exec_and_spew_methods(self):
        working = inspect_steam_cef_console_bridge({
            "console_type": "object",
            "exec_command_type": "function",
            "register_spew_type": "function",
        })
        self.assertTrue(working["ok"])
        missing = inspect_steam_cef_console_bridge({
            "console_type": "object",
            "exec_command_type": "undefined",
            "register_spew_type": "undefined",
        })
        self.assertFalse(missing["ok"])

    def test_probe_is_read_only_and_never_executes_console_commands(self):
        import inspect
        source = inspect.getsource(probe_steam_cef_console)
        self.assertNotIn("ExecCommand(", source)
        self.assertNotIn("subprocess", source)


class SteamCefSharedContextInspectionTests(unittest.TestCase):
    def _targets(self, websocket_url="ws://127.0.0.1:8080/devtools/page/shared"):
        return [{
            "type": "service_worker",
            "title": "SharedJSContext",
            "url": "steam://shared",
            "webSocketDebuggerUrl": websocket_url,
        }]

    def _response(self, payload):
        import json
        class FakeResponse:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size): return json.dumps(payload).encode("utf-8")
        return FakeResponse()

    def _cdp_result(self, value):
        import json
        return json.dumps({
            "id": 7401,
            "result": {
                "result": {
                    "type": "object",
                    "value": value,
                }
            },
        })

    def test_inspects_only_types_of_steam_console_bridge_members(self):
        import sys
        from types import SimpleNamespace
        targets = self._targets()
        result_value = {
            "console_type": "object",
            "exec_command_type": "function",
            "register_spew_type": "function",
        }

        class FakeWebSocket:
            def __init__(self):
                self.sent = []
                self.closed = False
            def send(self, payload): self.sent.append(payload)
            def recv(self): return self_test._cdp_result(result_value)
            def settimeout(self, timeout): self.timeout = timeout
            def close(self): self.closed = True

        fake_socket = FakeWebSocket()
        self_test = self
        fake_module = SimpleNamespace(
            create_connection=lambda *args, **kwargs: fake_socket
        )
        with patch("urllib.request.urlopen", side_effect=[
            self._response(targets), self._response(targets)
        ]), patch.dict(sys.modules, {"websocket": fake_module}):
            result = inspect_steam_cef_shared_context(ports=(8080,))

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], "bridge-detected")
        self.assertEqual(result["exec_command_type"], "function")
        self.assertEqual(result["register_spew_type"], "function")
        self.assertEqual(len(fake_socket.sent), 1)
        message = __import__("json").loads(fake_socket.sent[0])
        self.assertEqual(message["method"], "Runtime.evaluate")
        expression = message["params"]["expression"]
        self.assertIn("typeof consoleObject?.ExecCommand", expression)
        self.assertIn("typeof consoleObject?.RegisterForSpewOutput", expression)
        self.assertNotIn("ExecCommand(", expression)
        self.assertTrue(fake_socket.closed)

    def test_refuses_websocket_target_outside_loopback(self):
        import sys
        from types import SimpleNamespace
        targets = self._targets("ws://192.168.1.10:8080/devtools/page/shared")
        fake_module = SimpleNamespace(
            create_connection=lambda *args, **kwargs: self.fail("must not connect to non-loopback")
        )
        with patch("urllib.request.urlopen", side_effect=[
            self._response(targets), self._response(targets)
        ]), patch.dict(sys.modules, {"websocket": fake_module}):
            result = inspect_steam_cef_shared_context(ports=(8080,))
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "unsafe-websocket-url")

    def test_reports_bridge_unavailable_when_exec_or_spew_is_missing(self):
        import sys
        from types import SimpleNamespace
        targets = self._targets()
        socket = type("FakeWebSocket", (), {
            "send": lambda self, payload: None,
            "recv": lambda self: self_test._cdp_result({
                "console_type": "object",
                "exec_command_type": "undefined",
                "register_spew_type": "undefined",
            }),
            "settimeout": lambda self, timeout: None,
            "close": lambda self: None,
        })()
        self_test = self
        fake_module = SimpleNamespace(
            create_connection=lambda *args, **kwargs: socket
        )
        with patch("urllib.request.urlopen", side_effect=[
            self._response(targets), self._response(targets)
        ]), patch.dict(sys.modules, {"websocket": fake_module}):
            result = inspect_steam_cef_shared_context(ports=(8080,))
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "bridge-unavailable")

    def test_cdp_endpoint_must_match_discovered_loopback_port(self):
        import sys
        from types import SimpleNamespace
        targets = self._targets("ws://127.0.0.1:8081/devtools/page/shared")
        fake_module = SimpleNamespace(
            create_connection=lambda *args, **kwargs: self.fail("must not connect to other port")
        )
        with patch("urllib.request.urlopen", side_effect=[
            self._response(targets), self._response(targets)
        ]), patch.dict(sys.modules, {"websocket": fake_module}):
            result = inspect_steam_cef_shared_context(ports=(8080,))
        self.assertEqual(result["state"], "unsafe-websocket-url")



class SteamCefSpewCaptureTests(unittest.TestCase):
    def _targets(self):
        return [{
            "type": "service_worker",
            "title": "SharedJSContext",
            "url": "steam://shared",
            "webSocketDebuggerUrl": "ws://127.0.0.1:8080/devtools/page/shared",
        }]

    def _response(self, payload):
        import json
        class FakeResponse:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size): return json.dumps(payload).encode("utf-8")
        return FakeResponse()

    def _packet(self, request_id, value=None, method=None, params=None):
        import json
        if method:
            return json.dumps({"method": method, "params": params or {}})
        return json.dumps({
            "id": request_id,
            "result": {"result": {"type": "object", "value": value}},
        })

    def _run_capture(
        self,
        start_value,
        cleanup_value,
        *,
        events=(),
    ):
        import json
        import sys
        from types import SimpleNamespace

        class FakeWebSocket:
            def __init__(self):
                self.sent = []
                self.closed = False
                self.responses = []
                self.last_request_id = None
            def send(self, payload):
                self.sent.append(payload)
                request = json.loads(payload)
                self.last_request_id = request["id"]
                if request["method"] in {"Runtime.enable", "Runtime.addBinding"}:
                    if request["method"] == "Runtime.addBinding":
                        self.binding_name = request["params"]["name"]
                    self.responses.append(self_test._packet(request["id"], {}))
                elif request["method"] == "Runtime.evaluate":
                    expression = request["params"]["expression"]
                    if "RegisterForSpewOutput" in expression:
                        self.responses.append(self_test._packet(request["id"], start_value))
                    elif "const result = {found:true" in expression:
                        for event_packet in events:
                            packet = json.loads(event_packet)
                            if packet.get("method") == "Runtime.bindingCalled":
                                packet.setdefault("params", {})["name"] = self.binding_name
                            self.responses.append(json.dumps(packet))
                        self.responses.append(self_test._packet(request["id"], cleanup_value))
            def recv(self):
                if self.responses:
                    return self.responses.pop(0)
                raise TimeoutError("timed out")
            def settimeout(self, timeout):
                self.timeout = timeout
            def close(self):
                self.closed = True

        fake_socket = FakeWebSocket()
        self_test = self
        fake_module = SimpleNamespace(
            create_connection=lambda *args, **kwargs: fake_socket
        )
        with patch(
            "urllib.request.urlopen",
            side_effect=[self._response(self._targets()), self._response(self._targets())],
        ), patch.dict(sys.modules, {"websocket": fake_module}), patch("time.sleep"):
            result = capture_steam_cef_spew(ports=(8080,), duration_seconds=1)
        return result, fake_socket

    def test_binding_forwards_only_backend_categories_and_counts_console_events(self):
        import json
        event = self._packet(
            None,
            method="Runtime.bindingCalled",
            params={
                "name": "__wyrdSteamSpewBinding_test",
                "payload": json.dumps({"channel": "backend", "type": "info"}),
            },
        )
        console_event = self._packet(
            None,
            method="Runtime.consoleAPICalled",
            params={"type": "log", "args": [{"value": "download_depot secret text"}]},
        )
        result, socket = self._run_capture(
            {"ok": True, "state": "listening"},
            {
                "found": True,
                "unregistered": True,
                "cleanup_error": False,
            },
            events=(event, console_event),
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["backend_event_count"], 1)
        self.assertEqual(result["backend_event_types"]["info"], 1)
        self.assertEqual(result["console_event_count"], 1)
        self.assertEqual(result["console_event_types"]["log"], 1)
        self.assertNotIn("secret text", str(result))
        self.assertNotIn("download_depot secret text", str(result))
        self.assertNotIn("'spew':", str(result))
        sent = [json.loads(item) for item in socket.sent]
        methods = [item["method"] for item in sent]
        self.assertIn("Runtime.enable", methods)
        self.assertIn("Runtime.addBinding", methods)
        self.assertNotIn("ExecCommand", str(sent))
        self.assertTrue(socket.closed)

    def test_capture_records_bounded_relative_timing_and_sequence_without_event_text(self):
        import json
        packets = []
        for category in ("info", "input"):
            packets.append(self._packet(
                None,
                method="Runtime.bindingCalled",
                params={
                    "name": "__wyrdSteamSpewBinding_test",
                    "payload": json.dumps({"channel": "backend", "type": category}),
                },
            ))
        packets.append(self._packet(
            None,
            method="Runtime.consoleAPICalled",
            params={"type": "log", "args": [{"value": "private console text"}]},
        ))
        result, _ = self._run_capture(
            {"ok": True, "state": "listening"},
            {"found": True, "unregistered": True, "cleanup_error": False},
            events=tuple(packets),
        )
        self.assertTrue(result["ok"], result)
        samples = result["event_samples"]
        self.assertEqual(
            [(item["sequence"], item["channel"], item["category"]) for item in samples],
            [(1, "backend", "info"), (2, "backend", "input"), (3, "console", "log")],
        )
        self.assertTrue(all(type(item["elapsed_ms"]) in (int, float) for item in samples))
        self.assertTrue(all(item["elapsed_ms"] >= 0 for item in samples))
        self.assertNotIn("private console text", str(result))
        self.assertNotIn("args", str(result))
        self.assertFalse(result["event_samples_truncated"])

    def test_registers_listener_and_explicitly_unregisters(self):
        result, socket = self._run_capture(
            {"ok": True, "state": "listening"},
            {"found": True, "unregistered": True, "cleanup_error": False},
        )
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["unregistered"])
        sent = [__import__("json").loads(item) for item in socket.sent]
        expressions = [
            item["params"]["expression"]
            for item in sent if item["method"] == "Runtime.evaluate"
        ]
        self.assertTrue(any("RegisterForSpewOutput" in expression for expression in expressions))
        self.assertTrue(any("subscription.unregister()" in expression for expression in expressions))
        self.assertFalse(any("ExecCommand(" in expression for expression in expressions))

    def test_capture_duration_is_bounded(self):
        result = capture_steam_cef_spew(duration_seconds=31)
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "invalid")

    def test_refuses_non_loopback_capture_host(self):
        result = capture_steam_cef_spew(host="192.168.1.10")
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "refused")

    def test_no_events_is_distinct_from_capture_failure(self):
        result, socket = self._run_capture(
            {"ok": True, "state": "listening"},
            {"found": True, "unregistered": True, "cleanup_error": False},
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "no-events")
        self.assertEqual(result["backend_event_count"], 0)
        self.assertEqual(result["console_event_count"], 0)
        self.assertTrue(socket.closed)


if __name__ == "__main__":
    unittest.main()
