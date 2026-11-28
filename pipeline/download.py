"""公式サイトの番組表(B)・競走成績(K) LZH を取得してテキストで保存する。
usage: python pipeline/download.py 2023-01-01 2026-11-27
"""
import sys, os, time, datetime as dt, urllib.request, io
from concurrent.futures import ThreadPoolExecutor
import lhafile

RAW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "raw")
BASE = "https://www1.mbrace.or.jp/od2/{K}/{ym}/{k}{ymd}.lzh"


def fetch(kind: str, d: dt.date, force=False) -> str:
    """kind: 'B' or 'K'. 戻り値: ok / skip / none / err"""
    os.makedirs(RAW, exist_ok=True)
    out = os.path.join(RAW, f"{kind}{d:%y%m%d}.TXT")
    if os.path.exists(out) and not force:
        return "skip"
    url = BASE.format(K=kind, ym=f"{d:%Y%m}", k=kind.lower(), ymd=f"{d:%y%m%d}")
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            raw = urllib.request.urlopen(req, timeout=30).read()
            if raw[:1] == b"<" or len(raw) < 200:
                return "none"
            a = lhafile.Lhafile(io.BytesIO(raw))
            txt = a.read(a.namelist()[0]).decode("cp932", errors="replace")
            with open(out, "w", encoding="utf-8") as f:
                f.write(txt)
            time.sleep(0.1)
            return "ok"
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return "none"
            time.sleep(2 * (attempt + 1))
        except Exception:
            time.sleep(2 * (attempt + 1))
    return "err"


def main():
    os.makedirs(RAW, exist_ok=True)
    s = dt.date.fromisoformat(sys.argv[1])
    e = dt.date.fromisoformat(sys.argv[2])
    jobs = []
    d = s
    while d <= e:
        jobs += [("B", d), ("K", d)]
        d += dt.timedelta(days=1)
    jobs.reverse()
    cnt = {}
    with ThreadPoolExecutor(40) as ex:
        for i, r in enumerate(ex.map(lambda j: fetch(*j), jobs)):
            cnt[r] = cnt.get(r, 0) + 1
            if i % 200 == 0:
                print(i, len(jobs), cnt, flush=True)
    print("done", cnt)


if __name__ == "__main__":
    main()
