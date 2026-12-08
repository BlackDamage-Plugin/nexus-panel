// ng_sounds.js — Web Audio API tabanlı ses sistemi (dosya gerekmez)
(function() {
    'use strict';

    // AudioContext başlat (ilk kullanıcı etkileşiminde)
    let _ctx = null;
    let _enabled = localStorage.getItem('nexus_sound') !== 'false';

    function ctx() {
        if (!_ctx) _ctx = new (window.AudioContext || window.webkitAudioContext)();
        return _ctx;
    }

    function isEnabled() { return _enabled; }

    // ── Temel ses primitifleri ──────────────────────────────────────────────
    function playTone(freq, type, duration, gain, delay=0, fadeOut=true) {
        if (!isEnabled()) return;
        try {
            const c = ctx();
            const osc = c.createOscillator();
            const gainNode = c.createGain();
            osc.connect(gainNode);
            gainNode.connect(c.destination);
            osc.type = type;
            osc.frequency.setValueAtTime(freq, c.currentTime + delay);
            gainNode.gain.setValueAtTime(0, c.currentTime + delay);
            gainNode.gain.linearRampToValueAtTime(gain, c.currentTime + delay + 0.01);
            if (fadeOut) {
                gainNode.gain.exponentialRampToValueAtTime(0.001, c.currentTime + delay + duration);
            }
            osc.start(c.currentTime + delay);
            osc.stop(c.currentTime + delay + duration + 0.05);
        } catch(e) {}
    }

    function playNoise(duration, gain, delay=0) {
        if (!isEnabled()) return;
        try {
            const c = ctx();
            const bufSize = c.sampleRate * duration;
            const buf = c.createBuffer(1, bufSize, c.sampleRate);
            const data = buf.getChannelData(0);
            for (let i = 0; i < bufSize; i++) data[i] = Math.random() * 2 - 1;
            const src = c.createBufferSource();
            const filter = c.createBiquadFilter();
            const gainNode = c.createGain();
            src.buffer = buf;
            filter.type = 'bandpass';
            filter.frequency.value = 1200;
            src.connect(filter);
            filter.connect(gainNode);
            gainNode.connect(c.destination);
            gainNode.gain.setValueAtTime(gain, c.currentTime + delay);
            gainNode.gain.exponentialRampToValueAtTime(0.001, c.currentTime + delay + duration);
            src.start(c.currentTime + delay);
        } catch(e) {}
    }

    // ── Ses efektleri ───────────────────────────────────────────────────────
    window.NexusSound = {

        toggle: function() {
            _enabled = !_enabled;
            localStorage.setItem('nexus_sound', _enabled ? 'true' : 'false');
            return _enabled;
        },

        isEnabled: isEnabled,

        // Kısa tık - nav butonu, toggle
        click: function() {
            playTone(800, 'sine', 0.06, 0.15);
            playTone(600, 'sine', 0.04, 0.08, 0.03);
        },

        // Sayfa geçişi - swoosh
        pageTransition: function() {
            playTone(200, 'sine', 0.12, 0.1);
            playTone(400, 'sine', 0.1, 0.12, 0.04);
            playTone(700, 'sine', 0.08, 0.1, 0.08);
            playTone(1000, 'sine', 0.06, 0.08, 0.12);
        },

        // Başarılı işlem - yükselen melodi
        success: function() {
            const notes = [523, 659, 784, 1047];
            notes.forEach((f, i) => playTone(f, 'sine', 0.15, 0.12, i * 0.1));
        },

        // Hata - alçalan buzz
        error: function() {
            playTone(400, 'sawtooth', 0.08, 0.2);
            playTone(300, 'sawtooth', 0.08, 0.2, 0.09);
            playTone(200, 'sawtooth', 0.12, 0.2, 0.18);
        },

        // Çeviri başlat - power-up sekansı
        powerUp: function() {
            for (let i = 0; i < 8; i++) {
                playTone(200 + i * 80, 'square', 0.06, 0.08 + i * 0.01, i * 0.07);
            }
            playTone(1200, 'sine', 0.3, 0.2, 0.6);
        },

        // Çeviri durdur - power-down
        powerDown: function() {
            for (let i = 7; i >= 0; i--) {
                playTone(200 + i * 80, 'square', 0.06, 0.08, (7 - i) * 0.06);
            }
        },

        // Bildirim - gentle chime
        notify: function() {
            playTone(880, 'sine', 0.2, 0.15);
            playTone(1108, 'sine', 0.15, 0.12, 0.12);
        },

        // Log satırı - çok hafif tick (ops)
        logTick: function() {
            if (Math.random() > 0.15) return; // sadece %15 ihtimalle çal
            playTone(1200, 'sine', 0.03, 0.04);
        },

        // Tema değişimi
        themeChange: function() {
            playTone(440, 'sine', 0.08, 0.1);
            playTone(550, 'sine', 0.08, 0.1, 0.06);
            playTone(660, 'sine', 0.12, 0.12, 0.12);
        },

        // Hover üzerinde (çok hafif)
        hover: function() {
            playTone(1000, 'sine', 0.04, 0.03);
        },

        // Wiki fetch / glossary yükle
        fetch: function() {
            playNoise(0.05, 0.05);
            playTone(300, 'sine', 0.1, 0.08, 0.05);
            playTone(600, 'sine', 0.1, 0.1, 0.15);
        },

        // Ayar kaydet
        save: function() {
            playTone(523, 'sine', 0.1, 0.12);
            playTone(784, 'sine', 0.15, 0.14, 0.08);
        }
    };

    // ── Global tıklama sesi — HER tıklamada çalar ─────────────────────────────
    let _lastClickTime = 0;

    document.addEventListener('click', function(e) {
        if (!isEnabled()) return;

        // AudioContext'i açık tut
        if (_ctx && _ctx.state === 'suspended') _ctx.resume();

        // Çok hızlı çift tıklamaları filtrele (50ms)
        const now = Date.now();
        if (now - _lastClickTime < 50) return;
        _lastClickTime = now;

        // Buton / nav / özel element → tam click sesi
        const isBtn = e.target.closest(
            'button, .nav-btn, .btn, .nx-btn, [role="button"], .q-btn'
        );
        // Toggle / option rows → hafif tık
        const isToggle = e.target.closest(
            '.q-toggle, .q-checkbox, .q-radio, .q-item, [class*="toggle"]'
        );
        // Select / input focus → çok hafif
        const isInput = e.target.closest(
            'select, .q-select, .q-field, input, .field-input'
        );

        if (isBtn) {
            // Buton sesi — tam click
            NexusSound.click();
        } else if (isToggle) {
            // Toggle sesi — biraz daha hafif
            playTone(700, 'sine', 0.05, 0.10);
            playTone(900, 'sine', 0.04, 0.07, 0.04);
        } else if (isInput) {
            // Input focus sesi — çok hafif
            playTone(600, 'sine', 0.03, 0.05);
        } else {
            // Genel tıklama — minimal tık
            playTone(800, 'sine', 0.035, 0.06);
        }

    }, true);

    // AudioContext'i ilk etkileşimde aç
    document.addEventListener('click', function() {
        if (_ctx && _ctx.state === 'suspended') _ctx.resume();
    }, { once: false });

    console.log('[NexusSound] Ses sistemi hazir. NexusSound.toggle() ile ac/kapa.');
})();
