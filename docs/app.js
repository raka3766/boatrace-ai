(() => {
  const $ = (s) => document.querySelector(s);
  const el = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstChild; };
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const yen = (n) => Math.round(n).toLocaleString("ja-JP");
  const pct = (x, d = 0) => (x * 100).toFixed(d) + "%";
  const store = { get(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } }, set(k, v) { try { localStorage.setItem(k, v); } catch {} } };

  const S = { tab: "yoso", index: null, stats: null, date: null, day: null, stadium: "all", type: store.get("type", "balance"), open: new Set(), cache: {} };
  const TABS = { yoso: "予想", seiseki: "成績", kaisetsu: "解説" };
  const COLORS = ["#0b84d8", "#d3302a", "#1c9a4b", "#a06a00", "#8a4fd3", "#e0732a", "#5a6a7b", "#d14a9c"];

  async function getJSON(p) { const r = await fetch(p, { cache: "no-cache" }); if (!r.ok) throw new Error(p); return r.json(); }
  async function loadDay(d) { if (!S.cache[d]) S.cache[d] = await getJSON(`data/pred/${d}.json`); return S.cache[d]; }

  const ln = (n) => `<span class="ln b${n}">${n}</span>`;
  function ticket(c, won) {
    const sep = c.includes("=") ? "=" : "-";
    return `<span class="tk${won ? " won" : ""}">${c.split(sep).map(ln).join(`<i>${sep}</i>`)}</span>`;
  }
  const strat = (id) => S.stats.strategies.find((s) => s.id === id);
  function hitOf(race, sid) { const h = race.result && race.result.hits; return h && h[sid] ? h[sid] : null; }

  function picksHTML(race, sid) {
    const p = race.picks[sid];
    if (!p || !p.length) return `<span class="nopick">このタイプでは見送り</span>`;
    const h = hitOf(race, sid);
    return p.map((c) => ticket(c, h && h.combo === c)).join("");
  }

  function raceCard(st, race) {
    const key = `${st.code}-${race.rno}`;
    const s = strat(S.type);
    const h = hitOf(race, S.type);
    const bars = race.boats.map((b) => `<span class="b${b.lane}" style="flex:${Math.max(b.win, 0.012)}" title="${b.lane}号艇 ${pct(b.win)}">${b.win >= 0.07 ? Math.round(b.win * 100) : ""}</span>`).join("");
    let res = "";
    if (race.result) {
      const r = race.result;
      res = `<div class="res"><span>結果</span>${ticket(r.tri)}<span class="pay num">${yen(r.tri_pay)}円</span>` +
        (h ? `<span class="tag">的中 払戻${yen(h.pay)}円</span>` : (race.picks[S.type] || []).length ? `<span style="color:var(--muted)">不的中</span>` : "") + `</div>`;
    }
    const open = S.open.has(key);
    const node = el(`<article class="race${h ? " hit" : ""}">
      <button class="head" aria-expanded="${open}">
        <div class="rno num">${race.rno}R<small>${esc(race.deadline)}</small></div>
        <div class="meta"><b>${S.stadium === "all" ? esc(st.name) + " " : ""}${esc(race.rname)}</b><br>本命 ${ln(race.fav)} ${pct(race.boats[race.fav - 1].win)} ・ ${esc(race.boats[race.fav - 1].name)}</div>
        <div class="conf ${race.conf}" title="AI信頼度">${race.conf}</div>
        <div class="bars" aria-label="1着確率">${bars}</div>
        <div class="picks"><span class="lbl">${s.label}</span>${picksHTML(race, S.type)}</div>
        ${res}
      </button></article>`);
    if (open) node.appendChild(detail(race));
    node.querySelector(".head").addEventListener("click", () => { open ? S.open.delete(key) : S.open.add(key); render(); });
    return node;
  }

  function detail(race) {
    const rows = race.boats.map((b) => `<tr><td>${ln(b.lane)} ${esc(b.name)} <span style="color:var(--muted)">${b.cls}</span></td>
      <td class="num">${pct(b.win)}</td><td class="num">${pct(b.top2)}</td><td class="num">${pct(b.top3)}</td>
      <td class="num">${b.nat.toFixed(2)}</td><td class="num">${b.motor.toFixed(1)}</td>${race.result ? `<td class="num">${b.place || "-"}</td>` : ""}</tr>`).join("");
    const all = S.stats.strategies.map((s) => `<span>${s.icon} ${s.name}</span><div class="picks">${picksHTML(race, s.id)}</div>`).join("");
    const top = race.top.map((t) => `<span class="tk">${t.c.split("-").map(ln).join("<i>-</i>")}<i class="num" style="font-size:12px;margin-left:3px">${pct(t.p, 1)}</i></span>`).join("");
    return el(`<div class="detail">
      <div class="tblwrap"><table><thead><tr><th class="l">選手</th><th>1着</th><th>2連対</th><th>3連対</th><th>全国勝率</th><th>モーター2率</th>${race.result ? "<th>着</th>" : ""}</tr></thead><tbody>${rows}</tbody></table></div>
      <h4>全タイプの買い目</h4><div class="allp">${all}</div>
      <h4>3連単 確率上位</h4><div class="picks">${top}</div></div>`);
  }

  function daySummary(day) {
    let races = 0, bets = 0, ret = 0, hits = 0, done = 0;
    for (const st of day.stadiums) for (const r of st.races) {
      if (S.stadium !== "all" && st.code !== S.stadium) continue;
      const p = r.picks[S.type] || [];
      if (!p.length || !r.result) continue;
      done++; races++; bets += r.result.cost?.[S.type] ?? p.length; const h = hitOf(r, S.type); if (h) { hits++; ret += h.pay; }
    }
    if (!done) return null;
    const roi = ret / (bets * 100);
    return el(`<section class="summary"><div><div class="k">購入</div><div class="v num">${races}R / ${bets}点</div></div>
      <div><div class="k">的中</div><div class="v num">${hits}R (${pct(hits / races)})</div></div>
      <div><div class="k">回収率</div><div class="v num${roi >= 1 ? " good" : ""}">${pct(roi)}</div></div>
      <div><div class="k">収支</div><div class="v num${ret - bets * 100 >= 0 ? " good" : ""}">${ret - bets * 100 >= 0 ? "+" : ""}${yen(ret - bets * 100)}円</div></div>
      <div class="note">各買い目100円で購入した場合の実績（結果確定分）</div></section>`);
  }

  function renderYoso(main) {
    const day = S.day;
    if (!day) { main.appendChild(el(`<p class="empty">データを読み込めませんでした</p>`)); return; }
    const types = el(`<div class="types"></div>`);
    for (const s of S.stats.strategies) {
      const b = el(`<button class="type" aria-pressed="${s.id === S.type}">${s.icon} ${esc(s.name)}<small>${s.label}</small></button>`);
      b.addEventListener("click", () => { S.type = s.id; store.set("type", s.id); render(); });
      types.appendChild(b);
    }
    main.appendChild(types);
    const s = strat(S.type), bt = S.stats.backtest.rows[S.type];
    main.appendChild(el(`<p class="typedesc"><b>${esc(s.name)}</b>：${esc(s.desc)}。検証期間の的中率 <b class="num">${pct(bt.hit_rate, 1)}</b>・回収率 <b class="num">${pct(bt.roi, 1)}</b></p>`));
    const sum = daySummary(day);
    if (sum) main.appendChild(sum);
    let list = [];
    for (const st of day.stadiums) {
      if (S.stadium !== "all" && st.code !== S.stadium) continue;
      for (const r of st.races) if (S.stadium !== "all" || (r.picks[S.type] || []).length) list.push([st, r]);
    }
    if (S.stadium === "all") list.sort((a, b) => a[1].deadline.localeCompare(b[1].deadline));
    if (!list.length) main.appendChild(el(`<p class="empty">この日は「${esc(s.name)}」の対象レースがありません</p>`));
    const frag = document.createDocumentFragment();
    for (const [st, r] of list) frag.appendChild(raceCard(st, r));
    main.appendChild(frag);
  }

  function lineChart(series, labels) {
    const W = 680, H = 220, L = 34, R = 8, T = 10, B = 22;
    let lo = 0.5, hi = 1.2;
    for (const s of series) for (const v of s.v) { if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }
    lo = Math.floor(lo * 10) / 10; hi = Math.ceil(hi * 10) / 10;
    const n = labels.length, x = (i) => L + (W - L - R) * (n > 1 ? i / (n - 1) : 0), y = (v) => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
    let g = "";
    for (let v = lo; v <= hi + 1e-9; v += (hi - lo) > 1 ? 0.2 : 0.1) g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)" stroke-width="${Math.abs(v - 1) < 1e-9 ? 1.6 : 0.6}"/><text x="${L - 4}" y="${y(v) + 3}" text-anchor="end">${Math.round(v * 100)}%</text>`;
    const step = Math.max(1, Math.ceil(n / 6));
    for (let i = 0; i < n; i += step) g += `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${labels[i].slice(5)}</text>`;
    const paths = series.map((s, k) => `<polyline fill="none" stroke="${COLORS[k % COLORS.length]}" stroke-width="1.8" points="${s.v.map((v, i) => v == null ? "" : `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ")}"/>`).join("");
    const leg = series.map((s, k) => `<span><i style="background:${COLORS[k % COLORS.length]}"></i>${esc(s.name)}</span>`).join("");
    return `<svg class="chart" viewBox="0 0 ${W} ${H}" style="width:100%;height:auto" role="img" aria-label="累積回収率の推移">${g}${paths}</svg><div class="legend">${leg}</div>`;
  }

  function perfTable(rows) {
    return `<div class="tblwrap"><table><thead><tr><th class="l">タイプ</th><th>的中率</th><th>回収率</th><th>平均配当</th><th>購入R</th><th>点/R</th></tr></thead><tbody>` +
      S.stats.strategies.map((s) => { const r = rows[s.id]; const nm = `<td>${s.icon} ${esc(s.name)}<br><span style="color:var(--muted);font-size:11px">${s.label}</span></td>`;
        if (!r || !r.races) return `<tr>${nm}<td colspan="5" style="text-align:center;color:var(--muted)">実績なし</td></tr>`;
        return `<tr>${nm}<td class="num">${pct(r.hit_rate, 1)}</td><td class="num roi${r.roi >= 1 ? " up" : ""}">${pct(r.roi, 1)}</td><td class="num">${yen(r.avg_pay)}円</td><td class="num">${yen(r.races)}</td><td class="num">${(r.bets / r.races).toFixed(1)}</td></tr>`; }).join("") + `</tbody></table></div>`;
  }

  function renderSeiseki(main) {
    const st = S.stats, bt = st.backtest, lv = st.live;
    if (lv && lv.days) {
      main.appendChild(el(`<section class="card"><h2>公開後の実績</h2><p class="sub">${lv.from} 〜 ${lv.to}（${lv.days}日・${yen(lv.n_races)}レース）。レース前に公開した予想を、翌日の結果で自動採点しています。</p>${perfTable(lv.rows)}</section>`));
    }
    main.appendChild(el(`<section class="card"><h2>ブラインド検証</h2><p class="sub">${bt.from} 〜 ${bt.to}（${yen(bt.n_races)}レース）。この期間の結果を一切学習に使っていないモデルで予想し、あとから実際の結果・払戻金と照合しました。各買い目100円で計算。</p>${perfTable(bt.rows)}
      <h3>累積回収率の推移</h3>${lineChart(bt.curve.series, bt.curve.dates)}</section>`));
    const m = st.model;
    main.appendChild(el(`<section class="card"><h2>AIの基礎精度</h2><p class="sub">同じブラインド検証期間での数値</p>
      <div class="tblwrap"><table><thead><tr><th class="l">指標</th><th>AI</th><th>比較</th></tr></thead><tbody>
      <tr><td>1着的中率（本命艇が1着）</td><td class="num">${pct(m.win_acc, 1)}</td><td>1号艇固定 <span class="num">${pct(m.lane1_rate, 1)}</span></td></tr>
      <tr><td>3連単 1点目の的中率</td><td class="num">${pct(m.tri_top1, 1)}</td><td>ランダム <span class="num">0.8%</span></td></tr>
      <tr><td>3連単 上位6点の的中率</td><td class="num">${pct(m.tri_top6, 1)}</td><td>ランダム <span class="num">5.0%</span></td></tr>
      <tr><td>本命艇の3着内率</td><td class="num">${pct(m.fav_top3, 1)}</td><td></td></tr></tbody></table></div>
      <h3>信頼度ランク別（本命艇の1着率）</h3>
      <div class="tblwrap"><table><thead><tr><th class="l">ランク</th><th>レース割合</th><th>AIの予測</th><th>実際</th></tr></thead><tbody>
      ${m.conf.map((c) => `<tr><td><span class="conf ${c.rank}">${c.rank}</span></td><td class="num">${pct(c.share)}</td><td class="num">${pct(c.pred, 1)}</td><td class="num">${pct(c.actual, 1)}</td></tr>`).join("")}</tbody></table></div>
      <p class="sub" style="margin-top:8px">学習データ：${m.train_from} 〜 ${m.train_to} の ${yen(m.train_races)} レース</p></section>`));
  }

  function renderKaisetsu(main) {
    const m = S.stats.model;
    main.appendChild(el(`<section class="card"><h2>このアプリについて</h2>
      <p>全国24場の全レースを、独自のAIモデルが毎朝予想します。番組表が公開された時点の情報だけで予想し、結果が出たら自動で答え合わせをして成績に反映します。</p>
      <h3>予想の仕組み</h3>
      <ul><li><b>データ</b>：公式の番組表と競走成績 約${Math.round(m.train_races / 10000)}万レース分。選手の枠別成績・平均スタートタイミング・直近の調子・当地相性、モーターの近況、場ごとの枠の有利不利などを過去の結果から独自に集計しています。</li>
      <li><b>モデル</b>：6艇の着順の並びそのものを学習する勾配ブースティング（Plackett-Luce型）。さらに「誰が1着か」によって2・3着の出やすさが変わる展開（まくられた内側の艇は沈みやすい等）を枠番どうしの補正として学習し、3連単120通りすべての確率を計算します。</li>
      <li><b>買い目</b>：その確率から、タイプごとのルールで買い目を選びます。ルールは検証期間より前のデータだけで決めています。</li></ul>
      <h3>信頼度ランク</h3>
      <p>S・A・B・C は本命艇が1着になる確率の高さです。Sほど堅く、Cほど波乱含みです。</p>
      <h3>注意</h3>
      <div class="warn">予想は的中や利益を保証するものではありません。舟券は控除率が約25%あり、長期的に回収率100%を超えるのは簡単ではありません。成績タブの数字を確認のうえ、余裕資金の範囲でお楽しみください。舟券の購入は20歳から。オッズは反映していないため、購入前に公式サイトでご確認ください。</div>
      <p class="sub" style="margin-top:10px">モデル更新日 ${esc(S.stats.updated)} ・ データ出典：BOAT RACE オフィシャルウェブサイト</p></section>`));
  }

  function renderHeader() {
    const dates = $("#dates"), stads = $("#stadiums");
    dates.innerHTML = ""; stads.innerHTML = "";
    const show = S.tab === "yoso";
    dates.hidden = stads.hidden = !show;
    if (!show) return;
    const wd = "日月火水木金土";
    for (const d of S.index.dates.slice(0, 14)) {
      const dt = new Date(d + "T00:00:00");
      const b = el(`<button class="chip" aria-pressed="${d === S.date}">${dt.getMonth() + 1}/${dt.getDate()}<span class="sub">${wd[dt.getDay()]}${d === S.index.latest ? "・最新" : ""}</span></button>`);
      b.addEventListener("click", async () => { S.date = d; S.day = await loadDay(d); S.stadium = "all"; S.open.clear(); render(); window.scrollTo(0, 0); });
      dates.appendChild(b);
    }
    if (!S.day) return;
    const mk = (code, name) => { const b = el(`<button class="chip" aria-pressed="${code === S.stadium}">${esc(name)}</button>`); b.addEventListener("click", () => { S.stadium = code; S.open.clear(); render(); window.scrollTo(0, 0); }); stads.appendChild(b); };
    mk("all", "全場おすすめ");
    for (const st of S.day.stadiums) mk(st.code, st.name);
  }

  function render() {
    renderHeader();
    document.querySelectorAll("nav.tabs button").forEach((b) => b.setAttribute("aria-current", b.dataset.tab === S.tab ? "page" : "false"));
    const main = $("#main"); main.innerHTML = "";
    ({ yoso: renderYoso, seiseki: renderSeiseki, kaisetsu: renderKaisetsu })[S.tab](main);
  }

  function route() { const h = location.hash.replace("#", ""); S.tab = TABS[h] ? h : "yoso"; render(); window.scrollTo(0, 0); }

  async function start() {
    document.querySelectorAll("nav.tabs button").forEach((b) => b.addEventListener("click", () => { location.hash = b.dataset.tab; if (S.tab !== b.dataset.tab) { S.tab = b.dataset.tab; render(); } }));
    try {
      [S.index, S.stats] = await Promise.all([getJSON("data/index.json"), getJSON("data/stats.json")]);
      if (!strat(S.type)) S.type = S.stats.strategies[0].id;
      S.date = S.index.latest;
      S.day = await loadDay(S.date);
      $("#updated").textContent = `更新 ${S.index.generated_at}`;
    } catch (e) { $("#main").innerHTML = `<p class="empty">データの読み込みに失敗しました。通信環境を確認して再読み込みしてください。</p>`; return; }
    window.addEventListener("hashchange", route);
    route();
  }
  start();
  if ("serviceWorker" in navigator && location.protocol === "https:" && !/claude/.test(location.hostname)) navigator.serviceWorker.register("sw.js").catch(() => {});
})();
