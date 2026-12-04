"""Pinned Steam depot manifests for supported Skyrim SE full downgrades.

The catalogue is deliberately data-only. A manifest ID never proves a successful
downgrade; downloaded depot contents must be staged and the executable version
verified before any installed game file is replaced.
"""
from __future__ import annotations

from dataclasses import dataclass


STEAM_APP_ID = "489830"
STEAM_DEPOT_IDS = ("489831", "489832", "489833")
ESTIMATED_DOWNLOAD_GB = 20


@dataclass(frozen=True)
class SkyrimDowngradeTarget:
    key: str
    executable_version: str
    manifests: tuple[tuple[str, str], ...]
    estimated_download_gb: int = ESTIMATED_DOWNLOAD_GB

    def manifest_map(self) -> dict[str, str]:
        return dict(self.manifests)


# Steam manifest values sourced from Jackify Game Downgrader v0.2.7:
# https://github.com/Omni-guides/JackifyGameDowngrader/blob/v0.2.7/games/skyrim_se.json
# Keep the complete three-depot set together for each target runtime.
_TARGETS = {
    "1.5.97": SkyrimDowngradeTarget(
        key="1.5.97",
        executable_version="1.5.97.0",
        manifests=(
            ("489831", "7848722008564294070"),
            ("489832", "8702665189575304780"),
            ("489833", "2289561010626853674"),
        ),
    ),
    "1.6.640": SkyrimDowngradeTarget(
        key="1.6.640",
        executable_version="1.6.640.0",
        manifests=(
            ("489831", "3660787314279169352"),
            ("489832", "2756691988703496654"),
            ("489833", "5291801952219815735"),
        ),
    ),
    "1.6.1170": SkyrimDowngradeTarget(
        key="1.6.1170",
        executable_version="1.6.1170.0",
        manifests=(
            ("489831", "8442952117333549665"),
            ("489832", "8042843504692938467"),
            ("489833", "1914580699073641964"),
        ),
    ),
}


def supported_downgrade_targets() -> tuple[SkyrimDowngradeTarget, ...]:
    """Return supported targets, newest first."""
    return tuple(
        _TARGETS[key]
        for key in sorted(
            _TARGETS,
            key=lambda value: tuple(int(part) for part in value.split(".")),
            reverse=True,
        )
    )


def get_downgrade_target(key: str) -> SkyrimDowngradeTarget:
    """Return one known target or fail closed for an unknown version."""
    try:
        return _TARGETS[key]
    except KeyError as error:
        raise ValueError(f"Unsupported Skyrim SE downgrade target: {key}") from error
