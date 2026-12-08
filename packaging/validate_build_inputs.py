"""Fail early with a clear message when the app's required assets are absent."""
from build_config import missing_runtime_files, project_root


def main() -> int:
    missing = missing_runtime_files()
    if missing:
        print("Required NEXUS build inputs are missing:")
        for path in missing:
            print(f"  - {path}")
        print(
            "Upload the required project assets to these repository-relative paths, "
            "then rerun the Windows build."
        )
        return 1

    print(f"NEXUS build inputs verified under {project_root()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
