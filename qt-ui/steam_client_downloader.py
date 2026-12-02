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


def steam_library_roots(
    game_directory: Path,
    home: Path | None = None,
) -> tuple[Path, ...]:
    """Read Steam's registered libraryfolders.vdf without modifying it.

    This deliberately supports the standard quoted path fields emitted by
    Steam. If the file is malformed or cannot enumerate libraries, refuse to
    guess rather than claiming that a disk-space check is authoritative.
    """
    roots = _steam_roots(game_directory, home)
    game = Path(game_directory).expanduser().resolve(strict=True)
    detected_library = game.parents[2]
    vdf_candidates = [
        detected_library / "steamapps" / "libraryfolders.vdf",
        *[root / "steamapps" / "libraryfolders.vdf" for root in roots],
    ]
    vdf_path = next((path for path in vdf_candidates if path.is_file() and not path.is_symlink()), None)
    if vdf_path is None:
        raise RuntimeError(
            "Wyrd could not read Steam's libraryfolders.vdf to identify registered "
            "Steam libraries. Depot download is blocked rather than guessing."
        )

    try:
        content = vdf_path.read_text(encoding="utf-8", errors="strict")
    except (OSError, UnicodeError) as error:
        raise RuntimeError(f"Could not read Steam library configuration: {error}") from error

    import re
    matches = re.findall(r'"path"\s*"([^"]+)"', content, flags=re.IGNORECASE)
    if not matches:
        raise RuntimeError(
            "Steam libraryfolders.vdf contains no readable registered library paths. "
            "Wyrd will not guess the depot-cache volume."
        )

    libraries = {str(detected_library.resolve(strict=True)): detected_library.resolve(strict=True)}
    for raw in matches:
        normalized = raw.replace("\\\\", "/")
        candidate = Path(normalized).expanduser()
        if candidate.is_symlink():
            raise RuntimeError(f"Registered Steam library is a symlink: {candidate}")
        if not candidate.is_dir():
            continue
        resolved = candidate.resolve(strict=True)
        libraries[str(resolved)] = resolved
    if str(detected_library.resolve(strict=True)) not in libraries:
        raise RuntimeError("The Skyrim installation's own Steam library was not resolved.")
    return tuple(libraries[key] for key in sorted(libraries))



def steam_client_content_root_candidates(
    game_directory: Path,
    home: Path | None = None,
) -> tuple[Path, ...]:
    """Return read-only Steam depot output candidates for registered libraries."""
    libraries = steam_library_roots(game_directory, home)
    candidates = []
    for library in libraries:
        candidates.extend((
            library / "steamapps" / "content" / f"app_{STEAM_APP_ID}",
            library / "ubuntu12_32" / "steamapps" / "content" / f"app_{STEAM_APP_ID}",
        ))
    seen = {}
    for candidate in candidates:
        seen[str(candidate)] = candidate
    return tuple(seen[key] for key in sorted(seen))


