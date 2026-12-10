# NEXUS PRO — AI Subtitle Engine

NEXUS PRO is a desktop subtitle translation and quality-assurance panel for anime, series, and films. The planned application combines a NiceGUI interface with a translation pipeline for subtitle files (`.ass`, `.srt`, and `.vtt`), terminology/glossary context, and post-translation checks.

> **Repository status:** the source migration is in progress. This repository does not yet contain the complete application, its required data files, or a verified Windows build. Do not treat the current checkout as a runnable release.

## Migration and packaging notes

The `NEXUS_HANDOFF/` folder contains the source inventory, migration decisions, security cautions, and the Windows packaging research:

- [`NEXUS_HANDOFF/README.md`](NEXUS_HANDOFF/README.md) — handoff status and next steps
- [`NEXUS_HANDOFF/DRIVE_ENVANTER.md`](NEXUS_HANDOFF/DRIVE_ENVANTER.md) — file inventory and include/exclude decisions
- [`NEXUS_HANDOFF/NEXUS_GITHUB_EXE_REHBERI.md`](NEXUS_HANDOFF/NEXUS_GITHUB_EXE_REHBERI.md) — PyInstaller, CI, installer, and release plan
- [`NEXUS_HANDOFF/ARAŞTIRMA_NOTLARI.md`](NEXUS_HANDOFF/ARAŞTIRMA_NOTLARI.md) — supporting research notes

The target layout is the repository root (not a nested `nexus/` directory). The migrated UI entry point is `Sadece Çeviri/ng_app.py`.

## Security

- Real provider credentials are **not part of this repository**. Keep `api_keys.txt`, `tmdb_api_key.txt`, and key-status files local; these paths are excluded by `.gitignore`.
- [`packaging/api_keys.example.txt`](packaging/api_keys.example.txt) is a placeholder template only. Verify the format against the application's key parser before using it.
- Credentials that may have been exposed through a shared Drive folder should be revoked and replaced. Never paste real keys into GitHub, issues, logs, or chat.

## Planned Windows build

The initial PyInstaller **onedir** spec and Windows GitHub Actions workflow are in place. They have not been run yet: the ten large runtime assets listed in `packaging/build_config.py` must be added first. CI checks for missing assets and tracked credentials before attempting a Windows build. The installer stage is deferred until the portable EXE is validated.

## Development

The dependency list currently copied from the project Drive is [`requirements_full.txt`](requirements_full.txt); it has not yet been validated in a clean Windows environment. Development and release instructions will be finalized after the missing runtime assets are added and the portable build is tested.
