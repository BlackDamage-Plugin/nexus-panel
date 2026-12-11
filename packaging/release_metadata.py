"""Version/tag/artifact contract for the Windows installer and GitHub Releases."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from nexus_version import VERSION  # noqa: E402

_VERSION_PATTERN = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-beta\.([1-9]\d*))?$")


def validate_version(version: str = VERSION) -> tuple[int, int, int, int]:
    """Constrain versions to safe SemVer beta/stable names and PE file versions."""
    match = _VERSION_PATTERN.fullmatch(version)
    if not match:
        raise ValueError(f"Invalid NEXUS version: {version!r}; expected X.Y.Z or X.Y.Z-beta.N")
    major, minor, patch = (int(n) for n in match.group(1, 2, 3))
    # A stable release must sort higher than its betas in Windows file versions.
    revision = int(match.group(4)) if match.group(4) else 65535
    fields = (major, minor, patch, revision)
    if any(value > 65535 for value in fields) or (match.group(4) and revision == 65535):
        raise ValueError(f"NEXUS version exceeds Windows file version limits: {version!r}")
    return fields


def release_tag(version: str = VERSION) -> str:
    validate_version(version)
    return f"v{version}"


def installer_filename(version: str = VERSION) -> str:
    return f"NEXUS-Setup-{release_tag(version)}.exe"


def file_version(version: str = VERSION) -> str:
    return ".".join(str(n) for n in validate_version(version))


def notes_path(version: str = VERSION) -> Path:
    return ROOT / "docs" / "releases" / f"{release_tag(version)}.md"


def verify_notes(version: str = VERSION) -> Path:
    path = notes_path(version)
    if not path.is_file():
        raise ValueError(f"Bilingual release notes missing: {path}")
    text = path.read_text(encoding="utf-8")
    if "## Türkçe" not in text or "## English" not in text:
        raise ValueError(f"Release notes must contain Türkçe and English sections: {path}")
    return path


def verify_installer(path: Path, version: str = VERSION) -> Path:
    if path.name != installer_filename(version) or not path.is_file():
        raise ValueError(f"Versioned installer not found: {path}")
    with path.open("rb") as stream:
        is_pe = stream.read(2) == b"MZ"
    if path.stat().st_size < 100_000 or not is_pe:
        raise ValueError(f"Installer is not a plausible Windows executable: {path}")
    return path


def write_checksum(path: Path, version: str = VERSION) -> Path:
    verify_installer(path, version)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    checksum_path = path.with_name(path.name + ".sha256")
    checksum_path.write_text(f"{digest}  {path.name}\n", encoding="ascii")
    return checksum_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--version", action="store_true")
    mode.add_argument("--tag", action="store_true")
    mode.add_argument("--filename", action="store_true")
    mode.add_argument("--file-version", action="store_true")
    mode.add_argument("--verify-notes", action="store_true")
    mode.add_argument("--checksum", type=Path, metavar="PATH")
    args = parser.parse_args()
    try:
        if args.version:
            validate_version()
            print(VERSION)
        elif args.tag:
            print(release_tag())
        elif args.filename:
            print(installer_filename())
        elif args.file_version:
            print(file_version())
        elif args.verify_notes:
            print(verify_notes().relative_to(ROOT))
        elif args.checksum:
            print(write_checksum(args.checksum.resolve()).relative_to(ROOT))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"NEXUS packaging error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
