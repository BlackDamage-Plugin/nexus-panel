# Güvenlik Politikası / Security Policy

## 🇹🇷 Bildirme / Reporting

Bir güvenlik açığı bulduysanız **halka açık issue açmayın**.

If you find a security vulnerability, **do not open a public issue**.

- 🇬🇧 Use GitHub's **private vulnerability reporting**: Security → Report a vulnerability
- 🇹🇷 GitHub'ın **gizli güvenlik bildirimi**ni kullanın: Security → Report a vulnerability
- Yanıt hedefi: **72 saat**

## 🇹🇷 Kapsam / Scope

- ✅ Kod içindeki güvenlik açıkları (RCE, path traversal, veri sızıntısı)
- ✅ Güvensiz varsayılanlar (ör. API anahtarının repo'ya yazılması)
- ❌ Social engineering, fiziksel saldırılar
- ❌ Üçüncü taraf sağlayıcıların (AI API) kendi açıkları

## 🇬🇧 Scope

- ✅ Vulnerabilities in this codebase (RCE, path traversal, data leaks)
- ✅ Unsafe defaults (e.g. API keys committed to the repo)
- ❌ Social engineering, physical attacks
- ❌ Issues in third-party providers (AI APIs) themselves

## 🇹🇷 Anahtar Güvenliği / Key Safety

- `api_keys.txt`, `tmdb_api_key.txt`, key-status dosyaları **asla** commit edilmez (.gitignore'da).
- Anahtar sızdıysa **hemen iptal edin/rotasyona alın**.
- Asla anahtarınızı issue, PR, log veya sohbete yapıştırmayın.

Real keys must never be committed; if a key leaks, revoke it immediately.
