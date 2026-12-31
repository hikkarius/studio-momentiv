/* vx/chat.js — «Чат» on a stream clip: «Стрічка» (rows running up) and «Репліки» (white cards).
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K.
 * The server lays the words out (chat_plate.layout); this draws them on the phone as the render does.
 * Twins of chat_plate.py: place(), schedule(), pop(), stripRows() and the sizes below; picTail(), picRect() ↔ picture_chat.tail(), rect().
 * The words come from the recording by its link, or Gemini reads them from the picture of a finished video;
 * «З відео» shows the piece of the picture itself (picture_chat.py). */
window.VxParts = window.VxParts || {};
VxParts.chat = (K) => {
  const { ctx, st, $, escapeText, save, curSp, lookPos, fmtT } = K;
  const OW = 1080, OH = 1920;
  const STRIP = { size: 44, row: 74, x: 40, rows: 4, padTop: 60, pad: 36 };
  const CARD = { nick: 34, text: 50, row: 58, ava: 98, pad: 28, gap: 26, r: 46, tail: 8, x: 44, between: 24 };
  const BARE = { dot: 9, pad: 40, top: 71 };  // no nick
  const PIC = { size: 74, tall: 0.72, left: 40, r: 34 };
  const REPLY_SEC = 3.5, REPLY_GAP = 1, POP_SEC = 0.25, OUT_SEC = 0.15;
  const F = { nick: '900 SZpx "VX Rubik Black"', bold: '700 SZpx "VX Rubik"', text: '500 SZpx "VXL rubik"' };
  const font = (kind, size) => F[kind].replace("SZ", size);
  const chat = () => (st.opts && st.opts.chat) || null;
  // what the server said about this clip's chat, by clip and its bounds
  let data = null, dataKey = "", busy = "", busyWhat = "", error = "", linkOpen = false, planMemo = null, show = false;
  const pics = {};
  // the chat on the picture: what the server knows (box, shown, read), the video it is about; the source the author last used
  let pic = null, picPid = "";
  const isPic = (o) => !!o && (o.mode === "pic" || o.src === "pic");

  // ─── Where and when ───
  const areaH = (mode) => (mode === "strip" ? STRIP.padTop + STRIP.rows * STRIP.row + STRIP.pad : 2 * 160 + CARD.row + CARD.between);
  /** The part of the chat's frame that is shown: its bottom, where the new messages come. */
  function picTail(box, sw, sh) {
    const h = Math.min(box[3], (PIC.tall * box[2] * sw) / sh), r4 = (v) => Math.round(v * 1e4) / 1e4;
    return [box[0], r4(box[1] + box[3] - h), box[2], r4(h)];
  }
  /** The enlarged piece of the picture on the phone: [x, w, h] px. */
  function picRect(box, sw, sh, size) {
    const even = (v) => Math.max(2, Math.round(v / 2) * 2), ratio = (box[3] * sh) / (box[2] * sw);
    const w = Math.min(OW, even((OW * (size == null ? PIC.size : size)) / 100));
    return [Math.min(PIC.left, Math.floor((OW - w) / 2)), w, even(w * ratio)];
  }
  function place(mode, sp, cap, hook, y, h = areaH(mode)) {
    if (y != null) return Math.trunc(Math.max(0, Math.min(OH - h, (OH * y) / 100)));
    const at = (role) => { const p = (sp.parts || []).find((q) => q.role === role); return p ? p.dst : null; };
    const game = at("game") || [0, 0, OW, OH], cam = at("cam");
    const taken = [cap, hook].filter((v) => v != null).map((v) => [(OH * v) / 100 - 95, (OH * v) / 100 + 95]);
    if (cam) taken.push([cam[1], cam[1] + cam[3]]);
    const lo = 40, hi = Math.trunc(OH * 0.88) - h;
    const want = Math.trunc(Math.max(lo, Math.min(hi, mode !== "replies" ? Math.min(game[1] + game[3], Math.trunc(OH * 0.78)) - h : game[1] + 30)));
    const top = mode === "strip" ? STRIP.padTop : 0;
    for (let step = 0; step < 100; step++) {
      for (const p of mode !== "replies" ? [want - 20 * step, want + 20 * step] : [want + 20 * step, want - 20 * step]) {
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
  const emojiPic = (key) => {
    if (!pics[key]) { pics[key] = new Image(); pics[key].src = `/emoji/${key}.png`; }
    return pics[key].complete && pics[key].naturalWidth ? pics[key] : null;
  };
  function runs(g, x, base, list, size) {
    for (const r of list) {
      if (r.s != null) { g.fillText(r.s, x + r.x, base); continue; }
      const im = emojiPic(r.e);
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
      if (it.strip.nick) g.fillText(it.strip.nick, STRIP.x, base);
      else { g.beginPath(); g.arc(STRIP.x + BARE.dot, base - 24 + BARE.dot, BARE.dot, 0, 2 * Math.PI); g.fill(); }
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
    if (!nick) {
      g.font = font("bold", c.text); g.fillStyle = "#141414";
      lines.forEach((l, n) => runs(g, x + BARE.pad, y + BARE.top + n * c.row, l, c.text));
      g.restore();
      return;
    }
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
  // ─── The chat on the picture itself ───
  /** The frame around the chat (whole-frame fractions, one for the video); null while this clip's chat has nothing to do with the picture. */
  const chatBox = () => (isPic(chat()) && pic && picPid === ctx.pid() && pic.box) || null;
  const picCaps = () => { const [cap, hook] = lookPos(st.opts); return [st.opts.style === "none" ? null : cap, st.opts.hook ? hook : null]; };
  /** Where the piece stands on the phone: [x, y, w, h] px, without what «Обрізати краї» took away. */
  function picPlace(o, sp) {
    const box = chatBox(), s = st.stream;
    if (!box || !s) return null;
    const [x, w, h] = picRect(picTail(box, s.w, s.h), s.w, s.h, o.size);
    return [x, Math.floor(place("pic", sp, ...picCaps(), o.y, h) / 2) * 2, w, h];
  }
  function drawPic(g, v, W, t, o, sp) {
    const at = picPlace(o, sp), s = st.stream, c = K.cropOf();
    if (!at || (!o.all && dataKey === clipKey() && pic.shown && !pic.shown.some(([a, b]) => t >= a && t < b))) return;
    const part = picTail(chatBox(), s.w, s.h), src = c ? window.VerticalGeometry.cropBox(part, c, s.w, s.h) : part;
    if (!src) return;
    const k = W / OW, [x, y, w, h] = at.map((n) => n * k);
    g.save();
    g.beginPath(); g.roundRect(x, y, w, h, PIC.r * k); g.clip();
    g.imageSmoothingQuality = "high";
    g.drawImage(v, src[0] * v.videoWidth, src[1] * v.videoHeight, src[2] * v.videoWidth, src[3] * v.videoHeight, x, y, w, h);
    g.restore();
  }

  /** The chat on the phone at clip time t (vertical.js paintFrame calls it over the stream layout). */
  function drawChat(g, v, W, t) {
    const o = chat(), sp = curSp();
    if (o && o.mode === "pic") { if (sp) drawPic(g, v, W, t, o, sp); return; }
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

  const picUrl = () => url().replace(/stream-chat$/, "picture-chat");
  const send = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  // which chat is asked for: the clip, its bounds and where the words come from
  const wantKey = () => { const k = clipKey(); return k && `${isPic(chat()) ? "pic" : "link"}${k}`; };

  /** One long question at a time; an answer that came after the author went to another clip is dropped. */
  async function ask(what, question, done) {
    const key = wantKey(), pid = ctx.pid();
    busy = key; busyWhat = what; error = "";
    paint();
    try {
      const d = await question();
      if (busy !== key) return false;
      busy = "";
      if (isPic(chat())) { pic = d; picPid = pid; }
      data = isPic(chat()) ? { ...d, link: d.read ? "pic" : "" } : d;
      dataKey = clipKey(); loaded = key;
      if (done) done(d);
    } catch (e) {
      if (busy !== key) return false;
      busy = ""; dataKey = clipKey(); loaded = key; error = e.message;
      paint();
      return false;
    }
    paint();
    return true;
  }
  let loaded = "";

  /** Asks for the messages of this clip (once; again when its bounds, cuts or the source change). */
  async function load(fresh = false) {
    const key = wantKey();
    if (!chat() || st.opts.frame !== "stream" || !key || loaded === key || busy === key) return;
    error = ""; data = null;
    if (isPic(chat())) return loadPic(fresh);
    if (await ask("Шукаю чат…", () => ctx.api(url()))) {
      if (!data.link && data.suggest) return find(data.suggest);
      showFirst();
    }
  }
  /** fresh: the author has just pressed the tile here, so the studio may ask Gemini: where the chat is (once per video)
   *  and, for «Стрічка» and «Репліки», what is written. A clip only opened never costs a request. */
  async function loadPic(fresh) {
    if (!(await ask("Дивлюсь…", () => ctx.api(picUrl())))) return;
    if (pic.box === undefined && fresh && !(await run("find"))) return;
    if (chat().mode === "pic") return watchPic();
    if (!pic.read && fresh && pic.box) return run("read");
    showFirst();
  }
  const WHAT = { find: "Шукаю чат на кадрі…", read: "Gemini читає чат…", watch: "Дивлюсь, де чат читається…" };
  const run = (what) => ask(WHAT[what], () => ctx.api(picUrl(), send("POST", { do: what })), what === "read" ? () => { showFirst(); } : null);
  async function watchPic() {
    if (chat() && chat().mode === "pic" && !chat().all && pic && pic.box && !pic.shown) await run("watch");
  }
  async function saveChatBox(box) {
    const old = pic;
    pic = { ...(pic || {}), box }; picPid = ctx.pid();
    K.placeBoxes();
    if (await ask("Зберігаю рамку…", () => ctx.api(picUrl(), send("PUT", { box })))) await watchPic();
    else if (error) pic = old;
    K.placeBoxes();
  }

  async function find(link) {
    if (!link) { $("vxChatUrl").focus(); return; }
    if (await ask("Шукаю чат…", () => ctx.api(url(), send("PUT", { url: link })), () => { linkOpen = false; })) { srcOf[ctx.pid()] = "link"; showFirst(); }
    else if (error) { linkOpen = true; paint(); }
  }
  const srcOf = {};
  function setChat(patch, fresh = false) {
    const o = { ...(chat() || {}), ...patch };
    for (const k of Object.keys(o)) if (o[k] == null) delete o[k];
    if (o.mode) st.opts.chat = o; else delete st.opts.chat;
    save();
    st.touchedAt = performance.now();
    paint();
    K.placeBoxes();
    return load(fresh);
  }
  /** A tile. «Стрічка» and «Репліки» take the words from the recording when this video has a link to it, else from the picture. */
  async function pickMode(mode) {
    if (!mode) return setChat({ mode: null });
    const pid = ctx.pid(), key = clipKey();
    if (mode !== "pic" && !(chat() && chat().mode !== "pic") && !srcOf[pid]) {
      try { const d = await ctx.api(url()); srcOf[pid] = d.link || d.suggest ? "link" : "pic"; } catch { srcOf[pid] = "link"; }
      if (key !== clipKey()) return;
    }
    const same = chat() && chat().mode === mode;
    if (same) return;
    show = mode === "replies";
    loaded = "";
    await setChat({ mode, ...(mode === "pic" || (chat() && chat().mode !== "pic") ? {} : { src: srcOf[pid] === "pic" ? "pic" : null }) }, true);
    showFirst();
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
    const o = chat(), mode = o ? o.mode : "", here = !!data && dataKey === clipKey() && loaded === wantKey(), ofPic = isPic(o);
    document.querySelectorAll("#vxChat button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === mode)));
    $("vxChatMore").hidden = !mode;
    clearInterval(tick);
    if (!mode) return;
    const wait = !!busy, has = here && !!data.link, mine = has ? data.messages.filter((m) => m.t >= 0) : [];
    const ask = !ofPic && !wait && (linkOpen || (here && !data.link) || (!!error && !has));
    $("vxChatSrc").hidden = mode === "pic";
    document.querySelectorAll("#vxChatSrc button").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.v === "pic") === ofPic)));
    $("vxChatAsk").hidden = !ask;
    $("vxChatHave").hidden = ofPic || !(wait || (has && !linkOpen));
    $("vxChatOther").hidden = wait;
    $("vxChatPic").hidden = !ofPic;
    $("vxChatErr").hidden = !error;
    $("vxChatErr").textContent = error;
    const said = $(ofPic ? "vxChatPicSt" : "vxChatSt");
    if (wait) {
      if (!since) since = Date.now();
      const say = () => { const s = Math.round((Date.now() - since) / 1000); said.textContent = `${busyWhat}${s >= 3 ? ` ${s} с` : ""}${!ofPic && s >= 12 ? ". Може тривати кілька хвилин" : ""}`; };
      say(); tick = setInterval(say, 1000);
    } else {
      since = 0;
      said.innerHTML = ofPic && here && !pic.box ? `<b class="no">${pic.box === null ? "На кадрі не видно" : "Ще не шукав"}</b>`
        : mode === "pic" ? (here ? "<b>✓ Знайдено</b>" : "")
        : ofPic && here && !has ? "<b class=\"no\">Ще не прочитано</b>"
        : !here ? ""
        : mine.length ? `<b>✓ ${mine.length} ${words(mine.length, "повідомлення", "повідомлення", "повідомлень")} у кліпі</b>`
        : `<b class="no">${ofPic ? "Прочитати нічого не вдалося" : "У цьому кліпі чат мовчить"}</b>`;
    }
    if (ofPic) paintPic(o, mode, wait, here, has);
    const ready = !wait && has && mine.length > 0;
    const at = mode === "pic" && here && curSp() ? picPlace(o, curSp()) : null;
    $("vxChatPosRow").hidden = !(mode === "pic" ? at : ready);
    if ((at || (ready && mode !== "pic")) && curSp()) {
      const y = at ? at[1] : place(mode, curSp(), ...picCaps(), o.y);
      $("vxChatPos").max = String(Math.floor(100 - (100 * (at ? at[3] : areaH(mode))) / OH));
      if (document.activeElement !== $("vxChatPos") || o.y == null) $("vxChatPos").value = String(Math.round((100 * y) / OH));
      $("vxChatPosReset").disabled = o.y == null;
    }
    const list = $("vxChatList");
    list.hidden = $("vxChatPicks").hidden = !(ready && mode === "replies");
    if (list.hidden) return;
    const on = new Set(picksOf()), n = mine.filter((m) => on.has(m.id)).length;
    $("vxChatPicksN").textContent = `Вибрано ${n} ${words(n, "репліку", "репліки", "реплік")}`;
    $("vxChatAuto").hidden = !o.picks;
    const key = loaded + mine.map((m) => m.id + m.text).join();
    if (list.dataset.key !== key) {
      list.dataset.key = key;
      list.innerHTML = mine.map((m) => `<label><input type="checkbox" data-id="${escapeText(m.id)}"><time>${fmtT(Math.max(0, m.at))}</time><span>${m.nick ? `<b>${escapeText(m.nick)}</b> ` : ""}${escapeText(m.text)}</span></label>`).join("");
      list.scrollTop = 0;
    }
    list.querySelectorAll("input").forEach((i) => { i.checked = on.has(i.dataset.id); });
  }

  /** The rows of the chat that is on the picture. */
  function paintPic(o, mode, wait, here, has) {
    const box = here && pic.box;
    $("vxChatRead").hidden = wait || !here || (mode === "pic" && pic.box !== undefined) || pic.box === null;
    $("vxChatRead").textContent = mode === "pic" ? "Знайти" : has ? "Ще раз" : "Прочитати";
    $("vxChatRead").title = mode === "pic" ? "Gemini пошукає чат на кадрі: один запит на все відео" : "Gemini прочитає чат цього кліпу: один запит";
    $("vxChatFrame").hidden = wait || !here;
    const piece = mode === "pic" && !!box;
    $("vxChatHideRow").hidden = !piece;
    $("vxChatHide").checked = !o.all;
    const c = ctx.clip(), len = c.end_sec - c.start_sec, seen = piece && pic.shown ? pic.shown.reduce((n, [a, b]) => n + b - a, 0) : len;
    const gone = Math.round(len - seen);
    $("vxChatHidden").textContent = o.all || !piece || !pic.shown || gone < 1 ? "" : seen < 0.1 ? "сховано весь час" : `сховано ${gone} с`;
    $("vxChatSizeRow").hidden = !piece;
    if (document.activeElement !== $("vxChatSize")) $("vxChatSize").value = String(o.size == null ? PIC.size : o.size);
  }

  /** renderStream() calls it: the card follows the clip on the screen. */
  function renderChat() {
    if (!st.opts || st.opts.frame !== "stream") return;
    if (loaded !== wantKey() && !busy) { linkOpen = false; error = ""; }
    if (busy && busy !== wantKey()) busy = "";
    paint();
    load();
  }

  function wireChat() {
    for (const [kind, size] of [["nick", 44], ["bold", 50], ["text", 44]]) document.fonts?.load(font(kind, size), "Абв abc").catch(() => null);
    $("vxChat").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) pickMode(b.dataset.v); });
    $("vxChatSrc").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b || (b.dataset.v === "pic") === isPic(chat())) return;
      srcOf[ctx.pid()] = b.dataset.v;
      show = chat().mode === "replies";
      setChat({ src: b.dataset.v === "pic" ? "pic" : null, picks: null }, true);
    });
    $("vxChatRead").addEventListener("click", async () => { if (pic.box === undefined && !(await run("find"))) return; if (chat().mode === "pic") watchPic(); else if (pic.box) run("read"); });
    $("vxChatFrame").addEventListener("click", async () => {
      K.setView("frame");
      if (!pic || !pic.box) await saveChatBox([0.72, 0.34, 0.24, 0.32]);
    });
    $("vxChatHide").addEventListener("change", async (e) => { await setChat({ all: e.target.checked ? null : true }); watchPic(); });
    $("vxChatSize").addEventListener("input", (e) => setChat({ size: +e.target.value }));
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
  return { drawChat, renderChat, wireChat, chatBox, saveChatBox, chatPicRect: picRect, chatPlace: place, chatSchedule: schedule, chatPop: pop };
};
