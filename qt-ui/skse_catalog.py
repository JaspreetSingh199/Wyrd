"""Pinned SKSE64 builds keyed by distribution and exact Skyrim runtime.

Only exact builds listed by the official SKSE release and archived-build pages are supported.
Steam and GOG packages are intentionally separate even where runtimes look
similar. Unknown stores/runtimes are rejected rather than guessed.
"""
from __future__ import annotations

# Keys are (distribution, four-part SkyrimSE.exe runtime version).
SKSE_BUILDS = {
    ("steam", "1.5.97.0"): {
        "distribution": "steam",
        "skse_version": "2.0.20",
        "archive_name": "skse64_2_00_20.7z",
        "archive_url": "https://skse.silverlock.org/beta/skse64_2_00_20.7z",
        "runtime_dll": "skse64_1_5_97.dll",
        "source": "Official SKSE Special Edition build (Steam)",
        "archive_max_bytes": 5 * 1024 * 1024,
        "tested": False,
    },
    ("steam", "1.6.640.0"): {
        "distribution": "steam",
        "skse_version": "2.2.3",
        "archive_name": "skse64_2_02_03.7z",
        "archive_url": "https://skse.silverlock.org/beta/skse64_2_02_03.7z",
        "runtime_dll": "skse64_1_6_640.dll",
        "source": "Official archived SKSE Anniversary Edition build (Steam)",
        "archive_max_bytes": 5 * 1024 * 1024,
        "tested": False,
    },
    ("steam", "1.6.1170.0"): {
        "distribution": "steam",
        "skse_version": "2.2.6",
        "archive_name": "skse64_2_02_06.7z",
        "archive_url": "https://skse.silverlock.org/download/archive/skse64_2_02_06.7z",
        "runtime_dll": "skse64_1_6_1170.dll",
        "source": "Official archived SKSE Steam Anniversary Edition build",
        "archive_max_bytes": 5 * 1024 * 1024,
        "tested": False,
    },
    ("steam", "1.7.104.0"): {
        "distribution": "steam",
        "skse_version": "2.3.1",
        "archive_name": None,
        "archive_url": None,
        "runtime_dll": "skse64_1_7_104.dll",
        "source": "Official SKSE Steam build hosted on Nexus",
        "download_provider": "nexus",
        "download_url": "https://www.nexusmods.com/skyrimspecialedition/mods/30379?tab=files",
        "installable": False,
        "tested": False,
    },
    ("gog", "1.6.1179.0"): {
        "distribution": "gog",
        "skse_version": "2.2.6",
        "archive_name": "skse64_2_02_06_gog.7z",
        "archive_url": "https://skse.silverlock.org/beta/skse64_2_02_06_gog.7z",
        "runtime_dll": "skse64_1_6_1179.dll",
        "source": "Official SKSE GOG Anniversary Edition build",
        "archive_max_bytes": 5 * 1024 * 1024,
        # Catalogued from the official release page; Wyrd/GOG runtime testing
        # has not been performed.
        "tested": False,
    },
}
