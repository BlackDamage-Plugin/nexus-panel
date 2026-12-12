# -*- coding: utf-8 -*-
"""Deprecated ASS skip learner; legacy profiles are quarantined by default.

Version-one profiles may contain subtitle examples and inferred skip rules
that were applied without review. Runtime reads/writes and automatic learning
are disabled. The original per-user file is preserved until a reviewed,
versioned migration with fixtures and tested rollback exists.
"""

import re
import json
import os
import threading
from datetime import datetime
from typing import Optional, Tuple, List, Dict

# Legacy profiles may carry subtitle examples and inferred skip rules. They
# stay quarantined until reviewed migration, fixtures, versioning and rollback.
# This is not a user preference or remotely configurable flag.
LEGACY_LEARNING_ENABLED = False

# ─── Veritabanı dosyası yolu ─────────────────────────────────────────────────
from nexus_paths import user_root
DB_PATH = os.path.join(str(user_root()), '_learned_skip_patterns.json')

# ─── Tag ismi çıkarma (ass_tags_database'e bağımlılık olmadan) ───────────────
_TAG_NAME_RE = re.compile(r'\\(\d?[a-zA-Z]+)(?=[\d&.(\\]|$)')
_TAG_BLOCK_RE = re.compile(r'\{([^}]*)\}')


def _extract_tag_names(raw_text: str) -> frozenset:
    """Ham ASS metninden tag isimlerini çıkar."""
    names = set()
    for blk in _TAG_BLOCK_RE.finditer(raw_text):
        for tag in _TAG_NAME_RE.finditer(blk.group(1)):
            names.add(tag.group(1).lower())
    return frozenset(names)


def _strip_tags(text: str) -> str:
    """Tag'leri soy, temiz metni döndür."""
    t = _TAG_BLOCK_RE.sub('', text)
    t = re.sub(r'\{[^}]*$', '', t)          # kapanmamış tag
    t = t.replace('\\N', ' ').replace('\\n', ' ').replace('\\h', ' ')
    return t.strip()


def _tag_text_ratio(raw_text: str, pure: str) -> float:
    """Tag karakter sayısı / metin karakter sayısı oranı."""
    tag_len = sum(len(m.group(0)) for m in re.finditer(r'\{[^}]*\}', raw_text))
    txt_len = len(pure) if pure else 1
    return tag_len / txt_len


# =============================================================================
# ANA SINIF
# =============================================================================

