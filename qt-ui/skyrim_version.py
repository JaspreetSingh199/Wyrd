"""Read Skyrim's Windows executable version without starting Proton or Wine.

The parser reads the PE VERSIONINFO resource from SkyrimSE.exe. It is
intentionally read-only: version detection must never launch a compatibility
runtime or modify the game, Steam library, or AppID 489830 prefix.

The PE resource traversal is adapted from the GPL-3.0 implementation in
Jackify Game Downgrader: https://github.com/Omni-guides/JackifyGameDowngrader
Copyright (C) Omni-guides contributors.
"""
from __future__ import annotations

import struct
from pathlib import Path

_RT_VERSION = 16
_VS_VERSION_KEY = "VS_VERSION_INFO\x00".encode("utf-16-le")
_VS_FIXEDFILEINFO_SIGNATURE = 0xFEEF04BD


def _checked_unpack(data: bytes, fmt: str, offset: int) -> tuple:
    size = struct.calcsize(fmt)
    if offset < 0 or offset + size > len(data):
        raise ValueError("Truncated PE version resource.")
    return struct.unpack_from(fmt, data, offset)


def _rva_to_offset(
    sections: list[tuple[int, int, int, int]], rva: int, size: int = 1
) -> int | None:
    for virtual_size, virtual_address, raw_size, raw_pointer in sections:
        span = max(virtual_size, raw_size)
        if virtual_address <= rva < virtual_address + span:
            delta = rva - virtual_address
            if delta >= raw_size or size > raw_size - delta:
                return None
            return raw_pointer + delta
    return None


def _resource_entries(
    data: bytes, resource_base: int, resource_size: int, relative_offset: int
) -> list[tuple[int, int]]:
    header_offset = resource_base + relative_offset
    if relative_offset < 0 or relative_offset + 16 > resource_size:
        raise ValueError("Invalid PE resource directory.")
    named, ids = _checked_unpack(data, "<HH", header_offset + 12)
    count = named + ids
    entries_offset = relative_offset + 16
    if entries_offset + count * 8 > resource_size:
        raise ValueError("Truncated PE resource entries.")
    entries = []
    for index in range(count):
        entries.append(_checked_unpack(
            data, "<II", resource_base + entries_offset + index * 8
        ))
    return entries


def _find_version_resource(
    data: bytes, resource_base: int, resource_size: int
) -> tuple[int, int] | None:
    for resource_type, name_offset in _resource_entries(
        data, resource_base, resource_size, 0
    ):
        if resource_type != _RT_VERSION or not name_offset & 0x80000000:
            continue
        name_directory = name_offset & 0x7FFFFFFF
        for _name_id, language_offset in _resource_entries(
            data, resource_base, resource_size, name_directory
        ):
            if not language_offset & 0x80000000:
                continue
            language_directory = language_offset & 0x7FFFFFFF
            for _language_id, data_offset in _resource_entries(
                data, resource_base, resource_size, language_directory
            ):
                if data_offset & 0x80000000:
                    continue
                relative = data_offset
                if relative < 0 or relative + 16 > resource_size:
                    continue
                rva, size = _checked_unpack(
                    data, "<II", resource_base + relative
                )
                return rva, size
    return None


def _read_string_version(data: bytes, version_offset: int, version_size: int) -> str | None:
    """Read FileVersion/ProductVersion string values from a VS_VERSIONINFO blob.

    Some older Skyrim executables expose the correct runtime in the string
    table while VS_FIXEDFILEINFO contains a generic 1.0.0.0 value.
    """
    end = min(len(data), version_offset + version_size)
    for label in ("FileVersion", "ProductVersion"):
        key = (label + "\\x00").encode("utf-16-le")
        cursor = version_offset
        while True:
            found = data.find(key, cursor, end)
            if found < 0:
                break
            cursor = found + len(key)
            block_start = found - 6
            if block_start < version_offset:
                continue
            try:
                block_length, value_length, value_type = _checked_unpack(
                    data, "<HHH", block_start
                )
            except (ValueError, struct.error):
                continue
            if value_type != 1 or block_length < 6 + len(key):
                continue
            value_start = (found + len(key) + 3) & ~3
            value_bytes = value_length * 2
            if value_length <= 0 or value_start + value_bytes > min(end, block_start + block_length):
                continue
            raw = data[value_start:value_start + value_bytes]
            value = raw.decode("utf-16-le", errors="ignore").rstrip("\\x00").strip()
            if value and all(part.isdigit() for part in value.split(".")) and len(value.split(".")) >= 3:
                return value
    return None