def steam_client_content_root_volumes(
    game_directory: Path,
    home: Path | None = None,
) -> tuple[Path, ...]:
    """Identify the known Steam download volume without charging unrelated drives.

    Existing app_489830 output is authoritative. Before the first depot exists,
    use the detected game's registered Steam library as the only safe expected
    location; this assumption is recorded in the status text and handover.
    """
    libraries = steam_library_roots(game_directory, home)
    game = Path(game_directory).expanduser().resolve(strict=True)
    game_library = game.parents[2]
    existing_roots = []
    for library in libraries:
        for candidate in (
            library / "steamapps" / "content" / f"app_{STEAM_APP_ID}",
            library / "ubuntu12_32" / "steamapps" / "content" / f"app_{STEAM_APP_ID}",
        ):
            if candidate.is_symlink():
                raise RuntimeError(f"Steam depot content path is a symlink: {candidate}")
            if not candidate.exists():
                continue
            safe = _reject_symlinked_path_components(candidate, "Steam depot content")
            if not safe.is_dir():
                raise RuntimeError(f"Steam depot content is not a directory: {safe}")
            existing_roots.append(safe.resolve(strict=True))
    unique = {str(path): path for path in existing_roots}
    if len(unique) > 1:
        raise RuntimeError(
            "Steam depot content exists in multiple registered libraries. "
            "Wyrd will not guess which output Steam is using."
        )
    if unique:
        return (next(iter(unique.values())),)
    if str(game_library.resolve(strict=True)) not in {str(p) for p in libraries}:
        raise RuntimeError(
            "The detected Skyrim library is not present in Steam's registered library list."
        )
    return (game_library.resolve(strict=True),)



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
    """Passively capture Steam backend and CEF console event counts over CDP.

    Uses Runtime.addBinding + Runtime.bindingCalled, matching the reference
    Steam CEF transport. Stores only bounded event counts/categories, never
    console or spew message text. The temporary Steam subscription unregisters
    explicitly and also has a Steam-side expiry timer.
    """
    import json
    import time
    import urllib.error
    import urllib.request
    import uuid
    from urllib.parse import urlsplit

    if duration_seconds < 1 or duration_seconds > 30:
        return {"ok": False, "state": "invalid",
                "message": "Steam output capture duration must be between 1 and 30 seconds."}
    if timeout <= 0 or timeout > 5:
        return {"ok": False, "state": "invalid",
                "message": "Steam CEF connection timeout must be between 0 and 5 seconds."}
    if host not in {"127.0.0.1", "localhost", "::1"}:
        return {"ok": False, "state": "refused",
                "message": "Steam CEF capture is restricted to loopback."}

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
                return {"ok": False, "state": "endpoint-error", "port": port,
                        "message": f"Steam CEF target listing returned HTTP {response.status}."}
            targets_payload = json.loads(response.read(2_000_000).decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, urllib.error.URLError) as error:
        return {"ok": False, "state": "endpoint-error", "port": port,
                "message": f"Could not read Steam CEF targets: {type(error).__name__}."}

    if not isinstance(targets_payload, list):
        return {"ok": False, "state": "invalid-target-list", "port": port,
                "message": "Steam CEF returned an invalid target list."}

    targets = [
        item for item in targets_payload
        if isinstance(item, dict)
        and ("SharedJSContext" in str(item.get("title", ""))
             or "SharedJSContext" in str(item.get("url", "")))
        and isinstance(item.get("webSocketDebuggerUrl"), str)
    ]
    workers = [item for item in targets if item.get("type") == "service_worker"]
    if len(workers) == 1:
        targets = workers
    if len(targets) != 1:
        return {"ok": False,
                "state": "shared-context-ambiguous" if targets else "shared-context-missing",
                "port": port,
                "message": "Steam SharedJSContext target is ambiguous or missing; Wyrd will not guess."}

    target = targets[0]
    parsed = urlsplit(target["webSocketDebuggerUrl"])
    if (parsed.scheme != "ws"
            or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.port != port
            or parsed.username is not None or parsed.password is not None
            or not parsed.path.startswith("/devtools/")):
        return {"ok": False, "state": "unsafe-websocket-url", "port": port,
                "message": "Steam supplied a WebSocket URL outside the expected loopback CDP endpoint."}

    try:
        import websocket
    except ImportError:
        return {"ok": False, "state": "missing-dependency", "port": port,
                "message": "The websocket-client package is missing from Wyrd's active Python environment."}

    client = None
    token = "__wyrdSteamSpewProbe_" + uuid.uuid4().hex
    binding = "__wyrdSteamSpewBinding_" + uuid.uuid4().hex
    token_json = json.dumps(token)
    binding_json = json.dumps(binding)
    request_id = 7600
    registered = False
    cleanup_confirmed = False
    counters = {
        "backend_total": 0,
        "backend_types": {"assert": 0, "error": 0, "warning": 0, "info": 0, "input": 0, "unknown": 0},
        "console_total": 0,
        "console_types": {"error": 0, "warning": 0, "info": 0, "log": 0, "debug": 0, "other": 0},
    }
    # Store bounded relative timing and category metadata only, never payload text.
    event_samples = []
    max_events = 4096
    max_samples = 128
    capture_started = None

    def record_event(channel: str, category: str) -> None:
        if len(event_samples) >= max_samples or capture_started is None:
            return
        event_samples.append({
            "sequence": len(event_samples) + 1,
            "channel": channel,
            "category": category,
            "elapsed_ms": round((time.monotonic() - capture_started) * 1000, 3),
        })

    def send_cdp(payload: dict) -> None:
        client.send(json.dumps(payload))

    def evaluate(expression: str, expected_id: int) -> dict:
        send_cdp({
            "id": expected_id,
            "method": "Runtime.evaluate",
            "params": {"expression": expression, "returnByValue": True, "awaitPromise": True},
        })
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            client.settimeout(max(0.1, deadline - time.monotonic()))
            packet = json.loads(client.recv())
            if not isinstance(packet, dict):
                continue
            method = packet.get("method")
            if method == "Runtime.bindingCalled" and packet.get("params", {}).get("name") == binding:
                try:
                    event = json.loads(packet["params"].get("payload", "{}"))
                except (ValueError, TypeError):
                    continue
                if event.get("channel") == "backend":
                    kind = event.get("type", "unknown")
                    if kind not in counters["backend_types"]:
                        kind = "unknown"
                    if counters["backend_total"] < max_events:
                        counters["backend_total"] += 1
                        counters["backend_types"][kind] += 1
                        record_event("backend", kind)
                continue
            if method == "Runtime.consoleAPICalled":
                kind = packet.get("params", {}).get("type", "other")
                if kind not in counters["console_types"]:
                    kind = "other"
                if counters["console_total"] < max_events:
                    counters["console_total"] += 1
                    counters["console_types"][kind] += 1
                    record_event("console", kind)
                continue
            if packet.get("id") != expected_id:
                continue
            if packet.get("error"):
                raise RuntimeError("Steam CEF rejected a read-only spew operation.")
            result = packet.get("result", {})
            if result.get("exceptionDetails"):
                raise RuntimeError("Steam CEF raised a JavaScript exception during spew capture.")
            value = result.get("result", {}).get("value")
            if not isinstance(value, dict):
                raise RuntimeError("Steam CEF returned an invalid capture result.")
            return value
        raise TimeoutError("Steam CEF did not return a capture response before timeout.")

    start_expression = (
        "(() => { try { "
        f"const key = {token_json}; const binding = {binding_json}; "
        "const old = globalThis[key]; "
        "if (old?.subscription?.unregister) { try { old.subscription.unregister(); } catch (_) {} } "
        "if (old?.timer) clearTimeout(old.timer); "
        "const api = globalThis.SteamClient?.Console; "
        "if (typeof api?.RegisterForSpewOutput !== 'function') return {ok:false,state:'bridge-unavailable'}; "
        "if (typeof globalThis[binding] !== 'function') return {ok:false,state:'binding-unavailable'}; "
        "const probe = {active:true,subscription:null,timer:null,unregistered:false,cleanupError:false}; "
        "globalThis[key] = probe; "
        "let subscription; "
        "try { subscription = api.RegisterForSpewOutput((output) => { "
        "if (!probe.active) return; "
        "const allowed = ['assert','error','warning','info','input']; "
        "const rawType = output?.spew_type; "
        "const type = allowed.includes(rawType) ? rawType : 'unknown'; "
        "try { globalThis[binding](JSON.stringify({channel:'backend',type:type})); } "
        "catch (_) { try { subscription?.unregister?.(); } catch (_) {} probe.active = false; } "
        "}); } catch (_) { delete globalThis[key]; return {ok:false,state:'registration-error'}; } "
        "if (!subscription || typeof subscription.unregister !== 'function') { "
        "try { subscription?.unregister?.(); } catch (_) {} delete globalThis[key]; "
        "return {ok:false,state:'unregister-unavailable'}; } "
        "probe.subscription = subscription; "
        f"probe.timer = setTimeout(() => {{ try {{ subscription.unregister(); probe.unregistered = true; }} "
        f"catch (_) {{ probe.cleanupError = true; }} probe.active = false; }}, {int(duration_seconds * 1000) + 1500}); "
        "return {ok:true,state:'listening'}; "
        "} catch (_) { return {ok:false,state:'registration-error'}; } })()"
    )
    cleanup_expression = (
        "(() => { try { "
        f"const key = {token_json}; const probe = globalThis[key]; "
        "if (!probe) return {found:false,unregistered:false}; "
        "let unregistered = probe.unregistered === true; "
        "if (!unregistered && probe.subscription?.unregister) { "
        "try { probe.subscription.unregister(); unregistered = true; } catch (_) { probe.cleanupError = true; } } "
        "if (probe.timer) clearTimeout(probe.timer); probe.active = false; "
        "const result = {found:true,unregistered:unregistered,cleanup_error:probe.cleanupError === true}; "
        "delete globalThis[key]; return result; "
        "} catch (_) { return {found:false,unregistered:false,cleanup_error:true}; } })()"
    )

    try:
        client = websocket.create_connection(
            target["webSocketDebuggerUrl"], timeout=timeout, suppress_origin=True,
            http_no_proxy=["127.0.0.1", "localhost", "::1"],
        )
        send_cdp({"id": 7599, "method": "Runtime.enable"})
        send_cdp({"id": 7598, "method": "Runtime.addBinding", "params": {"name": binding}})
        client.settimeout(timeout)
        # Acknowledge both CDP setup requests before enabling the Steam callback.
        pending = {7599, 7598}
        deadline = time.monotonic() + timeout
        while pending and time.monotonic() < deadline:
            packet = json.loads(client.recv())
            if isinstance(packet, dict) and packet.get("id") in pending:
                if packet.get("error"):
                    raise RuntimeError("Steam CEF rejected Runtime.enable or Runtime.addBinding.")
                pending.remove(packet["id"])
        if pending:
            raise TimeoutError("Steam CEF did not acknowledge runtime binding setup.")

        started = evaluate(start_expression, 7601)
        if not started.get("ok"):
            return {"ok": False, "state": started.get("state", "registration-error"), "port": port,
                    "message": f"Steam output listener could not start: {started.get('state')}. No Steam Console command was executed."}
        registered = True

        # Keep the socket receiving bindingCalled and consoleAPICalled events throughout capture.
        capture_started = time.monotonic()
        deadline = capture_started + duration_seconds
        while time.monotonic() < deadline:
            client.settimeout(min(0.5, max(0.1, deadline - time.monotonic())))
            try:
                packet = json.loads(client.recv())
            except Exception as error:
                if "timed out" in str(error).lower():
                    continue
                raise
            if not isinstance(packet, dict):
                continue
            method = packet.get("method")
            if method == "Runtime.bindingCalled" and packet.get("params", {}).get("name") == binding:
                try:
                    event = json.loads(packet["params"].get("payload", "{}"))
                except (ValueError, TypeError):
                    continue
                if event.get("channel") == "backend":
                    kind = event.get("type", "unknown")
                    if kind not in counters["backend_types"]:
                        kind = "unknown"
                    if counters["backend_total"] < max_events:
                        counters["backend_total"] += 1
                        counters["backend_types"][kind] += 1
                        record_event("backend", kind)
            elif method == "Runtime.consoleAPICalled":
                kind = packet.get("params", {}).get("type", "other")
                if kind not in counters["console_types"]:
                    kind = "other"
                if counters["console_total"] < max_events:
                    counters["console_total"] += 1
                    counters["console_types"][kind] += 1
                    record_event("console", kind)

        cleanup = evaluate(cleanup_expression, 7602)
        cleanup_confirmed = bool(cleanup.get("found") and cleanup.get("unregistered") and not cleanup.get("cleanup_error"))
        if not cleanup_confirmed:
            return {
                "ok": False, "state": "cleanup-unconfirmed", "port": port,
                "message": "Wyrd could not confirm spew listener removal. A Steam-side expiry timer is also active. No Steam Console command was executed.",
            }
        backend_summary = ", ".join(f"{k}: {v}" for k, v in counters["backend_types"].items() if v)
        console_summary = ", ".join(f"{k}: {v}" for k, v in counters["console_types"].items() if v)
        message = (
            f"Steam output test finished. Backend spew: {counters['backend_total']}"
            + (f" ({backend_summary})" if backend_summary else "")
            + f". CEF console events: {counters['console_total']}"
            + (f" ({console_summary})" if console_summary else "")
            + ". Event text was not stored. Listener unregistered successfully."
        )
        return {
            "ok": True, "state": "captured" if counters["backend_total"] or counters["console_total"] else "no-events",
            "port": port, "backend_event_count": counters["backend_total"],
            "backend_event_types": counters["backend_types"],
            "console_event_count": counters["console_total"],
            "console_event_types": counters["console_types"],
            "event_samples": event_samples,
            "event_samples_truncated": (
                counters["backend_total"] + counters["console_total"] > len(event_samples)
            ),
            "unregistered": True, "message": message + " No Steam Console command was executed.",
        }
    except Exception as error:
        return {"ok": False, "state": "capture-error", "port": port,
                "message": f"Steam output capture failed safely: {type(error).__name__}. No Steam Console command was executed."}
    finally:
        if client is not None:
            if registered and not cleanup_confirmed:
                try:
                    evaluate(cleanup_expression, 7603)
                except Exception:
                    pass
            try:
                client.close()
            except Exception:
                pass
