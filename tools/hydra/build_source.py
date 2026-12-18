#!/usr/bin/env python3
"""Fail-closed Hydra source builder. Does not invent metadata or verification."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

HOST_PATHS = {
    'gofile.io': r'/d/[^/]+',
    'pixeldrain.com': r'/u/[^/]+',
    'mediafire.com': r'/file/[^/]+(?:/[^/]+)?(?:/file)?',
    'fuckingfast.co': r'/[^/]+',
    'rootz.so': r'/[^/]+',
    'archive.org': r'/download/[^/]+/.+',
}


def allowed_uri(uri):
    if not isinstance(uri, str) or any(c.isspace() for c in uri):
        return False
    try:
        p = urlsplit(uri)
        if p.scheme == 'magnet':
            return any(re.fullmatch(r'urn:btih:(?:[0-9a-fA-F]{40}|[A-Z2-7a-z]{32})', x)
                       for x in parse_qs(p.query).get('xt', []))
        host = (p.hostname or '').removeprefix('www.')
        return bool(p.scheme == 'https' and not p.username and not p.password
                    and p.port in (None, 443) and not p.fragment
                    and not p.path.lower().endswith('.torrent')
                    and host in HOST_PATHS
                    and re.fullmatch(HOST_PATHS[host], p.path))
    except ValueError:
        return False


def iso_date(value):
    if not isinstance(value, str) or not re.match(r'^\d{4}-\d{2}-\d{2}T', value):
        return False
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).tzinfo is not None
    except ValueError:
        return False


def build(candidates, evidence, minimum=100):
    """Evidence is supplied by a human reviewer, not inferred from HTTP status.

    canonicalId identifies the actual game/program across edition/title variants.
    Evidence timestamps record checks, never substitute for uploadDate.
    """
    if not isinstance(candidates, list) or not isinstance(evidence, dict):
        raise ValueError('Expected candidate array and evidence object')
    titles, ids, uris, output, errors = set(), set(), set(), [], []
    for n, row in enumerate(candidates):
        prefix = f'row {n + 1}'
        if not isinstance(row, dict):
            errors.append(f'{prefix}: expected object')
            continue
        title, size, date = (row.get(k) for k in ('title', 'fileSize', 'uploadDate'))
        links, identity = row.get('uris'), row.get('canonicalId')
        if (not isinstance(title, str) or not title.strip()
                or not isinstance(size, str) or not re.fullmatch(r'[0-9]+\.[0-9]{2} (?:KB|MB|GB|TB)', size)
                or not iso_date(date) or not isinstance(identity, str) or not identity.strip()
                or row.get('platform') != 'windows'
                or not isinstance(links, list) or not links):
            errors.append(f'{prefix}: invalid metadata or missing Windows/canonical identity')
            continue
        key = title.strip().lower()
        identity = identity.strip().lower()
        if key in titles or identity in ids:
            errors.append(f'{prefix}: duplicate title or canonical identity')
        titles.add(key)
        ids.add(identity)
        for uri in links:
            if not allowed_uri(uri):
                errors.append(f'{prefix}: unsupported URI')
                continue
            if uri in uris:
                errors.append(f'{prefix}: duplicate URI')
            uris.add(uri)
            proof = evidence.get(uri, {})
            if not isinstance(proof, dict):
                proof = {}
            if (proof.get('status') != 'verified' or not iso_date(proof.get('checkedAt'))
                    or proof.get('contentConfirmed') is not True
                    or not isinstance(proof.get('sourcePage'), str)
                    or not proof['sourcePage'].startswith('https://')):
                errors.append(f'{prefix}: missing reviewed link evidence')
        output.append(dict(title=title.strip(), fileSize=size, uris=links, uploadDate=date))
    if len(output) < minimum:
        errors.append(f'Minimum {minimum} records required; got {len(output)}')
    if errors:
        raise ValueError('\n'.join(errors))
    return {'name': 'Verified Windows catalog', 'downloads': output}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('candidates', type=Path)
    parser.add_argument('evidence', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = build(json.loads(args.candidates.read_text(encoding='utf-8')),
                       json.loads(args.evidence.read_text(encoding='utf-8')))
    except (ValueError, OSError) as exc:
        parser.exit(1, f'{exc}\nNo output written.\n')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Written {len(result["downloads"])} entries to {args.output}')


if __name__ == '__main__':
    main()
