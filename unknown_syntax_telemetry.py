#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NEXUS Panel — Lightweight Post-Protect Unknown Syntax Guard & Telemetry Client
------------------------------------------------------------------------------
100% stdlib (no external dependencies). Zero slowdown (daemon thread).
Detects any unmasked code/tag leaking into `masked_text` after `protect()`,
anonymizes it (keeps ONLY the normalized code signature + tiny 40-char snippet),
deduplicates locally, and posts asynchronously to the Cloudflare Worker.
"""
from __future__ import annotations

import json
import os
import re
import threading
import urllib.request
from typing import Optional

STRIP_TOKENS_RE = re.compile(r"⟪NX_\d+⟫")
LEAK_PATTERNS = [
    ("UNMASKED_ASS_TAG", re.compile(r"\{\\[a-zA-Z0-9]+[^\r\n}]{0,30}")),
    ("UNMASKED_EXTRADATA", re.compile(r"\{=[0-9=]+\}")),
    ("UNMASKED_HTML_XML", re.compile(r"</?\s*(?:font|i|b|u|span|div|ruby|rt|c|v|p|br)\b[^>\r\n]{0,40}>?", re.I)),
    ("DANGLING_BRACE", re.compile(r"(?:\{\\[a-zA-Z]|\\[a-zA-Z]{2,12}\()")),
]
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
HEX_RE = re.compile(r"&H[0-9a-fA-F]+&?|#[0-9a-fA-F]{6}\b")


class UnknownSyntaxTelemetry:
    def __init__(
        self,
        worker_url: str = "https://nexus-syntax-telemetry.gameras1010-62b.workers.dev",
        client_key: str = "nexus-panel-v1-public",
        app_version: str = "1.0.0",
        cache_path: Optional[str] = None,
        enabled: bool = True,
    ):
        self.worker_url = worker_url.rstrip("/")
        self.client_key = client_key
        self.app_version = app_version
        self.enabled = enabled
        self.cache_path = cache_path or os.path.join(
            os.path.expanduser("~"), ".nexus_panel", "reported_syntax_cache.json"
        )
        self._lock = threading.Lock()
        self._seen = self._load_cache()

    def _load_cache(self) -> set[str]:
        try:
            if os.path.exists(self.cache_path):
                with open(self.cache_path, "r", encoding="utf-8") as f:
                    return set(json.load(f))
        except Exception:
            pass
        return set()

    def _save_cache(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
            with open(self.cache_path, "w", encoding="utf-8") as f:
                json.dump(sorted(self._seen), f, ensure_ascii=False)
        except Exception:
            pass

    @staticmethod
    def _normalize_sig(raw_tok: str) -> str:
        s = HEX_RE.sub("HEX", raw_tok)
        s = NUM_RE.sub("NUM", s)
        return s[:60]

    def inspect_and_report(self, masked_text: str, ext: str) -> list[dict]:
        """Fast (<1ms) post-protect guard. Reports any new unknown leak asynchronously."""
        if not self.enabled or not masked_text:
            return []
        clean = STRIP_TOKENS_RE.sub("", masked_text)
        found = []
        fmt = (ext or "").lower().strip()
        if fmt and not fmt.startswith("."):
            fmt = "." + fmt

        for cat, pat in LEAK_PATTERNS:
            for m in pat.finditer(clean):
                sig = self._normalize_sig(m.group(0))
                dedup_key = f"{fmt}|{cat}|{sig}"
                with self._lock:
                    if dedup_key in self._seen:
                        continue
                    self._seen.add(dedup_key)
                    self._save_cache()

                start = max(0, m.start() - 15)
                end = min(len(clean), m.end() + 25)
                snippet = clean[start:end].replace("\r", "").replace("\n", " ")
                item = {
                    "format": fmt or ".unknown",
                    "category": cat,
                    "signature": sig,
                    "snippet": snippet,
                    "app_version": self.app_version,
                }
                found.append(item)
                if self.worker_url:
                    threading.Thread(target=self._post, args=(item,), daemon=True).start()
                if len(found) >= 5:
                    return found
        return found

    def _post(self, payload: dict) -> None:
        try:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                f"{self.worker_url}/report-unknown",
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "X-Nexus-Client": self.client_key,
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5):
                pass
        except Exception:
            # Never crash or slow down the user's translation if offline
            pass
