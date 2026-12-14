#!/usr/bin/env python3
"""Replay subtitle files through NEXUS's production dispatcher without a real API.

Reads source files or ZIP members in place, deduplicates by raw SHA-256, invokes
``processor.pipeline.main.process_and_replace_subtitle`` with an echo-only fake
translator, and writes metadata-only JSONL dispositions. No subtitle text,
member path, or provider payload is written to the report.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zipfile
from collections import Counter
from unittest import mock
from typing import Any, Iterable, Iterator

ROOT = Path(__file__).resolve().parents[1]
SUBTITLE_EXTENSIONS = {
    ".srt", ".ass", ".ssa", ".vtt", ".webvtt", ".sub", ".smi", ".sami",
    ".ttml", ".dfxp", ".xml", ".sbv", ".lrc", ".elrc", ".scc", ".txt",
}


class AuditTranslator:
    """Deterministic test translator that makes no network calls."""

    def __init__(self) -> None:
        from tests.fake_translator import FakeTranslator
        self._fake = FakeTranslator()
        self.config: dict[str, Any] = {}
        self.model_name = "fake/replay-echo"
        self.simple_mode = True
        self.selected_key = None
        self.key_manager = None
        self._additional_context = None
        self.batch_calls = 0
        self.single_calls = 0
        self.input_items = 0
        self.input_bytes = 0
        self.non_string_items = 0

    def _measure(self, values: Iterable[Any]) -> list[str]:
        values = list(values)
        self.input_items += len(values)
        result = []
        for value in values:
            if not isinstance(value, str):
                self.non_string_items += 1
                result.append(value)
                continue
            self.input_bytes += len(value.encode("utf-8", errors="replace"))
            result.append(value)
        return result

    def translate_batch(self, values, **kwargs):
        self.batch_calls += 1
        measured = self._measure(values)
        return self._fake.translate_batch(measured, **kwargs)

    def translate_single_line(self, value, *args, **kwargs):
        self.single_calls += 1
        measured = self._measure([value])[0]
        return self._fake.translate_single_line(measured, *args, **kwargs)

    def get_context_window(self):
        return self._fake.get_context_window()

    def seed_context_window(self, *args, **kwargs):
        return self._fake.seed_context_window(*args, **kwargs)

    def set_additional_context(self, *args, **kwargs):
        return self._fake.set_additional_context(*args, **kwargs)

    def set_hstream_mode(self, *args, **kwargs):
        return self._fake.set_hstream_mode(*args, **kwargs)

    def shorten_line(self, value, *args, **kwargs):
        return self._fake.shorten_line(value, *args, **kwargs)


def _manifest_rows(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    rows: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            row = json.loads(line)
            if not isinstance(row, dict) or row.get("status") not in {
                    "CHECKED_LINE_BY_LINE", "CHECKED_SOURCE_HASH", "SOURCE_SHA256_RECONCILED"}:
                continue
            digest = str(row.get("sha256", "")).lower()
            if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
                raise ValueError(f"Invalid SHA-256 in manifest at line {line_no}")
            if digest in rows:
                raise ValueError(f"Duplicate checked hash in manifest at line {line_no}")
            rows[digest] = row
    return rows


def _iter_inputs(paths: Iterable[Path], max_member_bytes: int):
    """Yield (source basename, extension, bytes, preliminary disposition)."""
    for path in paths:
        if path.is_dir():
            for file_path in sorted(path.rglob("*")):
                if not file_path.is_file() or file_path.suffix.lower() not in SUBTITLE_EXTENSIONS:
                    continue
                try:
                    size = file_path.stat().st_size
                    if size > max_member_bytes:
                        yield "<directory-input>", file_path.suffix.lower(), b"", "oversized"
                    else:
                        yield "<directory-input>", file_path.suffix.lower(), file_path.read_bytes(), None
                except OSError:
                    yield "<directory-input>", file_path.suffix.lower(), b"", "source_read_error"
            continue
        if path.suffix.lower() != ".zip":
            if path.suffix.lower() not in SUBTITLE_EXTENSIONS:
                continue
            try:
                size = path.stat().st_size
                if size > max_member_bytes:
                    yield "<single-file-input>", path.suffix.lower(), b"", "oversized"
                else:
                    yield "<single-file-input>", path.suffix.lower(), path.read_bytes(), None
            except OSError:
                yield "<single-file-input>", path.suffix.lower(), b"", "source_read_error"
            continue
        try:
            with zipfile.ZipFile(path) as archive:
                for info in archive.infolist():
                    ext = Path(info.filename).suffix.lower()
                    if info.is_dir() or ext not in SUBTITLE_EXTENSIONS:
                        continue
                    if info.flag_bits & 1:
                        yield path.name, ext, b"", "encrypted_member"
                    elif info.file_size > max_member_bytes:
                        yield path.name, ext, b"", "oversized"
                    else:
                        try:
                            yield path.name, ext, archive.read(info), None
                        except (OSError, RuntimeError, zipfile.BadZipFile):
                            yield path.name, ext, b"", "member_read_error"
        except (OSError, zipfile.BadZipFile, RuntimeError):
            yield path.name, "", b"", "archive_read_error"


def _line_count_matches(data: bytes, row: dict[str, Any]) -> bool | None:
    encoding = row.get("encoding_detected")
    expected = row.get("lines")
    if not isinstance(encoding, str) or not isinstance(expected, int):
        return None
    try:
        return len(data.decode(encoding).splitlines()) == expected
    except (LookupError, UnicodeDecodeError):
        return False


def replay(paths: list[Path], *, manifest_path: Path | None = None,
           require_manifest: bool = False, max_files: int | None = None,
           max_member_bytes: int = 64 * 1024 * 1024) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if max_member_bytes < 1 or (max_files is not None and max_files < 1):
        raise ValueError("Limits must be positive")
    manifest = _manifest_rows(manifest_path)
    seen_hashes: set[str] = set()
    summary: Counter[str] = Counter()
    by_ext: Counter[str] = Counter()
    reports: list[dict[str, Any]] = []
    byte_identical = 0
    source_unchanged = 0
    provider_calls = 0
    provider_items = 0
    provider_bytes = 0
    attempted = 0

    # Keep all application-side state (prefs, caches, reports) in a disposable
    # profile so this audit does not mutate the developer's normal installation.
    with tempfile.TemporaryDirectory(prefix="nexus-corpus-replay-") as profile:
        os.environ["NEXUS_USER_DIR"] = profile
        import sys
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from settings import load_prefs
        from tests._run_golden import _isolate_side_effects
        import processor.pipeline.main as pipeline
        import translation_report

        _isolate_side_effects(pipeline)

        class NullReport:
            finalized = True
            def __getattr__(self, _name):
                return lambda *_args, **_kwargs: None

        prefs = load_prefs()
        prefs.update({
            "translate": True,
            "force_translate": True,
            "use_fandom_glossary": False,
            "qa_rescue_pass": False,
            "generate_html_report": False,
            "fail_safe_translation": False,
            "validate_cps_cpl": False,
            "check_timing_overlaps": False,
            "cps_shorten": False,
            "media_title": "",
            "series_title": "",
        })
        work = Path(profile) / "replay"
        work.mkdir()
        source_path, output_path = work / "input.sub", work / "output.sub"

        with contextlib.redirect_stdout(open(os.devnull, "w")), \
             contextlib.redirect_stderr(open(os.devnull, "w")), \
             mock.patch.object(
                 translation_report, "start_report", side_effect=lambda *_: NullReport()), \
             mock.patch.object(
                 translation_report, "get_report", return_value=None), \
             mock.patch("time.sleep", return_value=None):
            for archive_name, ext, data, preliminary in _iter_inputs(paths, max_member_bytes):
                summary["source_members"] += 1
                by_ext[ext or "unknown"] += 1
                row: dict[str, Any] = {
                    "source_archive": archive_name,
                    "extension": ext,
                    "status": preliminary or "pending",
                    "source_sha256": None,
                    "manifest_record_status": None,
                    "provider_batch_calls": 0,
                    "provider_single_calls": 0,
                    "provider_items": 0,
                    "provider_utf8_bytes": 0,
                    "output_exists": False,
                    "source_unchanged": None,
                    "output_byte_identical": None,
                    "error_type": None,
                }
                if preliminary:
                    summary[preliminary] += 1
                    reports.append(row)
                    continue

                digest = hashlib.sha256(data).hexdigest()
                row["source_sha256"] = digest
                if digest in seen_hashes:
                    summary["duplicate_members"] += 1
                    row["status"] = "duplicate_sha256"
                    reports.append(row)
                    continue
                seen_hashes.add(digest)
                summary["unique_sources"] += 1
                manifest_row = manifest.get(digest)
                if manifest_row:
                    summary["manifest_hash_matches"] += 1
                    row["manifest_record_status"] = manifest_row.get("status")
                    summary[f"manifest_{manifest_row.get('status', 'unknown').lower()}"] += 1
                    if len(data) != manifest_row.get("bytes") or _line_count_matches(data, manifest_row) is False:
                        summary["manifest_mismatch"] += 1
                        row["status"] = "manifest_mismatch"
                        reports.append(row)
                        continue
                else:
                    summary["manifest_hash_unmatched"] += 1
                    if require_manifest:
                        summary["unlisted_input"] += 1
                        row["status"] = "unlisted_input"
                        reports.append(row)
                        continue

                if max_files is not None and attempted >= max_files:
                    # Keep traversal accounting deterministic, but stop running
                    # entries after the requested sample limit.
                    summary["not_replayed_after_limit"] += 1
                    row["status"] = "not_replayed_after_limit"
                    reports.append(row)
                    continue
                attempted += 1
                source_path = source_path.with_suffix(ext or ".txt")
                output_path = output_path.with_suffix(ext or ".txt")
                source_path.write_bytes(data)
                fake = AuditTranslator()
                try:
                    result = pipeline.process_and_replace_subtitle(
                        str(source_path), prefs, translator=fake, output_path=str(output_path))
                    row["output_exists"] = output_path.exists()
                    row["source_unchanged"] = source_path.read_bytes() == data
                    row["output_byte_identical"] = output_path.read_bytes() == data if output_path.exists() else None
                    if row["source_unchanged"]:
                        source_unchanged += 1
                    if row["output_byte_identical"]:
                        byte_identical += 1
                    if isinstance(result, dict) and result.get("success") and output_path.exists():
                        row["status"] = "success"
                        summary["success"] += 1
                    elif isinstance(result, dict):
                        row["status"] = "rejected"
                        summary["rejected"] += 1
                        row["error_type"] = "PipelineRejected"
                    else:
                        row["status"] = "invalid_result"
                        summary["invalid_result"] += 1
                        row["error_type"] = "InvalidResult"
                except Exception as exc:  # report type only; never expose raw text/path
                    row["status"] = "exception"
                    row["error_type"] = type(exc).__name__
                    summary["exception"] += 1
                finally:
                    provider_calls += fake.batch_calls + fake.single_calls
                    provider_items += fake.input_items
                    provider_bytes += fake.input_bytes
                    row["provider_batch_calls"] = fake.batch_calls
                    row["provider_single_calls"] = fake.single_calls
                    row["provider_items"] = fake.input_items
                    row["provider_utf8_bytes"] = fake.input_bytes
                    row["non_string_provider_items"] = fake.non_string_items
                    try:
                        output_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                reports.append(row)

    summary["unique_hashes"] = len(seen_hashes)
    summary["replayed"] = attempted
    summary["source_unchanged_count"] = source_unchanged
    summary["byte_identical_output_count"] = byte_identical
    summary["provider_calls"] = provider_calls
    summary["provider_items"] = provider_items
    summary["provider_utf8_bytes"] = provider_bytes
    summary["report_contains_raw_subtitle_text"] = False
    summary["report_contains_member_paths"] = False
    summary["manifest_rows"] = len(manifest)
    summary["by_extension"] = dict(sorted(by_ext.items()))
    summary["scope_note"] = (
        "Only the supplied files/archives were enumerated. Duplicate source hashes are "
        "replayed once. Every replay used the deterministic AuditTranslator; no real provider was configured."
    )
    return dict(summary), reports


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path,
                        help="source ZIP archives, individual subtitle files, or directories")
    parser.add_argument("--manifest", type=Path,
                        help="optional JSONL SHA-256 manifest (CHECKED_LINE_BY_LINE, CHECKED_SOURCE_HASH, or SOURCE_SHA256_RECONCILED) to verify against")
    parser.add_argument("--require-manifest", action="store_true",
                        help="do not replay hashes absent from --manifest")
    parser.add_argument("--max-files", type=int,
                        help="replay only the first N unique eligible files (sample mode)")
    parser.add_argument("--max-member-bytes", type=int, default=64 * 1024 * 1024)
    parser.add_argument("--report-jsonl", type=Path, required=True,
                        help="metadata-only per-file replay dispositions; keep outside Git")
    args = parser.parse_args()
    if args.require_manifest and args.manifest is None:
        parser.error("--require-manifest requires --manifest")
    try:
        summary, rows = replay(args.sources, manifest_path=args.manifest,
                               require_manifest=args.require_manifest,
                               max_files=args.max_files,
                               max_member_bytes=args.max_member_bytes)
        args.report_jsonl.parent.mkdir(parents=True, exist_ok=True)
        with args.report_jsonl.open("w", encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if not summary.get("exception") and not summary.get("manifest_mismatch") else 1


if __name__ == "__main__":
    raise SystemExit(main())
