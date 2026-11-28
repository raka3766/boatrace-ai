"""公式サイトから当日のオッズ・レース結果を取得する（1時間ごとの更新用）。"""
import re, html, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from strategy import TRI

BASE = "https://www.boatrace.jp/owpc/pc/race/"
UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Mobile Safari/537.36"
Z2H = str.maketrans("１２３４５６", "123456")


def _get(path):
    for attempt in range(3):
        try:
            req = urllib.request.Request(BASE + path, headers={"User-Agent": UA})
            return urllib.request.urlopen(req, timeout=40).read().decode("utf-8", errors="replace")
        except Exception:
            time.sleep(2 * (attempt + 1))
    return None


def _text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def fetch_odds3t(date, jcd, rno):
    """3連単オッズ。戻り値 (list[120] TRI順 / 無い組は0.0, 更新時刻 'H:MM') または None"""
    o = _get(f"odds3t?rno={rno}&jcd={jcd:02d}&hd={date.replace('-', '')}")
    if not o:
        return None
    cells = re.findall(r'<td class="oddsPoint[^"]*">([^<]*)</td>', o)
    if len(cells) != 120:
        return None
    odds = {}
    for k, c in enumerate(cells):
        f = k % 6
        others = [x for x in range(6) if x != f]
        s = others[(k // 6) // 4]
        t = [x for x in others if x != s][(k // 6) % 4]
        try:
            odds[(f, s, t)] = float(c)
        except ValueError:
            odds[(f, s, t)] = 0.0
    if max(odds.values()) <= 0:
        return None
    m = re.search(r"オッズ更新時間\s*([0-9]{1,2}:[0-9]{2})", _text(o))
    return [odds[c] for c in TRI], (m.group(1) if m else "")


def fetch_result(date, jcd, rno):
    """確定結果。戻り値 dict(combos={kind:(組,払戻)}, places=[6], refund_mask) または None（未確定）"""
    o = _get(f"raceresult?rno={rno}&jcd={jcd:02d}&hd={date.replace('-', '')}")
    if not o:
        return None
    tables = [_text(t) for t in re.findall(r"<table.*?</table>", o, flags=re.S)]
    pay = next((t for t in tables if t.startswith("勝式")), None)
    res = next((t for t in tables if t.startswith("着 枠")), None)
    if not pay or not res:
        return None
    m3 = re.search(r"3連単 (\d) - (\d) - (\d) ¥([\d,]+)", pay)
    mf = re.search(r"3連複 (\d) = (\d) = (\d) ¥([\d,]+)", pay)
    if not m3:
        return None
    combos = {"tri": ("-".join(m3.group(1, 2, 3)), int(m3.group(4).replace(",", "")))}
    if mf:
        combos["trio"] = ("-".join(mf.group(1, 2, 3)), int(mf.group(4).replace(",", "")))
    places = [0] * 6
    for pl, lane in re.findall(r"(\S+) ([1-6]) \d{4} ", res):
        pl = pl.translate(Z2H)
        places[int(lane) - 1] = int(pl) if pl.isdigit() else 0
    ref = next((t for t in tables if t.startswith("返還")), "")
    mask = sum(1 << (int(x) - 1) for x in set(re.findall(r"(?<!\d)([1-6])(?!\d)", ref.replace("返還", ""))))
    return dict(combos=combos, places=places, refund_mask=mask)


def fetch_many(fn, jobs, workers=6):
    """jobs: [(date, jcd, rno)] → {(jcd, rno): 結果}"""
    with ThreadPoolExecutor(workers) as ex:
        return {(j[1], j[2]): r for j, r in zip(jobs, ex.map(lambda j: fn(*j), jobs))}
