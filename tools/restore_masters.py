import re, ssl, sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

SRC = sys.argv[1]
OLD_URL = "https://raw.githubusercontent.com/tribhuwan7311-ship-it/Iptvproject/02064165af7651304fcb2452a6ecfd2e745c02da/fr-ma-dz.m3u"
KEEP_DIRECT = {"M6 HD (720p)", "M6 SD (1080p)"}
ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE

def fetch_text(url, ua='VLC/3.0.20 LibVLC/3.0.20'):
    req = urllib.request.Request(url, headers={'User-Agent': ua})
    with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
        return r.read(262144).decode('utf-8', 'replace')

def parse_entries(text):
    entries = []; cur = None
    for raw in text.splitlines():
        line = raw.rstrip('\n')
        if line.startswith('#EXTINF'):
            if cur: entries.append(cur)
            cur = {'lines': [line], 'url': None, 'name': line.rsplit(',', 1)[-1].strip(), 'ua': 'VLC/3.0.20 LibVLC/3.0.20'}
            m = re.search(r'http-user-agent="([^"]*)"', line)
            if m: cur['ua'] = m.group(1)
        elif cur is not None:
            if line.startswith('#EXTVLCOPT:http-user-agent='):
                cur['ua'] = line.split('=', 1)[1]; cur['lines'].append(line)
            elif line.strip() and not line.startswith('#'):
                cur['url'] = line.strip()
            elif line.strip():
                cur['lines'].append(line)
    if cur: entries.append(cur)
    return [e for e in entries if e['url']]

old = parse_entries(fetch_text(OLD_URL))
old_by_name = {}
for e in old:
    base = re.sub(r'\(\d+p\)', '', e['name']).strip().lower()
    old_by_name.setdefault(base, []).append(e)

cur_entries = parse_entries(open(SRC, encoding='utf-8', errors='replace').read())

def is_master(url, ua):
    try:
        return '#EXT-X-STREAM-INF' in fetch_text(url, ua)
    except Exception:
        return False

def work(e):
    if e['name'] in KEEP_DIRECT:
        return e, e['url'], 'kept-direct'
    base = re.sub(r'\(\d+p\)', '', e['name']).strip().lower()
    cands = old_by_name.get(base, [])
    for c in cands:
        if c['url'] != e['url']:
            if is_master(c['url'], c['ua']):
                return e, c['url'], 'restored-master'
    return e, e['url'], 'unchanged'

results = []
with ThreadPoolExecutor(max_workers=24) as ex:
    for r in ex.map(work, cur_entries):
        results.append(r)

from collections import Counter
counts = Counter(s for _, _, s in results)
out = ['#EXTM3U']
for e, url, status in results:
    lines = list(e['lines'])
    if status == 'restored-master':
        lines[0] = re.sub(r'\(\d+p\)', '(Auto)', lines[0])
    out.extend(lines)
    out.append(url)
    out.append('')
open(SRC, 'w').write('\n'.join(out))
print('total', len(results), dict(counts))
