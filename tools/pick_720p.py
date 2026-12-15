import re, ssl, sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

SRC = sys.argv[1]
ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
TOKEN_HINTS = ('token', 'expires', 'sig=', 'signature', 'auth', 'hdnts', 'hdnea')

def fetch(url, ua):
    req = urllib.request.Request(url, headers={'User-Agent': ua})
    with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
        return r.read(262144).decode('utf-8', 'replace')

def pick_variant(url, ua):
    try:
        text = fetch(url, ua)
    except Exception:
        return None, 'fetch-fail'
    if '#EXT-X-STREAM-INF' not in text:
        return None, 'single'
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    variants = []
    for i, l in enumerate(lines):
        if l.startswith('#EXT-X-STREAM-INF') and i + 1 < len(lines):
            m = re.search(r'RESOLUTION=(\d+)x(\d+)', l)
            h = int(m.group(2)) if m else 0
            b = re.search(r'BANDWIDTH=(\d+)', l)
            bw = int(b.group(1)) if b else 0
            variants.append((h, bw, urljoin(url, lines[i + 1])))
    if not variants:
        return None, 'single'
    heights = [v[0] for v in variants if v[0]]
    if heights and max(heights) <= 720:
        return None, 'already<=720'
    under = [v for v in variants if 0 < v[0] <= 720]
    if under:
        chosen = max(under, key=lambda v: (v[0], v[1]))
    else:
        known = [v for v in variants if v[0] > 720]
        chosen = min(known, key=lambda v: (v[0], v[1])) if known else min(variants, key=lambda v: v[1])
    if any(t in chosen[2].lower() for t in TOKEN_HINTS):
        return None, 'token-url'
    return chosen, 'rewritten'

def parse(path):
    entries = []; cur = None
    for raw in open(path, encoding='utf-8', errors='replace'):
        line = raw.rstrip('\n')
        if line.startswith('#EXTINF'):
            if cur: entries.append(cur)
            cur = {'lines': [line], 'url': None, 'ua': 'VLC/3.0.20 LibVLC/3.0.20'}
            m = re.search(r'http-user-agent="([^"]*)"', line)
            if m: cur['ua'] = m.group(1)
        elif cur is not None:
            if line.startswith('#EXTVLCOPT:http-user-agent='):
                cur['ua'] = line.split('=', 1)[1]
                cur['lines'].append(line)
            elif line.strip() and not line.startswith('#'):
                cur['url'] = line.strip()
            elif line.strip():
                cur['lines'].append(line)
    if cur: entries.append(cur)
    return [e for e in entries if e['url']]

entries = parse(SRC)
def work(e):
    chosen, status = pick_variant(e['url'], e['ua'])
    return e, chosen, status

results = []
with ThreadPoolExecutor(max_workers=24) as ex:
    for r in ex.map(work, entries):
        results.append(r)

from collections import Counter
counts = Counter(s for _, _, s in results)
out = ['#EXTM3U']
for e, chosen, status in results:
    lines = list(e['lines'])
    url = e['url']
    if chosen:
        h, bw, vurl = chosen
        url = vurl
        if h:
            lines[0] = re.sub(r'\(\d+p\)', f'({h}p)', lines[0])
    out.extend(lines)
    out.append(url)
    out.append('')
open(SRC, 'w').write('\n'.join(out))
print('total', len(results), dict(counts))
