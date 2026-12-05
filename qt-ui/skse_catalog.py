"""Pinned SKSE64 builds keyed by the exact Skyrim executable runtime.

Only builds whose game-runtime mapping has been checked against the SKSE
release notes are listed here. Unknown runtimes are deliberately unsupported.
"""
from __future__ import annotations

SKSE_BUILDS = {
    "1.6.1170.0": {
        "skse_version": "2.2.6",
        "archive_name": "skse64_2_02_06.7z",
        "archive_url": "https://skse.silverlock.org/download/archive/skse64_2_02_06.7z",
        "runtime_dll": "skse64_1_6_1170.dll",
        "source": "Official SKSE archive",
        # The official archive index reports approximately 734 KiB. SKSE does
        # not publish a cryptographic digest for archived 7z packages.
        "archive_max_bytes": 5 * 1024 * 1024,
    },
}
