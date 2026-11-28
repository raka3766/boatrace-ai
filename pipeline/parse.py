"""番組表(B)・競走成績(K) テキストを構造化データへ変換する。"""
import re, os, glob, unicodedata
import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
RAW = os.path.join(ROOT, "data", "raw")
PARSED = os.path.join(ROOT, "data", "parsed")

STADIUMS = {1: "桐生", 2: "戸田", 3: "江戸川", 4: "平和島", 5: "多摩川", 6: "浜名湖", 7: "蒲郡", 8: "常滑",
            9: "津", 10: "三国", 11: "びわこ", 12: "住之江", 13: "尼崎", 14: "鳴門", 15: "丸亀", 16: "児島",
            17: "宮島", 18: "徳山", 19: "下関", 20: "若松", 21: "芦屋", 22: "福岡", 23: "唐津", 24: "大村"}

Z2H = str.maketrans("０１２３４５６７８９", "0123456789")
B_RACE = re.compile(r"^[\s　]*([０-９0-9]{1,2})Ｒ\s+(.+?)\s+Ｈ(\S+?)ｍ\s+電話投票締切予定\s*(\S+)")
B_ROW = re.compile(r"^[1-6] \d{4}")
K_RACE = re.compile(r"^\s+(\d{1,2})R\s+(\S+)\s+.*H(\d+)m\s+(\S+)\s+風\s+(\S+)\s+(\d+)m\s+波\s+(\d+)cm")
K_ROW = re.compile(r"^  (\S{1,2})\s+([1-6]) (\d{4}) ")
PAY = {"単勝": "win", "２連単": "ex", "２連複": "qu", "３連単": "tri", "３連複": "trio"}


def _f(s):
    try:
        return float(s)
    except ValueError:
        return None


def _date(fn):
    b = os.path.basename(fn)
    return f"20{b[1:3]}-{b[3:5]}-{b[5:7]}"


def parse_b(path):
    """番組表 → 出走行のリスト"""
    date = _date(path)
    rows, stadium, race = [], None, None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        m = re.match(r"^(\d{2})BBGN", line)
        if m:
            stadium, race, title, day = int(m.group(1)), None, "", ""
            continue
        if stadium is None:
            continue
        if line.startswith("ボートレース") and "第" in line:
            t = re.split(r"\s{2,}", line.strip())
            title = t[-2].strip() if len(t) >= 3 else ""
            dm = re.search(r"(第\s*[０-９0-9]+日|初日|最終日)", unicodedata.normalize("NFKC", line))
            day = dm.group(1).replace(" ", "") if dm else ""
        m = B_RACE.match(line)
        if m:
            race = dict(rno=int(m.group(1).translate(Z2H)), rname=m.group(2).strip(),
                        dist=m.group(3).translate(Z2H), deadline=m.group(4).translate(Z2H).replace("：", ":"))
            race["fixed"] = int("進入固定" in race["rname"])
            race["rname"] = race["rname"].replace("進入固定", "").strip()
            continue
        if race and B_ROW.match(line) and len(line) >= 58:
            series = line[59:71]
            rows.append(dict(
                date=date, stadium=stadium, rno=race["rno"], rname=race["rname"], fixed=race["fixed"],
                deadline=race["deadline"], title=title, day=day,
                lane=int(line[0]), reg=int(line[2:6]), name=line[6:10].replace("　", ""),
                age=_f(line[10:12]), branch=line[12:14], weight=_f(line[14:16]), cls=line[16:18],
                nat_win=_f(line[18:23]), nat_2r=_f(line[23:29]), loc_win=_f(line[29:34]), loc_2r=_f(line[34:40]),
                motor_no=_f(line[40:43]), motor_2r=_f(line[43:49]), boat_no=_f(line[49:52]), boat_2r=_f(line[52:58]),
                series=series.strip().replace(" ", "")))
    return rows


