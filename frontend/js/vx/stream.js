/* vx/stream.js — «Стрім: вебка + гра»
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.stream = (K) => {
  const ctx = K.ctx;
  const G = window.VerticalGeometry;
  const { st, cleanLook, streamPlan, OW, NICK_STYLES, $, escapeText, OH, handlePoints, LOOK_DEFAULT, uhGo, uh, uhNote, SIZE_KEYS, r4, save, loadPlan, flush } = K;
  // this tab's own state: lookSeq, drag
  const streamOn = () => st.opts && st.opts.frame === "stream" && st.plan && st.plan.layout.kind === "stream" && st.stream;
  /** The webcam frame in effect: this clip's own (opts.stream_cam; false = none) → the video's. */
  const camOf = () => {
    const own = st.opts && st.opts.stream_cam;
    if (own === false) return null;
    return own || (st.stream && st.stream.cam) || null;
  };
  /** The face point of that frame (the video's one counts only while it is inside the frame). */
  const faceOf = () => {
    const cam = camOf(), f = st.stream && st.stream.face;
    if (!cam || !f) return null;
    return f[0] >= cam[0] && f[0] <= cam[0] + cam[2] && f[1] >= cam[1] && f[1] <= cam[1] + cam[3] ? f : null;
  };
  /** Both in the trimmed frame («Обрізка джерела»): the stream plan works on that frame. The video's own frame stays whole for editing. */
  const camC = () => {
    const cam = camOf(), c = K.cropOf(), s = st.stream;
    return c && cam && s ? G.cropBox(cam, c, s.w, s.h) : cam;
  };
  const faceC = () => {
    const face = faceOf(), c = K.cropOf(), s = st.stream;
    return c && face && s && camC() ? G.cropPoint(face, c, s.w, s.h) : (c ? null : face);
  };
  /** The look as the plan on the trimmed frame needs it (game_x, game_y move into the trimmed frame). */
  const lookC = (lk) => { const c = K.cropOf(), s = st.stream; return c && s ? G.cropLook(lk, c, s.w, s.h) : lk; };
  /** A point of the plan's (trimmed) frame as the whole-frame fraction a look keeps. */
  const fullPt = (p) => { const c = K.cropOf(), s = st.stream; return c && s ? G.uncropPoint(p, c, s.w, s.h) : p; };
  /** The look in effect: being dragged → this clip's own → the video's. */
  const look = () => cleanLook(st.live || (st.opts && st.opts.stream_look) || (st.stream && st.stream.look));
  /** The stream plan for the preview (memoised: draw() asks every frame). */
  function curSp() {
    if (!streamOn()) return null;
    const src = st.plan.src || { w: st.stream.w, h: st.stream.h };
    const lk = lookC(look());
    const key = JSON.stringify([camC(), faceC(), src.w, src.h, lk]);
    if (!st.spMemo || st.spMemo.key !== key) st.spMemo = { key, sp: streamPlan(camC(), faceC(), src.w, src.h, lk) };
    return st.spMemo.sp;
  }

  /** A part of the clip with its own picture (streamer on the whole screen, webcam moved), from the server. */
  function sceneAt(t) {
    const list = st.live || !st.plan || !st.plan.layout.stream ? null : st.plan.layout.stream.scenes;
    return list ? list.find((sc) => t >= sc.start && t < sc.end) || null : null;
  }
  function scenePlan(sc) {
    const lk = lookC(look()), src = st.plan.src;
    const key = JSON.stringify([sc.cam, sc.face, lk]);
    if (!sc.memo || sc.memo.key !== key) sc.memo = { key, sp: streamPlan(sc.cam, sc.face, src.w, src.h, lk) };
    return sc.memo.sp;
  }

  /** Same parts as the renderer: src in fractions of the frame, dst in px of 1080×1920. */
  function drawStream(g, v, sp, W, H) {
    const vw = v.videoWidth, vh = v.videoHeight, k = W / OW;
    g.fillStyle = "#000";
    g.fillRect(0, 0, W, H);
    if (sp.bg) {
      const s = Math.max(W / vw, H / vh);
      g.filter = "blur(10px) brightness(0.8)";
      g.drawImage(v, (W - vw * s) / 2, (H - vh * s) / 2, vw * s, vh * s);
      g.filter = "none";
    }
    for (const p of sp.parts) {
      const [sx, sy, sw, sh] = [p.src[0] * vw, p.src[1] * vh, p.src[2] * vw, p.src[3] * vh];
      const b = (p.border || 0) * k;
      const [dx, dy, dw, dh] = [p.dst[0] * k, p.dst[1] * k, p.dst[2] * k, p.dst[3] * k];
      g.save();
      if (p.radius) { g.beginPath(); g.roundRect(dx, dy, dw, dh, p.radius * k); g.clip(); }
      if (b) { g.fillStyle = `#${p.color || "FFFFFF"}`; g.fillRect(dx, dy, dw, dh); }
      g.drawImage(v, sx, sy, sw, sh, dx + b, dy + b, dw - 2 * b, dh - 2 * b);
      g.restore();
      if (p.role === "game" && sp.blur) {
        // the webcam inside the game picture is blurred, as in the render
        const bx0 = Math.max(p.src[0], sp.blur[0]), by0 = Math.max(p.src[1], sp.blur[1]);
        const bx1 = Math.min(p.src[0] + p.src[2], sp.blur[0] + sp.blur[2]), by1 = Math.min(p.src[1] + p.src[3], sp.blur[1] + sp.blur[3]);
        if (bx1 > bx0 && by1 > by0) {
          const fx = (x) => dx + ((x - p.src[0]) / p.src[2]) * dw, fy = (y) => dy + ((y - p.src[1]) / p.src[3]) * dh;
          g.save();
          g.beginPath();
          g.rect(fx(bx0), fy(by0), fx(bx1) - fx(bx0), fy(by1) - fy(by0));
          g.clip();
          g.filter = "blur(8px)";
          g.drawImage(v, bx0 * vw, by0 * vh, (bx1 - bx0) * vw, (by1 - by0) * vh, fx(bx0), fy(by0), fx(bx1) - fx(bx0), fy(by1) - fy(by0));
          g.restore();
          g.filter = "none";
        }
      }
    }
    if (sp.divider) {
      g.fillStyle = `#${sp.divider_color}`;
      g.fillRect(sp.divider[0] * k, sp.divider[1] * k, sp.divider[2] * k, sp.divider[3] * k);
    }
    if (sp.nick) drawNick(g, sp.nick, k);
  }

  /** The nick as the render draws it (streamer.nick_events). */
  function drawNick(g, nk, k) {
    const [wt, font, size, up, padx, pady, icon] = NICK_STYLES[nk.style] || NICK_STYLES.twitch;
    const text = up ? nk.text.toUpperCase() : nk.text;
    const x = nk.x * k, y = nk.y * k, w = nk.w * k, h = nk.h * k;
    const rr = (x0, y0, ww, hh, r, fill) => { g.fillStyle = fill; g.beginPath(); g.roundRect(x0, y0, ww, hh, r); g.fill(); };
    g.save();
    g.font = `${wt} ${size * k}px "${font}"`;
    g.textBaseline = "middle";
    const ty = y + h / 2;
    const tx = (x0) => g.fillText(text, x0, ty);
    if (nk.style === "twitch") {
      rr(x, y, w, h, 14 * k, "#9146ff");
      const ix = x + padx * k, iy = y + (h - 34 * k) / 2;
      rr(ix, iy, 32 * k, 26 * k, 5 * k, "#fff");
      g.beginPath(); g.moveTo(ix + 6 * k, iy + 25 * k); g.lineTo(ix + 6 * k, iy + 34 * k); g.lineTo(ix + 15 * k, iy + 25 * k); g.fill();
      g.fillStyle = "#9146ff"; g.fillRect(ix + 11 * k, iy + 7 * k, 4 * k, 10 * k); g.fillRect(ix + 20 * k, iy + 7 * k, 4 * k, 10 * k);
      g.fillStyle = "#fff"; tx(x + (padx + icon) * k);
    } else if (nk.style === "neon") {
      g.shadowColor = "#00e5ff"; g.shadowBlur = 16 * k; g.fillStyle = "#fff";
      g.lineWidth = 4 * k; g.strokeStyle = "#00e5ff"; g.strokeText(text, x + padx * k, ty); tx(x + padx * k);
    } else if (nk.style === "pill") {
      rr(x, y + 5 * k, w, h, h / 2, "#000"); rr(x, y, w, h, h / 2, "#fff"); g.fillStyle = "#111"; tx(x + padx * k);
    } else if (nk.style === "bold") {
      g.font = `italic ${wt} ${size * k}px "${font}"`;
      const yy = ty;
      g.fillStyle = "#000"; g.fillText(text, x + (padx + 5) * k, yy + 5 * k);
      g.lineJoin = "round"; g.lineWidth = 8 * k; g.strokeStyle = "#000"; g.strokeText(text, x + padx * k, yy);
      g.fillStyle = "#ffd400"; g.fillText(text, x + padx * k, yy);
    } else {
      g.translate(x + w / 2, y + h / 2); g.rotate(-4 * Math.PI / 180); g.translate(-(x + w / 2), -(y + h / 2));
      rr(x + 7 * k, y + 7 * k, w, h, 2 * k, "#111"); rr(x, y, w, h, 2 * k, "#ffd400"); g.fillStyle = "#111"; tx(x + padx * k);
    }
    g.restore();
  }

  function renderStream() {
    const on = st.opts.frame === "stream";
    $("vxStream").hidden = !on;
    $("vxView").hidden = !on;
    if (!on) st.view = "phone";
    document.querySelectorAll("#vxView button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === st.view)));
    const fed = st.view === "frame";
    $("vxFed").hidden = !fed;
    $("vxPhone").hidden = fed;
    const s = st.stream;
    const own = !!(st.opts && st.opts.stream_cam), off = s && (s.auto === false || (st.opts && st.opts.stream_cam === false));
    const [html, hint] = on && !s ? ["Шукаю…", ""]
      : s && camOf() ? [own ? "<b>✓ Своя рамка</b>" : s.auto === false ? "<b>✓ Вручну</b>" : "<b>✓ Знайдено</b>", ""]
      : off ? ["<b class=\"no\">Вимкнено</b>", "На телефоні лише гра."]
      : s ? ["<b class=\"no\">Не знайдено</b>", `${s.note || ""} Натисни «Рамка» і познач вебку на кадрі.`.trim()] : ["", ""];
    $("vxCamSt").innerHTML = html;
    $("vxCamSt").title = own ? "Ця рамка діє лише в цьому кліпі" : "";
    $("vxCamHint").textContent = hint;
    $("vxCamHint").hidden = !hint;
    $("vxCamOff").disabled = !camOf();
    renderLook();
    placeBoxes();
    K.renderChat();
  }

  /** Sliders and styling controls show the look in effect (the clip's own or the video's). */
  function renderLook() {
    const lk = look(), hasCam = !!camOf(), pip = lk.layout === "pip";
    $("vxLay").hidden = !hasCam;
    document.querySelectorAll("#vxLay button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === lk.layout)));
    $("vxRoundRow").hidden = !hasCam || !pip;
    $("vxDivRow").hidden = !hasCam || pip;
    $("vxFrameRow").hidden = !hasCam || (!pip && !lk.divider);
    $("vxFrameLbl").textContent = pip ? "Рамка" : "Колір";
    document.querySelectorAll("#vxCamRound button").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.v === "1") === lk.round)));
    document.querySelectorAll("#vxCamFrame button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === lk.frame)));
    document.querySelectorAll("#vxNickStyle button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === lk.nick_style)));
    $("vxCamDiv").checked = lk.divider;
    if (document.activeElement !== $("vxNick")) $("vxNick").value = lk.nick;
    $("vxNickStyle").hidden = !($("vxNick").value || "").trim();
    const own = isOwn();
    $("vxLookWho").textContent = own ? "Вигляд лише в цьому кліпі" : "Вигляд спільний для відео";
    $("vxLookDrop").hidden = !own;
    renderSel();
  }

  /** Corner handles of a box on the phone; at the phone's edge they move in, past its rounded corners. */


  /** The box with handles over the selected picture on the phone (click the webcam or the game). */
  function renderSel() {
    const el = $("vxSel");
    const sp = curSp();
    const part = sp && st.sel && st.view === "phone" ? sp.parts.find((p) => p.role === st.sel) : null;
    el.hidden = !part || (!ctx.video().paused && !st.gesture);
    if (el.hidden) return;
    const [x, y, w, h] = part.dst;
    Object.assign(el.style, { left: `${(x / OW) * 100}%`, top: `${(y / OH) * 100}%`, width: `${(w / OW) * 100}%`, height: `${(h / OH) * 100}%` });
    el.classList.toggle("game", part.role === "game");
    el.classList.toggle("attop", y <= 0);  // the chip goes under the top handles, never over them
    for (const [name, hx, hy] of handlePoints(part.dst)) {
      const i = el.querySelector(`i[data-h="${name}"]`);
      i.style.left = `calc(${((hx - x) / Math.max(1, w)) * 100}% - 8px)`;
      i.style.top = `calc(${((hy - y) / Math.max(1, h)) * 100}% - 8px)`;
    }
    const lk = look();
    $("vxSelName").textContent = part.role === "cam" ? (sp.layout === "pip" ? "Вікно з вебкою" : "Вебка") : "Гра";
    let pct = `${Math.round((part.role === "cam" ? lk.cam_zoom : lk.game_zoom) * 100)}%`;
    if (part.role === "cam" && (sp.layout === "pip" || sp.layout === "full")) pct = `${Math.round((w / OW) * 100)}% ширини`;
    else if (part.role === "game" && sp.layout === "full") pct = `${Math.round((part.win[2] / OW) * 100)}% ширини`;
    else if (part.role === "game" && sp.layout === "pip") {
      // the window's width against the phone's; the zoom inside it, if any
      pct = (lk.game_w === null ? "на весь екран" : `${Math.round((part.win[2] / OW) * 100)}% ширини`) + (lk.game_zoom > 1 ? ` · наближення ${Math.round(lk.game_zoom * 100)}%` : "");
    }
    $("vxSelPct").textContent = pct;
  }

  /** «↺» on the box: the selected picture as at first (styling and the other picture stay). */
  function resetSel() {
    const d = LOOK_DEFAULT;
    const sp = curSp();
    if (sp && sp.layout === "full") {
      // that window back where the preset puts it; the other stays
      const fw = { ...(look().full_win || {}) };
      Object.keys(fw).filter((k) => k.startsWith(st.sel === "cam" ? "cam_" : "game_")).forEach((k) => delete fw[k]);
      commitLook(st.sel === "cam" ? { cam_zoom: 1, cam_fx: null, cam_fy: null, full_win: fw } : { game_zoom: 1, game_x: 0.5, game_y: 0.5, game_box: null, full_win: fw });
      return;
    }
    if (st.sel === "cam") commitLook({ cam_zoom: 1, cam_fx: null, cam_fy: null, share: d.share, pip_x: d.pip_x, pip_y: d.pip_y, pip_w: d.pip_w });
    else if (st.sel === "game") commitLook({ game_zoom: 1, game_x: 0.5, game_y: 0.5, game_box: null, game_w: null, game_cx: 0.5, game_cy: 0.5 });
  }

  /** While dragging a slider or a picture: preview only. */
  function liveLook(patch) {
    st.live = { ...look(), ...patch };
    afterLook();
  }
  const savedLook = () => cleanLook((st.opts && st.opts.stream_look) || (st.stream && st.stream.look));
  const undoLook = uhGo;
  function renderHist() {
    for (const [id, list] of [["vxUndo", uh.undo], ["vxRedo", uh.redo], ["vxSecUndo", uh.undo], ["vxSecRedo", uh.redo]]) {
      const el = $(id);
      if (el && el.disabled === !!list.length) el.disabled = !list.length;
    }
  }

  const isOwn = () => !!(st.opts && st.opts.stream_look);
  /** The first edit of a clip gives it its own look and webcam frame (a copy of the video's); later edits change that copy. */
  function ensureOwn() {
    if (isOwn()) return;
    st.opts.stream_look = cleanLook(st.stream && st.stream.look);
    if (st.opts.stream_cam == null && st.stream) st.opts.stream_cam = st.stream.cam ? [...st.stream.cam] : false;
  }

  /** Keeps the change in THIS clip only; «Застосувати до всіх кліпів» shares it with the video. */
  async function commitLook(patch, { keepHistory = false } = {}) {
    const lk = cleanLook({ ...look(), ...patch });
    if (!keepHistory) uhNote();
    SIZE_KEYS.forEach((k) => { if (typeof lk[k] === "number") lk[k] = r4(lk[k]); });
    st.live = null;
    ensureOwn();
    st.opts.stream_look = lk;
    save();
    afterLook();
  }

  /** The clip goes back to the video's look and webcam frame. */
  function dropOwn() {
    uhNote();
    st.opts.stream_look = null;
    st.opts.stream_cam = null;
    st.live = null;
    save();
    afterLook();
    flush().then(() => loadPlan(true));
  }

  /** This clip's look and webcam frame become the video's; clips with their own look are asked first. */
  async function applyToAll() {
    const lk = look(), cam = camOf();
    const pid = ctx.pid();
    const others = ctx.clips().filter((c) => c.clip_index !== ctx.clip().clip_index && c.vertical_opts && (c.vertical_opts.stream_look || c.vertical_opts.stream_cam != null));
    if (others.length && typeof askConfirm === "function" &&
        !(await askConfirm(`${others.length} ${others.length === 1 ? "кліп має" : "кліпів мають"} свій вигляд рамок. Вони теж стануть такими, як цей.`, { ok: "Застосувати до всіх", title: "Замінити їхній вигляд?" }))) return;
    try {
      st.stream = await ctx.api(`/api/projects/${pid}/stream`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cam, look: lk }),
      });
      st.streamPid = pid;
      for (const c of others) {
        const o = { ...c.vertical_opts, stream_look: null, stream_cam: null };
        await ctx.patch({ vertical_opts: o }, true, c);
      }
    } catch (e) {
      ctx.toast("Не вдалося застосувати до всіх кліпів: " + e.message, true);
      return;
    }
    uhNote();
    st.opts.stream_look = null;
    st.opts.stream_cam = null;
    st.live = null;
    save();
    afterLook();
    await flush();
    await loadPlan(true);
    ctx.toast("Рамки застосовано до всіх кліпів цього відео");
  }
  function afterLook() {
    renderLook();
    renderHist();
    K.renderChat();
    const sp = curSp();
    if (sp && st.opts.pos == null) { const p = K.lookPos(st.opts)[0]; $("vxPos").value = p; $("vxPosV").value = `${$("vxPos").value}%`; $("vxCap").style.top = `${p}%`; }
    if (sp && st.opts.hook_pos == null) { const hp = sp.hook_pos ?? 9.9; $("vxHookPos").value = hp; $("vxHookPosV").value = `${$("vxHookPos").value}%`; $("vxHook").style.top = `${hp}%`; }
    placeBoxes();
  }

  /** Puts the webcam frame and the game area over the 16:9 picture (percentages of the frame). */
  function placeBoxes() {
    if ($("vxFed").hidden) return;
    const s = st.stream, cb = $("vxCamB"), gb = $("vxGameB");
    const put = (el, r) => { el.style.left = `${r[0] * 100}%`; el.style.top = `${r[1] * 100}%`; el.style.width = `${r[2] * 100}%`; el.style.height = `${r[3] * 100}%`; };
    const cam = st.drag && st.drag.cam ? st.drag.cam : camOf();
    cb.hidden = !cam;
    if (cam) { put(cb, cam); cb.classList.toggle("low", cam[1] < 0.08); }
    const chat = st.drag && st.drag.chat ? st.drag.chat : K.chatBox();
    $("vxChatB").hidden = !chat;
    if (chat) { put($("vxChatB"), chat); $("vxChatB").classList.toggle("low", chat[1] < 0.08); }
    const sp = curSp();
    const game = sp && sp.parts.find((p) => p.role === "game");
    const whole = !game || (!look().game_box && game.src[2] > 0.99 && game.src[3] > 0.99);
    gb.hidden = whole;
    if (!whole) put(gb, K.cropOf() ? G.uncropBox(game.src, K.cropOf(), s.w, s.h) : game.src);
  }

  function drawSource() {
    const cv = $("vxSrc"), v = ctx.video();
    if (!v.videoWidth || v.readyState < 2) return;
    const h = Math.round((cv.width * v.videoHeight) / v.videoWidth);
    if (cv.height !== h) {  // a video of another shape: the picture and the frames over it keep its proportions
      cv.height = h;
      $("vxFed").style.aspectRatio = `${v.videoWidth} / ${v.videoHeight}`;
      $("vxFed").style.setProperty("--ar", (v.videoWidth / v.videoHeight).toFixed(4));
    }
    const g = cv.getContext("2d");
    g.drawImage(v, 0, 0, cv.width, cv.height);
  }

  /** The webcam frame (cam = [x, y, w, h], or null = no webcam) is kept in THIS clip; the video's own one stays. */
  async function saveStream(body) {
    if ("cam" in body) {
      uhNote();
      ensureOwn();
      st.opts.stream_cam = body.cam ? body.cam.map(r4) : false;
      st.drag = null;
      st.spMemo = null;
      save();
      afterLook();
      renderStream();
      await flush();
      await loadPlan(true);
      return;
    }
    try {
      st.stream = await ctx.api(`/api/projects/${ctx.pid()}/stream`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      st.streamPid = ctx.pid();
    } catch (e) {
      ctx.toast("Не вдалося зберегти рамку: " + e.message, true);
    }
    st.drag = null;
    await loadPlan(true);
  }

  async function redetect() {
    const btn = $("vxCamFind");
    btn.disabled = true;
    $("vxCamSt").textContent = "Шукаю… до 10 с";
    try {
      st.stream = await ctx.api(`/api/projects/${ctx.pid()}/stream/redetect`, { method: "POST" });
      st.streamPid = ctx.pid();
    } catch (e) {
      ctx.toast("Не вдалося знайти вебку: " + e.message, true);
    }
    btn.disabled = false;
    await loadPlan(true);
  }

  function setView(v) {
    st.view = v;
    renderStream();
  }

  /** The free game frame: h empty = the whole frame moved; else a corner / side ('n','s','w','e' and pairs) dragged, any shape.
   *  box = [x, y, w, h] and the pointer move (dx, dy) are fractions of the whole source frame. Returns the look patch. */
  function gameFree(box, h, px, py, dx, dy) {
    const MIN = 0.06, cl = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    let [x, y, w, hh] = box;
    if (!h) { x = cl(x + dx, 0, 1 - w); y = cl(y + dy, 0, 1 - hh); }
    else {
      let x1 = x + w, y1 = y + hh;
      if (h.includes("w")) x = cl(x + dx, 0, x1 - MIN);
      if (h.includes("e")) x1 = cl(x1 + dx, x + MIN, 1);
      if (h.includes("n")) y = cl(y + dy, 0, y1 - MIN);
      if (h.includes("s")) y1 = cl(y1 + dy, y + MIN, 1);
      w = x1 - x; hh = y1 - y;
    }
    const gb = [r4(x), r4(y), r4(w), r4(hh)];
    return { game_box: gb, game_zoom: 1, game_x: r4(gb[0] + gb[2] / 2), game_y: r4(gb[1] + gb[3] / 2) };
  }

  /** «Рамки на кадрі»: dragging the webcam frame (move or a corner) and the game area. */
  function startDrag(e) {
    const fed = $("vxFed");
    const r = fed.getBoundingClientRect();
    const handle = e.target.closest("i[data-h]");
    const onCam = e.target.closest("#vxCamB");
    const onGame = e.target.closest("#vxGameB");
    const onChat = e.target.closest("#vxChatB");
    if (!onCam && !onGame && !onChat) return;
    e.preventDefault();
    const x0 = (e.clientX - r.left) / r.width, y0 = (e.clientY - r.top) / r.height;
    const cam0 = onChat ? [...K.chatBox()] : camOf() ? [...camOf()] : null;  // the webcam and the chat frame are dragged alike
    const sp = curSp();
    const game = sp && sp.parts.find((p) => p.role === "game");
    const mode = onCam || onChat ? (handle ? handle.dataset.h : "move") : (handle ? "g:" + handle.dataset.h : "game");
    const gbEl = $("vxGameB");
    // the game frame as drawn now (whole-frame fractions): the drag changes it by pointer deltas
    const box0 = [parseFloat(gbEl.style.left) / 100, parseFloat(gbEl.style.top) / 100, parseFloat(gbEl.style.width) / 100, parseFloat(gbEl.style.height) / 100];
    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    const move = (ev) => {
      const dx = (ev.clientX - r.left) / r.width - x0, dy = (ev.clientY - r.top) / r.height - y0;
      if (mode === "game" || mode.startsWith("g:")) { liveLook(gameFree(box0, mode === "game" ? "" : mode.slice(2), x0 + dx, y0 + dy, dx, dy)); return; }
      let [x, y, w, h] = cam0;
      if (mode === "move") { x = clamp(x + dx, 0, 1 - w); y = clamp(y + dy, 0, 1 - h); }
      else {
        let x1 = x + w, y1 = y + h;
        if (mode.includes("w")) x = clamp(x + dx, 0, x1 - 0.04);
        if (mode.includes("e")) x1 = clamp(x1 + dx, x + 0.04, 1);
        if (mode.includes("n")) y = clamp(y + dy, 0, y1 - 0.04);
        if (mode.includes("s")) y1 = clamp(y1 + dy, y + 0.04, 1);
        w = x1 - x; h = y1 - y;
      }
      st.drag = { [onChat ? "chat" : "cam"]: [x, y, w, h] };
      placeBoxes();
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      if (mode === "game" || mode.startsWith("g:")) {
        if (st.live) commitLook({ game_box: st.live.game_box, game_zoom: st.live.game_zoom, game_x: st.live.game_x, game_y: st.live.game_y });
        return;
      }
      const d = st.drag;
      if (d && d.cam) saveStream({ cam: d.cam.map(r4) });
      if (d && d.chat) { st.drag = null; K.saveChatBox(d.chat.map(r4)); }
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }


  return { camOf, faceOf, camC, faceC, lookC, fullPt, streamOn, look, curSp, sceneAt, scenePlan, drawStream, renderStream, renderSel, resetSel, liveLook, undoLook, renderHist, commitLook, afterLook, applyToAll, dropOwn, drawSource, saveStream, redetect, setView, startDrag, placeBoxes };
};
