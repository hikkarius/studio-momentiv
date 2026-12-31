/* vx/windows.js — the windows of «Стрім» (webcam, game, chat, nick, added ones): moving and resizing them on the phone and
 * the panel at the right. A part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() with the kit K.
 * The layouts are only starting points. The first move, resize, corner or frame turns the look into «Моя»: its
 * `wins` are taken from the plan on the phone (VerticalGeometry.winsOf), so nothing jumps. Zoom and what is seen inside
 * stay settings of a layout while it is not «Моя». Geometry and its twin in Python: vertical_geometry.js, streamer.py. */
window.VxParts = window.VxParts || {};
VxParts.windows = (K) => {
  const { ctx, st, $, OW, OH, look, curSp, camC, camOf, fullPt, liveLook, commitLook, handlePoints, snapRect, showGuides, phoneXY, saveStream, setView, redetect, LOOK_DEFAULT, streamPlan, faceC, lookC, GRAB_PX } = K;
  const G = window.VerticalGeometry, { clampN } = G;
  const HANDLE = 48, MIN_W = 0.12, MIN_H = 0.06, STICK = 60;  // STICK: a picture standing against something leaves its place only after so many px
  const chatKit = () => K.chatWin;  // the chat's part is built after this one

  // ─── The windows ───
  const frameSize = () => st.plan.src || { w: st.stream.w, h: st.stream.h };
  /** Both pictures and the added windows as they stand now, ready to be written into the look (whole-frame fractions). */
  function winsNow(sp = curSp()) {
    const src = frameSize(), w = G.winsOf({ ...sp, look: look() }, camC(), src.w, src.h);
    if (sp.layout !== "free" && w.game) w.game.c = fullPt(w.game.c);
    return w;
  }
  const isExtra = (id) => /^x\d$/.test(id || "");
  const winOf = (wins, id) => (isExtra(id) ? wins.extra[+id[1]] : wins[id]);
  function put(wins, id, patch) {
    if (!isExtra(id)) return { ...wins, [id]: { ...wins[id], ...patch } };
    return { ...wins, extra: wins.extra.map((e, i) => (i === +id[1] ? { ...e, ...patch } : e)) };
  }
  const change = (id, patch) => { const w = winsNow(); if (winOf(w, id)) commitLook({ free: true, wins: put(w, id, patch) }); };
  const partOf = (sp, id) => sp && sp.parts.find((p) => p.id === id);
  /** Where a window is on the phone, px; the chat is one of them. */
  const rectOf = (sp, id) => (id === "chat" ? chatKit().rect() : (partOf(sp, id) || {}).dst || null);
  const others = (sp, id) => sp.parts.filter((p) => p.id !== id).map((p) => p.dst).concat(id === "chat" ? [] : [chatKit().rect()].filter(Boolean));

  /** The window d made k times larger around the point (ax, ay); it stays inside the phone and keeps its shape. */
  function scaled(d, k, ax, ay) {
    const s = clampN(k, Math.max(MIN_W / d[2], MIN_H / d[3]), Math.min(1 / d[2], 1 / d[3])), w = d[2] * s, h = d[3] * s;
    return [clampN(ax + (d[0] - ax) * s, 0, 1 - w), clampN(ay + (d[1] - ay) * s, 0, 1 - h), w, h];
  }
  const middle = (d) => [d[0] + d[2] / 2, d[1] + d[3] / 2];
  /** width : height of all there is to show in a window. */
  function aspectOf(id, wins) {
    const { w, h } = frameSize();
    if (id === "game") return w / h;
    if (id === "cam") { const b = G.camBox(camC(), w, h); return b[2] / b[3]; }
    const b = winOf(wins, id).b;
    return (b[2] * st.stream.w) / (b[3] * st.stream.h);
  }
  /** The window d with another shape: the same width and middle, inside the phone. */
  function shaped(d, aspect) {
    let w = d[2], h = (w * OW) / aspect / OH;
    if (h > 1) { w /= h; h = 1; }
    const [x, y] = middle(d);
    return [clampN(x - w / 2, 0, 1 - w), clampN(y - h / 2, 0, 1 - h), w, h];
  }

  // zoom and what is seen inside: in a layout they are its own settings
  const zoomOf = (id) => { const lk = look(); return lk.free ? (winOf(winsNow(), id) || { z: 1 }).z : id === "game" ? lk.game_zoom : lk.cam_zoom; };
  function zoomPatch(id, z) {
    const lk = look(), v = Math.round(clampN(z, 1, Math.max(3, lk.free ? zoomOf(id) : 3)) * 100) / 100;
    return lk.free || isExtra(id) ? { free: true, wins: put(winsNow(), id, { z: v }) } : { [id === "game" ? "game_zoom" : "cam_zoom"]: v };
  }
  /** The picture inside window `part` pulled by (dx, dy) px of the phone; start: the look and the windows when the drag began. */
  function panPatch(id, part, start, dx, dy) {
    const { w, h } = frameSize(), fx = -(dx / part.dst[2]) * part.src[2], fy = -(dy / part.dst[3]) * part.src[3];
    const cx = part.src[0] + part.src[2] / 2 + fx, cy = part.src[1] + part.src[3] / 2 + fy;
    if (id === "game") {
      const c = fullPt([clampN(cx, 0, 1), clampN(cy, 0, 1)]).map((v) => clampN(v, 0, 1));
      return start.free ? { wins: put(start.wins, id, { c }) } : { game_x: c[0], game_y: c[1] };
    }
    let box;
    if (id === "cam") box = G.camBox(camC(), w, h).map((v, i) => v / (i % 2 ? h : w));
    else box = winOf(lookC({ ...LOOK_DEFAULT, wins: start.wins }).wins, id).b;
    const c = [clampN((cx - box[0]) / box[2], 0, 1), clampN((cy - box[1]) / box[3], 0, 1)];
    if (start.free || id !== "cam") return { free: true, wins: put(start.wins, id, { c }) };
    // a layout counts the webcam's height from the face, a little above the middle
    return { cam_fx: c[0], cam_fy: clampN((part.src[1] + part.src[3] * 0.45 + fy - box[1]) / box[3], 0, 1) };
  }

  // ─── On the phone ───
  const SIDES = ([x, y, w, h]) => [["n", x + w / 2, y], ["s", x + w / 2, y + h], ["w", x, y + h / 2], ["e", x + w, y + h / 2]].map(([k, a, b]) => [k, clampN(a, 26, OW - 26), clampN(b, 26, OH - 26)]);
  const seamNow = (sp) => (sp.layout === "top" || sp.layout === "free" ? G.seamOf(rectOf(sp, "cam"), rectOf(sp, "game")) : null);
  /** What is under the point (x, y) of the 1080×1920 phone. */
  function phoneHit(x, y) {
    const sp = curSp();
    if (!sp || st.view !== "phone") return null;
    // grab areas are set in screen pixels, so a small phone does not make the targets tiny
    const k = OW / Math.max(120, $("vxCanvas").getBoundingClientRect().width);
    const grab = Math.max(HANDLE, GRAB_PX * k), near = Math.max(30, 12 * k), pad = Math.max(10, 8 * k);
    const inside = (r) => r && x >= r[0] && x <= r[0] + r[2] && y >= r[1] && y <= r[1] + r[3];
    const nk = sp.nick;
    if (nk && inside([nk.x - pad, nk.y - pad, nk.w + 2 * pad, nk.h + 2 * pad])) return { mode: "nick", id: "nick" };
    const sel = rectOf(sp, st.sel), within = inside(sel);
    // inside a small window the handles leave the middle free, else it could not be moved
    const gx = within ? Math.min(grab, sel[2] * 0.3) : grab, gy = within ? Math.min(grab, sel[3] * 0.3) : grab;
    if (sel) for (const [h, hx, hy] of handlePoints(sel)) if (Math.abs(x - hx) < gx && Math.abs(y - hy) < gy) return { mode: "corner", h, id: st.sel };
    const seam = seamNow(sp);
    if (seam !== null && Math.abs(y - seam) < near && !inside(chatKit().rect())) return { mode: "seam", id: "cam" };
    if (sel && st.sel !== "chat") {
      for (const [h, hx, hy] of SIDES(sel)) if (Math.abs(x - hx) < gx && Math.abs(y - hy) < gy) return { mode: "side", h, id: st.sel };
    }
    if (inside(chatKit().rect())) return { mode: "win", id: "chat" };
    const p = [...sp.parts].reverse().find((q) => inside(q.dst));
    return p ? { mode: "win", id: p.id } : null;
  }
  const GRIP = ["seam", "corner", "side", "nick"];  // these keep their hold even under the text
  function cursorAt(hit) {
    if (!hit) return "";
    if (hit.mode === "corner") return hit.h === "nw" || hit.h === "se" ? "nwse-resize" : "nesw-resize";
    if (hit.mode === "side") return hit.h === "n" || hit.h === "s" ? "ns-resize" : "ew-resize";
    if (hit.mode === "seam") return "ns-resize";
    if (hit.mode === "win" && hit.id !== st.sel) return "pointer";
    const r = rectOf(curSp(), hit.id);
    return hit.mode === "win" && r && r[2] >= OW - 1 && r[3] >= OH - 1 ? "grab" : "move";
  }

  /** A side pulled to v px: sticks to the phone's edges and middle and to the other windows. */
  function snapLine(v, along, sp, id, off) {
    const all = [0, along ? OW : OH, (along ? OW : OH) / 2, ...others(sp, id).flatMap((r) => (along ? [r[0], r[0] + r[2]] : [r[1], r[1] + r[3]]))];
    const best = off ? null : all.filter((l) => Math.abs(l - v) < 24).sort((a, b) => Math.abs(a - v) - Math.abs(b - v))[0];
    showGuides(along && best != null ? [best] : [], !along && best != null ? [best] : []);
    return best == null ? v : best;
  }

  function winDown(e, hit, x0, y0) {
    const before = st.sel;
    if (!hit) { select(null); return; }
    if (hit.id !== "nick") st.sel = hit.id;
    const picked = st.sel !== before;  // the first click only selects; a click on the selected picture plays/pauses
    if (picked) open(st.sel);
    renderSel();
    if (picked) toView();
    const ph = $("vxPhone"), id = hit.id, sp = curSp(), part = partOf(sp, id), r0 = rectOf(sp, id), lk = look();
    try { ph.setPointerCapture(e.pointerId); } catch (_) { /* pointer already released */ }
    const start = { free: !!lk.free, wins: winsNow(sp) }, nk = sp.nick;
    const d0 = r0 && [r0[0] / OW, r0[1] / OH, r0[2] / OW, r0[3] / OH], rest = r0 ? others(sp, id) : [];
    const setD = (d) => liveLook({ free: true, wins: put(start.wins, id, { d }) });
    let left = false;  // the window has left its place
    st.gesture = { moved: false };
    const move = (ev) => {
      const [x, y] = phoneXY(ev), dx = x - x0, dy = y - y0;
      if (!st.gesture.moved && Math.hypot(dx, dy) < 12) return;
      st.gesture.moved = true;
      ph.style.cursor = hit.mode === "win" ? "grabbing" : cursorAt(hit);
      if (hit.mode === "nick") {
        const [sx, sy] = snapRect(clampN(nk.x + dx, 0, OW - nk.w), clampN(nk.y + dy, 0, OH - nk.h), nk.w, nk.h, null, ev.altKey);
        liveLook({ nick_x: sx / OW, nick_y: sy / OH });
      } else if (hit.mode === "seam") {
        // the author's own game frame sets the heights by itself, so there the edge moves the windows, not the layout's share
        if (sp.layout === "top" && !lk.game_box) { liveLook({ share: clampN(y / OH, 0.22, 0.6) }); return; }
        const [a, b] = start.wins.cam.d[1] < start.wins.game.d[1] ? ["cam", "game"] : ["game", "cam"], da = start.wins[a].d, db = start.wins[b].d, end = db[1] + db[3];
        const at = clampN(y / OH, da[1] + 0.1, end - 0.1);
        liveLook({ free: true, wins: put(put(start.wins, a, { d: [da[0], da[1], da[2], at - da[1]] }), b, { d: [db[0], at, db[2], end - at] }) });
      } else if (hit.mode === "corner") {
        // the opposite corner stays where it is
        const ax = hit.h.includes("e") ? r0[0] : r0[0] + r0[2], ay = hit.h.includes("s") ? r0[1] : r0[1] + r0[3];
        const kx = Math.abs(x - ax) / r0[2], ky = Math.abs(y - ay) / r0[3];
        const d = scaled(d0, Math.abs(kx - 1) > Math.abs(ky - 1) ? kx : ky, ax / OW, ay / OH);
        if (id === "chat") chatKit().live(d); else setD(d);
      } else if (hit.mode === "side") {
        const along = hit.h === "w" || hit.h === "e", i = along ? 0 : 1, size = along ? OW : OH, least = along ? MIN_W : MIN_H;
        const v = snapLine(clampN(r0[i] + (hit.h === "e" || hit.h === "s" ? r0[i + 2] : 0) + (along ? dx : dy), 0, size), along, sp, id, ev.altKey) / size;
        const d = [...d0], end = d0[i] + d0[i + 2];
        if (hit.h === "e" || hit.h === "s") d[i + 2] = Math.max(least, v - d0[i]);
        else { d[i] = Math.min(v, end - least); d[i + 2] = end - d[i]; }
        setD(d);
      } else {
        // where the window has room it moves; one that fills the phone (or with Shift) shows another part of its picture
        const roomX = r0[2] < OW - 1, roomY = r0[3] < OH - 1, stuck = part && (r0[2] >= OW - 1 || r0[3] >= OH - 1);
        if (part && (ev.shiftKey || (!roomX && !roomY))) { liveLook(panPatch(id, part, start, dx, dy)); return; }
        const far = (v) => (stuck && !left && Math.abs(v) < STICK ? 0 : v), mx = roomX ? far(dx) : 0, my = roomY ? far(dy) : 0;
        if (part && !left && !mx && !my) { liveLook(panPatch(id, part, start, roomX ? 0 : dx, roomY ? 0 : dy)); return; }
        left = true;
        const [sx, sy] = snapRect(clampN(r0[0] + mx, 0, OW - r0[2]), clampN(r0[1] + my, 0, OH - r0[3]), r0[2], r0[3], rest, ev.altKey);
        const d = [sx / OW, sy / OH, d0[2], d0[3]];
        if (id === "chat") chatKit().live(d); else setD(d);
      }
    };
    const up = () => {
      for (const [n, f] of [["pointermove", move], ["pointerup", up], ["pointercancel", up]]) ph.removeEventListener(n, f);
      ph.style.cursor = "";
      showGuides([], []);
      const moved = st.gesture && st.gesture.moved;
      st.gesture = null;
      if (moved || picked) st.suppressClick = true;
      if (moved) {
        const l = st.live;
        st.live = null;
        if (id === "chat") chatKit().keep(); else if (l) commitLook(l);
      }
      renderSel();
    };
    for (const [n, f] of [["pointermove", move], ["pointerup", up], ["pointercancel", up]]) ph.addEventListener(n, f);
  }

  /** Mouse wheel over a picture: zoom inside it (kept 0.5 s after the last notch). */
  function winWheel(e, hit) {
    if (!hit || !partOf(curSp(), hit.id)) return;
    e.preventDefault();
    if (st.sel !== hit.id) { st.sel = hit.id; open(hit.id); }
    liveLook(zoomPatch(hit.id, zoomOf(hit.id) + (e.deltaY < 0 ? 0.1 : -0.1)));
    keepSoon();
  }
  const keepLive = () => { clearTimeout(st.wheelTimer); const l = st.live; st.live = null; if (l) commitLook(l); };
  const keepSoon = () => { clearTimeout(st.wheelTimer); st.wheelTimer = setTimeout(keepLive, 500); };

  const isFull = (r) => r[2] >= OW - 1 && r[3] >= OH - 1;
  const sizeText = (r) => (isFull(r) ? "на весь екран" : `${Math.round((r[2] / OW) * 100)}%`);
  const nameOf = (id) => (id === "cam" ? "Вебка" : id === "chat" ? "Чат" : id === "game" ? (camOf() ? "Гра" : "Відео") : `Вікно ${+id[1] + 1}`);

  /** The box with handles over the selected window. */
  function renderSel() {
    renderWins();
    const el = $("vxSel"), sp = curSp(), r = st.view === "phone" && sp ? rectOf(sp, st.sel) : null;
    el.hidden = !r || (!ctx.video().paused && !st.gesture);
    if (el.hidden) return;
    const [x, y, w, h] = r;
    Object.assign(el.style, { left: `${(x / OW) * 100}%`, top: `${(y / OH) * 100}%`, width: `${(w / OW) * 100}%`, height: `${(h / OH) * 100}%` });
    el.classList.toggle("game", st.sel !== "cam");
    el.classList.toggle("attop", y <= 0);  // the chip goes under the top handles, never over them
    const small = w < 620 || h < 420;  // a small window: the chip stands beside it, not over its handles
    const room = y + h < OH - 50 * (OW / Math.max(120, $("vxCanvas").getBoundingClientRect().width));
    el.classList.toggle("under", small && room);
    el.classList.toggle("above", small && !room);
    $("vxSelChip").style.left = small ? `${((clampN(x + w / 2, 270, OW - 270) - x) / w) * 100}%` : "";
    for (const [name, hx, hy] of [...handlePoints(r), ...SIDES(r)]) {
      const i = el.querySelector(`i[data-h="${name}"]`);
      i.hidden = name.length === 1 && (st.sel === "chat" || (name === "n" || name === "s" ? w : h) < 150);
      i.style.left = `${((hx - x) / Math.max(1, w)) * 100}%`;
      i.style.top = `${((hy - y) / Math.max(1, h)) * 100}%`;
    }
    const z = st.sel === "chat" ? 1 : zoomOf(st.sel);
    $("vxSelName").textContent = nameOf(st.sel);
    $("vxSelPct").textContent = sizeText(r) + (z > 1.005 ? ` · зум ${Math.round(z * 100)}%` : "");
  }

  /** «↺»: the window where its layout puts it. */
  function resetSel(id = st.sel) {
    if (id === "chat") { chatKit().reset(); return; }
    const lk = look(), src = frameSize();
    if (isExtra(id)) { const w = winsNow(); change(id, { d: shaped([0.25, 0.35, 0.5, 0.2], aspectOf(id, w)), c: [0.5, 0.5], z: 1 }); return; }
    if (!lk.free) {
      const d = LOOK_DEFAULT, fw = { ...(lk.full_win || {}) };
      Object.keys(fw).filter((k) => k.startsWith(id === "cam" ? "cam_" : "game_")).forEach((k) => delete fw[k]);
      commitLook(id === "cam" ? { cam_zoom: 1, cam_fx: null, cam_fy: null, share: d.share, pip_x: d.pip_x, pip_y: d.pip_y, pip_w: d.pip_w, full_win: fw }
        : { game_zoom: 1, game_x: 0.5, game_y: 0.5, game_box: null, game_w: null, game_cx: 0.5, game_cy: 0.5, full_win: fw });
      return;
    }
    const plan = streamPlan(camC(), faceC(), src.w, src.h, { ...LOOK_DEFAULT, layout: lk.layout }), w = G.winsOf(plan, camC(), src.w, src.h)[id];
    if (w) change(id, { d: w.d, z: w.z, c: id === "game" ? fullPt(w.c) : w.c });
  }

  // ─── At the right: all the windows, or in their place the settings of the picked one ───
  let opened = "", more = false;
  const open = (id) => { opened = id || ""; };
  const toView = () => $("vxWinCard").scrollIntoView({ block: "nearest" });  // a low screen: the settings stand under the fold
  function select(id) { st.sel = id; open(id); renderSel(); }
  const rows = () => ["cam", "game", ...((look().wins || {}).extra || []).map((_, i) => `x${i}`), "chat", "nick"];

  /** The windows of «Моя»: the remembered ones, else as they stand now. */
  const mine = () => { const w = look().wins || {}; return w.cam || w.game ? w : winsNow(); };
  /** Not on the phone: hidden by its eye, or there is nothing to show. */
  function isOff(id, sp) {
    const lk = look();
    if (id === "chat") return !chatKit().on();
    if (id === "nick") return !lk.nick || !!lk.nick_off;
    if (id === "cam" && !camOf()) return true;
    return !partOf(sp, id);
  }
  function eye(id) {
    const lk = look(), sp = curSp();
    if (isOff(id, sp) && id !== "nick") st.sel = id;  // shown again: it is the one to work with
    if (id === "chat") { chatKit().toggle(); return; }
    if (id === "nick") {
      if (!lk.nick) { open("nick"); renderSel(); $("vxNick").focus(); return; }
      commitLook({ nick_off: !lk.nick_off });
      return;
    }
    if (id === "cam" && !camOf()) { markCam(); return; }
    if (isExtra(id) && !lk.free) { commitLook({ free: true, wins: put(mine(), id, { off: undefined }) }); return; }  // it lives in «Моя»
    const wins = winsNow(sp), off = !isOff(id, sp), mate = id === "cam" ? "game" : "cam";
    let next = put(wins, id, { off: off || undefined });
    // one on the other: the one that stays takes the whole place, and gives it back
    if (!isExtra(id) && wins[mate] && wins[id] && !wins[mate].off) {
      const a = wins[id].d, b = wins[mate].d, wide = a[2] > 0.99;
      if (off && G.seamOf(rectOf(sp, id), rectOf(sp, mate)) !== null) next = put(next, mate, { d: [b[0], Math.min(a[1], b[1]), b[2], Math.min(1, a[3] + b[3])] });
      else if (!off && wide && b[3] > 0.99 && a[3] < 0.95) {
        if (a[1] < 0.01) next = put(next, mate, { d: [0, a[3], 1, 1 - a[3]] });
        else if (a[1] + a[3] > 0.99) next = put(next, mate, { d: [0, 0, 1, a[1]] });
      }
    }
    if (off && st.sel === id) st.sel = null;
    commitLook({ free: true, wins: next });
  }

  function renderWins() {
    if (!st.opts || st.opts.frame !== "stream") return;
    const sp = curSp(), lk = look(), box = $("vxWinTabs"), ids = rows(), cam = !!camOf(), extra = ids.filter(isExtra);
    if (opened && !ids.includes(opened)) opened = "";
    $("vxLayCard").hidden = box.hidden = $("vxEnd").hidden = !!opened;
    $("vxWinCard").hidden = !opened;
    // the added windows come and go; the other tiles are always there
    if (box.dataset.n !== String(extra.length)) {
      box.querySelectorAll("[data-x]").forEach((t) => t.remove());
      extra.forEach((id) => {
        const t = box.querySelector('[data-w="nick"]').cloneNode(true);
        t.dataset.w = id; t.dataset.x = "1";
        t.querySelector("use").setAttribute("href", "#i-frame");
        $("vxWinAdd").before(t);
      });
      box.dataset.n = String(extra.length);
    }
    for (const id of ids) {
      const t = box.querySelector(`[data-w="${id}"]`), off = isOff(id, sp);
      t.classList.toggle("off", off);
      t.title = off ? "Зараз не видно" : "";
      t.querySelector("b").textContent = id === "nick" ? "Нік" : nameOf(id);
    }
    $("vxWinAdd").hidden = extra.length >= G.EXTRA_MAX;
    if (!opened) return;
    const hidden = isOff(opened, sp), eyeB = $("vxWinEye"), name = opened === "nick" ? "Нік" : nameOf(opened);
    $("vxWinName").textContent = name;
    $("vxWinSays").textContent = !hidden && opened !== "chat" ? "" : opened === "nick" ? (lk.nick ? "сховано" : "")
      : opened === "cam" && !cam ? (st.stream ? "немає" : "шукаю…") : opened === "chat" ? chatKit().says("") : "сховано";
    eyeB.setAttribute("aria-pressed", String(!hidden));
    eyeB.title = hidden ? "Показати" : "Сховати";
    eyeB.setAttribute("aria-label", `${eyeB.title}: ${name}`);
    $("vxWinDel").hidden = !isExtra(opened);
    $("vxChatBody").hidden = opened !== "chat";
    $("vxNickBody").hidden = opened !== "nick";
    const body = $("vxWinBody"), of = opened === "cam" || opened === "game" || isExtra(opened) ? opened : "";
    body.hidden = !of;
    if (!of) return;
    const wins = sp ? winsNow(sp) : { extra: [] }, w = winOf(wins, of), seen = !!(sp && partOf(sp, of));
    body.querySelectorAll("[data-for]").forEach((el) => { el.hidden = !el.dataset.for.split(" ").includes(of[0] === "x" ? "x" : of); });
    body.querySelectorAll("[data-seen]").forEach((el) => { el.hidden = !seen; });
    $("vxWinMore").setAttribute("aria-expanded", String(more));
    $("vxWinExtra").hidden = !seen || !more;
    if (!$("vxCamHint").textContent) $("vxCamHint").hidden = true;
    if (of === "cam") $("vxDivRow").hidden = !sp || !seen || !(lk.layout === "full" && !lk.free) && seamNow(sp) === null;
    $("vxDivCol").hidden = $("vxDivRow").hidden || of !== "cam" || !lk.divider;
    if (!seen || !w) return;
    const size = $("vxWinSize"), zoom = $("vxWinZoom"), z = zoomOf(of), pct = Math.round(w.d[2] * 100);
    size.max = String(Math.floor(100 * w.d[2] * Math.min(1 / w.d[2], 1 / w.d[3]) + 0.01));
    if (document.activeElement !== size || !st.live) size.value = String(pct);
    $("vxWinSizeV").value = `${pct}%`;
    if (document.activeElement !== zoom || !st.live) zoom.value = String(Math.round(z * 100));
    $("vxWinZoomV").value = `${Math.round(z * 100)}%`;
    document.querySelectorAll("#vxCamRound button").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.v === "1") === w.r)));
    document.querySelectorAll("#vxCamFrame button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === w.f)));
    document.querySelectorAll("#vxDivCol button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === lk.frame)));
    $("vxCamDiv").checked = lk.divider;
  }
  /** Corners and frame: «Гра на весь екран» has them for the webcam among its own settings. */
  function setStyle(id, patch) {
    const lk = look();
    if (id === "cam" && !lk.free && lk.layout === "pip") commitLook("r" in patch ? { round: patch.r } : { frame: patch.f });
    else change(id, patch);
  }

  function markCam() {
    if (st.stream && !camOf()) saveStream({ cam: st.stream.cam || [0.02, 0.66, 0.26, 0.3] });
    st.sel = "cam"; open("cam");
    setView("frame");
  }
  function addWin() {
    if (!curSp()) return;
    const wins = winsNow(), b = [0.35, 0.35, 0.3, 0.3], n = wins.extra.length;
    const asp = (b[2] * st.stream.w) / (b[3] * st.stream.h), taken = [rectOf(curSp(), "cam"), chatKit().rect(), ...curSp().parts.filter((p) => p.role === "extra").map((p) => p.dst)].filter(Boolean);
    const tries = [0.45, 0.6, 0.78, 0.3, 0.05].map((y) => shaped([0.25, y, 0.5, 0.2], asp));  // where nothing else stands
    const d = tries.find((t) => taken.every((r) => (t[1] + t[3]) * OH <= r[1] || t[1] * OH >= r[1] + r[3])) || tries[0];
    st.sel = `x${n}`; open(st.sel);
    commitLook({ free: true, wins: { ...wins, extra: [...wins.extra, { d, b, c: [0.5, 0.5], z: 1, r: true, f: "white" }] } });
    setView("frame");
  }

  /** An added window goes away for good (Ctrl+Z brings it back). */
  function delWin(id) {
    const lk = look(), wins = lk.free ? winsNow() : lk.wins, i = +id[1];
    if (!wins || !wins.extra[i]) return;
    st.sel = null; open("");
    commitLook({ wins: { ...wins, extra: wins.extra.filter((_, k) => k !== i) } });  // a ready layout stays on
    ctx.toast("Вікно видалено. Ctrl+Z поверне");
  }

  /** The shown piece of the source was framed anew in «Рамки на кадрі»: the window takes its shape. box: whole-frame fractions. */
  function framed(id, box, live) {
    const wins = live.wins, w = winOf(wins, id), asp = (box[2] * st.stream.w) / (box[3] * st.stream.h), d = shaped(live.d, asp);
    if (isExtra(id)) return { free: true, wins: put(wins, id, { b: box, d, c: [0.5, 0.5], z: 1 }) };
    const src = frameSize(), most = G.fit(asp, [0, 0, src.w, src.h], [0, 0])[2];
    return { free: true, wins: put(wins, id, { d, c: [box[0] + box[2] / 2, box[1] + box[3] / 2], z: Math.max(1, most / (box[2] * st.stream.w)), off: w.off }) };
  }

  function wireWins() {
    $("vxWinTabs").addEventListener("click", (e) => {
      const tab = e.target.closest("[data-w]");
      if (!tab) return;
      const id = tab.dataset.w;
      open(id);
      st.sel = id !== "nick" && !isOff(id, curSp()) ? id : null;
      renderSel();
      toView();
    });
    $("vxWinAdd").addEventListener("click", addWin);
    $("vxLay").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      const lk = look(), v = b.dataset.v;
      if (v !== "free" && (lk.free || lk.layout !== v)) commitLook({ layout: v, free: false });
      else if (v !== "free") commitLook(Object.fromEntries(G.SIZE_KEYS.map((k) => [k, LOOK_DEFAULT[k]])));  // the layout again: its sizes as at first
      else if (!lk.free) commitLook({ free: true, wins: mine() });
    });
    const now = () => winOf(winsNow(), opened);
    $("vxWinSize").addEventListener("input", (e) => {
      const w = now();
      if (w) liveLook({ free: true, wins: put(winsNow(), opened, { d: scaled(w.d, e.target.value / 100 / w.d[2], ...middle(w.d)) }) });
    });
    $("vxWinZoom").addEventListener("input", (e) => liveLook(zoomPatch(opened, e.target.value / 100)));
    for (const id of ["vxWinSize", "vxWinZoom"]) $(id).addEventListener("change", keepLive);
    $("vxWinMore").addEventListener("click", () => { more = !more; renderSel(); });
    $("vxWinWhole").addEventListener("click", () => { const w = now(); if (w) change(opened, { d: shaped(w.d, aspectOf(opened, winsNow())), z: 1, c: [0.5, 0.5] }); });
    $("vxWinFill").addEventListener("click", () => { if (now()) change(opened, { d: [0, 0, 1, 1] }); });
    $("vxWinPick").addEventListener("click", () => (opened === "cam" ? markCam() : setView("frame")));
    $("vxWinBack").addEventListener("click", () => select(null));
    const pop = (on) => { $("vxEndPop").hidden = !on; $("vxEndMore").setAttribute("aria-expanded", String(on)); };
    $("vxEndMore").addEventListener("click", () => pop($("vxEndPop").hidden));
    $("vxEndPop").addEventListener("click", (e) => { if (e.target.closest("button")) pop(false); });
    document.addEventListener("pointerdown", (e) => { if (!$("vxEndPop").hidden && !e.target.closest(".vx-endm")) pop(false); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("vxEndPop").hidden) { pop(false); $("vxEndMore").focus(); } });
    $("vxEndCrop").addEventListener("click", () => $("vxCropOpen").click());
    $("vxWinDel").addEventListener("click", () => delWin(opened));
    $("vxWinEye").addEventListener("click", () => eye(opened));
    // Delete: the added window goes away (a hidden one too, it is picked only at the right), the others have only their eye
    const delId = () => st.sel || opened;
    document.addEventListener("keydown", (e) => {
      if ((e.key !== "Delete" && e.key !== "Backspace") || e.ctrlKey || e.metaKey || e.altKey || !isExtra(delId()) || st.tsel || !st.opts || st.opts.frame !== "stream") return;
      if ($("edVx").hidden || $("editor").hidden || $("vxStream").offsetParent === null || document.querySelector(".ask-dialog")) return;
      const t = e.target;
      if (t.isContentEditable || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || (t.tagName === "INPUT" && t.type !== "range")) return;
      e.preventDefault();
      delWin(delId());
    });
    $("vxCamFind").addEventListener("click", redetect);
    $("vxCamRound").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setStyle(opened, { r: b.dataset.v === "1" }); });
    $("vxCamFrame").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setStyle(opened, { f: b.dataset.v }); });
    $("vxCamDiv").addEventListener("change", (e) => commitLook({ divider: e.target.checked }));
    $("vxDivCol").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) commitLook({ frame: b.dataset.v }); });
    $("vxSelReset").addEventListener("click", (e) => { e.stopPropagation(); resetSel(); });
    $("vxSelReset").addEventListener("pointerdown", (e) => e.stopPropagation());
  }
  return { phoneHit, winDown, winWheel, cursorAt, GRIP, renderSel, resetSel, wireWins, winsNow, framed };
};
