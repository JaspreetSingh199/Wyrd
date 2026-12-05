"""Background workers for DepotDownloader and Skyrim staging."""
from __future__ import annotations

import codecs
import os
import re
import secrets
import select
import subprocess
import time
import sys
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from depotdownloader import (
    TOOL_VERSION,
    create_download_job,
    read_job_record,
    update_job_after_download,
    validate_downloaded_depots,
    write_job_record,
)
from skyrim_depot_catalog import STEAM_APP_ID, STEAM_DEPOT_IDS, get_downgrade_target
from skyrim_downgrade_transaction import create_verified_game_backup, prepare_staging_directory

STEAM_USERNAME = "jasper180001"
_ANSI = re.compile(r"\x1B(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1B\\))")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _safe_terminal_text(value: str) -> str:
    value = _ANSI.sub("", value).replace("\r", "\n")
    return _CONTROL.sub("", value)


class _QrOutputFilter:
    """Remove DepotDownloader's QRCoder 1.6.0 Unicode QR art from stdout.

    QRCoder 1.6.0 defaults to two characters for both module colors:
    "██" for dark modules and "  " for light modules. It emits one text
    line per QR module row. Preserve the whitespace while parsing.
    """

    HEADER = "Use the Steam Mobile App to sign in with this QR code:"

    def __init__(self) -> None:
        self._pending = ""
        self._capturing = False
        self._discarding_qr = False
        self._row_width: int | None = None
        self._rows: list[str] = []

    @staticmethod
    def _is_qr_row(line: str) -> bool:
        if len(line) < 42 or len(line) > 500 or len(line) % 2:
            return False
        return all(
            line[index:index + 2] in {"██", "  "}
            for index in range(0, len(line), 2)
        )

    def _consume_line(self, line: str) -> list[tuple[str, object]]:
        events: list[tuple[str, object]] = []
        line = line.rstrip("\r")
        if self.HEADER in line:
            prefix = line.split(self.HEADER, 1)[0]
            if prefix:
                events.append(("text", prefix + "\n"))
            self._capturing = True
            self._discarding_qr = False
            self._row_width = None
            self._rows = []
            events.append(("qr_pending", None))
            return events

        if self._discarding_qr:
            if self._is_qr_row(line):
                return []
            self._discarding_qr = False
            if line.strip():
                return [("text", line + "\n")]
            return []

        if not self._capturing:
            return [("text", line + "\n")]

        if not self._is_qr_row(line):
            self._capturing = False
            self._discarding_qr = True
            self._row_width = None
            self._rows = []
            events.append((
                "qr_error",
                "DepotDownloader's QR text did not match the pinned QRCoder 1.6.0 format. "
                "Cancel this attempt and retry the Steam sign-in.",
            ))
            return events

        if self._row_width is None:
            self._row_width = len(line)
        elif len(line) != self._row_width:
            self._capturing = False
            self._discarding_qr = True
            self._row_width = None
            self._rows = []
            events.append((
                "qr_error",
                "DepotDownloader returned an inconsistent QR matrix. "
                "Cancel this attempt and retry the Steam sign-in.",
            ))
            return events

        self._rows.append(line)
        # In QRCoder 1.6.0 each source module row is printed once. There are
        # two output characters per module, so the QR has row_width / 2 rows.
        expected_rows = self._row_width // 2
        if len(self._rows) == expected_rows:
            events.append(("qr_ready", list(self._rows)))
            self._capturing = False
            self._row_width = None
            self._rows = []
        return events

    def feed(self, chunk: str) -> list[tuple[str, object]]:
        self._pending += chunk
        events: list[tuple[str, object]] = []
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            events.extend(self._consume_line(line))
        return events

    def finish(self) -> list[tuple[str, object]]:
        events: list[tuple[str, object]] = []
        if self._pending:
            events.extend(self._consume_line(self._pending))
            self._pending = ""
        if self._capturing:
            self._capturing = False
            self._row_width = None
            self._rows = []
            events.append((
                "qr_error",
                "DepotDownloader closed its output before the QR matrix was complete. "
                "Cancel this attempt and retry the Steam sign-in.",
            ))
        return events


