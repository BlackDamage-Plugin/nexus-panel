"""Bounded *local UI only* worker output; never write these values to JSONL.

A worker line may contain private paths, subtitle text, provider responses or
credentials. The installed desktop UI listens on loopback. Keep raw text in
memory for that UI, render it as text (not executable HTML), and never put it
in notifications, the sanitized journal, or an automatic upload/export.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
import shlex
import subprocess
import sys
import traceback
from typing import AsyncIterator, BinaryIO, Iterator, Sequence

LOCAL_OUTPUT_WARNING = (
    "⚠ Ham komut/işçi çıktısı yerel arayüzde görünür: dosya yolları, altyazı metni, "
    "sağlayıcı yanıtları veya kimlik bilgileri içerebilir. Kopyalayıp paylaşmadan "
    "önce inceleyin. Ham çıktı Tanılama Günlüğü dosyalarına yazılmaz."
)
MAX_LINE_CHARS = 4096
MAX_PIPE_LINE_BYTES = 8192
TRUNCATED = " … [uzun satır kısaltıldı]"
# Remove terminal styling, including OSC hyperlinks (which might include URLs).
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
_SPLIT_LINE = re.compile(rb"[\r\n]")


@dataclass(frozen=True, slots=True)
class LocalLine:
    """Explicit opt-in: this text may be shown in the loopback UI, not saved."""
    text: str


def local_line(text: str) -> LocalLine:
    if not isinstance(text, str):
        raise TypeError("local output must be text")
    text = _ANSI.sub("", text)
    # Keep traceback indentation and newlines, but not terminal control codes.
    text = "".join(char if char >= " " or char in "\t\n" else "�" for char in text)
    if len(text) > MAX_LINE_CHARS:
        text = text[:MAX_LINE_CHARS] + TRUNCATED
    return LocalLine(text)


def local_command(argv: Sequence[str], cwd: str) -> tuple[LocalLine, LocalLine]:
    """Display the *actual* argv/cwd. Never pass these objects to record()."""
    command = subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)
    return local_line(f"[KOMUT] {command}"), local_line(f"[ÇALIŞMA KLASÖRÜ] {cwd}")


def local_exception(exc: BaseException, context: str = "HATA") -> LocalLine:
    """Only for the local console; exception text may include private data."""
    return local_line(f"[{context}] {type(exc).__name__}: {exc}")


def print_worker_exception(exc: BaseException, context: str) -> None:
    """Emit real exception + traceback into the worker's *stdout pipe*.

    The UI displays that pipe locally with an explicit sensitivity warning;
    the separate structured diagnostic journal still records type/frames only.
    A CLI user can also redirect stdout themselves, outside our control.
    """
    if sys.stdout is not None:
        print(f"[{context}] {type(exc).__name__}: {exc}")
        traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stdout)


class _BoundedLines:
    """Incrementally frame a worker's bytes without storing an unbounded line."""

    def __init__(self) -> None:
        self.buffer = b""
        self.discarding = False

    def feed(self, chunk: bytes) -> list[str]:
        lines = []
        pieces = _SPLIT_LINE.split(self.buffer + chunk)
        for piece in pieces[:-1]:
            if piece and not self.discarding:
                prefix = piece[:MAX_PIPE_LINE_BYTES].decode("utf-8", errors="replace")
                lines.append(prefix + (TRUNCATED if len(piece) > MAX_PIPE_LINE_BYTES else ""))
            self.discarding = False
        self.buffer = pieces[-1]
        if len(self.buffer) > MAX_PIPE_LINE_BYTES:
            if not self.discarding:
                lines.append(self.buffer[:MAX_PIPE_LINE_BYTES].decode("utf-8", errors="replace") + TRUNCATED)
            self.discarding = True
        if self.discarding:
            self.buffer = b""  # continue draining the pipe until the next CR/LF
        return lines

    def finish(self) -> list[str]:
        return [self.buffer.decode("utf-8", errors="replace")] if self.buffer and not self.discarding else []


def _check_chunk_size(chunk_size: int) -> None:
    if not isinstance(chunk_size, int) or not 1 <= chunk_size <= MAX_PIPE_LINE_BYTES:
        raise ValueError("worker pipe chunk size must be bounded")


def iter_worker_lines(pipe: BinaryIO, *, chunk_size: int = 256) -> Iterator[str]:
    """Stream CR/LF-delimited worker bytes from an unbuffered Popen pipe."""
    _check_chunk_size(chunk_size)
    decoder = _BoundedLines()
    while chunk := pipe.read(chunk_size):
        yield from decoder.feed(chunk)
    yield from decoder.finish()


async def async_iter_worker_lines(pipe, *, chunk_size: int = 256) -> AsyncIterator[str]:
    """Same bounded framing for asyncio subprocess StreamReader pipes."""
    _check_chunk_size(chunk_size)
    decoder = _BoundedLines()
    while chunk := await pipe.read(chunk_size):
        for line in decoder.feed(chunk):
            yield line
    for line in decoder.finish():
        yield line
