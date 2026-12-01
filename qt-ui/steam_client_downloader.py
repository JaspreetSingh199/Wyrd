"""Steam-client-assisted download planning and read-only depot discovery.

Wyrd never authenticates with Steam or handles credentials. The signed-in Steam
client downloads the pinned depots after the user runs one copied console command
at a time. Steam owns the resulting content directories; this module never
creates, deletes, renames or writes inside them.
"""
from __future__ import annotations

from pathlib import Path

from mo2_registry import _reject_symlinked_path_components
from skyrim_depot_catalog import STEAM_APP_ID, STEAM_DEPOT_IDS, get_downgrade_target


STEAM_CONSOLE_URIS = ("steam://open/console", "steam://nav/console")


def steam_console_commands(target_key: str) -> tuple[dict, ...]:
    """Build the exact, ordered Steam Console commands for one pinned target."""
    target = get_downgrade_target(target_key)
    return tuple(
        {
            "depot_id": depot_id,
            "manifest_id": manifest_id,
            "command": f"download_depot {STEAM_APP_ID} {depot_id} {manifest_id}",
        }
        for depot_id, manifest_id in target.manifests
    )


def _steam_roots(game_directory: Path, home: Path | None = None) -> tuple[Path, ...]:
    game = Path(game_directory).expanduser()
    if game.is_symlink():
        raise RuntimeError("The detected Skyrim directory is a symlink; refusing depot discovery.")
    try:
        game = game.resolve(strict=True)
    except OSError as error:
        raise RuntimeError(f"Could not resolve the Skyrim directory: {error}") from error
    if not game.is_dir() or len(game.parents) < 3:
        raise RuntimeError("The detected Skyrim path does not have a recognizable Steam library layout.")

    user_home = Path(home).expanduser() if home is not None else Path.home()
    candidates = [
        game.parents[2],
        user_home / ".local" / "share" / "Steam",
        user_home / ".steam" / "steam",
        user_home / ".steam" / "root",
        user_home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
    ]
    roots = []
    seen = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=False)
        except OSError:
            continue
        key = str(resolved)
        if key not in seen:
            roots.append(resolved)
            seen.add(key)
    return tuple(roots)


def steam_client_content_root_candidates(
    game_directory: Path,
    home: Path | None = None,
) -> tuple[Path, ...]:
    """Return common Linux Steam Client depot-cache locations without creating them."""
    roots = _steam_roots(game_directory, home)
    candidates = []
    seen = set()
    for root in roots:
        for candidate in (
            root / "steamapps" / "content" / f"app_{STEAM_APP_ID}",
            root / "ubuntu12_32" / "steamapps" / "content" / f"app_{STEAM_APP_ID}",
        ):
            key = str(candidate)
            if key not in seen:
                candidates.append(candidate)
                seen.add(key)
    return tuple(candidates)


