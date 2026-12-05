"""Pinned SKSE64 builds keyed by the exact Skyrim executable runtime.

Only builds listed by the official SKSE release page are supported. Unknown
runtimes are deliberately unsupported rather than guessed.
"""
from __future__ import annotations

SKSE_BUILDS = {
    "1.5.97.0": {
        "skse_version": "2.0.20",
        "archive_name": "skse64_2_00_20.7z",
        "archive_url": "https://skse.silverlock.org/beta/skse64_2_00_20.7z",
        "runtime_dll": "skse64_1_5_97.dll",
        "source": "Official SKSE Special Edition build",
        # SKSE's official page does not publish a cryptographic digest.
        # A conservative size ceiling is used before archive validation.
        "archive_max_bytes": 5 * 1024 * 1024,
    },
}
