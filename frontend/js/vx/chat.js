/* vx/chat.js — «Чат» on a stream clip: «Стрічка» (rows running up) and «Репліки» (white cards).
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K.
 * The server lays the words out (chat_plate.layout); this draws them on the phone as the render does.
 * Twins of chat_plate.py: place(), schedule(), pop(), stripRows() and the sizes below. */
window.VxParts = window.VxParts || {};
VxParts.chat = (K) => {
  const { ctx, st, $, escapeText, save, curSp, lookPos, fmtT } = K;
  const OW = 1080, OH = 1920;
  const STRIP = { size: 44, row: 74, x: 40, rows: 4, padTop: 60, pad: 36 };
  const CARD = { nick: 34, text: 50, row: 58, ava: 98, pad: 28, gap: 26, r: 46, tail: 8, x: 44, between: 24 };
  const REPLY_SEC = 3.5, REPLY_GAP = 1, POP_SEC = 0.25, OUT_SEC = 0.15;
  const F = { nick: '900 SZpx "VX Rubik Black"', bold: '700 SZpx "VX Rubik"', text: '500 SZpx "VXL rubik"' };
  const font = (kind, size) => F[kind].replace("SZ", size);
  const chat = () => (st.opts && st.opts.chat) || null;
  // what the server said about this clip's chat, by clip and its bounds
  let data = null, dataKey = "", busy = "", error = "", linkOpen = false, planMemo = null, show = false;
  const pics = {};

  // ─── Where and when ───
  const areaH = (mode) => (mode === "strip" ? STRIP.padTop + STRIP.rows * STRIP.row + STRIP.pad : 2 * 160 + CARD.row + CARD.between);
  function place(mode, sp, cap, hook, y) {
    const h = areaH(mode);
    if (y != null) return Math.trunc(Math.max(0, Math.min(OH - h, (OH * y) / 100)));
    const at = (role) => { const p = (sp.parts || []).find((q) => q.role === role); return p ? p.dst : null; };
    const game = at("game") || [0, 0, OW, OH], cam = at("cam");
    const taken = [cap, hook].filter((v) => v != null).map((v) => [(OH * v) / 100 - 95, (OH * v) / 100 + 95]);
    if (cam) taken.push([cam[1], cam[1] + cam[3]]);
    const lo = 40, hi = Math.trunc(OH * 0.88) - h;
    const want = Math.trunc(Math.max(lo, Math.min(hi, mode === "strip" ? Math.min(game[1] + game[3], Math.trunc(OH * 0.78)) - h : game[1] + 30)));
    const top = mode === "strip" ? STRIP.padTop : 0;
    for (let step = 0; step < 100; step++) {
      for (const p of mode === "strip" ? [want - 20 * step, want + 20 * step] : [want + 20 * step, want - 20 * step]) {
        if (p >= lo && p <= hi && taken.every(([a, b]) => p + h <= a || p + top >= b)) return p;
      }
    }
    return want;
  }
  function schedule(items, duration) {
    const out = [];
    for (const it of [...items].sort((a, b) => a.at - b.at)) {
      const at = Math.max(0, it.at, out.length ? out[out.length - 1].at + REPLY_GAP : 0);
      if (at > duration - 0.5) break;
      out.push({ ...it, at, end: Math.min(duration, at + REPLY_SEC), side: out.length % 2 });
    }
    for (let k = 0; k + 2 < out.length; k++) out[k].end = Math.min(out[k].end, out[k + 2].at);
    out.forEach((r, k) => { r.y = r.side ? Math.max(...[out[k - 1], out[k + 1]].filter(Boolean).map((o) => o.reply.h)) + CARD.between : 0; });
    return out;
  }
  function pop(r, t) {
    if (t < r.at - 1e-6 || t >= r.end - 1e-6) return [1, 0];
    const p = 1 - (1 - Math.min(1, (t - r.at) / POP_SEC)) ** 3;
    return [0.8 + 0.2 * p, Math.min(p, Math.max(0, Math.min(1, (r.end - t) / OUT_SEC)))];
  }
  function stripRows(items, t) {
    const out = [];
    let row = STRIP.rows;
    for (let i = items.length - 1; i >= 0; i--) {
      if (items[i].at > t + 1e-6) continue;
      row -= items[i].strip.lines.length;
      if (row < 0) break;
      out.push([row, items[i]]);
    }
    return out;
  }

  // ─── Drawing ───
  const pic = (key) => {
    if (!pics[key]) { pics[key] = new Image(); pics[key].src = `/emoji/${key}.png`; }
    return pics[key].complete && pics[key].naturalWidth ? pics[key] : null;
  };
  function runs(g, x, base, list, size) {
    for (const r of list) {
      if (r.s != null) { g.fillText(r.s, x + r.x, base); continue; }
      const im = pic(r.e);
      if (im) { const sh = g.shadowColor; g.shadowColor = "transparent"; g.drawImage(im, x + r.x, base - size * 0.86, size, size); g.shadowColor = sh; }
    }
  }
  function drawStrip(g, items, t, y, k) {
    const rows = stripRows(items, t);
    if (!rows.length) return;
    const h = areaH("strip");
    const shade = g.createLinearGradient(0, y, 0, y + h);
    shade.addColorStop(0, "rgba(0,0,0,0)"); shade.addColorStop(0.5, "rgba(0,0,0,.62)"); shade.addColorStop(1 - STRIP.pad / h, "rgba(0,0,0,.62)"); shade.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = shade;
    g.fillRect(0, y, OW, h);
    g.shadowColor = "rgba(0,0,0,.9)"; g.shadowBlur = 6 * k; g.shadowOffsetY = 2 * k;
    for (const [row, it] of rows) {
      const base = y + STRIP.padTop + row * STRIP.row + 52;
      g.font = font("nick", STRIP.size); g.fillStyle = `#${it.strip.color}`;
      g.fillText(it.strip.nick, STRIP.x, base);
      g.font = font("text", STRIP.size); g.fillStyle = "#fff";
      it.strip.lines.forEach((l, n) => runs(g, STRIP.x, base + n * STRIP.row, l, STRIP.size));
    }
  }
  function drawCard(g, r, t, y0, k) {
    const [size, alpha] = pop(r, t);
    if (alpha <= 0) return;
    const c = CARD, { w, h, nick, color, letter, lines } = r.reply;
    const x = r.side ? OW - c.x - w : c.x, y = y0 + r.y;
    g.save();
    g.globalAlpha = alpha;
    // grows out of the corner it speaks with
    const ox = r.side ? x + w : x, oy = y + h;
    g.translate(ox, oy); g.scale(size, size); g.translate(-ox, -oy);
    g.shadowColor = "rgba(0,0,0,.35)"; g.shadowBlur = 16 * k; g.shadowOffsetY = 6 * k;
    g.fillStyle = "#fff";
    g.beginPath(); g.roundRect(x, y, w, h, r.side ? [c.r, c.r, c.tail, c.r] : [c.r, c.r, c.r, c.tail]); g.fill();
    g.shadowColor = "transparent";
    const ax = x + c.pad, ay = y + (h - c.ava) / 2;
    g.fillStyle = `#${color}`; g.beginPath(); g.arc(ax + c.ava / 2, ay + c.ava / 2, c.ava / 2, 0, 2 * Math.PI); g.fill();
    g.textAlign = "center"; g.font = font("nick", 42); g.fillStyle = "#fff"; g.fillText(letter, ax + c.ava / 2, ay + c.ava / 2 + 15);
    g.textAlign = "left";
    const tx = ax + c.ava + c.gap;
    g.font = font("text", c.nick); g.fillStyle = "#6B6B6B"; g.fillText(nick, tx, y + 58);
    g.font = font("bold", c.text); g.fillStyle = "#141414";
    lines.forEach((l, n) => runs(g, tx, y + 118 + n * c.row, l, c.text));
    g.restore();
  }

  const picksOf = () => (chat() && chat().picks) || (data ? data.picks : []);
  function clipKey() { const c = ctx.clip(); return c ? JSON.stringify([ctx.pid(), c.clip_index, c.start_sec, c.end_sec, Editor.cutsOf(c)]) : ""; }
  /** The chat on the phone at clip time t (vertical.js paintFrame calls it over the stream layout). */
  function drawChat(g, W, t) {
    const o = chat(), sp = curSp();
    if (!o || !data || !sp || !data.messages.length || dataKey !== clipKey()) return;
    const c = ctx.clip(), [cap, hook] = lookPos(st.opts);
    const y = place(o.mode, sp, st.opts.style === "none" ? null : cap, st.opts.hook ? hook : null, o.y);
    const now = Editor.playPos(c, t), len = Editor.playLen(c), k = W / OW;
    g.save();
    g.scale(k, k);
    g.textBaseline = "alphabetic";
    if (o.mode === "strip") drawStrip(g, data.messages.filter((m) => m.thin), now, y, k);
    else {
      const key = JSON.stringify([picksOf(), len, dataKey]);
      if (!planMemo || planMemo.key !== key || planMemo.data !== data) {
        const on = new Set(picksOf());
        planMemo = { key, data, plan: schedule(data.messages.filter((m) => m.t >= 0 && on.has(m.id)), len) };
      }
      planMemo.plan.forEach((r) => drawCard(g, r, now, y, k));
    }
    g.restore();
  }

  // ─── The card in «Кадр» ───
  const url = () => { const c = ctx.clip(); return `/api/projects/${ctx.pid()}/clips/${c.clip_index}/stream-chat`; };
  const words = (n, one, few, many) => { const a = n % 10, b = n % 100; return a === 1 && b !== 11 ? one : a >= 2 && a <= 4 && (b < 12 || b > 14) ? few : many; };

  /** Asks for the messages of this clip (once; again when its bounds or cuts change). */
  async function load() {
    const key = clipKey();
    if (!chat() || st.opts.frame !== "stream" || !key || dataKey === key || busy === key) return;
    busy = key; error = ""; data = null;
    paint();
    try {
      const d = await ctx.api(url());
      if (busy !== key) return;
      data = d; dataKey = key; busy = "";
      if (!d.link && d.suggest) return find(d.suggest);
      showFirst();
    } catch (e) {
      if (busy !== key) return;
      dataKey = key; busy = ""; error = e.message;
    }
    paint();
  }
  async function find(link) {
    if (!link) { $("vxChatUrl").focus(); return; }
    const key = clipKey();
    busy = key; error = "";
    paint();
    try {
      const d = await ctx.api(url(), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: link }) });
      if (busy !== key) return;
      data = d; dataKey = key; linkOpen = false; busy = "";
      showFirst();
    } catch (e) {
      if (busy !== key) return;
      busy = ""; dataKey = key; error = e.message;
      linkOpen = true;
    }
    paint();
  }
  function setChat(patch) {
    const o = { ...(chat() || {}), ...patch };
    for (const k of Object.keys(o)) if (o[k] == null) delete o[k];
    if (o.mode) st.opts.chat = o; else delete st.opts.chat;
    save();
    st.touchedAt = performance.now();
    paint();
    load();
  }

  /** «Репліки» just switched on over a standing picture without any: go to the first one, else nothing seems to change. */
  function showFirst() {
    if (!show || !data || busy || dataKey !== clipKey()) return;
    show = false;
    const v = ctx.video(), first = data.messages.find((m) => m.id === picksOf()[0]);
    if (first && v.paused && chat() && chat().mode === "replies") v.currentTime = ctx.clip().start_sec + first.t + 0.6;
  }

  let tick = 0, since = 0;
  function paint() {
    const o = chat(), mode = o ? o.mode : "", here = !!data && dataKey === clipKey();
    document.querySelectorAll("#vxChat button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === mode)));
    $("vxChatMore").hidden = !mode;
    clearInterval(tick);
    if (!mode) return;
    const wait = !!busy, has = here && !!data.link, mine = has ? data.messages.filter((m) => m.t >= 0) : [];
    const ask = !wait && (linkOpen || (here && !data.link) || (!!error && !has));
    $("vxChatAsk").hidden = !ask;
    $("vxChatHave").hidden = !(wait || (has && !linkOpen));
    $("vxChatOther").hidden = wait;
    $("vxChatErr").hidden = !error;
    $("vxChatErr").textContent = error;
    if (wait) {
      if (!since) since = Date.now();
      const say = () => { const s = Math.round((Date.now() - since) / 1000); $("vxChatSt").textContent = `Шукаю чат…${s >= 3 ? ` ${s} с` : ""}${s >= 12 ? ". Може тривати кілька хвилин" : ""}`; };
      say(); tick = setInterval(say, 1000);
    } else {
      since = 0;
      $("vxChatSt").innerHTML = mine.length ? `<b>✓ ${mine.length} ${words(mine.length, "повідомлення", "повідомлення", "повідомлень")} у кліпі</b>` : "<b class=\"no\">У цьому кліпі чат мовчить</b>";
    }
    const ready = !wait && has && mine.length > 0;
    $("vxChatPosRow").hidden = !ready;
    if (ready && curSp()) {
      const [cap, hook] = lookPos(st.opts);
      const y = place(mode, curSp(), st.opts.style === "none" ? null : cap, st.opts.hook ? hook : null, o.y);
      $("vxChatPos").max = String(Math.floor(100 - (100 * areaH(mode)) / OH));
      if (document.activeElement !== $("vxChatPos") || o.y == null) $("vxChatPos").value = String(Math.round((100 * y) / OH));
      $("vxChatPosReset").disabled = o.y == null;
    }
    const list = $("vxChatList");
    list.hidden = $("vxChatPicks").hidden = !(ready && mode === "replies");
    if (list.hidden) return;
    const on = new Set(picksOf()), n = mine.filter((m) => on.has(m.id)).length;
    $("vxChatPicksN").textContent = `Вибрано ${n} ${words(n, "репліку", "репліки", "реплік")}`;
    $("vxChatAuto").hidden = !o.picks;
    const key = dataKey + mine.length;
    if (list.dataset.key !== key) {
      list.dataset.key = key;
      list.innerHTML = mine.map((m) => `<label><input type="checkbox" data-id="${escapeText(m.id)}"><time>${fmtT(m.at)}</time><span><b>${escapeText(m.nick)}</b> ${escapeText(m.text)}</span></label>`).join("");
      list.scrollTop = 0;
    }
    list.querySelectorAll("input").forEach((i) => { i.checked = on.has(i.dataset.id); });
  }

  /** renderStream() calls it: the card follows the clip on the screen. */
  function renderChat() {
    if (!st.opts || st.opts.frame !== "stream") return;
    if (dataKey !== clipKey() && !busy) { linkOpen = false; error = ""; }
    if (busy && busy !== clipKey()) busy = "";
    paint();
    load();
  }

  function wireChat() {
    for (const [kind, size] of [["nick", 44], ["bold", 50], ["text", 44]]) document.fonts?.load(font(kind, size), "Абв abc").catch(() => null);
    $("vxChat").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setChat({ mode: b.dataset.v || null }); if (b && b.dataset.v === "replies") { show = true; showFirst(); } });
    $("vxChatFind").addEventListener("click", () => find($("vxChatUrl").value.trim()));
    $("vxChatUrl").addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter") find(e.target.value.trim()); });
    $("vxChatOther").addEventListener("click", () => { linkOpen = true; error = ""; paint(); $("vxChatUrl").value = ""; $("vxChatUrl").focus(); });
    $("vxChatPos").addEventListener("input", (e) => setChat({ y: +e.target.value }));
    $("vxChatPosReset").addEventListener("click", () => setChat({ y: null }));
    $("vxChatAuto").addEventListener("click", () => setChat({ picks: null }));
    $("vxChatList").addEventListener("change", (e) => {
      const id = e.target.dataset.id, on = new Set(picksOf());
      if (e.target.checked) on.add(id); else on.delete(id);
      const m = data.messages.find((x) => x.id === id), v = ctx.video();
      setChat({ picks: data.messages.filter((x) => on.has(x.id)).map((x) => x.id) });
      // the ticked one is seen on the phone at once
      if (e.target.checked && v.paused) v.currentTime = ctx.clip().start_sec + m.t + 0.5;
    });
  }
  return { drawChat, renderChat, wireChat, chatPlace: place, chatSchedule: schedule, chatPop: pop };
};