def inspect_steam_client_depots(
    game_directory: Path,
    target_key: str,
    content_root: Path | None = None,
) -> dict:
    """Read-only validation of the three Steam-client depot directories.

    Steam Console does not expose its terminal output to Wyrd. The user must
    confirm all three "Depot download complete" messages and close Steam before
    invoking this check. This function then requires one unambiguous content
    root, all three non-empty depot folders, and regular files only. The staging
    transaction performs the authoritative executable-version verification.
    """
    target = get_downgrade_target(target_key)
    candidates = (
        (Path(content_root).expanduser(),)
        if content_root is not None
        else steam_client_content_root_candidates(game_directory)
    )
    existing_roots = []
    for candidate in candidates:
        if candidate.is_symlink():
            return {
                "ok": False,
                "state": "failed",
                "message": f"Steam depot content path is a symlink: {candidate}",
            }
        if not candidate.exists():
            continue
        try:
            safe = _reject_symlinked_path_components(candidate, "Steam Client depot content")
        except RuntimeError as error:
            return {"ok": False, "state": "failed", "message": str(error)}
        if not safe.is_dir():
            return {
                "ok": False,
                "state": "failed",
                "message": f"Steam depot content path is not a directory: {safe}",
            }
        if any((safe / f"depot_{depot_id}").exists() for depot_id in STEAM_DEPOT_IDS):
            existing_roots.append(safe.resolve(strict=True))

    unique_roots = {str(path): path for path in existing_roots}
    if not unique_roots:
        searched = "\n".join(str(path) for path in candidates)
        return {
            "ok": False,
            "state": "missing",
            "message": (
                "No Steam Client depot output was found. Run all three copied commands, "
                "wait for each completion message, and close Steam before verifying. "
                "Searched:\n" + searched
            ),
        }
    if len(unique_roots) != 1:
        return {
            "ok": False,
            "state": "ambiguous",
            "message": (
                "Steam depot output exists in more than one candidate location. "
                "Wyrd will not combine or guess between Steam-owned folders:\n"
                + "\n".join(sorted(unique_roots))
            ),
        }

    root = next(iter(unique_roots.values()))
    directories = {}
    missing = []
    for depot_id in STEAM_DEPOT_IDS:
        depot = root / f"depot_{depot_id}"
        if depot.is_symlink():
            return {
                "ok": False,
                "state": "failed",
                "message": f"Steam depot {depot_id} is a symlink: {depot}",
            }
        if not depot.exists():
            missing.append(depot_id)
            continue
        try:
            safe_depot = _reject_symlinked_path_components(depot, f"Steam depot {depot_id}")
        except RuntimeError as error:
            return {"ok": False, "state": "failed", "message": str(error)}
        if not safe_depot.is_dir():
            return {
                "ok": False,
                "state": "failed",
                "message": f"Steam depot {depot_id} is not a directory: {safe_depot}",
            }

        file_count = 0
        for entry in safe_depot.rglob("*"):
            if entry.is_symlink():
                return {
                    "ok": False,
                    "state": "failed",
                    "message": f"Steam depot {depot_id} contains a symlink: {entry}",
                }
            if entry.is_dir():
                continue
            if not entry.is_file():
                return {
                    "ok": False,
                    "state": "failed",
                    "message": f"Steam depot {depot_id} contains a special file: {entry}",
                }
            file_count += 1
        if file_count == 0:
            missing.append(depot_id)
            continue
        directories[depot_id] = str(safe_depot)

    if missing:
        return {
            "ok": False,
            "state": "incomplete",
            "message": (
                "Steam depot output is incomplete or empty for: "
                + ", ".join(missing)
                + ". No game files have been changed."
            ),
            "missing_depots": missing,
            "content_root": str(root),
        }

    return {
        "ok": True,
        "state": "complete",
        "content_root": str(root),
        "depot_directories": directories,
        "target_version": target.executable_version,
        "message": (
            "All three Steam Client depot folders are present and readable. "
            "Wyrd will now build a separate staging directory and verify SkyrimSE.exe."
        ),
    }


def initial_steam_depot_progress(
    target_key: str,
    *,
    first_command_copied: bool = False,
) -> dict:
    """Create ordered per-depot copy/completion state for a target runtime."""
    commands = steam_console_commands(target_key)
    return {
        item["depot_id"]: {
            "copied": bool(first_command_copied and index == 0),
            "complete": False,
        }
        for index, item in enumerate(commands)
    }


def validate_steam_depot_progress(
    target_key: str,
    progress: dict | None = None,
    *,
    legacy_commands_copied: int | None = None,
) -> dict:
    """Validate per-depot state, or migrate the previous sequential counter.

    A later depot cannot be copied until the previous depot is confirmed
    complete. Legacy sessions are migrated conservatively: every command
    before the last copied command was confirmed complete by the old workflow.
    """
    commands = steam_console_commands(target_key)
    depot_ids = [item["depot_id"] for item in commands]

    if progress is None:
        if type(legacy_commands_copied) is not int or not 1 <= legacy_commands_copied <= len(depot_ids):
            raise ValueError("Saved depot progress is missing or invalid.")
        progress = {
            depot_id: {
                "copied": index < legacy_commands_copied,
                "complete": index < legacy_commands_copied - 1,
            }
            for index, depot_id in enumerate(depot_ids)
        }

    if not isinstance(progress, dict) or set(progress) != set(depot_ids):
        raise ValueError("Saved depot progress does not match the selected target.")

    normalized = {}
    previous_complete = True
    for depot_id in depot_ids:
        item = progress.get(depot_id)
        if (
            not isinstance(item, dict)
            or type(item.get("copied")) is not bool
            or type(item.get("complete")) is not bool
        ):
            raise ValueError(f"Saved progress for depot {depot_id} is invalid.")
        copied = item["copied"]
        complete = item["complete"]
        if complete and not copied:
            raise ValueError(f"Depot {depot_id} cannot be complete before its command is copied.")
        if copied and not previous_complete:
            raise ValueError(
                f"Depot {depot_id} cannot be copied until the previous depot is confirmed complete."
            )
        if complete and not previous_complete:
            raise ValueError(
                f"Depot {depot_id} cannot be completed until the previous depot is confirmed complete."
            )
        normalized[depot_id] = {"copied": copied, "complete": complete}
        previous_complete = complete

    return normalized


