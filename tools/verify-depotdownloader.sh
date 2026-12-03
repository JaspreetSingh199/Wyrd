#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
RELEASE_FILE="$SCRIPT_DIR/../qt-ui/depotdownloader_release.json"

if [[ ! -f "$RELEASE_FILE" ]]; then
    echo "Release pin file not found: $RELEASE_FILE" >&2
    exit 2
fi

mapfile -t RELEASE_VALUES < <(python3 - "$RELEASE_FILE" <<'PY'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as stream:
    release = json.load(stream)
for key in ("version", "asset", "download_url", "size_bytes", "sha256", "commit_sha"):
    value = release.get(key)
    if not isinstance(value, (str, int)) or not str(value):
        raise SystemExit(f"Invalid release pin field: {key}")
    print(value)
PY
)

VERSION="${RELEASE_VALUES[0]}"
ASSET="${RELEASE_VALUES[1]}"
URL="${RELEASE_VALUES[2]}"
EXPECTED_SIZE="${RELEASE_VALUES[3]}"
EXPECTED_SHA256="${RELEASE_VALUES[4]}"
COMMIT_SHA="${RELEASE_VALUES[5]}"
MODE="${1:---binary}"

case "$MODE" in
    --binary|--manifest-probe) ;;
    *)
        echo "Usage: $0 [--binary|--manifest-probe]" >&2
        exit 2
        ;;
esac

case "$(uname -m)" in
    x86_64|amd64) ;;
    *)
        echo "This pin is for Linux x86_64; detected architecture: $(uname -m)" >&2
        exit 2
        ;;
esac

for dependency in curl sha256sum python3 od tee awk tr stat install mkdir mv rm mktemp; do
    if ! command -v "$dependency" >/dev/null 2>&1; then
        echo "Required command not found: $dependency" >&2
        exit 2
    fi
done

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
WYRD_DATA="$DATA_HOME/wyrd"
TOOL_PARENT="$WYRD_DATA/tools/depotdownloader"
INSTALL_DIR="$TOOL_PARENT/$VERSION"
BINARY="$INSTALL_DIR/DepotDownloader"
LOCAL_MANIFEST="$INSTALL_DIR/release-manifest.json"

for path in "$WYRD_DATA" "$WYRD_DATA/tools" "$TOOL_PARENT" "$INSTALL_DIR"; do
    if [[ -L "$path" ]]; then
        echo "Refusing symlinked Wyrd tool path: $path" >&2
        exit 2
    fi
done

TEMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/wyrd-depotdownloader-$VERSION.XXXXXX")"
STAGE_DIR=""
cleanup() {
    rm -rf -- "$TEMP_ROOT"
    if [[ -n "${STAGE_DIR:-}" && "$STAGE_DIR" == "$TOOL_PARENT/."* ]]; then
        rm -rf -- "$STAGE_DIR"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

verify_existing_install() {
    [[ -d "$INSTALL_DIR" && ! -L "$INSTALL_DIR" ]] || return 1
    [[ -f "$BINARY" && ! -L "$BINARY" && -x "$BINARY" ]] || return 1
    [[ -f "$LOCAL_MANIFEST" && ! -L "$LOCAL_MANIFEST" ]] || return 1

    local installed_sha installed_version pinned_sha pinned_commit
    installed_sha="$(sha256sum "$BINARY" | awk '{print $1}')"
    mapfile -t INSTALLED_VALUES < <(python3 - "$LOCAL_MANIFEST" <<'PY'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as stream:
    item = json.load(stream)
print(item.get("binary_sha256", ""))
print(item.get("archive_sha256", ""))
print(item.get("commit_sha", ""))
PY
)
    installed_version="${INSTALLED_VALUES[0]:-}"
    pinned_sha="${INSTALLED_VALUES[1]:-}"
    pinned_commit="${INSTALLED_VALUES[2]:-}"
    [[ "$installed_version" == "$installed_sha" ]] || return 1
    [[ "$pinned_sha" == "$EXPECTED_SHA256" && "$pinned_commit" == "$COMMIT_SHA" ]] || return 1

    local version_output
    version_output="$("$BINARY" -V 2>&1)"
    grep -Fq "DepotDownloader v$VERSION" <<<"$version_output" || return 1
    printf '%s\n' "$version_output"
}

if verify_existing_install; then
    echo "Using verified Wyrd-managed DepotDownloader $VERSION at $BINARY"
else
    if [[ -e "$INSTALL_DIR" || -L "$INSTALL_DIR" ]]; then
        echo "An existing $VERSION install is incomplete or failed its integrity check." >&2
        echo "Nothing was overwritten. Remove this exact Wyrd tool version directory manually to reinstall:" >&2
        echo "  $INSTALL_DIR" >&2
        exit 2
    fi

    ARCHIVE="$TEMP_ROOT/$ASSET"
    echo "Downloading official SteamRE release asset: $ASSET"
    curl --fail --location --show-error --silent --retry 3 --output "$ARCHIVE" "$URL"

    ACTUAL_SIZE="$(stat -c '%s' "$ARCHIVE")"
    if [[ "$ACTUAL_SIZE" != "$EXPECTED_SIZE" ]]; then
        echo "Asset size mismatch: expected $EXPECTED_SIZE bytes, received $ACTUAL_SIZE." >&2
        exit 1
    fi

    if ! printf '%s  %s\n' "$EXPECTED_SHA256" "$ARCHIVE" | sha256sum --check --status; then
        echo "DepotDownloader archive SHA-256 mismatch. The archive will not be extracted or executed." >&2
        exit 1
    fi
    echo "Archive size and SHA-256 match the pinned release metadata."

    EXTRACTED_BINARY="$TEMP_ROOT/DepotDownloader"
    python3 - "$ARCHIVE" "$EXTRACTED_BINARY" <<'PY'
import os
import stat
import sys
import zipfile
from pathlib import PurePosixPath

archive_path, output_path = sys.argv[1:3]
with zipfile.ZipFile(archive_path) as archive:
    bad = archive.testzip()
    if bad is not None:
        raise SystemExit(f"ZIP CRC validation failed: {bad}")

    for info in archive.infolist():
        name = info.filename
        normalized = name.replace("\\", "/")
        path = PurePosixPath(normalized)
        if "\\" in name or path.is_absolute() or ".." in path.parts:
            raise SystemExit(f"Unsafe ZIP member path: {name!r}")
        mode = (info.external_attr >> 16) & 0o170000
        if mode == stat.S_IFLNK:
            raise SystemExit(f"Symlink in DepotDownloader archive: {name!r}")

    matches = [info for info in archive.infolist()
               if info.filename == "DepotDownloader" and not info.is_dir()]
    if len(matches) != 1:
        raise SystemExit("Expected exactly one root-level DepotDownloader executable.")

    with archive.open(matches[0]) as source, open(output_path, "xb") as target:
        while True:
            block = source.read(1024 * 1024)
            if not block:
                break
            target.write(block)

os.chmod(output_path, 0o755)
PY

    VERSION_OUTPUT="$("$EXTRACTED_BINARY" -V 2>&1)"
    if ! grep -Fq "DepotDownloader v$VERSION" <<<"$VERSION_OUTPUT"; then
        echo "Downloaded executable did not report the pinned version $VERSION:" >&2
        printf '%s\n' "$VERSION_OUTPUT" >&2
        exit 1
    fi
    # .NET reports the distribution's OSDescription (for example,
    # "CachyOS") rather than necessarily including the word "Linux".
    # Validate the native ELF header and x86-64 machine type instead.
    python3 - "$EXTRACTED_BINARY" <<'PY'
import struct
import sys

path = sys.argv[1]
with open(path, "rb") as stream:
    header = stream.read(64)

if len(header) < 20 or header[:4] != b"\x7fELF":
    raise SystemExit("DepotDownloader asset is not an ELF executable.")
if header[4] != 2:
    raise SystemExit("DepotDownloader ELF is not 64-bit.")
if header[5] != 1:
    raise SystemExit("DepotDownloader ELF is not little-endian.")
machine = struct.unpack_from("<H", header, 18)[0]
if machine != 62:
    raise SystemExit(f"DepotDownloader ELF machine is {machine}, expected x86-64 (62).")
PY

    mkdir -p "$TOOL_PARENT"
    STAGE_DIR="$TOOL_PARENT/.$VERSION.install.$"
    if [[ -e "$STAGE_DIR" || -L "$STAGE_DIR" ]]; then
        echo "Temporary install path already exists: $STAGE_DIR" >&2
        exit 2
    fi
    mkdir "$STAGE_DIR"
    install -m 0755 "$EXTRACTED_BINARY" "$STAGE_DIR/DepotDownloader"
    BINARY_SHA256="$(sha256sum "$STAGE_DIR/DepotDownloader" | awk '{print $1}')"

    python3 - "$STAGE_DIR/release-manifest.json" "$VERSION" "$ASSET" "$URL" "$EXPECTED_SIZE" "$EXPECTED_SHA256" "$COMMIT_SHA" "$BINARY_SHA256" <<'PY'
import json
import sys
(path, version, asset, url, size, archive_sha, commit, binary_sha) = sys.argv[1:]
record = {
    "version": version,
    "asset": asset,
    "download_url": url,
    "size_bytes": int(size),
    "archive_sha256": archive_sha,
    "commit_sha": commit,
    "binary_sha256": binary_sha,
    "verified_by": "tools/verify-depotdownloader.sh",
}
with open(path, "w", encoding="utf-8") as stream:
    json.dump(record, stream, indent=2)
    stream.write("\n")
PY

    mv -- "$STAGE_DIR" "$INSTALL_DIR"
    echo "Installed verified DepotDownloader $VERSION at $BINARY"
    printf '%s\n' "$VERSION_OUTPUT"
fi

if [[ "$MODE" == "--binary" ]]; then
    echo "Binary verification complete. No Steam login or game files were accessed."
    exit 0
fi

# Run the manifest probe with an isolated HOME/XDG root. DepotDownloader 3.4.0
# writes its own account.config into .NET per-user Isolated Storage after QR
# auth; this temporary home is removed by the EXIT trap.
PROBE_HOME="$TEMP_ROOT/probe-home"
PROBE_JOB="$TEMP_ROOT/probe-job"
PROBE_LOG="$TEMP_ROOT/probe-output.log"
mkdir -p "$PROBE_HOME/.local/share" "$PROBE_HOME/.config" "$PROBE_JOB"

LOGIN_ID="$(od -An -N4 -tu4 /dev/urandom | tr -d '[:space:]')"
while [[ -z "$LOGIN_ID" || "$LOGIN_ID" == "0" ]]; do
    LOGIN_ID="$(od -An -N4 -tu4 /dev/urandom | tr -d '[:space:]')"
done

DEPOTS=(489831 489832 489833)
MANIFESTS=(
    7848722008564294070
    8702665189575304780
    2289561010626853674
)

echo
echo "Starting a non-downloading manifest probe for Skyrim SE."
echo "DepotDownloader will display a QR code. Scan it with the Steam mobile app."
echo "This probe uses a temporary HOME and a random Steam LoginID ($LOGIN_ID)."
echo "No depot payload files are downloaded; only manifest requests are tested."
echo

set +e
(
    cd "$PROBE_JOB"
    env \
        HOME="$PROBE_HOME" \
        XDG_DATA_HOME="$PROBE_HOME/.local/share" \
        XDG_CONFIG_HOME="$PROBE_HOME/.config" \
        "$BINARY" \
        -app 489830 \
        -depot "${DEPOTS[@]}" \
        -manifest "${MANIFESTS[@]}" \
        -os windows \
        -loginid "$LOGIN_ID" \
        -qr \
        -manifest-only
) 2>&1 | tee "$PROBE_LOG"
PROBE_STATUS=${PIPESTATUS[0]}
set -e

if [[ "$PROBE_STATUS" -ne 0 ]]; then
    echo "DepotDownloader manifest probe failed with exit code $PROBE_STATUS." >&2
    exit "$PROBE_STATUS"
fi

for manifest in "${MANIFESTS[@]}"; do
    if ! grep -Fq "Manifest $manifest (" "$PROBE_LOG"; then
        echo "The process exited successfully but did not confirm manifest $manifest." >&2
        echo "Treating the probe as failed; Apply remains blocked." >&2
        exit 1
    fi
done

for depot in "${DEPOTS[@]}"; do
    depot_parent="$PROBE_JOB/depots/$depot"
    [[ -d "$depot_parent" && ! -L "$depot_parent" ]] || {
        echo "Missing isolated output directory for depot $depot." >&2
        exit 1
    }
    roots=( "$depot_parent"/* )
    if [[ "${#roots[@]}" -ne 1 || ! -d "${roots[0]}" || -L "${roots[0]}" ]]; then
        echo "Unexpected default output layout for depot $depot." >&2
        exit 1
    fi
    if [[ ! -d "${roots[0]}/.DepotDownloader/staging" ]]; then
        echo "Expected DepotDownloader metadata/staging directory is missing for depot $depot." >&2
        exit 1
    fi
done

echo
echo "PASS: all three pinned Skyrim manifests were returned."
echo "PASS: DepotDownloader created a distinct default output root for each depot."
echo "PASS: no game payload files were downloaded."
echo "The temporary Steam auth store and probe workspace will now be removed."