class DepotDownloadWorker(QThread):
    output = Signal(str)
    status = Signal(str)
    progress = Signal(int, str)
    authenticated = Signal(bool)
    qr_pending = Signal()
    qr_ready = Signal(object)
    qr_error = Signal(str)
    completed = Signal(dict)

    def __init__(
        self,
        target_key: str,
        *,
        remember_login: bool,
        remembered_session_ready: bool,
    ) -> None:
        super().__init__()
        self.target_key = target_key
        self.remember_login = bool(remember_login)
        self.remembered_session_ready = bool(remembered_session_ready)
        self._process: subprocess.Popen | None = None
        self._cancel_requested = False
        self.job_directory: Path | None = None
        self._auth_reported = False
        self._remembered_session_rejected = False
        self._active_depot_id: str | None = None
        self._depot_progress: dict[str, float] = {}

    def cancel(self) -> None:
        self._cancel_requested = True
        process = self._process
        if process is not None and process.poll() is None:
            try:
                # Only the DepotDownloader child is signalled. Steam, MO2 and
                # Skyrim are never enumerated for termination or signalled.
                process.terminate()
            except OSError:
                pass

    def _report_download_progress(self, text: str) -> None:
        """Emit per-depot progress from DepotDownloader's completed-file lines.

        SteamRE 3.4.0 prints a percentage after each completed file. It is
        scoped to the current depot, not the combined three-depot job. It can
        pause while chunks for one large file are being fetched.
        """
        for line in _safe_terminal_text(text).splitlines():
            started = re.search(r"\bDownloading depot\s+(\d+)\b", line, re.IGNORECASE)
            if started:
                depot_id = started.group(1)
                if depot_id in STEAM_DEPOT_IDS:
                    self._active_depot_id = depot_id
                    number = STEAM_DEPOT_IDS.index(depot_id) + 1
                    percent = int(round(self._depot_progress.get(depot_id, 0.0)))
                    self.progress.emit(
                        percent,
                        f"Downloading depot {number}/3 ({depot_id}) — waiting for file progress",
                    )
                continue

            completed = re.search(r"\bDepot\s+(\d+)\s+-\s+Downloaded\b", line, re.IGNORECASE)
            if completed:
                depot_id = completed.group(1)
                if depot_id in STEAM_DEPOT_IDS:
                    self._depot_progress[depot_id] = 100.0
                    number = STEAM_DEPOT_IDS.index(depot_id) + 1
                    self.progress.emit(100, f"Depot {number}/3 ({depot_id}) complete")
                    if self._active_depot_id == depot_id:
                        self._active_depot_id = None
                continue

            file_progress = re.match(r"^\s*(\d{1,3}(?:\.\d+)?)%\s+.+$", line)
            depot_id = self._active_depot_id
            if file_progress and depot_id in STEAM_DEPOT_IDS:
                percent = min(100.0, max(0.0, float(file_progress.group(1))))
                percent = max(percent, self._depot_progress.get(depot_id, 0.0))
                self._depot_progress[depot_id] = percent
                number = STEAM_DEPOT_IDS.index(depot_id) + 1
                self.progress.emit(
                    int(round(percent)),
                    f"Downloading depot {number}/3 ({depot_id}) — "
                    f"{percent:.1f}% of depot payload complete",
                )

    def _report_authentication(self, text: str) -> None:
        if self._auth_reported:
            return
        if f"Got AppInfo for {STEAM_APP_ID}" in text:
            self._auth_reported = True
            self.authenticated.emit(self.remember_login)

    def run(self) -> None:
        try:
            target = get_downgrade_target(self.target_key)
            module_root = Path(
                getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)
            ).resolve()
            verifier = module_root / "tools" / "verify-depotdownloader.sh"
            if not verifier.is_file() or verifier.is_symlink():
                raise RuntimeError(
                    "Wyrd's pinned DepotDownloader verifier is missing. "
                    "Run Wyrd from its complete repository installation."
                )

            self.status.emit("Verifying the pinned DepotDownloader installation…")
            verified = subprocess.run(
                ["bash", str(verifier), "--binary"],
                cwd=str(module_root),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=240,
                check=False,
            )
            if verified.stdout:
                self.output.emit(_safe_terminal_text(verified.stdout))
            if verified.returncode != 0:
                raise RuntimeError(
                    f"DepotDownloader verification failed (exit {verified.returncode}). "
                    "No Steam login or game files were started."
                )
            if self._cancel_requested:
                self.completed.emit({
                    "ok": False, "cancelled": True,
                    "message": "Download cancelled before Steam authentication began. No job was created.",
                })
                return

            self.job_directory, record = create_download_job(self.target_key)
            record["status"] = "authenticating"
            record["remember_session_requested"] = self.remember_login
            record["auth_method"] = (
                "remembered-session"
                if self.remember_login and self.remembered_session_ready
                else "qr"
            )
            write_job_record(self.job_directory, record)

            binary = (
                Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
                / "wyrd" / "tools" / "depotdownloader" / TOOL_VERSION / "DepotDownloader"
            )
            if binary.is_symlink() or not binary.is_file() or not os.access(binary, os.X_OK):
                raise RuntimeError("The verified DepotDownloader executable is not available.")

            login_id = secrets.randbelow(0xFFFFFFFF) + 1
            depot_ids = [item[0] for item in target.manifests]
            manifest_ids = [item[1] for item in target.manifests]
            command = [
                str(binary),
                "-app", STEAM_APP_ID,
                "-depot", *depot_ids,
                "-manifest", *manifest_ids,
                "-os", "windows",
                "-loginid", str(login_id),
            ]
            if self.remember_login and self.remembered_session_ready:
                command.extend(["-username", STEAM_USERNAME, "-remember-password"])
            else:
                command.append("-qr")
                if self.remember_login:
                    command.append("-remember-password")

            record = read_job_record(self.job_directory)
            record["status"] = "downloading"
            record["started_at"] = datetime.now(timezone.utc).isoformat()
            record["login_id_randomized"] = True
            write_job_record(self.job_directory, record)
            if self._cancel_requested:
                record["status"] = "cancelled"
                record["failure_reason"] = "The user cancelled before DepotDownloader started."
                write_job_record(self.job_directory, record)
                self.completed.emit({
                    "ok": False, "cancelled": True,
                    "message": "Download cancelled before Steam authentication began. The empty job record was retained.",
                    "job_directory": str(self.job_directory),
                })
                return

            self.status.emit(
                "Waiting for Steam authentication. Listening for DepotDownloader's QR challenge."
                if "-qr" in command else
                "Using the saved DepotDownloader Steam session…"
            )
            self._process = subprocess.Popen(
                command,
                cwd=str(self.job_directory),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
                start_new_session=True,
            )
            stream = self._process.stdout
            if stream is None:
                raise RuntimeError("DepotDownloader output stream could not be opened.")
            descriptor = stream.fileno()
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            qr_filter = _QrOutputFilter()

            def forward_output_events(events: list[tuple[str, object]]) -> None:
                for event, value in events:
                    if event == "text":
                        safe_text = _safe_terminal_text(str(value))
                        self.output.emit(safe_text)
                        self._report_download_progress(safe_text)
                    elif event == "qr_pending":
                        self.qr_pending.emit()
                    elif event == "qr_ready":
                        self.qr_ready.emit(value)
                    elif event == "qr_error":
                        self.qr_error.emit(str(value))

            marker_buffer = ""
            cancel_started_at = None
            while True:
                ready, _, _ = select.select([descriptor], [], [], 0.2)
                if ready:
                    chunk = os.read(descriptor, 8192)
                    if chunk:
                        decoded = decoder.decode(chunk)
                        if decoded:
                            # The QR matrix is intercepted before normal console
                            # formatting. Its block characters and significant
                            # trailing spaces are never sent to QPlainTextEdit.
                            forward_output_events(qr_filter.feed(decoded))
                            marker_buffer = (marker_buffer + decoded)[-2048:]
                            decoded_lower = decoded.casefold()
                            if any(
                                token.casefold() in decoded_lower
                                for token in ("AccessDenied", "Failed to authenticate", "InvalidPassword")
                            ):
                                self._remembered_session_rejected = True
                            self._report_authentication(marker_buffer)
                    else:
                        break
                if self._process.poll() is not None and not ready:
                    break
                if self._cancel_requested and self._process.poll() is None:
                    if cancel_started_at is None:
                        cancel_started_at = time.monotonic()
                        try:
                            self._process.terminate()
                        except OSError:
                            pass
                    elif time.monotonic() - cancel_started_at >= 8:
                        try:
                            # This PID is the DepotDownloader child created above.
                            # Do not use process-name scans or signal any Steam/game process.
                            self._process.kill()
                        except OSError:
                            pass

            tail = decoder.decode(b"", final=True)
            if tail:
                forward_output_events(qr_filter.feed(tail))
                marker_buffer = (marker_buffer + tail)[-2048:]
                tail_lower = tail.casefold()
                if any(
                    token.casefold() in tail_lower
                    for token in ("AccessDenied", "Failed to authenticate", "InvalidPassword")
                ):
                    self._remembered_session_rejected = True
                self._report_authentication(marker_buffer)
            forward_output_events(qr_filter.finish())
            return_code = self._process.wait()

            record = read_job_record(self.job_directory)
            record["exit_code"] = int(return_code)
            record["authenticated"] = self._auth_reported
            if self._cancel_requested:
                record["status"] = "cancelled"
                record["failure_reason"] = "The user cancelled the DepotDownloader process."
                write_job_record(self.job_directory, record)
                self.completed.emit({
                    "ok": False, "cancelled": True,
                    "message": "Download cancelled. The incomplete job workspace was retained.",
                    "job_directory": str(self.job_directory),
                })
                return
            if return_code != 0:
                record["status"] = "failed"
                record["failure_reason"] = f"DepotDownloader exited with code {return_code}."
                write_job_record(self.job_directory, record)
                self.completed.emit({
                    "ok": False,
                    "message": f"DepotDownloader exited with code {return_code}. "
                               "The incomplete workspace was retained for inspection.",
                    "job_directory": str(self.job_directory),
                    "remembered_session_retry_with_qr": (
                        self.remember_login and self.remembered_session_ready
                    ),
                })
                return

            self.status.emit("Validating the three downloaded depot trees…")
            # Keep the transcript in memory only. It is not persisted to Wyrd logs
            # or job metadata because downloader output contains QR/auth material.
            output_text = marker_buffer
            validation = validate_downloaded_depots(self.job_directory, output_text)
            update_job_after_download(self.job_directory, validation)
            record = read_job_record(self.job_directory)
            record["authenticated"] = self._auth_reported
            write_job_record(self.job_directory, record)
            self.completed.emit({
                "ok": True,
                "message": (
                    f"Downloaded and validated {validation['payload_file_count']:,} files "
                    f"({validation['payload_size_bytes'] / (1024 ** 3):.2f} GiB) "
                    f"across all three Skyrim {target.key} depots."
                ),
                "job_directory": str(self.job_directory),
                "target_key": target.key,
                **validation,
            })
        except Exception as error:
            if self.job_directory is not None:
                try:
                    record = read_job_record(self.job_directory)
                    record["status"] = "failed"
                    record["failure_reason"] = str(error)[:500]
                    write_job_record(self.job_directory, record)
                except Exception:
                    pass
            self.completed.emit({
                "ok": False,
                "message": f"DepotDownloader job failed safely: {error}",
                "job_directory": str(self.job_directory) if self.job_directory else "",
                "remembered_session_retry_with_qr": (
                    self.remember_login and self.remembered_session_ready
                    and self._remembered_session_rejected
                ),
            })
        finally:
            if self._process is not None:
                if self._process.poll() is None:
                    try:
                        self._process.kill()
                        self._process.wait(timeout=5)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                try:
                    if self._process.stdout:
                        self._process.stdout.close()
                except OSError:
                    pass



