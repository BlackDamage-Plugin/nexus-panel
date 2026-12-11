"""Guard the public repository against accidentally committed credentials.

Output is intentionally redacted: the checker reports only a path, line, and
credential category, never the matching value.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_BASENAMES = {
    "api_keys.txt",
    "tmdb_api_key.txt",
    "exhausted_api_keys.txt",
    "keys_status.json",
    "_notif_history.jsonl", "_notif_queue.jsonl",
    "_notif_export.json", "_notif_export.txt",
}
TEXT_SUFFIXES = {
    ".bat", ".cfg", ".ini", ".iss", ".js", ".json", ".md", ".py",
    ".spec", ".txt", ".vbs", ".yaml", ".yml",
}
TOKEN_PATTERNS = {
    "OpenAI/OpenRouter-style token": re.compile(r"\bsk-(?:or-)?[A-Za-z0-9_-]{20,}\b"),
    "Anthropic token": re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    "Slack token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
}
CONFIG_SECRET_FIELDS = {
    "api_key", "antigravity_api_key", "tmdb_api_key", "lotr_api_key",
    "openai_api_key", "openrouter_api_key", "gemini_api_key",
}


def repository_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE,
    )
    names = result.stdout.decode("utf-8", errors="replace").split("\0")
    return [ROOT / name for name in names if name]


def populated_secret_fields(value, prefix="") -> list[str]:
    found = []
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if str(key).lower() in CONFIG_SECRET_FIELDS and item not in (None, "", [], {}):
                found.append(path)
            found.extend(populated_secret_fields(item, path))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(populated_secret_fields(item, f"{prefix}[{index}]"))
    return found


def main() -> int:
    issues = []
    files = repository_files()

    for path in files:
        if path.name in FORBIDDEN_BASENAMES:
            issues.append(f"{path.relative_to(ROOT)}: forbidden credential/state file")
        if ("diagnostics" in path.relative_to(ROOT).parts
                or (path.name.startswith("nexus-") and ".jsonl" in path.name)):
            issues.append(f"{path.relative_to(ROOT)}: private diagnostic journal must not be committed")

    config_path = ROOT / "translator_config.json"
    if config_path.is_file():
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            for field in populated_secret_fields(config):
                issues.append(f"translator_config.json: populated credential field {field}")
        except (OSError, json.JSONDecodeError) as error:
            issues.append(f"translator_config.json: invalid JSON ({type(error).__name__})")

    for path in files:
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            with path.open("r", encoding="utf-8", errors="ignore") as stream:
                for line_number, line in enumerate(stream, 1):
                    for label, pattern in TOKEN_PATTERNS.items():
                        if pattern.search(line):
                            issues.append(
                                f"{path.relative_to(ROOT)}:{line_number}: possible {label} (value redacted)"
                            )
        except OSError:
            issues.append(f"{path.relative_to(ROOT)}: could not read for credential scan")

    if issues:
        print("Credential safety check failed:")
        for issue in issues:
            print(f"  - {issue}")
        return 1

    print(f"Credential safety check passed ({len(files)} candidate files inspected).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
