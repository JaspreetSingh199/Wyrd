"""Regression tests for safe recovery of Wyrd-managed ReShade shaders."""
from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import reshade_shaders
from reshade_shaders import inspect_shader_pack, install_default_shader_pack


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._stream = io.BytesIO(payload)
        self.headers = {"Content-Length": str(len(payload))}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self._stream.close()

    def read(self, size=-1):
        return self._stream.read(size)


class ReShadeShaderRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.game = root / "SteamLibrary" / "steamapps" / "common" / "Skyrim Special Edition"
        self.game.mkdir(parents=True)
        (self.game / "SkyrimSE.exe").write_bytes(b"fixture executable")
        self.wyrd_root = root / "wyrd-state"
        self.wyrd_root.mkdir()
        self.managed_paths = patch.object(
            reshade_shaders,
            "managed_paths",
            return_value={"root": self.wyrd_root},
        )
        self.managed_paths.start()
        self.addCleanup(self.managed_paths.stop)
        self.state_dir, self.manifest_path = reshade_shaders._state_paths(self.game)

    def _write_manifest(self):
        manifest = {
            "schema_version": 1,
            "game_path": str(self.game),
            "repository": reshade_shaders.SHADER_REPOSITORY,
            "branch": reshade_shaders.SHADER_BRANCH,
            "files": {
                "Shaders/Old.fx": hashlib.sha256(b"old effect").hexdigest(),
                "Textures/Old.png": hashlib.sha256(b"old texture").hexdigest(),
            },
            "uimask_kind": "placeholder",
        }
        reshade_shaders._write_manifest(self.manifest_path, manifest)
        return manifest

    @staticmethod
    def _archive() -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "reshade-shaders-slim/Shaders/Standard.fx",
                "technique Standard {}",
            )
            archive.writestr(
                "reshade-shaders-slim/Textures/Noise.png",
                b"fixture texture",
            )
        return buffer.getvalue()

    def test_missing_folder_with_valid_wyrd_manifest_is_recoverable(self):
        previous = self._write_manifest()

        result = inspect_shader_pack(self.game)

        self.assertEqual(result["state"], "missing")
        self.assertTrue(result["recoverable"])
        self.assertEqual(result["file_count"], len(previous["files"]))
        self.assertEqual(result["effect_count"], 0)
        self.assertIn("Install Default Shaders", result["message"])
        self.assertFalse((self.game / "reshade-shaders").exists())
        self.assertTrue(self.manifest_path.is_file())

    def test_missing_folder_can_be_reinstalled_and_stale_manifest_is_replaced(self):
        self._write_manifest()
        previous_manifest_hash = reshade_shaders._sha256(self.manifest_path)
        archive = self._archive()

        with patch.object(
            reshade_shaders.urllib.request,
            "urlopen",
            return_value=_FakeResponse(archive),
        ):
            installed = install_default_shader_pack(self.game)

        self.assertTrue(installed["ok"], installed.get("message"))
        shader_root = self.game / "reshade-shaders"
        effect = shader_root / "Shaders" / "Standard.fx"
        texture = shader_root / "Textures" / "Noise.png"
        mask = shader_root / "Textures" / "UIMask.png"
        self.assertTrue(effect.is_file())
        self.assertTrue(texture.is_file())
        self.assertTrue(mask.is_file())
        self.assertNotEqual(reshade_shaders._sha256(self.manifest_path), previous_manifest_hash)

        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["repository"], reshade_shaders.SHADER_REPOSITORY)
        self.assertEqual(manifest["files"]["Shaders/Standard.fx"], reshade_shaders._sha256(effect))
        self.assertEqual(manifest["files"]["Textures/Noise.png"], reshade_shaders._sha256(texture))
        self.assertEqual(manifest["files"]["Textures/UIMask.png"], reshade_shaders._sha256(mask))
        inspected = inspect_shader_pack(self.game)
        self.assertEqual(inspected["state"], "installed")
        self.assertGreater(inspected["effect_count"], 0)

    def test_failed_reinstall_keeps_stale_manifest_and_does_not_create_shader_folder(self):
        self._write_manifest()
        previous_manifest_hash = reshade_shaders._sha256(self.manifest_path)

        with patch.object(
            reshade_shaders.urllib.request,
            "urlopen",
            side_effect=OSError("network fixture failure"),
        ):
            result = install_default_shader_pack(self.game)

        self.assertFalse(result["ok"])
        self.assertEqual(reshade_shaders._sha256(self.manifest_path), previous_manifest_hash)
        self.assertFalse((self.game / "reshade-shaders").exists())
        self.assertEqual(inspect_shader_pack(self.game)["state"], "missing")

    def test_invalid_stale_manifest_is_blocked_not_replaced(self):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(
            json.dumps({"schema_version": 999, "game_path": str(self.game), "files": {}}),
            encoding="utf-8",
        )
        before = self.manifest_path.read_bytes()

        state = inspect_shader_pack(self.game)
        result = install_default_shader_pack(self.game)

        self.assertEqual(state["state"], "blocked")
        self.assertFalse(result["ok"])
        self.assertEqual(self.manifest_path.read_bytes(), before)
        self.assertFalse((self.game / "reshade-shaders").exists())

    def test_existing_unmanaged_shader_folder_is_never_reinstalled_over(self):
        shader_root = self.game / "reshade-shaders"
        (shader_root / "Shaders").mkdir(parents=True)
        user_effect = shader_root / "Shaders" / "MyEffect.fx"
        user_effect.write_text("user owned", encoding="utf-8")
        before = user_effect.read_bytes()

        state = inspect_shader_pack(self.game)
        result = install_default_shader_pack(self.game)

        self.assertEqual(state["state"], "existing")
        self.assertFalse(result["ok"])
        self.assertEqual(user_effect.read_bytes(), before)

    def test_shader_root_symlink_is_blocked(self):
        elsewhere = Path(self.temp.name) / "external-shaders"
        elsewhere.mkdir()
        (self.game / "reshade-shaders").symlink_to(elsewhere, target_is_directory=True)

        state = inspect_shader_pack(self.game)
        result = install_default_shader_pack(self.game)

        self.assertEqual(state["state"], "blocked")
        self.assertFalse(result["ok"])
        self.assertEqual(list(elsewhere.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