class AssSkipLearner:
    """
    Adaptif ASS satır pattern öğrenme motoru.
    Thread-safe, lazy-load, otomatik kayıt.
    """

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        """Singleton — tüm pipeline aynı instance'ı paylaşır."""
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._loaded = False
            return cls._instance

    def _ensure_loaded(self):
        if self._loaded:
            return
        # The legacy file is intentionally not parsed or executed; preserve it.
        self._db: Dict = {'version': 1, 'patterns': [], 'text_patterns': []}
        self._dirty = False
        if LEGACY_LEARNING_ENABLED:
            import ass_skip_learner as _m
            db_path = _m.DB_PATH
            if os.path.exists(db_path):
                try:
                    with open(db_path, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    if isinstance(data, dict) and 'patterns' in data:
                        self._db = data
                except Exception:
                    pass
        self._loaded = True

    # ─────────────────────────────────────────────────────────────────────────
    # SORGULAMA — check()
    # ─────────────────────────────────────────────────────────────────────────

    def check(self, raw_text: str, pure_stripped: str = '') -> Tuple[Optional[str], str]:
        """Compatibility API: quarantined legacy profiles always return no decision."""
        if not LEGACY_LEARNING_ENABLED:
            return None, ''
        self._ensure_loaded()
        if not raw_text:
            return None, ''

        pure = pure_stripped or _strip_tags(raw_text)
        tags = _extract_tag_names(raw_text)
        ratio = _tag_text_ratio(raw_text, pure)
        text_len = len(pure)

        # 1. Tag kombinasyon pattern'leri
        for p in self._db.get('patterns', []):
            if p.get('type') != 'tag_combo':
                continue
            req_tags = frozenset(p.get('tags', []))
            if not req_tags:
                continue
            max_len = p.get('max_text_len', 999)
            min_ratio = p.get('min_ratio', 0.0)
            action = p.get('action', 'skip')

            # Eşleşme: orüntüdeki tag'lerin en az %70'i bu satırda var mı?
            # (tam subset yerine overlap — benzer ama birebir aynı olmayan tag combolar da yakalanır)
            overlap = len(req_tags & tags)
            overlap_ratio = overlap / len(req_tags) if req_tags else 0.0
            if overlap_ratio < 0.70:
                continue

            if text_len <= max_len and (min_ratio == 0.0 or ratio >= min_ratio):
                # Hit! Sayacı artır
                p['hit_count'] = p.get('hit_count', 0) + 1
                self._dirty = True
                reason = f"learned:{p.get('reason', p['id'])}"
                return action, reason

        # 2. Metin regex pattern'leri
        for p in self._db.get('text_patterns', []):
            if p.get('type') != 'text_regex':
                continue
            try:
                if re.match(p['pattern'], pure):
                    action = p.get('action', 'skip')
                    p['hit_count'] = p.get('hit_count', 0) + 1
                    self._dirty = True
                    reason = f"learned:{p.get('reason', p['id'])}"
                    return action, reason
            except re.error:
                continue

        return None, ''  # Öğrenilmiş pattern yok

    # ─────────────────────────────────────────────────────────────────────────
    # ÖĞRENME — learn()
    # ─────────────────────────────────────────────────────────────────────────

    def learn(
        self,
        raw_text: str,
        pure_stripped: str,
        action: str = 'skip',
        reason: str = 'auto_learned',
        confidence: float = 0.85,
    ) -> Optional[str]:
        """Compatibility API; disabled until reviewed candidate promotion exists."""
        if not LEGACY_LEARNING_ENABLED:
            return None
        self._ensure_loaded()
        pure = pure_stripped or _strip_tags(raw_text)
        tags = list(_extract_tag_names(raw_text))
        text_len = len(pure)
        ratio = _tag_text_ratio(raw_text, pure)

        # Zaten aynı pattern var mı? (tag kombinasyonu + benzer text_len)
        for p in self._db.get('patterns', []):
            if p.get('type') != 'tag_combo':
                continue
            existing = frozenset(p.get('tags', []))
            new_tags = frozenset(tags)
            if existing == new_tags and abs(p.get('max_text_len', 0) - text_len) <= 3:
                # Güncelle
                p['hit_count'] = p.get('hit_count', 0) + 1
                p['action'] = action
                self._dirty = True
                return p['id']

        # Yeni pattern oluştur
        pid = f"lp_{len(self._db['patterns']) + 1:04d}"
        new_p = {
            'id': pid,
            'type': 'tag_combo',
            'tags': sorted(tags),
            'max_text_len': max(text_len, 3),
            'min_ratio': 0.0,  # ratio satırdan satıra değişir, kısıtlama yok
            'action': action,
            'reason': reason,
            'confidence': confidence,
            'hit_count': 1,
            'added': datetime.now().strftime('%Y-%m-%d'),
            'example': raw_text[:120],
        }
        self._db['patterns'].append(new_p)
        self._dirty = True
        return pid

    def learn_text_pattern(
        self,
        pattern: str,
        action: str = 'skip',
        reason: str = 'auto_text_pattern',
    ) -> Optional[str]:
        """Compatibility API; user-supplied regular expressions are disabled."""
        if not LEGACY_LEARNING_ENABLED:
            return None
        self._ensure_loaded()
        # Zaten var mı?
        for p in self._db.get('text_patterns', []):
            if p.get('pattern') == pattern:
                p['hit_count'] = p.get('hit_count', 0) + 1
                self._dirty = True
                return p['id']

        pid = f"tp_{len(self._db['text_patterns']) + 1:04d}"
        new_p = {
            'id': pid,
            'type': 'text_regex',
            'pattern': pattern,
            'action': action,
            'reason': reason,
            'hit_count': 1,
            'added': datetime.now().strftime('%Y-%m-%d'),
        }
        self._db['text_patterns'].append(new_p)
        self._dirty = True
        return pid

    # ─────────────────────────────────────────────────────────────────────────
    # KAYDETME — save()
    # ─────────────────────────────────────────────────────────────────────────

    def save(self, force: bool = False):
        """DB'yi diske yaz; quarantined legacy path asla ezilmez."""
        if not LEGACY_LEARNING_ENABLED:
            return
        self._ensure_loaded()
        if not self._dirty and not force:
            return
        import ass_skip_learner as _m
        db_path = _m.DB_PATH
        try:
            with open(db_path, 'w', encoding='utf-8') as f:
                json.dump(self._db, f, ensure_ascii=False, indent=2)
            self._dirty = False
        except Exception as e:
            print('[AssSkipLearner] Kayit hatasi: %s' % e)

    def auto_save_if_dirty(self):
        """Save only an enabled, explicitly reviewed learner profile."""
        if not LEGACY_LEARNING_ENABLED:
            return
        if self._dirty:
            self.save()

    # ─────────────────────────────────────────────────────────────────────────
    # İSTATİSTİK — stats()
    # ─────────────────────────────────────────────────────────────────────────

    def stats(self) -> dict:
        if not LEGACY_LEARNING_ENABLED:
            return {
                'tag_combo_patterns': 0, 'text_patterns': 0, 'total_hits': 0,
                'skip_patterns': 0, 'protect_patterns': 0,
                'legacy_learning_enabled': False,
                'legacy_profile_quarantined': os.path.isfile(DB_PATH),
            }
        self._ensure_loaded()
        patterns = self._db.get('patterns', [])
        text_pats = self._db.get('text_patterns', [])
        return {
            'tag_combo_patterns': len(patterns),
            'text_patterns': len(text_pats),
            'total_hits': sum(p.get('hit_count', 0) for p in patterns + text_pats),
            'skip_patterns': sum(1 for p in patterns if p.get('action') == 'skip'),
            'protect_patterns': sum(1 for p in patterns if p.get('action') == 'protect'),
            'legacy_learning_enabled': True,
            'legacy_profile_quarantined': False,
            'db_path': DB_PATH,
        }

    def list_patterns(self) -> List[dict]:
        self._ensure_loaded()
        return list(self._db.get('patterns', []))

    def remove_pattern(self, pid: str) -> bool:
        self._ensure_loaded()
        before = len(self._db['patterns'])
        self._db['patterns'] = [p for p in self._db['patterns'] if p['id'] != pid]
        if len(self._db['patterns']) < before:
            self._dirty = True
            return True
        return False


# =============================================================================
# GLOBAL INSTANCE (singleton)
# =============================================================================
_learner: Optional[AssSkipLearner] = None


def get_learner() -> AssSkipLearner:
    """Global singleton learner'ı döndür."""
    global _learner
    if _learner is None:
        _learner = AssSkipLearner()
    return _learner


# =============================================================================
# PIPELINE ENTEGRASYON YARDIMCILARI
# =============================================================================

def check_learned(raw_text: str, pure_stripped: str = '') -> Tuple[Optional[str], str]:
    """
    Tek satırlık pipeline entegrasyon fonksiyonu.

    Kullanım (ass_content_classifier.py içinde):
        action, reason = check_learned(raw_text, pure_stripped)
        if action == 'skip':
            return ClassificationResult('skip', reason, ...)
        elif action == 'protect':
            pass  # placeholder sistemi devreye girer, normal akış

    Returns:
        ('skip', reason) | ('protect', reason) | (None, '')
    """
    return get_learner().check(raw_text, pure_stripped)


def learn_and_save(raw_text: str, pure_stripped: str, action: str = 'skip',
                   reason: str = 'auto', auto_save: bool = True) -> Optional[str]:
    """
    Yeni pattern öğret ve opsiyonel olarak kaydet.
    Pipeline içinden otomatik çağrılabilir.
    """
    learner = get_learner()
    pid = learner.learn(raw_text, pure_stripped, action=action, reason=reason)
    if auto_save:
        learner.auto_save_if_dirty()
    return pid


def pipeline_end_save():
    """Subtitle dosyası işlendikten sonra çağrıl — DB'yi kaydet."""
    get_learner().auto_save_if_dirty()


# =============================================================================
# OTOMATİK ÖĞRENME — pipeline'dan tetiklenir
# =============================================================================

def auto_learn_from_classifier_result(
    raw_text: str,
    pure_stripped: str,
    classifier_action: str,
    classifier_reason: str,
):
    """Refuse automatic promotion until evidence has review and rollback tests."""
    return


if __name__ == '__main__':
    print(get_learner().stats())
