"""Private worker → NiceGUI notification bridge.

Only fixed event codes are written to the queue/history. Do not persist or
render arbitrary worker messages: filenames, glossary titles and even server
error descriptions can contain prompts, account/session IDs or credentials.
Pre-upgrade history can contain raw messages; readers suppress those values
without silently deleting a user's local history. Clear old history locally
when sharing a diagnostic bundle.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from nexus_paths import user_root

_DIR = str(user_root())
_QUEUE_F = os.path.join(_DIR, '_notif_queue.jsonl')
_HISTORY_F = os.path.join(_DIR, '_notif_history.jsonl')
_MAX_HISTORY = 500
_LOCK = threading.Lock()

# Static text only. Callers pass the code, never a formatted subtitle, title,
# filename, response, exception or raw provider text. Unknown/legacy codes are
# deliberately redacted on both write and read.
_NOTICES = {
    'force_translation': 'Zorla çeviri etkin; önbellek atlanıyor.',
    'analysis_done': 'Altyazı analizi tamamlandı (sayılar gizli).',
    'signs_found': 'Ekran yazıları tespit edildi.',
    'timestamp_fix': 'Çift katmanlı satırlar işlendi.',
    'fuzzy_cache': 'Çeviri belleği yüklendi.',
    'glossary_loaded': 'Sözlük terimleri yüklendi (başlık gizli).',
    'dedup': 'Tekrarlanan satırlar tekilleştirildi.',
    'batch_started': 'Toplu çeviri başladı.',
    'partial_failure': 'Bazı satırlar çevrilemedi; kaynak korundu.',
    'dedup_broadcast': 'Tekrarlanan satırlara çeviri yayıldı.',
    'rescue_started': 'Kurtarma geçişi başladı.',
    'rescue_done': 'Kurtarma geçişi tamamlandı.',
    'song_started': 'Şarkı sözü geçişi başladı.',
    'song_done': 'Şarkı sözü geçişi tamamlandı.',
    'song_missing': 'Şarkı sözü bulunamadı.',
    'qa_rescue': 'QA kurtarma geçişi tamamlandı.',
    'fail_safe': 'Çeviri başarısız; önceki çıktı korundu.',
    'file_saved': 'Çıktı kaydedildi (dosya adı gizli).',
    'song_cache': 'Şarkı sözü önbellekten yüklendi.',
    'karaoke_done': 'Karaoke satırları işlendi.',
    'redacted': 'Eski veya bilinmeyen bildirim (ayrıntılar gizli).',
}
_TYPES = frozenset(('positive', 'negative', 'warning', 'info'))


def _private_text_file(path: str, *, truncate: bool = False):
    """Open local queue/history with private permissions on POSIX."""
    flags = os.O_WRONLY | os.O_CREAT | (os.O_TRUNC if truncate else os.O_APPEND)
    fd = os.open(path, flags, 0o600)
    try:
        if os.name != 'nt':
            os.fchmod(fd, 0o600)  # Protect a pre-upgrade history, too.
        return os.fdopen(fd, 'w' if truncate else 'a', encoding='utf-8')
    except BaseException:
        os.close(fd)
        raise


def safe_notification_entry(item: dict) -> dict:
    """Closed-schema display/export of new and legacy on-disk entries."""
    if not isinstance(item, dict):
        item = {}
    code = item.get('code')
    if not isinstance(code, str) or code not in _NOTICES:
        code = 'redacted'
    ntype = item.get('type')
    if ntype == 'error':  # Old fail-safe calls used a non-NiceGUI type.
        ntype = 'negative'
    if not isinstance(ntype, str) or ntype not in _TYPES:
        ntype = 'info'
    ts = item.get('ts')
    if not isinstance(ts, (int, float)) or isinstance(ts, bool) or not math.isfinite(ts) or not 0 <= ts <= 10_000_000_000:
        ts = 0
    timeout = item.get('timeout')
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1000 <= timeout <= 30_000:
        timeout = 4000
    return {'code': code, 'msg': _NOTICES[code], 'type': ntype,
            'timeout': timeout, 'ts': ts}


def push_notif(code: str, ntype: str = 'info', timeout: int = 4000, icon: str = ''):
    """Append a fixed status code to a local queue and bounded history.

    The unused `icon` parameter preserves existing callers but is not stored:
    an arbitrary icon string is also untrusted content.
    """
    entry = safe_notification_entry({'code': code, 'type': ntype,
                                     'timeout': timeout, 'ts': time.time()})
    # Do not write even a caller-supplied message to disk. The UI reconstructs
    # `msg` using the local fixed table when reading the code.
    stored = {key: entry[key] for key in ('code', 'type', 'timeout', 'ts')}
    line = json.dumps(stored, ensure_ascii=False) + '\n'
    try:
        with _LOCK:
            with _private_text_file(_QUEUE_F) as f:
                f.write(line)
            with _private_text_file(_HISTORY_F) as f:
                f.write(line)
            _trim_history()
    except OSError:
        pass  # Notifications must never fail a translation.


def flush_notifs() -> list[dict]:
    """Return only rebuilt statuses and clear the queued notices."""
    if not os.path.exists(_QUEUE_F):
        return []
    entries = []
    now = time.time()
    try:
        with _LOCK:
            if os.name != 'nt':
                os.chmod(_QUEUE_F, 0o600)
            with open(_QUEUE_F, 'r', encoding='utf-8') as f:
                raw = f.read()
            with _private_text_file(_QUEUE_F, truncate=True):
                pass
        for line in raw.splitlines():
            try:
                n = safe_notification_entry(json.loads(line))
                if 0 <= now - n['ts'] < 30:
                    entries.append(n)
            except (ValueError, TypeError):
                continue
    except OSError:
        pass
    return entries


def clear_queue():
    """Clear stale notices before a new translation."""
    try:
        with _LOCK:
            with _private_text_file(_QUEUE_F, truncate=True):
                pass
    except OSError:
        pass


def _trim_history():
    """Bound local history (called under _LOCK)."""
    try:
        if not os.path.exists(_HISTORY_F):
            return
        with open(_HISTORY_F, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        if len(lines) > _MAX_HISTORY:
            with _private_text_file(_HISTORY_F, truncate=True) as f:
                f.writelines(lines[-_MAX_HISTORY:])
    except OSError:
        pass


def get_history(limit: int = 200) -> list[dict]:
    """Newest first; never return raw pre-upgrade messages to UI/export."""
    if not isinstance(limit, int) or limit <= 0 or not os.path.exists(_HISTORY_F):
        return []
    entries = []
    try:
        with _LOCK:
            if os.name != 'nt':
                os.chmod(_HISTORY_F, 0o600)
            with open(_HISTORY_F, 'r', encoding='utf-8') as f:
                lines = f.readlines()
        for line in reversed(lines[-max(0, min(limit, _MAX_HISTORY)):]):
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    entries.append(safe_notification_entry(item))
            except (ValueError, TypeError):
                continue
    except OSError:
        pass
    return entries


def clear_history():
    """Clear local notification history when the user explicitly requests it."""
    try:
        with _LOCK:
            with _private_text_file(_HISTORY_F, truncate=True):
                pass
    except OSError:
        pass


def get_history_stats() -> dict:
    history = get_history(limit=500)
    stats = {'total': len(history), 'positive': 0, 'warning': 0, 'negative': 0, 'info': 0, 'last_ts': 0}
    for n in history:
        t = n['type']
        stats[t] += 1
        if n['ts'] > stats['last_ts']:
            stats['last_ts'] = n['ts']
    return stats