def _parse_pe_file_version(data: bytes) -> str | None:
    if len(data) < 0x40 or data[:2] != b"MZ":
        return None

    pe_offset, = _checked_unpack(data, "<I", 0x3C)
    if data[pe_offset:pe_offset + 4] != b"PE\0\0":
        return None

    file_header = pe_offset + 4
    number_of_sections, = _checked_unpack(data, "<H", file_header + 2)
    optional_size, = _checked_unpack(data, "<H", file_header + 16)
    optional_header = file_header + 20
    optional_end = optional_header + optional_size
    if optional_end > len(data):
        return None

    magic, = _checked_unpack(data, "<H", optional_header)
    if magic == 0x10B:  # PE32
        directory_count_offset = optional_header + 92
        directories_offset = optional_header + 96
    elif magic == 0x20B:  # PE32+
        directory_count_offset = optional_header + 108
        directories_offset = optional_header + 112
    else:
        return None

    if directories_offset + 3 * 8 > optional_end:
        return None
    directory_count, = _checked_unpack(data, "<I", directory_count_offset)
    if directory_count < 3:
        return None
    resource_rva, resource_size = _checked_unpack(
        data, "<II", directories_offset + 2 * 8
    )
    if not resource_rva or resource_size < 16:
        return None

    section_table = optional_end
    sections: list[tuple[int, int, int, int]] = []
    for index in range(number_of_sections):
        section = section_table + index * 40
        virtual_size, virtual_address, raw_size, raw_pointer = _checked_unpack(
            data, "<IIII", section + 8
        )
        sections.append((virtual_size, virtual_address, raw_size, raw_pointer))

    resource_base = _rva_to_offset(sections, resource_rva, resource_size)
    if resource_base is None or resource_base + resource_size > len(data):
        return None

    resource = _find_version_resource(data, resource_base, resource_size)
    if resource is None:
        return None
    version_rva, version_size = resource
    version_offset = _rva_to_offset(sections, version_rva, version_size)
    if version_offset is None or version_size < 6 + len(_VS_VERSION_KEY) + 16:
        return None
    if version_offset + version_size > len(data):
        return None

    # VS_VERSIONINFO: WORD length, WORD value length, WORD type, UTF-16 key,
    # DWORD alignment, then VS_FIXEDFILEINFO.
    key_start = version_offset + 6
    key_end = key_start + len(_VS_VERSION_KEY)
    if data[key_start:key_end] != _VS_VERSION_KEY:
        return None
    fixed_info = (key_end + 3) & ~3
    signature, = _checked_unpack(data, "<I", fixed_info)
    if signature == _VS_FIXEDFILEINFO_SIGNATURE:
        version_ms, version_ls = _checked_unpack(data, "<II", fixed_info + 8)
        fixed_version = ".".join(str(part) for part in (
            version_ms >> 16, version_ms & 0xFFFF,
            version_ls >> 16, version_ls & 0xFFFF,
        ))
    else:
        fixed_version = None

    # Prefer the named runtime string when the fixed version is generic. The
    # Skyrim 1.5.97 executable reports 1.0.0.0 in VS_FIXEDFILEINFO while its
    # FileVersion and ProductVersion strings correctly report 1.5.97.0.
    if fixed_version in {None, "1.0.0.0"}:
        string_version = _read_string_version(data, version_offset, version_size)
        if string_version:
            return string_version
    return fixed_version


def read_pe_file_version(executable: Path) -> str | None:
    """Return a PE executable's four-part file version, or None if unavailable."""
    path = Path(executable).expanduser()
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return _parse_pe_file_version(path.read_bytes())
    except (OSError, ValueError, struct.error, OverflowError):
        return None


def read_skyrim_runtime_version(game_directory: Path) -> str | None:
    """Read the installed Skyrim SE runtime version from SkyrimSE.exe."""
    return read_pe_file_version(Path(game_directory) / "SkyrimSE.exe")
