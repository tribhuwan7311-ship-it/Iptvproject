import re, ssl, subprocess, sys, tempfile, os
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

SRC = sys.argv[1]
ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE

def fetch(url, ua, limit=262144):
    req = urllib.request.Request(url, headers={'User-Agent': ua})
    with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
        return r.read(limit)

def first_segment(url, ua):
    text = fetch(url, ua).decode('utf-8', 'replace')
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    target = url
    for i, l in enumerate(lines):
        if l.startswith('#EXT-X-STREAM-INF'):
            target = urljoin(url, lines[i + 1]); break
    text = fetch(target, ua).decode('utf-8', 'replace')
    segs = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith('#')]
    if not segs:
        return None
    return urljoin(target, segs[-1])

def video_codec(url, ua):
    try:
        seg = first_segment(url, ua)
        if not seg:
            return None
        data = fetch(seg, ua, 1048576)
        with tempfile.NamedTemporaryFile(suffix='.ts', delete=False) as f:
            f.write(data); path = f.name
        try:
            out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                                  '-show_entries', 'stream=codec_name', '-of', 'csv=p=0', path],
                                 capture_output=True, text=True, timeout=20)
            return out.stdout.strip().split(',')[0] or None
        finally:
            os.unlink(path)
    except Exception:
        return None

def parse(path):
    entries = []; cur = None
    for raw in open(path, encoding='utf-8', errors='replace'):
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

def work(e):
    url = e['url']; ua = e['ua']; status = []
    if url.startswith('http://'):
        https_url = 'https://' + url[len('http://'):]
        try:
            fetch(https_url, ua, 65536)
            url = https_url; status.append('https-upgraded')
        except Exception:
            pass
    codec = video_codec(url, ua)
    if codec == 'hevc':
        return e, url, 'removed-hevc'
    if codec is None:
        status.append('codec-unknown-kept')
    return e, url, '+'.join(status) if status else 'ok'

entries = parse(SRC)
results = []
with ThreadPoolExecutor(max_workers=16) as ex:
    for r in ex.map(work, entries):
        results.append(r)

from collections import Counter
counts = Counter(s for _, _, s in results)
out = ['#EXTM3U']
kept = 0
for e, url, status in results:
    if status == 'removed-hevc':
        continue
    kept += 1
    out.extend(e['lines'])
    out.append(url)
    out.append('')
open(SRC, 'w').write('\n'.join(out))
print('total', len(results), 'kept', kept, dict(counts))
removed = [e['name'] for e, _, s in results if s == 'removed-hevc']
print('HEVC removed:', removed)