def parse_k(path):
    """競走成績 → (着順行, レース情報行)"""
    date = _date(path)
    res, races, stadium, cur = [], [], None, None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        m = re.match(r"^(\d{2})KBGN", line)
        if m:
            stadium, cur = int(m.group(1)), None
            continue
        if stadium is None:
            continue
        m = K_RACE.match(line)
        if m:
            cur = dict(date=date, stadium=stadium, rno=int(m.group(1)), weather=m.group(4).replace("　", ""),
                       wind_dir=m.group(5).replace("　", ""), wind=int(m.group(6)), wave=int(m.group(7)),
                       kimarite="")
            races.append(cur)
            continue
        if cur is None:
            continue
        if "ﾚｰｽﾀｲﾑ" in line:
            cur["kimarite"] = line.split("ﾚｰｽﾀｲﾑ")[-1].replace("　", "").strip()
            continue
        m = K_ROW.match(line)
        if m:
            place = m.group(1)
            t = line[21:].split()
            ex = _f(t[2]) if len(t) > 2 else None
            course = int(t[3]) if len(t) > 3 and t[3] in "123456" else None
            st_raw = t[4] if len(t) > 4 else ""
            st = _f(st_raw.lstrip("FL")) if st_raw else None
            if st is not None and st_raw.startswith("F"):
                st = -st
            res.append(dict(date=date, stadium=stadium, rno=cur["rno"], lane=int(m.group(2)), reg=int(m.group(3)),
                            place=int(place) if place.isdigit() else 0, status=place if not place.isdigit() else "",
                            exhibit=ex, course=course, st=st))
            continue
        s = line.strip()
        for k, key in PAY.items():
            if s.startswith(k) and key + "_combo" not in cur:
                t = s.split()
                if len(t) >= 3 and t[2].isdigit():
                    cur[key + "_combo"], cur[key + "_pay"] = t[1], int(t[2])
                    if "人気" in t and t[-1].isdigit():
                        cur[key + "_pop"] = int(t[-1])
    return res, races


def build(months=None):
    """raw → data/parsed/{entries,results,races}/YYYY-MM.csv.gz（月ごと）"""
    os.makedirs(PARSED, exist_ok=True)
    files = sorted(glob.glob(os.path.join(RAW, "*.TXT")))
    by_month = {}
    for f in files:
        b = os.path.basename(f)
        by_month.setdefault(f"20{b[1:3]}-{b[3:5]}", []).append(f)
    for ym, fs in sorted(by_month.items()):
        if months and ym not in months:
            continue
        E, R, Q = [], [], []
        for f in fs:
            if os.path.basename(f)[0] == "B":
                E += parse_b(f)
            else:
                r, q = parse_k(f)
                R += r
                Q += q
        for name, rows in (("entries", E), ("results", R), ("races", Q)):
            if rows:
                pd.DataFrame(rows).to_csv(os.path.join(PARSED, f"{name}_{ym}.csv.gz"), index=False)
        print(ym, len(E), len(R), len(Q), flush=True)


def have_dates(name, months):
    """解析済みデータに含まれる日付の集合（指定した月だけ調べる）"""
    out = set()
    for ym in months:
        f = os.path.join(PARSED, f"{name}_{ym}.csv.gz")
        if os.path.exists(f):
            out |= set(pd.read_csv(f, usecols=["date"])["date"].unique())
    return out


def update(files):
    """指定した生ファイルだけを解析し、月別CSVの該当日を差し替える（他の日は残す）。"""
    new = {"entries": [], "results": [], "races": []}
    for f in files:
        if os.path.basename(f)[0] == "B":
            new["entries"] += parse_b(f)
        else:
            r, q = parse_k(f)
            new["results"] += r
            new["races"] += q
    for name, rows in new.items():
        if not rows:
            continue
        df = pd.DataFrame(rows)
        for ym, part in df.groupby(df["date"].str[:7]):
            path = os.path.join(PARSED, f"{name}_{ym}.csv.gz")
            if os.path.exists(path):
                old = pd.read_csv(path, dtype={"series": str, "status": str})
                part = pd.concat([old[~old["date"].isin(set(part["date"]))], part], ignore_index=True)
            part.sort_values("date", kind="stable").to_csv(path, index=False)
            print("updated", name, ym, len(part), flush=True)


def load(name):
    fs = sorted(glob.glob(os.path.join(PARSED, f"{name}_*.csv.gz")))
    return pd.concat([pd.read_csv(f, dtype={"series": str, "status": str}) for f in fs], ignore_index=True)


if __name__ == "__main__":
    import sys
    build(set(sys.argv[1:]) or None)
