#!/usr/bin/env python3
"""Test every stream in chef.m3u; write working/removed results."""
import json, re, ssl, sys, time
import urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin

import sys
SRC = sys.argv[1]
PREFIX = sys.argv[2]
OUT_JSON = PREFIX + "-test-results.json"
TIMEOUT = 10
DEFAULT_UA = "VLC/3.0.20 LibVLC/3.0.20"

def parse(path):
    entries, cur = [], None
    for raw in open(path, encoding="utf-8", errors="replace"):
        line = raw.strip()
        if line.startswith("#EXTINF"):
            if cur: entries.append(cur)
            name = line.rsplit(",", 1)[-1].strip()
            m = re.search(r'group-title="([^"]*)"', line)
            cur = {"extinf": line, "extra": [], "url": None,
                   "name": name, "group": m.group(1) if m else ""}
        elif line.startswith("#"):
            if cur is not None and not line.startswith("#EXTM3U"):
                cur["extra"].append(line)
        elif line:
            if cur is not None:
                cur["url"] = line
    if cur: entries.append(cur)
    return [e for e in entries if e["url"]]

def headers_for(entry):
    ua, ref = DEFAULT_UA, None
    m = re.search(r'http-user-agent="([^"]+)"', entry["extinf"])
    if m: ua = m.group(1)
    for ex in entry["extra"]:
        if ex.startswith("#EXTVLCOPT:http-user-agent="):
            ua = ex.split("=", 1)[1]
        if ex.startswith("#EXTVLCOPT:http-referrer="):
            ref = ex.split("=", 1)[1]
    h = {"User-Agent": ua}
    if ref: h["Referer"] = ref
    return h

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

def fetch(url, headers, max_bytes=262144, timeout=TIMEOUT, range_req=False):
    h = dict(headers)
    if range_req: h["Range"] = "bytes=0-1023"
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        data = r.read(max_bytes)
        return r.status, r.geturl(), data, r.headers.get_content_type()

def first_child(text):
    """First non-comment line of a playlist (variant or segment)."""
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return None

def test_once(entry):
    url, headers = entry["url"], headers_for(entry)
    try:
        status, final, data, ctype = fetch(url, headers)
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:
        return False, type(e).__name__
    if status not in (200, 206):
        return False, f"HTTP {status}"
    text = data.decode("utf-8", errors="replace")
    if "#EXTM3U" in text[:200] or "mpegurl" in (ctype or "") or url.split("?")[0].endswith((".m3u8", ".m3u")):
        if "#EXTM3U" not in text[:200]:
            return False, "invalid playlist"
        child = first_child(text)
        if not child:
            return False, "empty playlist"
        child_url = urljoin(final, child)
        # If master playlist, child is a variant playlist: go one level deeper
        if "#EXT-X-STREAM-INF" in text:
            try:
                s2, f2, d2, _ = fetch(child_url, headers)
            except urllib.error.HTTPError as e:
                return False, f"variant HTTP {e.code}"
            except Exception as e:
                return False, f"variant {type(e).__name__}"
            t2 = d2.decode("utf-8", errors="replace")
            if "#EXTM3U" not in t2[:200]:
                return False, "invalid variant playlist"
            seg = first_child(t2)
            if not seg:
                return False, "empty variant playlist"
            child_url = urljoin(f2, seg)
        # Fetch first segment (range request)
        try:
            s3, _, d3, _ = fetch(child_url, headers, max_bytes=4096, range_req=True)
        except urllib.error.HTTPError as e:
            return False, f"segment HTTP {e.code}"
        except Exception as e:
            return False, f"segment {type(e).__name__}"
        if s3 not in (200, 206) or not d3:
            return False, f"segment HTTP {s3}"
        return True, "ok"
    # Direct media stream
    if data:
        return True, "ok (direct stream)"
    return False, "empty response"

def test(entry):
    ok, reason = test_once(entry)
    if not ok and (reason.startswith(("Timeout", "URLError")) or "HTTP 5" in reason or "HTTP 429" in reason or "segment" in reason):
        time.sleep(1.5)
        ok, reason = test_once(entry)
    return ok, reason

def main():
    entries = parse(SRC)
    print(f"testing {len(entries)} channels", flush=True)
    results = {}
    done = 0
    with ThreadPoolExecutor(max_workers=24) as ex:
        futs = {ex.submit(test, e): i for i, e in enumerate(entries)}
        for fut in as_completed(futs):
            i = futs[fut]
            ok, reason = fut.result()
            results[i] = {"ok": ok, "reason": reason,
                          "name": entries[i]["name"], "group": entries[i]["group"]}
            done += 1
            if done % 100 == 0:
                print(f"progress {done}/{len(entries)}", flush=True)
    working = [entries[i] for i in sorted(results) if results[i]["ok"]]
    removed = [(entries[i], results[i]["reason"]) for i in sorted(results) if not results[i]["ok"]]
    with open(OUT_JSON, "w") as f:
        json.dump({"total": len(entries), "working": len(working),
                   "removed": len(removed),
                   "results": {str(k): v for k, v in results.items()}}, f, indent=1)
    # rebuilt chef.m3u (working only)
    out = ["#EXTM3U"]
    for e in working:
        out.append(e["extinf"]); out.extend(e["extra"]); out.append(e["url"]); out.append("")
    open(PREFIX + "-working.m3u", "w").write("\n".join(out))
    # lists
    with open(PREFIX + "-working-list.txt", "w") as f:
        f.write(f"WORKING CHANNELS: {len(working)} of {len(entries)}\nTested 2026-12-15 from Muse's server.\n\n")
        for n, e in enumerate(working, 1):
            f.write(f"{n}. [{e['group']}] {e['name']}\n")
    with open(PREFIX + "-removed-list.txt", "w") as f:
        f.write(f"REMOVED (NOT WORKING): {len(removed)} of {len(entries)}\nTested 2026-12-15 from Muse's server.\n\n")
        for n, (e, r) in enumerate(removed, 1):
            f.write(f"{n}. [{e['group']}] {e['name']} — {r}\n")
    print(f"DONE working={len(working)} removed={len(removed)}", flush=True)

if __name__ == "__main__":
    main()