class DowngradeBackupWorker(QThread):
    """Create and verify a separate pre-Apply copy of the installed game."""

    status = Signal(str)
    completed = Signal(dict)

    def __init__(
        self,
        game_directory: Path,
        expected_source_game_sha256: str | None = None,
        expected_creation_club_manifest_sha256: str | None = None,
    ) -> None:
        super().__init__()
        self.game_directory = Path(game_directory)
        self.expected_source_game_sha256 = expected_source_game_sha256
        self.expected_creation_club_manifest_sha256 = expected_creation_club_manifest_sha256

    def run(self) -> None:
        try:
            self.status.emit("Hashing the installed Skyrim folder and checking backup space…")
            result = create_verified_game_backup(self.game_directory)
            if (
                self.expected_source_game_sha256
                and result.get("sha256") != self.expected_source_game_sha256
            ):
                raise RuntimeError(
                    "The installed Skyrim folder changed after the install stage was built. "
                    "The verified copy was retained at "
                    f"{result.get('backup_directory')}; re-stage the current game before applying."
                )
            if (
                self.expected_creation_club_manifest_sha256
                and result.get("creation_club_manifest_sha256")
                != self.expected_creation_club_manifest_sha256
            ):
                raise RuntimeError(
                    "Creation Club files or Skyrim.ccc changed after staging. The verified copy was "
                    f"retained at {result.get('backup_directory')}; re-stage the current game."
                )
            self.completed.emit(result)
        except Exception as error:
            self.completed.emit({
                "ok": False,
                "message": f"Skyrim backup failed safely: {error}",
            })