def probe_steam_cef_console(
    *,
    host: str = "127.0.0.1",
    ports: tuple[int, ...] = (8080, 1337, 9222),
    timeout: float = 0.6,
) -> dict:
    """Read-only probe for an already-enabled Steam CEF debugging endpoint.

    Does not start Steam, enable remote debugging, modify Steam files, or
    execute Steam Console commands. Only loopback endpoints are permitted.
    """
    import json
    import urllib.error
    import urllib.request

    if host not in {"127.0.0.1", "localhost", "::1"}:
        return {"ok": False, "state": "refused",
                "message": "Steam CEF probing is restricted to loopback for safety."}
    if not ports or any(type(port) is not int or not 1 <= port <= 65535 for port in ports):
        return {"ok": False, "state": "invalid", "message": "Invalid Steam CEF probe port list."}
    if timeout <= 0 or timeout > 5:
        return {"ok": False, "state": "invalid", "message": "Invalid Steam CEF probe timeout."}

    for port in ports:
        request = urllib.request.Request(
            f"http://{host}:{port}/json/list",
            headers={"Accept": "application/json"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status != 200:
                    continue
                payload = json.loads(response.read(2_000_000).decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError, urllib.error.URLError):
            continue
        if not isinstance(payload, list):
            continue
        targets = [
            item for item in payload
            if isinstance(item, dict)
            and isinstance(item.get("webSocketDebuggerUrl"), str)
            and isinstance(item.get("type"), str)
        ]
        shared = [
            item for item in targets
            if "SharedJSContext" in str(item.get("title", ""))
            or "SharedJSContext" in str(item.get("url", ""))
        ]
        if shared:
            return {
                "ok": True, "state": "endpoint-found", "port": port,
                "target_count": len(targets), "shared_context_count": len(shared),
                "message": (
                    f"Steam CEF endpoint found on loopback port {port}. "
                    "CDP reachability only; the Steam Console bridge is not yet verified."
                ),
            }
        return {
            "ok": False, "state": "targets-found", "port": port,
            "target_count": len(targets),
            "message": f"CEF responded on port {port}, but no SharedJSContext target exists.",
        }
    return {
        "ok": False, "state": "not-enabled",
        "message": "No Steam CEF debugging endpoint found on loopback ports "
                   + ", ".join(map(str, ports))
                   + ". Steam files and settings were not changed.",
    }



def inspect_steam_cef_shared_context(
    *,
    host: str = "127.0.0.1",
    ports: tuple[int, ...] = (8080, 1337, 9222),
    timeout: float = 2.0,
) -> dict:
    """Inspect Steam's SharedJSContext through loopback CDP without executing commands.

    Only a fixed Runtime.evaluate expression containing typeof checks is sent.
    No Steam Console command, arbitrary caller-provided JavaScript, or mutation
    is sent. The returned bridge capability remains undocumented and provisional.
    """
    import json
    import time
    import urllib.error
    import urllib.request
    from urllib.parse import urlsplit

    if timeout <= 0 or timeout > 5:
        return {
            "ok": False, "state": "invalid",
            "message": "The Steam CEF inspection timeout must be between 0 and 5 seconds.",
        }

    endpoint = probe_steam_cef_console(host=host, ports=ports, timeout=min(timeout, 1.0))
    if not endpoint.get("ok"):
        return endpoint

    port = endpoint["port"]
    request = urllib.request.Request(
        f"http://{host}:{port}/json/list",
        headers={"Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                return {
                    "ok": False, "state": "endpoint-error",
                    "message": f"Steam CEF target listing returned HTTP {response.status}.",
                }
            payload = json.loads(response.read(2_000_000).decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, urllib.error.URLError) as error:
        return {
            "ok": False, "state": "endpoint-error",
            "message": f"Could not read the Steam CEF target listing: {error}",
        }

    if not isinstance(payload, list):
        return {
            "ok": False, "state": "invalid-target-list",
            "message": "Steam CEF returned an invalid target list.",
        }

    targets = [
        item for item in payload
        if isinstance(item, dict)
        and (
            "SharedJSContext" in str(item.get("title", ""))
            or "SharedJSContext" in str(item.get("url", ""))
        )
        and isinstance(item.get("webSocketDebuggerUrl"), str)
    ]
    if not targets:
        return {
            "ok": False, "state": "shared-context-missing",
            "port": port,
            "message": "Steam CEF endpoint is available, but SharedJSContext disappeared before inspection.",
        }
    if len(targets) > 1:
        service_workers = [item for item in targets if item.get("type") == "service_worker"]
        if len(service_workers) == 1:
            targets = service_workers
        else:
            return {
                "ok": False, "state": "ambiguous-shared-context",
                "port": port, "target_count": len(targets),
                "message": "More than one SharedJSContext target was found; Wyrd will not guess which to inspect.",
            }

    target = targets[0]
    websocket_url = target["webSocketDebuggerUrl"]
    parsed = urlsplit(websocket_url)
    if (
        parsed.scheme != "ws"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.port != port
        or parsed.username is not None
        or parsed.password is not None
        or not parsed.path.startswith("/devtools/")
    ):
        return {
            "ok": False, "state": "unsafe-websocket-url",
            "port": port,
            "message": "Steam supplied a WebSocket URL outside the expected loopback CDP endpoint; connection refused.",
        }

    try:
        import websocket
    except ImportError:
        return {
            "ok": False, "state": "missing-dependency",
            "port": port,
            "message": (
                "Wyrd's websocket-client dependency is missing from its current Python "
                "environment. Close Wyrd and run qt-ui/run.sh again so the launcher "
                "synchronizes requirements.txt, then retry this inspection."
            ),
        }

    client = None
    try:
        client = websocket.create_connection(
            websocket_url,
            timeout=timeout,
            suppress_origin=True,
            http_no_proxy=["127.0.0.1", "localhost", "::1"],
        )
        expression = (
            "(() => { try { "
            "const root = typeof SteamClient === 'undefined' ? undefined : SteamClient; "
            "const consoleObject = root?.Console; "
            "return { "
            "console_type: typeof consoleObject, "
            "exec_command_type: typeof consoleObject?.ExecCommand, "
            "register_spew_type: typeof consoleObject?.RegisterForSpewOutput "
            "}; "
            "} catch (error) { return { inspection_error: String(error) }; } })()"
        )
        request_id = 7401
        client.send(json.dumps({
            "id": request_id,
            "method": "Runtime.evaluate",
            "params": {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        }))

        deadline = time.monotonic() + timeout
        evaluation = None
        while time.monotonic() < deadline:
            client.settimeout(max(0.1, deadline - time.monotonic()))
            message = json.loads(client.recv())
            if not isinstance(message, dict) or message.get("id") != request_id:
                continue
            if message.get("error"):
                return {
                    "ok": False, "state": "cdp-error", "port": port,
                    "message": "Steam CEF rejected the read-only Runtime.evaluate request.",
                }
            protocol_result = message.get("result", {})
            if protocol_result.get("exceptionDetails"):
                return {
                    "ok": False, "state": "evaluation-error", "port": port,
                    "message": "The read-only Steam bridge inspection raised a JavaScript exception.",
                }
            remote_result = protocol_result.get("result", {})
            evaluation = remote_result.get("value")
            break

        if not isinstance(evaluation, dict):
            return {
                "ok": False, "state": "cdp-timeout", "port": port,
                "message": "Steam CEF did not return the read-only bridge inspection result in time.",
            }

        report = inspect_steam_cef_console_bridge(evaluation)
        return {
            **report,
            "port": port,
            "target_type": str(target.get("type", "")),
            "target_title": str(target.get("title", "")),
            "console_type": evaluation.get("console_type"),
            "exec_command_type": evaluation.get("exec_command_type"),
            "register_spew_type": evaluation.get("register_spew_type"),
            "message": report["message"] + " No Steam Console command was executed.",
        }
    except Exception as error:
        return {
            "ok": False, "state": "cdp-connection-error", "port": port,
            "message": f"Could not inspect Steam SharedJSContext: {type(error).__name__}.",
        }
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


def inspect_steam_cef_console_bridge(evaluation_result: dict | None) -> dict:
    """Interpret read-only type checks made inside SharedJSContext."""
    if not isinstance(evaluation_result, dict):
        return {"ok": False, "state": "invalid", "message": "No valid bridge inspection result."}
    names = ("console_type", "exec_command_type", "register_spew_type")
    if not all(isinstance(evaluation_result.get(name), str) for name in names):
        return {"ok": False, "state": "invalid", "message": "Bridge inspection result is incomplete."}
    available = (
        evaluation_result["console_type"] == "object"
        and evaluation_result["exec_command_type"] == "function"
        and evaluation_result["register_spew_type"] == "function"
    )
    if available:
        return {
            "ok": True, "state": "bridge-detected",
            "message": (
                "SteamClient.Console.ExecCommand and RegisterForSpewOutput exist. "
                "This undocumented interface is build-dependent; Wyrd has not executed a command."
            ),
        }
    return {
        "ok": False, "state": "bridge-unavailable",
        "message": "Steam Console command or spew subscription bridge is unavailable in this build.",
    }



def capture_steam_cef_spew(
    *,
    host: str = "127.0.0.1",
    ports: tuple[int, ...] = (8080, 1337, 9222),
    duration_seconds: float = 15.0,
    timeout: float = 2.0,
) -> dict:
    """Passively capture Steam spew event counts, then unregister the listener.

    The callback stores only event category counts. It never stores or returns
    Steam log text. A JavaScript expiry timer unregisters the listener even if
    the CDP connection drops; Wyrd also explicitly unregisters in its finally
    path. No Steam Console command is executed.
    """
    import json
    import time
    import urllib.error
    import urllib.request
    import uuid
    from urllib.parse import urlsplit

    if duration_seconds < 1 or duration_seconds > 30:
        return {
            "ok": False, "state": "invalid",
            "message": "Steam output capture duration must be between 1 and 30 seconds.",
        }
    if timeout <= 0 or timeout > 5:
        return {
            "ok": False, "state": "invalid",
            "message": "Steam CEF connection timeout must be between 0 and 5 seconds.",
        }
    if host not in {"127.0.0.1", "localhost", "::1"}:
        return {
            "ok": False, "state": "refused",
            "message": "Steam CEF capture is restricted to loopback.",
        }

    endpoint = probe_steam_cef_console(host=host, ports=ports, timeout=min(timeout, 1.0))
    if not endpoint.get("ok"):
        return endpoint
    port = endpoint["port"]

    request = urllib.request.Request(
        f"http://{host}:{port}/json/list",
        headers={"Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                return {
                    "ok": False, "state": "endpoint-error", "port": port,
                    "message": f"Steam CEF target listing returned HTTP {response.status}.",
                }
            targets_payload = json.loads(response.read(2_000_000).decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, urllib.error.URLError) as error:
        return {
            "ok": False, "state": "endpoint-error", "port": port,
            "message": f"Could not read Steam CEF targets: {type(error).__name__}.",
        }

    if not isinstance(targets_payload, list):
        return {
            "ok": False, "state": "invalid-target-list", "port": port,
            "message": "Steam CEF returned an invalid target list.",
        }

    targets = [
        item for item in targets_payload
        if isinstance(item, dict)
        and (
            "SharedJSContext" in str(item.get("title", ""))
            or "SharedJSContext" in str(item.get("url", ""))
        )
        and isinstance(item.get("webSocketDebuggerUrl"), str)
    ]
    service_workers = [item for item in targets if item.get("type") == "service_worker"]
    if len(service_workers) == 1:
        targets = service_workers
    if len(targets) != 1:
        return {
            "ok": False, "state": "shared-context-ambiguous" if targets else "shared-context-missing",
            "port": port,
            "message": (
                "Wyrd found multiple SharedJSContext targets and will not guess."
                if targets else
                "Steam CEF is reachable, but no SharedJSContext target was found."
            ),
        }

    target = targets[0]
    websocket_url = target["webSocketDebuggerUrl"]
    parsed = urlsplit(websocket_url)
    if (
        parsed.scheme != "ws"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.port != port
        or parsed.username is not None
        or parsed.password is not None
        or not parsed.path.startswith("/devtools/")
    ):
        return {
            "ok": False, "state": "unsafe-websocket-url", "port": port,
            "message": "Steam supplied a WebSocket URL outside the expected loopback CDP endpoint; connection refused.",
        }

    try:
        import websocket
    except ImportError:
        return {
            "ok": False, "state": "missing-dependency", "port": port,
            "message": "The websocket-client package is missing from Wyrd's active Python environment.",
        }

    client = None
    token = "__wyrdSteamSpewProbe_" + uuid.uuid4().hex
    token_json = json.dumps(token)
    request_id = 7500
    registered = False
    cleanup_result = None

    def evaluate(expression: str) -> dict:
        nonlocal request_id
        request_id += 1
        current_id = request_id
        client.send(json.dumps({
            "id": current_id,
            "method": "Runtime.evaluate",
            "params": {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        }))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            client.settimeout(max(0.1, deadline - time.monotonic()))
            message = json.loads(client.recv())
            if not isinstance(message, dict) or message.get("id") != current_id:
                continue
            if message.get("error"):
                raise RuntimeError("Steam CEF rejected the read-only spew operation.")
            protocol_result = message.get("result", {})
            if protocol_result.get("exceptionDetails"):
                raise RuntimeError("Steam CEF raised an exception during spew capture.")
            remote_result = protocol_result.get("result", {})
            value = remote_result.get("value")
            if not isinstance(value, dict):
                raise RuntimeError("Steam CEF returned an invalid spew capture result.")
            return value
        raise TimeoutError("Steam CEF did not respond before the inspection timeout.")

    start_expression = (
        "(() => { try { "
        f"const key = {token_json}; "
        "const previous = globalThis[key]; "
        "if (previous && previous.active && previous.subscription "
        "&& typeof previous.subscription.unregister === 'function') { "
        "try { previous.subscription.unregister(); } catch (_) {} "
        "} "
        "if (previous && previous.expiryTimer && typeof clearTimeout === 'function') "
        "clearTimeout(previous.expiryTimer); "
        "const consoleObject = globalThis.SteamClient && globalThis.SteamClient.Console; "
        "if (!consoleObject || typeof consoleObject.RegisterForSpewOutput !== 'function') "
        "return { ok: false, state: 'bridge-unavailable' }; "
        "if (typeof globalThis.setTimeout !== 'function') "
        "return { ok: false, state: 'timer-unavailable' }; "
        f"const duration = {int(duration_seconds * 1000)}; "
        "const probe = { active: true, total: 0, counts: {assert:0,error:0,warning:0,info:0,input:0,unknown:0}, "
        "subscription: null, expiryTimer: null, unregistered: false, cleanupError: false }; "
        "globalThis[key] = probe; "
        "let subscription; "
        "try { "
        "subscription = consoleObject.RegisterForSpewOutput((output) => { "
        "if (!probe.active || probe.total >= 4096) return; "
        "const rawType = output && output.spew_type; "
        "const allowed = ['assert','error','warning','info','input']; "
        "const kind = allowed.includes(rawType) ? rawType : 'unknown'; "
        "probe.total += 1; probe.counts[kind] += 1; "
        "}); "
        "} catch (error) { delete globalThis[key]; return { ok: false, state: 'registration-error' }; } "
        "if (!subscription || typeof subscription.unregister !== 'function') { "
        "try { if (subscription && typeof subscription.unregister === 'function') subscription.unregister(); } catch (_) {} "
        "delete globalThis[key]; return { ok: false, state: 'unregister-unavailable' }; "
        "} "
        "probe.subscription = subscription; "
        "probe.expiryTimer = globalThis.setTimeout(() => { "
        "try { subscription.unregister(); probe.unregistered = true; } "
        "catch (_) { probe.cleanupError = true; } "
        "probe.active = false; "
        "}, duration + 1500); "
        "return { ok: true, state: 'listening', unregister_type: typeof subscription.unregister }; "
        "} catch (_) { return { ok: false, state: 'registration-error' }; } })()"
    )

    cleanup_expression = (
        "(() => { try { "
        f"const key = {token_json}; "
        "const probe = globalThis[key]; "
        "if (!probe) return { found: false, unregistered: false, total: 0, counts: {} }; "
        "let unregistered = probe.unregistered === true; "
        "if (probe.subscription && typeof probe.subscription.unregister === 'function' && !unregistered) { "
        "try { probe.subscription.unregister(); unregistered = true; } "
        "catch (_) { probe.cleanupError = true; } "
        "} "
        "if (probe.expiryTimer && typeof clearTimeout === 'function') clearTimeout(probe.expiryTimer); "
        "probe.active = false; "
        "const result = { found: true, total: probe.total, counts: probe.counts, "
        "unregistered: unregistered, cleanup_error: probe.cleanupError === true }; "
        "delete globalThis[key]; "
        "return result; "
        "} catch (_) { return { found: false, unregistered: false, cleanup_error: true }; } })()"
    )

    try:
        client = websocket.create_connection(
            websocket_url,
            timeout=timeout,
            suppress_origin=True,
            http_no_proxy=["127.0.0.1", "localhost", "::1"],
        )
        started = evaluate(start_expression)
        if not started.get("ok"):
            return {
                "ok": False,
                "state": started.get("state", "registration-error"),
                "port": port,
                "message": (
                    "Steam could not register a safely removable spew listener: "
                    + str(started.get("state", "unknown"))
                    + ". No Steam Console command was executed."
                ),
            }
        registered = True

        time.sleep(duration_seconds)
        cleanup_result = evaluate(cleanup_expression)
        if not cleanup_result.get("found") or not cleanup_result.get("unregistered"):
            return {
                "ok": False, "state": "cleanup-unconfirmed", "port": port,
                "message": (
                    "The spew listener was registered, but Wyrd could not confirm explicit "
                    "unregistration. Its Steam-side expiry timer is set to remove it automatically. "
                    "Restarting Steam is not required. No command was executed."
                ),
            }

        counts = cleanup_result.get("counts", {})
        total = cleanup_result.get("total", 0)
        safe_counts = {
            key: int(counts.get(key, 0))
            for key in ("assert", "error", "warning", "info", "input", "unknown")
            if isinstance(counts, dict)
        }
        summary = ", ".join(f"{key}: {value}" for key, value in safe_counts.items() if value)
        if total:
            message = (
                f"Steam spew listener captured {total} output events"
                + (f" ({summary})" if summary else "")
                + ". Message text was not stored. Listener unregistered successfully."
            )
        else:
            message = (
                "Steam spew listener registered and unregistered successfully, but no output "
                "events arrived during the capture window. Message text was not stored."
            )
        return {
            "ok": True,
            "state": "captured" if total else "no-events",
            "port": port,
            "event_count": int(total),
            "event_types": safe_counts,
            "unregistered": True,
            "message": message + " No Steam Console command was executed.",
        }
    except Exception as error:
        return {
            "ok": False,
            "state": "capture-error",
            "port": port,
            "message": (
                f"Steam spew capture failed: {type(error).__name__}. "
                "Wyrd attempted to unregister the listener; the Steam-side expiry timer "
                "will also remove it. No Steam Console command was executed."
            ),
        }
    finally:
        if client is not None:
            if registered and cleanup_result is None:
                try:
                    cleanup_result = evaluate(cleanup_expression)
                except Exception:
                    pass
            try:
                client.close()
            except Exception:
                pass
