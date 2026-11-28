(() => {
  const $ = (s) => document.querySelector(s);
  const el = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstChild; };
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const yen = (n) => Math.round(n).toLocaleString("ja-JP");
  const pct = (x, d = 0) => (x * 100).toFixed(d) + "%";
  const store = { get(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } }, set(k, v) { try { localStorage.setItem(k, v); } catch {} } };

  const S = { tab: "home", index: null, stats: null, date: null, day: null, stadium: "all", type: store.get("type", "balance"),
    open: new Set(), cache: {}, liveOnly: store.get("liveOnly", "1") === "1", period: store.get("period", "30"),
    budget: +store.get("budget", 3000), perRace: +store.get("perRace", 1000), planType: store.get("planType", "auto") };
  const TABS = ["home", "yoso", "yosan", "seiseki", "kaisetsu"];
  const TONE = { gensen: "#0f8f8f", odds: "#0b84d8", sanpuku: "#1c9a4b", balance: "#8a4fd3", chuana: "#d98a00", ana: "#de322c", oana: "#d14a9c" };
  const GLYPH = {
    gensen: '<circle cx="20" cy="20" r="10" fill="none" stroke="#fff" stroke-width="3"/><circle cx="20" cy="20" r="3.5" fill="#fff"/><path d="M20 5v6M20 29v6M5 20h6M29 20h6" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/>',
    odds: '<polyline points="9,27 16,20 22,24 31,12" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/><circle cx="31" cy="12" r="3" fill="#fff"/>',
    sanpuku: '<polygon points="20,9 31,29 9,29" fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round"/>',
    balance: '<path d="M20 9v22M10 14h20M10 14l-4 9h8zM30 14l-4 9h8zM14 31h12" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>',
    chuana: '<polygon points="20,8 31,18 20,32 9,18" fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round"/><path d="M9 18h22" stroke="#fff" stroke-width="2"/>',
    ana: '<path d="M20 7c1 6 9 9 9 17a9 9 0 0 1-18 0c0-4 2-6 4-8 0 3 1 4 3 4 0-5 0-9 2-13z" fill="#fff"/>',
    oana: '<polygon points="20,7 23.5,16 33,16.5 25.5,22.5 28,32 20,26.5 12,32 14.5,22.5 7,16.5 16.5,16" fill="#fff"/>' };
  const avatar = (id, size = 40) => `<svg class="av" width="${size}" height="${size}" viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="20" fill="${TONE[id] || "#5a6a7b"}"/>${GLYPH[id] || ""}</svg>`;

  async function getJSON(p) { const r = await fetch(p, { cache: "no-cache" }); if (!r.ok) throw new Error(p); return r.json(); }
  async function loadDay(d) { if (!S.cache[d]) S.cache[d] = await getJSON(`data/pred/${d}.json`); return S.cache[d]; }

  // ---- 時刻（日本時間） ----
  function jstNow() { const n = new Date(); return new Date(n.getTime() + (n.getTimezoneOffset() + 540) * 60000); }
  function todayJST() { const j = jstNow(); return `${j.getFullYear()}-${String(j.getMonth() + 1).padStart(2, "0")}-${String(j.getDate()).padStart(2, "0")}`; }
  function minsLeft(race) { // 締切までの分。過去日は -9999、未来日は 9999
    const t = todayJST(); if (S.date < t) return -9999; if (S.date > t) return 9999;
    const j = jstNow(), [h, m] = race.deadline.split(":").map(Number); return h * 60 + m - (j.getHours() * 60 + j.getMinutes());
  }
  const isOpen = (race) => !race.result && minsLeft(race) > 0;
  function leftLabel(race) {
    if (race.result) return `<span class="st done">確定</span>`;
    const m = minsLeft(race);
    if (m <= 0) return `<span class="st wait">${m === -9999 ? "結果待ち" : "締切"}</span>`;
    if (m === 9999) return "";
    return `<span class="st ${m <= 20 ? "soon" : "open"}">あと${m >= 60 ? Math.floor(m / 60) + "時間" + (m % 60) + "分" : m + "分"}</span>`;
  }

  // ---- 部品 ----
  const ln = (n) => `<span class="ln b${n}">${n}</span>`;
  function ticket(p, won, showOdds = true) {
    const c = typeof p === "string" ? p : p.c, sep = c.includes("=") ? "=" : "-";
    return `<span class="tk${won ? " won" : ""}${p.m === 0 ? " sub" : ""}">${c.split(sep).map(ln).join(`<i>${sep}</i>`)}${showOdds && p.o ? `<i class="od num">${p.o >= 100 ? Math.round(p.o) : p.o.toFixed(1)}倍</i>` : ""}</span>`;
  }
  const strat = (id) => S.stats.strategies.find((s) => s.id === id);
  const hitOf = (race, sid) => (race.result && race.result.hits && race.result.hits[sid]) || null;
  const allRaces = (day) => day.stadiums.flatMap((st) => st.races.map((r) => [st, r]));
  function picksHTML(race, sid) {
    const p = race.picks[sid];
    if (!p || !p.length) return `<span class="nopick">見送り</span>`;
    const h = hitOf(race, sid), nsub = p.filter((x) => x.m === 0).length;
    return p.map((x, i) => (nsub && x.m === 0 && (i === 0 || p[i - 1].m !== 0) ? `<span class="lbl osae">押さえ</span>` : "") + ticket(x, h && h.combo === x.c)).join("");
  }

  // ---- 成績の集計（stats.daily から期間を切り出す） ----
  function agg(sid, from, to) {
    const d = S.stats.daily, q = d.rows[sid], o = { races: 0, bets: 0, hits: 0, ret: 0 };
    if (q) d.dates.forEach((dt, i) => { if (dt >= from && (!to || dt <= to)) { o.races += q.races[i]; o.bets += q.bets[i]; o.hits += q.hits[i]; o.ret += q.ret[i]; } });
    o.roi = o.bets ? o.ret / (o.bets * 100) : 0; o.hit_rate = o.races ? o.hits / o.races : 0; o.avg_pay = o.hits ? o.ret / o.hits : 0;
    return o;
  }
  function periodFrom(p) {
    const d = S.stats.daily.dates;
    if (p === "all") return d[0];
    if (p === "live") return S.stats.launch_date;
    return d[Math.max(0, d.length - +p)];
  }
  function ranking(p) {
    const from = periodFrom(p);
    return S.stats.strategies.map((s) => ({ s, r: agg(s.id, from) })).sort((a, b) => (b.r.bets > 0) - (a.r.bets > 0) || b.r.roi - a.r.roi);
  }
  function recommended() { // 本日のおすすめ予想師: 直近30日の回収率 × 本日の対象レースがあること
    const from = periodFrom("30");
    const cnt = {}; if (S.todayDay) for (const [, r] of allRaces(S.todayDay)) for (const sid in r.picks) if (r.picks[sid].length) cnt[sid] = (cnt[sid] || 0) + 1;
    const list = S.stats.strategies.map((s) => { const r = agg(s.id, from); return { s, r, n: cnt[s.id] || 0, score: (r.ret + 20000 * 0.8) / (r.bets * 100 + 20000) }; });
    const ok = list.filter((x) => x.n >= 3 && x.r.races >= 20);
    return { best: (ok.length ? ok : list).sort((a, b) => b.score - a.score)[0], list };
  }

  // ---- レースカード ----
  function raceCard(st, race, sid = S.type, opts = {}) {
    const key = `${st.code}-${race.rno}`, s = strat(sid), h = hitOf(race, sid);
    const bars = race.boats.map((b) => `<span class="b${b.lane}" style="flex:${Math.max(b.win, 0.012)}" title="${b.lane}号艇 ${pct(b.win)}">${b.win >= 0.07 ? Math.round(b.win * 100) : ""}</span>`).join("");
    let res = "";
    if (race.result) {
      const r = race.result;
      res = `<div class="res"><span>結果</span>${ticket(r.tri, false, false)}<span class="pay num">${yen(r.tri_pay)}円</span>` +
        (h ? `<span class="tag">的中 払戻${yen(h.pay)}円</span>` : (race.picks[sid] || []).length ? `<span class="muted">不的中</span>` : "") + `</div>`;
    }
    const open = S.open.has(key);
    const node = el(`<article class="race${h ? " hit" : ""}">
      <button class="head" aria-expanded="${open}">
        <div class="rno num">${race.rno}R<small>${esc(race.deadline)}</small></div>
        <div class="meta"><b>${opts.showStadium || S.stadium === "all" ? esc(st.name) + " " : ""}${esc(race.rname)}</b> ${leftLabel(race)}<br>本命 ${ln(race.fav)} ${pct(race.boats[race.fav - 1].win)} ・ ${esc(race.boats[race.fav - 1].name)}</div>
        <div class="conf ${race.conf}" title="AI信頼度">${race.conf}</div>
        <div class="bars" aria-label="1着確率">${bars}</div>
        <div class="picks"><span class="lbl">${s.label}${(race.picks[sid] || []).some((x) => x.m === 0) ? " 本線" : ""}</span>${picksHTML(race, sid)}</div>
        <p class="why">${avatar(sid, 18)}${esc((race.why || {})[sid] || "")}</p>
        ${res}
      </button></article>`);
    if (open) node.appendChild(detail(race));
    node.querySelector(".head").addEventListener("click", () => { open ? S.open.delete(key) : S.open.add(key); render(true); });
    return node;
  }

  function detail(race) {
    const order = race.boats.map((b) => b.lane).sort((a, b) => race.boats[b - 1].win - race.boats[a - 1].win);
    const mark = (l) => ["◎", "○", "▲", "△"][order.indexOf(l)] || "";
    const rows = race.boats.map((b) => `<tr><td><span class="mark">${mark(b.lane)}</span>${ln(b.lane)} ${esc(b.name)} <span class="muted">${b.cls}</span></td>
      <td class="num">${pct(b.win)}</td><td class="num">${pct(b.top3)}</td><td class="num">${b.nat.toFixed(2)}</td><td class="num">${b.lw ? pct(b.lw) : "-"}</td>
      <td class="num">${b.st ? b.st.toFixed(2) : "-"}</td><td class="num">${b.motor.toFixed(0)}%</td>${race.result ? `<td class="num">${b.place || "-"}</td>` : ""}</tr>`).join("");
    const all = S.stats.strategies.map((s) => `<div class="allrow">${avatar(s.id, 22)}<div><b>${esc(s.name)}</b><div class="picks">${picksHTML(race, s.id)}</div><p class="why">${esc((race.why || {})[s.id] || "")}</p></div></div>`).join("");
    const top = race.top.map((t) => `<span class="tk">${t.c.split("-").map(ln).join("<i>-</i>")}<i class="od num">${pct(t.p, 1)}</i></span>`).join("");
    return el(`<div class="detail">
      <p class="comment"><b>AIの見立て</b>${esc(race.comment || "")}</p>
      <div class="tblwrap"><table><thead><tr><th class="l">選手</th><th>1着</th><th>3連対</th><th>全国勝率</th><th>枠別1着率</th><th>平均ST</th><th>モーター</th>${race.result ? "<th>着</th>" : ""}</tr></thead><tbody>${rows}</tbody></table></div>
      <h4>予想師ごとの買い目と理由</h4><div class="allp">${all}</div>
      <h4>3連単 確率上位10</h4><div class="picks">${top}</div></div>`);
  }

  // ---- ホーム ----
  function goRace(st, race, sid) { S.tab = "yoso"; if (sid) S.type = sid; S.stadium = st.code; S.liveOnly = false; S.open = new Set([`${st.code}-${race.rno}`]); location.hash = "yoso"; render(); window.scrollTo(0, 0); }
  function mini(st, r, note, sid) {
    const b = el(`<button class="mini"><span class="rno num">${r.rno}R</span><span class="mm"><b>${esc(st.name)}</b> <span class="num">${r.deadline}</span> ${leftLabel(r)}<br><span class="muted">${note}</span></span><span class="conf ${r.conf}">${r.conf}</span></button>`);
    b.addEventListener("click", () => goRace(st, r, sid)); return b;
  }
  function renderHome(main) {
    const day = S.todayDay, isToday = S.index.latest === todayJST();
    const races = allRaces(day), open = races.filter(([, r]) => isOpen(r)), done = races.filter(([, r]) => r.result);
    const next = open.slice().sort((a, b) => a[1].deadline.localeCompare(b[1].deadline))[0];
    const d = new Date(S.index.latest + "T00:00:00");
    main.appendChild(el(`<section class="hero"><div><div class="k">${d.getMonth() + 1}月${d.getDate()}日（${"日月火水木金土"[d.getDay()]}）${isToday ? "本日" : "最新"}の開催</div>
      <div class="big num">${day.stadiums.length}<small>場</small> ${races.length}<small>レース</small></div></div>
      <div class="heroR"><div class="k">${next ? "次の締切" : "結果確定"}</div><div class="v">${next ? `${esc(next[0].name)}${next[1].rno}R <span class="num">${next[1].deadline}</span>` : `<span class="num">${done.length}/${races.length}</span>R`}</div>${next ? leftLabel(next[1]) : ""}</div></section>`));

    // おすすめ予想師
    const rec = recommended(), b = rec.best;
    const sec = el(`<section class="card rec"><div class="eyebrow">本日のおすすめ予想師</div>
      <div class="recmain">${avatar(b.s.id, 64)}<div><h2>${esc(b.s.who)}</h2><div class="muted">${esc(b.s.name)}${b.s.name === b.s.label ? "" : `（${b.s.label}）`}・${esc(b.s.tagline)}</div></div></div>
      <div class="kpis"><div><div class="k">直近30日 回収率</div><div class="v num${b.r.roi >= 1 ? " good" : ""}">${b.r.bets ? pct(b.r.roi) : "-"}</div></div>
        <div><div class="k">的中率</div><div class="v num">${b.r.races ? pct(b.r.hit_rate, 1) : "-"}</div></div>
        <div><div class="k">本日の対象</div><div class="v num">${b.n}<small>R</small></div></div></div>
      <p class="why">${b.r.races >= 20 ? `直近30日（${yen(b.r.races)}レース購入）の回収率が、本日対象レースのある予想師の中で最も高いため選びました。` : "実績がまだ少ないため、検証期間の成績をもとに選びました。"}${b.r.roi < 1 ? "回収率は100%未満なので、少額で楽しむ前提でどうぞ。" : ""}</p>
      <div class="btns"><button class="btn" id="recGo">買い目を見る</button><button class="btn ghost" id="recPlan">この予想師で予算プラン</button></div>
      <div class="others">${rec.list.filter((x) => x.s.id !== b.s.id).map((x) => `<button class="oth" data-id="${x.s.id}">${avatar(x.s.id, 28)}<span><b>${esc(x.s.who)}</b><br><span class="muted num">${x.r.bets ? pct(x.r.roi) : "集計中"}・本日${x.n}R</span></span></button>`).join("")}</div></section>`);
    const toType = (id) => { S.type = id; store.set("type", id); S.tab = "yoso"; S.stadium = "all"; location.hash = "yoso"; render(); window.scrollTo(0, 0); };
    sec.querySelector("#recGo").addEventListener("click", () => toType(b.s.id));
    sec.querySelector("#recPlan").addEventListener("click", () => { S.planType = b.s.id; store.set("planType", b.s.id); location.hash = "yosan"; });
    sec.querySelectorAll(".oth").forEach((x) => x.addEventListener("click", () => toType(x.dataset.id)));
    main.appendChild(sec);

    // 注目レース
    const pool = open.length ? open : races;
    const pm = (r) => r.boats[r.fav - 1].win;
    const bestEV = (r) => { let m = null; for (const sid in r.picks) if (!strat(sid).live) for (const p of r.picks[sid]) if (p.p >= 0.03 && (!m || p.p * p.o > m.ev)) m = { ev: p.p * p.o, p, sid }; return m; };
    const groups = [
      ["堅いレース", "本命艇の1着確率が高い順", pool.slice().sort((a, c) => pm(c[1]) - pm(a[1])).slice(0, 3).map(([st, r]) => [st, r, `${r.fav}号艇 ${esc(r.boats[r.fav - 1].name)} ${pct(pm(r))}`, "sanpuku"])],
      ["波乱含みのレース", "本命艇の1着確率が低い順", pool.slice().sort((a, c) => pm(a[1]) - pm(c[1])).slice(0, 3).map(([st, r]) => [st, r, `本命でも${pct(pm(r))}。穴党向き`, "ana"])],
      ["期待値の高い買い目", "AI確率×推定オッズが大きい順（確率3%以上）", pool.map(([st, r]) => [st, r, bestEV(r)]).filter((x) => x[2]).sort((a, c) => c[2].ev - a[2].ev).slice(0, 3).map(([st, r, m]) => [st, r, `${m.p.c}　期待値${m.ev.toFixed(2)}（${esc(strat(m.sid).name)}）`, m.sid])]];
    const pick = el(`<section class="card"><h2>注目レース</h2><p class="sub">${open.length ? "これから発売のレースから" : "本日の全レースから"}</p></section>`);
    for (const [t, sub, items] of groups) { if (!items.length) continue; pick.appendChild(el(`<h3>${t}<small>${sub}</small></h3>`)); const w = el(`<div class="minis"></div>`); items.forEach((x) => w.appendChild(mini(...x))); pick.appendChild(w); }
    main.appendChild(pick);

    // 的中速報
    const hits = [];
    for (const [st, r] of done) for (const sid in r.result.hits) hits.push({ st, r, sid, h: r.result.hits[sid] });
    hits.sort((a, c) => c.h.pay - a.h.pay);
    const hs = el(`<section class="card"><h2>的中速報</h2><p class="sub">${done.length}レース確定・的中${hits.length}件（払戻の大きい順）</p></section>`);
    if (!hits.length) hs.appendChild(el(`<p class="muted" style="margin:0">${done.length ? "まだ的中がありません。" : "結果が出ると、ここに的中した予想が並びます。"}</p>`));
    else { const w = el(`<div class="hits"></div>`); hits.slice(0, 8).forEach((x) => { const bb = el(`<button class="hitrow">${avatar(x.sid, 26)}<span class="mm"><b>${esc(x.st.name)}${x.r.rno}R</b> ${esc(strat(x.sid).who)}<br>${ticket(x.h.combo, true, false)}</span><span class="pay num">${yen(x.h.pay)}円</span></button>`); bb.addEventListener("click", () => goRace(x.st, x.r, x.sid)); w.appendChild(bb); }); hs.appendChild(w); }
    main.appendChild(hs);

    main.appendChild(rankCard("30", true));
  }

  // ---- 予想 ----
  function typeBar(cur, on) {
    const types = el(`<div class="types"></div>`);
    for (const s of S.stats.strategies) {
      const b = el(`<button class="type" aria-pressed="${s.id === cur}">${avatar(s.id, 22)}<span>${esc(s.name)}<small>${s.label}</small></span></button>`);
      b.addEventListener("click", () => on(s.id)); types.appendChild(b);
    }
    return types;
  }
  function daySummary(day) {
    let races = 0, bets = 0, ret = 0, hits = 0;
    for (const [st, r] of allRaces(day)) {
      if (S.stadium !== "all" && st.code !== S.stadium) continue;
      if (!r.result || !(r.picks[S.type] || []).length) continue;
      const c = r.result.cost?.[S.type] ?? 0; if (!c) continue;
      races++; bets += c; const h = hitOf(r, S.type); if (h) { hits++; ret += h.pay; }
    }
    if (!races) return null;
    const roi = ret / (bets * 100), pl = ret - bets * 100;
    return el(`<section class="summary"><div><div class="k">購入</div><div class="v num">${races}R / ${bets}点</div></div>
      <div><div class="k">的中</div><div class="v num">${hits}R (${pct(hits / races)})</div></div>
      <div><div class="k">回収率</div><div class="v num${roi >= 1 ? " good" : ""}">${pct(roi)}</div></div>
      <div><div class="k">収支</div><div class="v num${pl >= 0 ? " good" : ""}">${pl >= 0 ? "+" : ""}${yen(pl)}円</div></div>
      <div class="note">各買い目100円で購入した場合の実績（結果確定分）</div></section>`);
  }
  function renderYoso(main) {
    const day = S.day, s = strat(S.type);
    main.appendChild(typeBar(S.type, (id) => { S.type = id; store.set("type", id); render(); }));
    const r30 = agg(S.type, periodFrom("30"));
    main.appendChild(el(`<p class="typedesc">${avatar(S.type, 30)}<span><b>${esc(s.who)}</b>：${esc(s.desc)}。${r30.bets ? `直近30日 的中率 <b class="num">${pct(r30.hit_rate, 1)}</b>・回収率 <b class="num">${pct(r30.roi, 1)}</b>` : "実績は集計中です"}${s.live ? "。締切の約1時間半前から1時間ごとにオッズを取り直します" : ""}</span></p>`));
    const sum = daySummary(day); if (sum) main.appendChild(sum);
    const anyOpen = allRaces(day).some(([, r]) => isOpen(r));
    if (anyOpen) {
      const t = el(`<label class="toggle"><input type="checkbox" id="liveOnly" ${S.liveOnly ? "checked" : ""}> 発売中のレースだけ表示</label>`);
      t.querySelector("input").addEventListener("change", (e) => { S.liveOnly = e.target.checked; store.set("liveOnly", S.liveOnly ? "1" : "0"); render(); });
      main.appendChild(t);
    }
    let list = allRaces(day).filter(([st, r]) => (S.stadium === "all" ? (r.picks[S.type] || []).length : st.code === S.stadium) && !(anyOpen && S.liveOnly && !isOpen(r)));
    if (S.stadium === "all") list.sort((a, b) => a[1].deadline.localeCompare(b[1].deadline));
    if (!list.length) main.appendChild(el(`<p class="empty">${s.live && !day.stadiums.some((x) => x.races.some((r) => r.odds_at)) ? "オッズの取得待ちです。発売が進むと買い目が表示されます。" : `条件に合う「${esc(s.name)}」のレースがありません`}</p>`));
    const frag = document.createDocumentFragment();
    for (const [st, r] of list) frag.appendChild(raceCard(st, r));
    main.appendChild(frag);
  }

  // ---- 予算プラン ----
  function buildPlan(day, sid, budget, perRace, onlyOpen) {
    const cands = [];
    for (const [st, r] of allRaces(day)) {
      const p = r.picks[sid] || []; if (!p.length || (onlyOpen && !isOpen(r))) continue;
      cands.push({ st, r, ev: p.reduce((a, x) => a + x.p * x.o, 0) / p.length });
    }
    cands.sort((a, b) => b.ev - a.ev);
    // 1レースに寄せすぎないよう、最大6レース程度に分散（1レースの上限は超えない）
    const base = Math.min(perRace, Math.max(400, Math.floor(budget / Math.min(6, Math.max(1, cands.length)) / 100) * 100));
    let left = budget; const plan = [];
    for (const c of cands) {
      const b = Math.floor(Math.min(base, left) / 100) * 100; if (b < 100) break;
      const tk = c.r.picks[sid].slice().sort((x, y) => (y.m ?? 1) - (x.m ?? 1) || y.p * y.o - x.p * x.o).slice(0, b / 100);  // 本線を優先
      const w = tk.map((x) => 1 / Math.max(x.o, 1)), ws = w.reduce((a, x) => a + x, 0);
      const stakes = tk.map((x, i) => Math.max(100, Math.round((b * w[i]) / ws / 100) * 100));
      let sum = stakes.reduce((a, x) => a + x, 0);
      while (sum > b) { const i = stakes.indexOf(Math.max(...stakes)); stakes[i] -= 100; sum -= 100; }
      left -= sum;
      plan.push({ ...c, bets: tk.map((x, i) => ({ ...x, stake: stakes[i] })), sum });
    }
    plan.sort((a, b) => a.r.deadline.localeCompare(b.r.deadline));
    return plan;
  }
  function renderYosan(main) {
    const day = S.day, rec = recommended().best.s.id, sid = S.planType === "auto" ? rec : S.planType, s = strat(sid);
    const anyOpen = allRaces(day).some(([, r]) => isOpen(r));
    const form = el(`<section class="card plan"><h2>予算プラン</h2><p class="sub">予算を入れると、おすすめのレース・買い目・金額を配分します。</p>
      <div class="fields"><label for="budget">本日の予算<span><input id="budget" type="number" inputmode="numeric" min="100" step="100" value="${S.budget}"> 円</span></label>
      <label for="perRace">1レースの上限<span><input id="perRace" type="number" inputmode="numeric" min="100" step="100" value="${S.perRace}"> 円</span></label>
      <label for="planType">予想師<span><select id="planType"><option value="auto">おまかせ（${esc(strat(rec).who)}）</option>${S.stats.strategies.map((x) => `<option value="${x.id}" ${S.planType === x.id ? "selected" : ""}>${esc(x.who)}・${esc(x.name)}</option>`).join("")}</select></span></label></div>
      <div class="quick">${[1000, 3000, 5000, 10000].map((v) => `<button class="chip" data-v="${v}">${yen(v)}円</button>`).join("")}</div></section>`);
    const upd = () => { S.budget = Math.max(100, +form.querySelector("#budget").value || 0); S.perRace = Math.max(100, +form.querySelector("#perRace").value || 0); S.planType = form.querySelector("#planType").value;
      store.set("budget", S.budget); store.set("perRace", S.perRace); store.set("planType", S.planType); render(true); };
    form.querySelectorAll("input,select").forEach((x) => x.addEventListener("change", upd));
    form.querySelectorAll(".quick .chip").forEach((x) => x.addEventListener("click", () => { form.querySelector("#budget").value = x.dataset.v; upd(); }));
    main.appendChild(form);

    const plan = buildPlan(day, sid, S.budget, S.perRace, anyOpen);
    if (!plan.length) { main.appendChild(el(`<p class="empty">${s.live ? "オッズ取得後に買い目が出ます。別の予想師を選ぶか、時間をおいて開いてください。" : "条件に合うレースがありません。予算か予想師を変えてみてください。"}</p>`)); return; }
    const total = plan.reduce((a, x) => a + x.sum, 0), nb = plan.reduce((a, x) => a + x.bets.length, 0);
    const exp = plan.reduce((a, x) => a + x.bets.reduce((q, t) => q + t.stake * t.p * t.o, 0), 0);
    const pAny = 1 - plan.reduce((a, x) => a * (1 - Math.min(0.99, x.bets.reduce((q, t) => q + t.p, 0))), 1);
    const settled = plan.filter((x) => x.r.result), back = settled.reduce((a, x) => { const h = hitOf(x.r, sid); const t = h && x.bets.find((q) => q.c === h.combo); return a + (t ? (t.stake / 100) * h.pay : 0); }, 0);
    const spent = settled.reduce((a, x) => a + x.sum, 0);
    main.appendChild(el(`<section class="summary"><div><div class="k">購入額</div><div class="v num">${yen(total)}円</div></div>
      <div><div class="k">レース / 点数</div><div class="v num">${plan.length}R / ${nb}点</div></div>
      <div><div class="k">1つ以上当たる確率</div><div class="v num">${pct(pAny)}</div></div>
      <div><div class="k">期待回収率</div><div class="v num${exp / total >= 1 ? " good" : ""}">${pct(exp / total, 1)}</div></div>
      ${settled.length ? `<div><div class="k">実際の結果（${settled.length}R確定）</div><div class="v num${back - spent >= 0 ? " good" : ""}">${yen(back)}円 / 収支${back - spent >= 0 ? "+" : ""}${yen(back - spent)}円</div></div>` : ""}
      <p class="why" style="flex-basis:100%">${avatar(sid, 18)}${esc(s.who)}の買い目のうち、期待値（AI確率×${s.live ? "実" : "推定"}オッズ）が高いレースから順に${anyOpen ? "発売中の" : ""}${plan.length}レースを選びました。同じレース内では、どれが当たっても払戻がほぼ同じになるよう、オッズの低い買い目に厚く配分しています。${exp / total < 1 ? "期待回収率は100%未満です。続けるほど減る計算なので、余裕資金の範囲で。" : "期待回収率は100%を超えていますが、推定値であり保証はありません。"}${total < S.budget - 99 ? `予算のうち${yen(S.budget - total)}円は、条件に合うレースが足りないため残しています。` : ""}</p></section>`));
    for (const x of plan) {
      const h = hitOf(x.r, sid), top = x.bets[0];
      const pay = Math.round(x.bets.reduce((a, t) => a + t.stake * t.o, 0) / x.bets.length / 100) * 100;
      const rows = x.bets.map((t) => `<div class="bet${h && h.combo === t.c ? " won" : ""}">${ticket(t, h && h.combo === t.c)}<span class="num stake">${yen(t.stake)}円</span></div>`).join("");
      const card = el(`<article class="race${h ? " hit" : ""}"><div class="head planhead">
        <div class="rno num">${x.r.rno}R<small>${x.r.deadline}</small></div>
        <div class="meta"><b>${esc(x.st.name)} ${esc(x.r.rname)}</b> ${leftLabel(x.r)}<br>計 <b class="num">${yen(x.sum)}円</b>・当たれば約<b class="num">${yen(pay)}円</b></div>
        <div class="conf ${x.r.conf}">${x.r.conf}</div>
        <div class="bets">${rows}</div>
        <p class="why">${avatar(sid, 18)}信頼度${x.r.conf}。本線${top.c}はAI確率${pct(top.p, 1)}・${s.live ? "実" : "推定"}${top.o.toFixed(1)}倍（期待値${(top.p * top.o).toFixed(2)}）。${esc((x.r.comment || "").split("。")[0])}。</p>
        ${x.r.result ? `<div class="res"><span>結果</span>${ticket(x.r.result.tri, false, false)}<span class="pay num">${yen(x.r.result.tri_pay)}円</span>${h ? `<span class="tag">的中</span>` : `<span class="muted">不的中</span>`}</div>` : ""}
      </div></article>`);
      main.appendChild(card);
    }
  }

  // ---- 成績 ----
  function rankCard(p, compact) {
    const rk = ranking(p), max = Math.max(1, ...rk.map((x) => x.r.roi));
    const names = { 7: "直近7日", 30: "直近30日", all: "全期間", live: "公開後" };
    const rows = rk.map((x, i) => `<div class="rk"><span class="pos num${i < 3 && x.r.bets ? " top" : ""}">${x.r.bets ? i + 1 : "-"}</span>${avatar(x.s.id, 30)}
      <span class="nm"><b>${esc(x.s.who)}</b><small>${esc(x.s.name)}${x.s.name === x.s.label ? "" : "・" + x.s.label}${x.r.bets ? `・的中${pct(x.r.hit_rate, 1)}・${yen(x.r.races)}R` : ""}</small>
      <span class="bar"><i style="width:${x.r.bets ? Math.min(100, (x.r.roi / max) * 100) : 0}%;background:${TONE[x.s.id]}"></i><em style="left:${Math.min(100, 100 / max)}%"></em></span></span>
      <span class="roi num${x.r.roi >= 1 ? " up" : ""}">${x.r.bets ? pct(x.r.roi, 1) : "集計中"}</span></div>`).join("");
    const sec = el(`<section class="card"><h2>回収率ランキング</h2><p class="sub">${names[p]}・各買い目100円で購入した場合。バーの縦線が100%</p>
      ${compact ? "" : `<div class="seg">${["7", "30", "all", "live"].map((k) => `<button aria-pressed="${k === p}" data-p="${k}">${names[k]}</button>`).join("")}</div>`}
      <div class="rks">${rows}</div>${compact ? `<div class="btns"><button class="btn ghost" id="toRank">成績をくわしく見る</button></div>` : ""}</section>`);
    sec.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => { S.period = b.dataset.p; store.set("period", S.period); render(true); }));
    const t = sec.querySelector("#toRank"); if (t) t.addEventListener("click", () => { location.hash = "seiseki"; });
    return sec;
  }
  function lineChart(p) {
    const d = S.stats.daily, from = periodFrom(p), idx = d.dates.map((x, i) => (x >= from ? i : -1)).filter((i) => i >= 0), labels = idx.map((i) => d.dates[i]);
    const series = S.stats.strategies.map((s) => { let c = 0, g = 0; const q = d.rows[s.id]; return { s, v: idx.map((i) => { c += q.bets[i] * 100; g += q.ret[i]; return c >= 20000 ? g / c : null; }) }; }).filter((x) => x.v.some((v) => v != null));
    if (labels.length < 2 || !series.length) return "";
    const W = 680, H = 230, L = 36, R = 8, T = 10, B = 22;
    let lo = 0.6, hi = 1.1; for (const s of series) for (const v of s.v) if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    lo = Math.max(0, Math.floor(lo * 10) / 10); hi = Math.min(2, Math.ceil(hi * 10) / 10);
    const n = labels.length, x = (i) => L + ((W - L - R) * i) / (n - 1), y = (v) => T + (H - T - B) * (1 - (Math.min(hi, Math.max(lo, v)) - lo) / (hi - lo));
    let g = ""; const stp = hi - lo > 0.8 ? 0.2 : 0.1;
    for (let v = lo; v <= hi + 1e-9; v += stp) g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)" stroke-width="${Math.abs(v - 1) < 1e-9 ? 1.8 : 0.6}"/><text x="${L - 4}" y="${y(v) + 3}" text-anchor="end">${Math.round(v * 100)}%</text>`;
    for (let i = 0; i < n; i += Math.max(1, Math.ceil(n / 6))) g += `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${labels[i].slice(5).replace("-", "/")}</text>`;
    const paths = series.map((s) => `<polyline fill="none" stroke="${TONE[s.s.id]}" stroke-width="2" stroke-linejoin="round" points="${s.v.map((v, i) => (v == null ? "" : `${x(i).toFixed(1)},${y(v).toFixed(1)}`)).join(" ")}"/>`).join("");
    return `<h3>累積回収率の推移</h3><svg class="chart" viewBox="0 0 ${W} ${H}" style="width:100%;height:auto" role="img" aria-label="累積回収率の推移">${g}${paths}</svg><div class="legend">${series.map((s) => `<span><i style="background:${TONE[s.s.id]}"></i>${esc(s.s.who)}</span>`).join("")}</div>`;
  }
  function renderSeiseki(main) {
    const st = S.stats, bt = st.backtest, m = st.model;
    const rc = rankCard(S.period); rc.insertAdjacentHTML("beforeend", lineChart(S.period)); main.appendChild(rc);
    const d = st.daily, last = d.dates.slice(-7).reverse();
    main.appendChild(el(`<section class="card"><h2>日別の回収率</h2><p class="sub">直近7日。赤は100%超え</p><div class="tblwrap"><table><thead><tr><th class="l">日付</th>${st.strategies.map((s) => `<th>${esc(s.name)}</th>`).join("")}</tr></thead><tbody>
      ${last.map((dt) => `<tr><td class="num">${dt.slice(5).replace("-", "/")}</td>${st.strategies.map((s) => { const r = agg(s.id, dt, dt); return `<td class="num roi${r.roi >= 1 ? " up" : ""}">${r.bets ? pct(r.roi) : "-"}</td>`; }).join("")}</tr>`).join("")}</tbody></table></div></section>`));
    const lg = bt.long;
    if (lg) main.appendChild(el(`<section class="card"><h2>長期検証</h2><p class="sub">${lg.from} 〜 ${lg.to} より前（${yen(lg.n_races)}レース）。各時点で「それより前のデータだけ」で学習したモデルの予想を、実際の結果と照合。買い目の設定はこの期間の成績で決めています。オッズ狙いは確定オッズを集めた ${lg.odds_from} 〜 ${lg.odds_to} のみ。</p>
      <div class="tblwrap"><table><thead><tr><th class="l">予想タイプ</th><th>的中率</th><th>回収率</th><th>平均配当</th><th>購入R</th></tr></thead><tbody>
      ${st.strategies.map((s) => { const r = lg.rows[s.id]; return r ? `<tr><td>${esc(s.name)}</td><td class="num">${pct(r.hit_rate, 1)}</td><td class="num roi${r.roi >= 1 ? " up" : ""}">${pct(r.roi, 1)}</td><td class="num">${yen(r.avg_pay)}円</td><td class="num">${yen(r.races)}</td></tr>` : ""; }).join("")}</tbody></table></div></section>`));
    main.appendChild(el(`<section class="card"><h2>ブラインド検証</h2><p class="sub">${bt.from} 〜 ${bt.to}（${yen(bt.n_races)}レース）。学習にも設定選びにも一切使っていない期間です。期間が短いので、当たりの少ないタイプほど数字が上下します。オッズ狙いは確定オッズでの検証で、実際は締切前のオッズで買うため下振れすることがあります。</p>
      <div class="tblwrap"><table><thead><tr><th class="l">予想タイプ</th><th>的中率</th><th>回収率</th><th>平均配当</th><th>購入R</th><th>点/R</th></tr></thead><tbody>
      ${st.strategies.map((s) => { const r = bt.rows[s.id]; return r ? `<tr><td>${esc(s.name)}</td><td class="num">${pct(r.hit_rate, 1)}</td><td class="num roi${r.roi >= 1 ? " up" : ""}">${pct(r.roi, 1)}</td><td class="num">${yen(r.avg_pay)}円</td><td class="num">${yen(r.races)}</td><td class="num">${(r.bets / r.races).toFixed(1)}</td></tr>` : ""; }).join("")}</tbody></table></div></section>`));
    main.appendChild(el(`<section class="card"><h2>AIの基礎精度</h2><p class="sub">同じブラインド検証期間での数値</p>
      <div class="tblwrap"><table><thead><tr><th class="l">指標</th><th>AI</th><th>比較</th></tr></thead><tbody>
      <tr><td>本命艇が1着</td><td class="num">${pct(m.win_acc, 1)}</td><td>1号艇固定 <span class="num">${pct(m.lane1_rate, 1)}</span></td></tr>
      <tr><td>3連単 1点目が的中</td><td class="num">${pct(m.tri_top1, 1)}</td><td>ランダム <span class="num">0.8%</span></td></tr>
      <tr><td>3連単 上位6点で的中</td><td class="num">${pct(m.tri_top6, 1)}</td><td>ランダム <span class="num">5.0%</span></td></tr>
      <tr><td>本命艇が3着以内</td><td class="num">${pct(m.fav_top3, 1)}</td><td></td></tr></tbody></table></div>
      <h3>信頼度ランク別（本命艇の1着率）</h3>
      <div class="tblwrap"><table><thead><tr><th class="l">ランク</th><th>レース割合</th><th>AIの予測</th><th>実際</th></tr></thead><tbody>
      ${m.conf.map((c) => `<tr><td><span class="conf ${c.rank}">${c.rank}</span></td><td class="num">${pct(c.share)}</td><td class="num">${pct(c.pred, 1)}</td><td class="num">${pct(c.actual, 1)}</td></tr>`).join("")}</tbody></table></div>
      <p class="sub" style="margin-top:8px">学習データ：${m.train_from} 〜 ${m.train_to} の ${yen(m.train_races)} レース</p></section>`));
  }

  // ---- 解説 ----
  function renderKaisetsu(main) {
    const m = S.stats.model;
    main.appendChild(el(`<section class="card"><h2>このアプリについて</h2>
      <p>全国24場の全レースを、独自のAIモデルが予想します。1時間ごとに、発売中レースのオッズと終了したレースの結果を取り込み、答え合わせをして成績に反映します。</p>
      <h3>${S.stats.strategies.length}人の予想師</h3>
      <div class="whos">${S.stats.strategies.map((s) => `<div class="allrow">${avatar(s.id, 36)}<div><b>${esc(s.who)}</b> <span class="muted">${esc(s.name)}・${s.label}</span><p class="why" style="margin:2px 0 0">${esc(s.desc)}。</p></div></div>`).join("")}</div>
      <h3>予想の仕組み</h3>
      <ul><li><b>データ</b>：公式の番組表と競走成績 約${Math.round(m.train_races / 10000)}万レース分。選手の枠別成績・平均スタートタイミング・直近の調子・当地相性、モーターの近況、場ごとの枠の有利不利を独自に集計。</li>
      <li><b>着順モデル</b>：6艇の着順の並びそのものを学習し、「誰が1着か」で2・3着が変わる展開も考慮して、3連単120通りの確率を計算。</li>
      <li><b>配当の推定</b>：過去の払戻金から「当たったらいくら付くか」を推定。確率×配当＝期待値で買い目を絞ります。</li>
      <li><b>オッズ狙い</b>：締切の約1時間半前から実際のオッズを取得し、「AIの確率のわりにオッズが高い」買い目を選びます。過去5か月の確定オッズで検証して基準を決めました。</li>
      <li><b>買い目の基準</b>：約25万レースぶんの検証で、年ごとに安定して回収率が高かった設定を採用。期待値の低いレースは見送るので、買い目の出ないレースが多くなります。</li></ul>
      <h3>更新のタイミング</h3>
      <p>毎時おおむね7分ごろに更新します（混雑で数分〜数十分遅れることがあります）。オッズは取得時点のもので、締切までに変わります。</p>
      <h3>注意</h3>
      <div class="warn">予想は的中や利益を保証するものではありません。舟券は控除率が約25%あり、長期的に回収率100%を超えるのは簡単ではありません。成績タブの数字を確認のうえ、余裕資金の範囲でお楽しみください。舟券の購入は20歳から。</div>
      <p class="sub" style="margin-top:10px">モデル更新日 ${esc(S.stats.updated)} ・ データ出典：BOAT RACE オフィシャルウェブサイト</p></section>`));
  }

  // ---- 共通 ----
  function renderHeader() {
    const dates = $("#dates"), stads = $("#stadiums");
    dates.innerHTML = ""; stads.innerHTML = "";
    dates.hidden = !(S.tab === "yoso" || S.tab === "yosan"); stads.hidden = S.tab !== "yoso";
    if (dates.hidden) return;
    const wd = "日月火水木金土";
    for (const d of S.index.dates.slice(0, 31)) {
      const dt = new Date(d + "T00:00:00");
      const b = el(`<button class="chip" aria-pressed="${d === S.date}">${dt.getMonth() + 1}/${dt.getDate()}<span class="sub">${wd[dt.getDay()]}${d === S.index.latest ? "・最新" : ""}</span></button>`);
      b.addEventListener("click", async () => { S.date = d; S.day = await loadDay(d); S.stadium = "all"; S.open.clear(); render(); window.scrollTo(0, 0); });
      dates.appendChild(b);
    }
    if (stads.hidden || !S.day) return;
    const mk = (code, name) => { const b = el(`<button class="chip" aria-pressed="${code === S.stadium}">${esc(name)}</button>`); b.addEventListener("click", () => { S.stadium = code; S.open.clear(); render(); window.scrollTo(0, 0); }); stads.appendChild(b); };
    mk("all", "全場おすすめ");
    for (const st of S.day.stadiums) mk(st.code, st.name);
  }
  function render(keepScroll) {
    const y = window.scrollY;
    renderHeader();
    document.querySelectorAll("nav.tabs button").forEach((b) => b.setAttribute("aria-current", b.dataset.tab === S.tab ? "page" : "false"));
    const main = $("#main"); main.innerHTML = "";
    ({ home: renderHome, yoso: renderYoso, yosan: renderYosan, seiseki: renderSeiseki, kaisetsu: renderKaisetsu })[S.tab](main);
    if (keepScroll) window.scrollTo(0, y);
  }
  function route() { const h = location.hash.replace("#", ""); const t = TABS.includes(h) ? h : "home"; if (t !== S.tab) { S.tab = t; render(); window.scrollTo(0, 0); } }
  async function refresh() { // 開いたままでも新しいデータを取り込む
    try {
      const ix = await getJSON("data/index.json");
      if (ix.generated_at === S.index.generated_at) return;
      S.index = ix; S.cache = {}; S.stats = await getJSON("data/stats.json");
      S.todayDay = await loadDay(ix.latest); if (!ix.dates.includes(S.date)) S.date = ix.latest; S.day = await loadDay(S.date);
      $("#updated").textContent = `更新 ${ix.generated_at}`; render(true);
    } catch {}
  }
  async function start() {
    document.querySelectorAll("nav.tabs button").forEach((b) => b.addEventListener("click", () => { if (location.hash.replace("#", "") === b.dataset.tab) return; location.hash = b.dataset.tab; }));
    try {
      [S.index, S.stats] = await Promise.all([getJSON("data/index.json"), getJSON("data/stats.json")]);
      if (!strat(S.type)) S.type = "balance";
      if (S.planType !== "auto" && !strat(S.planType)) S.planType = "auto";
      S.date = S.index.latest; S.day = S.todayDay = await loadDay(S.date);
      $("#updated").textContent = `更新 ${S.index.generated_at}`;
    } catch (e) { $("#main").innerHTML = `<p class="empty">データの読み込みに失敗しました。通信環境を確認して再読み込みしてください。</p>`; return; }
    window.addEventListener("hashchange", route);
    const h = location.hash.replace("#", ""); S.tab = TABS.includes(h) ? h : "home"; render();
    setInterval(() => { if (!document.hidden) { refresh(); if (S.tab === "home") render(true); } }, 5 * 60000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  }
  start();
  if ("serviceWorker" in navigator && location.protocol === "https:" && !/claude/.test(location.hostname)) navigator.serviceWorker.register("sw.js").catch(() => {});
})();