class DowngradeStageWorker(QThread):
    status = Signal(str)
    completed = Signal(dict)

    def __init__(self, job_directory: Path, game_directory: Path) -> None:
        super().__init__()
        self.job_directory = Path(job_directory)
        self.game_directory = Path(game_directory)

    def run(self) -> None:
        try:
            from depotdownloader import (
                get_output_roots, read_job_record, validate_downloaded_depots,
                write_job_record,
            )
            record = read_job_record(self.job_directory)
            target = get_downgrade_target(str(record["target_key"]))
            self.status.emit("Revalidating downloaded files and checking staging space…")
            recorded_roots = get_output_roots(self.job_directory)
            synthetic_total = (
                f"Total downloaded: {int(record.get('downloader_downloaded_bytes', 0))} bytes"
            )
            validation = validate_downloaded_depots(self.job_directory, synthetic_total)
            validated_roots = {
                depot_id: Path(path).resolve(strict=True)
                for depot_id, path in validation["output_roots"].items()
            }
            if validated_roots != {
                depot_id: path.resolve(strict=True)
                for depot_id, path in recorded_roots.items()
            }:
                raise RuntimeError(
                    "The validated depot output paths no longer match the Wyrd job record."
                )
            if (
                int(validation["payload_file_count"]) != int(record.get("payload_file_count", -1))
                or int(validation["payload_size_bytes"]) != int(record.get("payload_size_bytes", -1))
            ):
                raise RuntimeError(
                    "The downloaded payload changed after validation; staging was refused."
                )
            output_roots = validated_roots
            self.status.emit(
                f"Building a verified Skyrim {target.executable_version} staging directory…"
            )
            result = prepare_staging_directory(
                self.game_directory, output_roots, target.key,
            )
            record["status"] = "staged"
            record["stage_directory"] = result["stage_directory"]
            record["staged_file_count"] = result["file_count"]
            record["staged_size_bytes"] = result["size_bytes"]
            record["stage_source_game_version"] = result["source_game_version"]
            record["stage_source_game_sha256"] = result["source_game_sha256"]
            record["stage_creation_club_manifest_sha256"] = result["creation_club_manifest_sha256"]
            record["staged_creation_club_file_count"] = result["creation_club_file_count"]
            record["staged_creation_club_plugin_count"] = result["creation_club_plugin_count"]
            record["staged_creation_club_size_bytes"] = result["creation_club_size_bytes"]
            record["staged_creation_club_conflict_count"] = result["creation_club_conflict_count"]
            record["staged_creation_club_conflicts"] = result["creation_club_conflicts"]
            write_job_record(self.job_directory, record)
            self.completed.emit({"ok": True, **result, "job_directory": str(self.job_directory)})
        except Exception as error:
            self.completed.emit({
                "ok": False,
                "message": f"Staging was refused; the installed game was not changed: {error}",
                "job_directory": str(self.job_directory),
            })


