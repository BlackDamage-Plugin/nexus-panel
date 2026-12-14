#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NEXUS Unified Subtitle Protection Router
----------------------------------------
Combines:
  1. Magic-byte binary container guard (Matroska .mks, ZIP, GZIP, RAR, EBU-STL)
  2. ASS / SSA Protection Engine (Arena #1 — 209,857+ real ASS/SSA verified)
  3. Universal Multi-Format Protection Engine (Arena #2 — 13 non-ASS formats verified)
  4. Lightweight Non-Blocking Unknown Syntax Telemetry (Cloudflare Worker -> GitHub Issues)

Public API:
    masked, token_map = ROUTER.protect(source_text, extension)
    restored = ROUTER.restore(translated_text, token_map)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from ass_protection_engine import AssProtectionEngine
from universal_subtitle_protection import (
    SubtitleContainerDetected,
    SubtitleProtectionError,
    UniversalSubtitleProtectionEngine,
)
from unknown_syntax_telemetry import UnknownSyntaxTelemetry
from nexus_version import VERSION as NEXUS_VERSION

ASS_EXTENSIONS = {".ass", ".ssa"}


@dataclass
class RoutedTokenMap:
    """Wrapper carrying the engine tag and underlying token map for exact restoration."""
    engine: str  # "ass" or "universal"
    extension: str
    inner_map: Any
    detected_leaks: tuple[dict, ...] = ()


class SubtitleProtectionRouter:
    """Unified protection facade across all 15 subtitle formats + live unknown-syntax telemetry."""

    def __init__(
        self,
        *,
        tolerant_ass_restore: bool = True,
        telemetry_enabled: bool = True,
        telemetry_worker_url: str = "https://nexus-syntax-telemetry.gameras1010-62b.workers.dev",
    ) -> None:
        self.ass_engine = AssProtectionEngine(tolerant_restore=tolerant_ass_restore)
        self.universal_engine = UniversalSubtitleProtectionEngine()
        self.telemetry = UnknownSyntaxTelemetry(
            worker_url=telemetry_worker_url,
            app_version=NEXUS_VERSION,
            enabled=telemetry_enabled,
        )

    @staticmethod
    def normalize_ext(ext: str) -> str:
        e = (ext or "").strip().lower()
        if e and not e.startswith("."):
            e = "." + e
        return e

    def inspect_bytes(self, raw: bytes, filename: str):
        """Reject misnamed binary containers (.mks, .zip, etc.) before text decoding."""
        return self.universal_engine.inspect_bytes(raw, filename)

    def protect(self, text: str, ext: str) -> tuple[str, RoutedTokenMap]:
        norm_ext = self.normalize_ext(ext)
        if norm_ext in ASS_EXTENSIONS:
            masked, inner = self.ass_engine.protect(text, norm_ext)
            engine_name = "ass"
        else:
            masked, inner = self.universal_engine.protect(text, norm_ext)
            engine_name = "universal"

        leaks = tuple(self.telemetry.inspect_and_report(masked, norm_ext))
        return masked, RoutedTokenMap(
            engine=engine_name,
            extension=norm_ext,
            inner_map=inner,
            detected_leaks=leaks,
        )

    def restore(self, translated_text: str, token_map: RoutedTokenMap) -> str:
        if token_map.engine == "ass":
            return self.ass_engine.restore(translated_text, token_map.inner_map)
        return self.universal_engine.restore(translated_text, token_map.inner_map)


ROUTER = SubtitleProtectionRouter()


def protect(text: str, ext: str) -> tuple[str, RoutedTokenMap]:
    return ROUTER.protect(text, ext)


def restore(translated_text: str, token_map: RoutedTokenMap) -> str:
    return ROUTER.restore(translated_text, token_map)


__all__ = [
    "ROUTER",
    "RoutedTokenMap",
    "SubtitleContainerDetected",
    "SubtitleProtectionError",
    "SubtitleProtectionRouter",
    "protect",
    "restore",
]
