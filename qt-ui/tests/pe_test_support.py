"""Tiny PE32+ fixture builder shared by the Skyrim executable-version tests."""
import struct


def make_versioned_pe(version=(1, 6, 1170, 0)) -> bytes:
    """Build a minimal PE32+ image with one RT_VERSION resource."""
    data = bytearray(0x500)
    pe = 0x80
    file_header = pe + 4
    optional_header = file_header + 20
    optional_size = 0xF0
    section_header = optional_header + optional_size
    resource_base = 0x200

    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, pe)
    data[pe:pe + 4] = b"PE\0\0"
    struct.pack_into("<H", data, file_header + 2, 1)
    struct.pack_into("<H", data, file_header + 16, optional_size)
    struct.pack_into("<H", data, optional_header, 0x20B)
    struct.pack_into("<I", data, optional_header + 108, 16)
    struct.pack_into("<II", data, optional_header + 112 + 2 * 8, 0x1000, 0x200)
    struct.pack_into("<IIII", data, section_header + 8, 0x200, 0x1000, 0x200, resource_base)

    struct.pack_into("<HH", data, resource_base + 12, 0, 1)
    struct.pack_into("<II", data, resource_base + 16, 16, 0x80000020)
    name_dir = resource_base + 0x20
    struct.pack_into("<HH", data, name_dir + 12, 0, 1)
    struct.pack_into("<II", data, name_dir + 16, 1, 0x80000040)
    language_dir = resource_base + 0x40
    struct.pack_into("<HH", data, language_dir + 12, 0, 1)
    struct.pack_into("<II", data, language_dir + 16, 1033, 0x60)
    struct.pack_into("<IIII", data, resource_base + 0x60, 0x1100, 0x80, 0, 0)

    version_offset = 0x300
    struct.pack_into("<HHH", data, version_offset, 0x80, 52, 0)
    key = "VS_VERSION_INFO\0".encode("utf-16-le")
    key_start = version_offset + 6
    data[key_start:key_start + len(key)] = key
    fixed_info = (key_start + len(key) + 3) & ~3
    major, minor, build, revision = version
    version_ms = (major << 16) | minor
    version_ls = (build << 16) | revision
    fixed_values = [
        0xFEEF04BD, 0x00010000, version_ms, version_ls,
        0, 0, 0, 0, 0, 0, 0, 0, 0,
    ]
    struct.pack_into("<13I", data, fixed_info, *fixed_values)
    return bytes(data)