class DowngradeApplyWorker(QThread):
    """Perform the confirmed game-folder swap away from the Qt UI thread."""

    status = Signal(str)
    completed = Signal(dict)

    def __init__(
        self,
        job_directory: Path,
        game_directory: Path,
        backup_directory: Path,
        *,
        allow_new_content_catalog: bool = False,
        allow_creation_club_conflicts: bool = False,
    ) -> None:
        super().__init__()
        self.job_directory = Path(job_directory)
        self.game_directory = Path(game_directory)
        self.backup_directory = Path(backup_directory)
        self.allow_new_content_catalog = bool(allow_new_content_catalog)
        self.allow_creation_club_conflicts = bool(allow_creation_club_conflicts)

    def run(self) -> None:
        skse_removal_snapshot = None
        try:
            from datetime import datetime, timezone
            from depotdownloader import read_job_record, write_job_record
            from skyrim_downgrade_transaction import (
                apply_staged_downgrade,
                game_tree_sha256,
                verify_game_backup_snapshot,
                verify_game_source_snapshot,
            )
            from skse_manager import inspect_skse_installation, remove_skse
            from steam_manifest_patcher import verify_skyrim_manifest_protection

            record = read_job_record(self.job_directory)
            stage_value = record.get("stage_directory")
            if not stage_value:
                raise RuntimeError("The saved job has no verified install stage.")
            pre_backup = (
                record.get("pre_apply_backup")
                if isinstance(record.get("pre_apply_backup"), dict) else {}
            )
            stage_game_sha256 = str(record.get("stage_source_game_sha256", "")).strip()
            stage_cc_sha256 = str(record.get("stage_creation_club_manifest_sha256", "")).strip()
            source_version = str(record.get("stage_source_game_version", "")).strip()
            if not stage_game_sha256 or not stage_cc_sha256 or not source_version:
                raise RuntimeError(
                    "This stage predates source-snapshot verification. Rebuild the install folder "
                    "and create a new verified backup before applying."
                )
            if (
                pre_backup.get("sha256") != stage_game_sha256
                or pre_backup.get("creation_club_manifest_sha256") != stage_cc_sha256
            ):
                raise RuntimeError(
                    "The verified pre-Apply backup does not match the exact Skyrim/Creation Club "
                    "snapshot used to build this stage. Re-stage and create a fresh backup."
                )
            verify_game_backup_snapshot(
                Path(str(pre_backup.get("directory", ""))),
                stage_game_sha256,
                expected_version=source_version,
                expected_creation_club_manifest_sha256=stage_cc_sha256,
            )

            # Verify the complete live source tree BEFORE Wyrd deliberately
            # removes its own SKSE files. The old flow removed SKSE in the UI
            # before starting this worker, which guaranteed a digest mismatch
            # for any game that had Wyrd-managed SKSE installed at staging.
            self.status.emit("Verifying the installed Skyrim snapshot…")
            verify_game_source_snapshot(
                self.game_directory,
                stage_game_sha256,
                expected_version=source_version,
                expected_creation_club_manifest_sha256=stage_cc_sha256,
            )

            protection = (
                record.get("steam_manifest_protection")
                if isinstance(record.get("steam_manifest_protection"), dict) else {}
            )
            self.status.emit("Rechecking Steam manifest protection…")
            verify_skyrim_manifest_protection(self.game_directory, protection)

            # Remove only Wyrd-owned SKSE after the original stage/backup/live
            # snapshots have all matched. Unmanaged files are left in place.
            skse_state = inspect_skse_installation(self.game_directory)
            skse_status = skse_state.get("state")
            if skse_status in {"modified", "error"}:
                raise RuntimeError(
                    "Wyrd cannot safely remove its current SKSE installation before the version switch. "
                    + skse_state.get("message", "SKSE ownership or integrity needs attention.")
                )
            if skse_status != "unmanaged" and skse_state.get("file_count"):
                self.status.emit("Creating a recovery snapshot and removing Wyrd-managed SKSE…")
                removal = remove_skse(self.game_directory)
                if not removal.get("ok"):
                    raise RuntimeError(
                        removal.get("message", "Wyrd-managed SKSE could not be removed safely.")
                    )
                skse_removal_snapshot = removal.get("snapshot")

            # SKSE removal is an intentional, ownership-verified change after
            # the source snapshot was checked. Pin the resulting tree and check
            # it again in apply_staged_downgrade immediately before the swap.
            expected_live_game_sha256 = game_tree_sha256(self.game_directory)
            self.status.emit("Applying the verified Skyrim folder. Do not close Wyrd…")
            result = apply_staged_downgrade(
                self.game_directory,
                Path(str(stage_value)),
                str(record["target_key"]),
                confirmed=True,
                backup_directory=self.backup_directory,
                expected_source_game_sha256=stage_game_sha256,
                expected_live_game_sha256=expected_live_game_sha256,
                expected_creation_club_manifest_sha256=stage_cc_sha256,
                expected_source_version=source_version,
                allow_new_content_catalog=self.allow_new_content_catalog,
                creation_club_conflicts=record.get("staged_creation_club_conflicts", []),
                allow_creation_club_conflicts=self.allow_creation_club_conflicts,
            )
            record["status"] = "applied"
            record["backup_directory"] = result["backup_directory"]
            record["applied_at"] = datetime.now(timezone.utc).isoformat()
            message = result["message"]
            try:
                write_job_record(self.job_directory, record)
            except (OSError, RuntimeError, ValueError) as metadata_error:
                message += (
                    "\n\nThe game swap succeeded, but Wyrd could not update the job record: "
                    + str(metadata_error)
                )
            self.completed.emit({
                "ok": True,
                "message": message,
                "backup_directory": result["backup_directory"],
                "installed_version": result["installed_version"],
                "job_record": record,
            })
        except (OSError, RuntimeError, ValueError, KeyError) as error:
            message = f"Apply failed safely: {error}"
            if skse_removal_snapshot:
                try:
                    from skse_manager import restore_removed_skse

                    restored = restore_removed_skse(self.game_directory, skse_removal_snapshot)
                    if restored.get("ok"):
                        message += "\n\nThe previous Wyrd-managed SKSE installation was restored."
                    else:
                        message += (
                            "\n\nSKSE recovery needs attention. Keep the removal snapshot and review: "
                            + restored.get("message", "Automatic SKSE restoration failed.")
                        )
                except Exception as restore_error:
                    message += (
                        "\n\nSKSE recovery needs attention. Keep the removal snapshot. "
                        f"Automatic restoration error: {restore_error}"
                    )
            self.completed.emit({
                "ok": False,
                "message": message,
            })


class SkyrimBackupRestoreWorker(QThread):
    """Restore a verified full-game backup without blocking the Qt event loop."""

    status = Signal(str)
    completed = Signal(dict)

    def __init__(self, game_directory: Path, backup_directory: Path) -> None:
        super().__init__()
        self.game_directory = Path(game_directory)
        self.backup_directory = Path(backup_directory)

    def run(self) -> None:
        try:
            from skyrim_downgrade_transaction import restore_game_backup
            self.status.emit("Validating the selected Skyrim backup…")
            self.status.emit("Copying the full game backup. This can take several minutes…")
            result = restore_game_backup(
                self.game_directory,
                self.backup_directory,
                confirmed=True,
            )
            self.status.emit("Verifying the restored Skyrim installation…")
            self.completed.emit(result)
        except Exception as error:
            self.completed.emit({
                "ok": False,
                "message": f"Skyrim backup restore failed safely: {error}",
            })
