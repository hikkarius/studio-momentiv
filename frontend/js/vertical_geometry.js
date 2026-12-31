/**
 * vertical_geometry.js — the pure geometry of «Стрім: вебка + гра» for the phone preview:
 * look defaults and limits, framing (fit), the game window, the nickname size, streamPlan().
 * streamPlan() is the twin of streamer.plan() on the server. Split out of vertical.js; no behaviour change.
 * Loaded before vertical.js, which takes these names from window.VerticalGeometry.
 */
window.VerticalGeometry = (function () {
  const OW = 1080, OH = 1920;
  const LOOK_DEFAULT = { layout: "top", share: 0.34, cam_zoom: 1, game_zoom: 1, cam_fx: null, cam_fy: null, game_x: 0.5, game_y: 0.5,
    pip_x: 0.04, pip_y: 0.035, pip_w: 0.48, game_w: null, game_cx: 0.5, game_cy: 0.5, game_box: null, full_win: null, round: false, frame: "white", divider: false,
    nick: "", nick_style: "twitch", nick_x: null, nick_y: null };
  const SIZE_KEYS = ["share", "cam_zoom", "game_zoom", "cam_fx", "cam_fy", "game_x", "game_y", "pip_x", "pip_y", "pip_w", "game_w", "game_cx", "game_cy", "game_box", "full_win"];
  // «Моя» (streamer.LOOK_EXTRA): keys a look has only when they are set
  const WIN_MIN = 0.1, WIN_ZOOM_MAX = 16, EXTRA_MAX = 3;
  const FRAME_COLORS = { none: null, white: "FFFFFF", cam: "9146FF", gold: "E6C068" };
  const PIP_POS = 80;  // where the subtitles stand by default (streamer.PIP_POS)
  /** Subtitles never stand on the streamer's face by default: over the webcam window they go right above it (streamer._off_window). */
  function offWindow(pos, y, h) {
    const above = (100 * y) / OH - 6;
    return (100 * y) / OH < pos + 5 && (100 * (y + h)) / OH > pos - 5 && above >= 20 ? Math.round(10 * above) / 10 : pos;
  }
  const PIP_BORDER = 6, PIP_RADIUS = 28, NICK_TOP = [36, 48];
  // streamer.NICK_STYLES: canvas font, size, uppercase, padding x, padding y, icon width
  const NICK_STYLES = { twitch: ["900", "VX Rubik Black", 42, false, 18, 8, 44], neon: ["900", "VX Unbounded", 38, true, 12, 10, 0],
    pill: ["900", "VX Montserrat", 40, false, 26, 8, 0], bold: ["900", "VX Rubik Black", 52, true, 8, 4, 0], tape: ["600", "VX Oswald", 48, true, 20, 4, 0] };
  let measureCtx = null;
  function nickSize(text, style) {
    const [wt, font, size, up, px, py, icon] = NICK_STYLES[style] || NICK_STYLES.twitch;
    measureCtx = measureCtx || document.createElement("canvas").getContext("2d");
    measureCtx.font = `${wt} ${size}px "${font}"`;
    return [Math.round(measureCtx.measureText(up ? text.toUpperCase() : text).width + 2 * px + icon), Math.round(size * 1.25) + 2 * py];
  }
  const clampN = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const even = (v) => Math.max(2, Math.floor(Math.round(v) / 2) * 2);
  const r4 = (v) => Math.round(v * 10000) / 10000;

  /** Same ranges as streamer.clean_look. */
  const FULL_WIN_RANGES = { cam_w: [0.25, 1], cam_x: [0, 1], cam_y: [0, 1], game_w: [0.2, 4], game_cx: [-1, 2], game_cy: [-1, 2] };
  /** «Вебка + вся гра» windows the user moved (twin of streamer._clean_full_win); nothing → null (the preset). */
  function cleanFullWin(v) {
    if (!v || typeof v !== "object") return null;
    const out = {};
    for (const [k, [lo, hi]] of Object.entries(FULL_WIN_RANGES)) {
      const n = v[k] === null || v[k] === undefined ? NaN : Number(v[k]);
      if (Number.isFinite(n)) out[k] = Math.round(clampN(n, lo, hi) * 1e4) / 1e4;
    }
    return Object.keys(out).length ? out : null;
  }
  const GAME_BOX_MIN = 0.06;
  /** Twin of streamer.clean_game_box: the free game frame [x, y, w, h] (fractions of the whole frame) or null (auto). */
  function cleanGameBox(v) {
    if (!Array.isArray(v) || v.length !== 4) return null;
    const n = v.map((t) => (t === null || t === "" || typeof t === "boolean" ? NaN : Number(t)));
    if (!n.every(Number.isFinite)) return null;
    const x = clampN(n[0], 0, 1 - GAME_BOX_MIN), y = clampN(n[1], 0, 1 - GAME_BOX_MIN);
    const w = clampN(n[2], GAME_BOX_MIN, 1 - x), h = clampN(n[3], GAME_BOX_MIN, 1 - y);
    return [x, y, w, h].map((t) => Math.round(t * 1e4) / 1e4);
  }
  const nums = (v, n) => (Array.isArray(v) && v.length === n && v.every((t) => typeof t === "number" && Number.isFinite(t)) ? v : null);
  const fine = (t, k) => Math.round(t * k) / k;
  /** Twin of streamer._clean_win: one window of «Моя», always inside the phone. */
  function cleanWin(v, ownBox = false) {
    const d = v && typeof v === "object" ? nums(v.d, 4) : null, b = d && ownBox ? cleanGameBox(v.b) : null;
    if (!d || (ownBox && !b)) return null;
    const w = clampN(d[2], WIN_MIN, 1), h = clampN(d[3], WIN_MIN / 2, 1), c = nums(v.c, 2) || [0.5, 0.5], z = (nums([v.z], 1) || [1])[0];
    const out = { d: [clampN(d[0], 0, 1 - w), clampN(d[1], 0, 1 - h), w, h].map((t) => fine(t, 1e5)), c: c.map((t) => fine(clampN(t, 0, 1), 1e4)),
      z: fine(clampN(z, 1, WIN_ZOOM_MAX), 1e4), r: v.r === true, f: typeof v.f === "string" && v.f in FRAME_COLORS ? v.f : "none" };
    if (v.off === true) out.off = true;
    if (ownBox) out.b = b;
    return out;
  }
  function cleanWins(v) {
    if (!v || typeof v !== "object" || Array.isArray(v)) return null;
    const out = {};
    for (const k of ["cam", "game"]) { const w = cleanWin(v[k]); if (w) out[k] = w; }
    out.extra = (Array.isArray(v.extra) ? v.extra : []).slice(0, EXTRA_MAX).map((e) => cleanWin(e, true)).filter(Boolean);
    return out.cam || out.game || out.extra.length ? out : null;
  }
  function cleanLook(raw) {
    const o = { ...LOOK_DEFAULT, ...(raw || {}) };
    const wins = cleanWins(o.wins), on = { free: o.free === true && !!wins, nick_off: o.nick_off === true };
    delete o.wins;
    if (wins) o.wins = wins;
    for (const k of Object.keys(on)) { delete o[k]; if (on[k]) o[k] = true; }
    const num = (k, lo, hi, nullable) => {
      if (nullable && (o[k] === null || o[k] === undefined)) { o[k] = null; return; }
      const v = Number(o[k]);
      o[k] = Number.isFinite(v) ? clampN(v, lo, hi) : LOOK_DEFAULT[k];
    };
    if (!["top", "full", "pip"].includes(o.layout)) o.layout = "top";
    num("share", 0.22, 0.6); num("cam_zoom", 1, 3); num("game_zoom", 1, 3);
    num("cam_fx", 0, 1, true); num("cam_fy", 0, 1, true); num("game_x", 0, 1); num("game_y", 0, 1);
    num("pip_w", 0.25, 1); num("pip_x", 0, 1); num("pip_y", 0, 1); num("nick_x", 0, 1, true); num("nick_y", 0, 1, true);
    num("game_w", 0.2, 4, true); num("game_cx", -1, 2); num("game_cy", -1, 2);
    o.game_box = cleanGameBox(o.game_box);
    o.full_win = cleanFullWin(o.full_win);
    if (!(o.nick_style in NICK_STYLES)) o.nick_style = "twitch";
    if (!(o.frame in FRAME_COLORS)) o.frame = "white";
    o.round = !!o.round; o.divider = !!o.divider;
    o.nick = String(o.nick || "").replace(/[{}\\\n\r]/g, "").trim().slice(0, 30);
    return o;
  }

  function fit(aspect, box, focus, zoom = 1, bias = 0.45) {
    const [bx, by, bw, bh] = box;
    let w, h;
    if (bw / bh > aspect) { w = bh * aspect; h = bh; } else { w = bw; h = bw / aspect; }
    w /= zoom; h /= zoom;
    return [clampN(focus[0] - w / 2, bx, bx + bw - w), clampN(focus[1] - h * bias, by, by + bh - h), w, h];
  }

  const WIN_KEEP = 120;  // px of the game window that always stay on the phone
  /** Twin of streamer._game_window(): «Гра на весь екран», the game as a 16:9 window (game_w null = the whole phone). */
  function gameWindow(lk, frame, focus) {
    const W = frame[2], H = frame[3];
    const shown = fit(W / H, frame, focus, lk.game_zoom, 0.5);
    const r1 = (v) => Math.round(v * 10) / 10;
    if (lk.game_w === null) {
      const r = fit(OW / OH, frame, focus, lk.game_zoom, 0.5), k = OH / r[3];
      return { src: r, dst: [0, 0, OW, OH], win: [(shown[0] - r[0]) * k, (shown[1] - r[1]) * k, shown[2] * k, shown[3] * k].map(r1), bg: false };
    }
    const ww = lk.game_w * OW, wh = ww * shown[3] / shown[2];
    const cx = clampN(lk.game_cx * OW, WIN_KEEP - ww / 2, OW - WIN_KEEP + ww / 2), cy = clampN(lk.game_cy * OH, WIN_KEEP - wh / 2, OH - WIN_KEEP + wh / 2);
    const wx = cx - ww / 2, wy = cy - wh / 2;
    const x0 = Math.max(0, wx), y0 = Math.max(0, wy), x1 = Math.min(OW, wx + ww), y1 = Math.min(OH, wy + wh);
    const src = [shown[0] + (x0 - wx) / ww * shown[2], shown[1] + (y0 - wy) / wh * shown[3], (x1 - x0) / ww * shown[2], (y1 - y0) / wh * shown[3]];
    const covers = x0 <= 0 && y0 <= 0 && x1 >= OW && y1 >= OH;
    return { src, dst: covers ? [0, 0, OW, OH] : [x0, y0, x1 - x0, y1 - y0], win: [wx, wy, ww, wh].map(r1), bg: !covers };
  }

  /** Twin of streamer._win_px: a window of «Моя» in even px; windows that share an edge still share it. */
  function winPx(d) {
    const [x0, y0, x1, y1] = [d[0] * OW, d[1] * OH, (d[0] + d[2]) * OW, (d[1] + d[3]) * OH].map((v) => 2 * Math.round(v / 2));
    return [x0, y0, x1 - x0, y1 - y0];
  }
  /** Twin of streamer._seam: where the webcam and the game stand one right on the other, almost as wide as the phone. */
  function seamOf(cam, game) {
    if (!cam || !game || Math.min(cam[2], game[2]) < OW * 0.9) return null;
    for (const [top, low] of [[cam, game], [game, cam]]) if (Math.abs(top[1] + top[3] - low[1]) <= 6) return low[1];
    return null;
  }
  /** Twin of streamer.default_win: the window of a picture that «Моя» does not know yet. */
  const defaultWin = (role, box) => cleanWin({ d: role === "game" ? [0, 0, 1, 1] : [0.04, 0.035, 0.48, 0.48 * OW * box[3] / box[2] / OH] });
  /** The webcam frame without the overlay's own border line, px of the source: what a window's «c» counts in. */
  function camBox(cam, W, H) {
    const cb = [cam[0] * W, cam[1] * H, cam[2] * W, cam[3] * H], m = 0.004 * W;
    return cb[2] > 8 * m && cb[3] > 8 * m ? [cb[0] + m, cb[1] + m, cb[2] - 2 * m, cb[3] - 2 * m] : cb;
  }
  /** Any plan as windows of «Моя», so that the first touch moves nothing. The game's «c» is in the plan's own (trimmed) frame. */
  function winsOf(sp, cam, W, H) {
    const lk = sp.look, out = { extra: [], ...(lk.wins || {}) };
    if (sp.layout === "free") {
      if (!out.game) out.game = defaultWin("game");
      if (cam && !out.cam) out.cam = defaultWin("cam", camBox(cam, W, H));
      return out;
    }
    for (const p of sp.parts) {
      const box = p.role === "cam" ? camBox(cam, W, H) : [0, 0, W, H], [x, y, w, h] = [p.src[0] * W, p.src[1] * H, p.src[2] * W, p.src[3] * H];
      const most = fit(w / h, box, [0, 0])[2], pip = p.role === "cam" && sp.layout === "pip";
      out[p.role] = { d: [p.dst[0] / OW, p.dst[1] / OH, p.dst[2] / OW, p.dst[3] / OH], c: [(x + w / 2 - box[0]) / box[2], (y + h / 2 - box[1]) / box[3]],
        z: most / w, r: pip && lk.round, f: pip ? lk.frame : "none" };
    }
    return out;
  }

  /** Twin of streamer.plan(): the same parts for the live preview (the render uses the Python one). */
  function streamPlan(cam, face, W, H, look) {
    const lk = cleanLook(look);
    const layout = lk.free ? "free" : cam ? lk.layout : "game";
    const gf = [lk.game_x * W, lk.game_y * H];
    const frame = [0, 0, W, H];
    const gbx = lk.game_box;
    const gframe = gbx ? [gbx[0] * W, gbx[1] * H, gbx[2] * W, gbx[3] * H] : frame;
    let cb = null, f = null, m = 0;
    if (cam) {
      cb = [cam[0] * W, cam[1] * H, cam[2] * W, cam[3] * H];
      m = 0.004 * W;
      if (cb[2] > 8 * m && cb[3] > 8 * m) cb = [cb[0] + m, cb[1] + m, cb[2] - 2 * m, cb[3] - 2 * m];
      if (lk.cam_fx !== null && lk.cam_fy !== null) f = [cb[0] + lk.cam_fx * cb[2], cb[1] + lk.cam_fy * cb[3]];
      else if (face) f = [face[0] * W, face[1] * H];
      else f = [cb[0] + cb[2] / 2, cb[1] + cb[3] / 2];
      f = [clampN(f[0], cb[0], cb[0] + cb[2]), clampN(f[1], cb[1], cb[1] + cb[3])];
    }
    const color = FRAME_COLORS[lk.frame];
    const frac = (b) => [b[0] / W, b[1] / H, b[2] / W, b[3] / H];
    const part = (role, src, dst, border = 0, radius = 0, col = null) => ({ role, id: role, src: frac(src), dst: dst.map((v) => Math.trunc(v)), border, radius, color: border ? col || color : null });
    const parts = [];
    let bg = false, pos = null, hookPos = null, divider = null, at = null, camOff = false;
    if (layout === "free") {
      const wins = lk.wins, camWin = cam ? wins.cam || defaultWin("cam", cb) : null, seen = {};
      camOff = !!(camWin && camWin.off);
      const todo = [["game", "game", wins.game || defaultWin("game"), frame], ["cam", "cam", camWin, cb]];
      wins.extra.forEach((w, i) => todo.push(["extra", `x${i}`, w, [w.b[0] * W, w.b[1] * H, w.b[2] * W, w.b[3] * H]]));
      for (const [role, id, win, box] of todo) {
        if (!win || win.off) continue;
        const dst = winPx(win.d), col = FRAME_COLORS[win.f], b = col ? PIP_BORDER : 0;
        const c = role === "game" ? [win.c[0] * W, win.c[1] * H] : [box[0] + win.c[0] * box[2], box[1] + win.c[1] * box[3]];
        parts.push({ ...part(role, fit((dst[2] - 2 * b) / (dst[3] - 2 * b), box, c, win.z, 0.5), dst, b, win.r ? PIP_RADIUS : 0, col), id });
        if (role !== "extra") seen[role] = dst;
      }
      parts.sort((p, q) => q.dst[2] * q.dst[3] - p.dst[2] * p.dst[3]);  // a small picture is never lost behind a big one
      const cd = seen.cam, gd = seen.game, seam = seamOf(cd, gd);
      bg = !(parts.some((p) => p.dst[2] === OW && p.dst[3] === OH && !p.radius)
        || (seam !== null && Math.min(cd[1], gd[1]) === 0 && cd[3] + gd[3] === OH && cd[2] === OW && gd[2] === OW && !parts.some((p) => p.role !== "extra" && p.radius)));
      const low = cd || gd ? Math.max(...Object.values(seen).map((d) => d[1] + d[3])) : OH;
      at = NICK_TOP;
      if (seam !== null) {
        pos = Math.round(1000 * seam / OH) / 10;
        if (lk.divider) divider = [cd[0], seam - 3, cd[2], 6];
      } else {
        if (low < OH * 0.9) pos = Math.round(10 * Math.min(85, 100 * (low + 150) / OH)) / 10;  // under the windows
        if (cd && offWindow(pos || PIP_POS, cd[1], cd[3]) !== (pos || PIP_POS)) pos = offWindow(pos || PIP_POS, cd[1], cd[3]);
      }
      if (cd && cd[2] < OW * 0.9) {
        if (cd[1] < OH * 0.3) hookPos = Math.round(10 * Math.min(80, 100 * (cd[1] + cd[3] + 40) / OH)) / 10;
        const nh = nickSize(lk.nick || "x", lk.nick_style)[1];
        at = cd[1] + cd[3] + 14 + nh < OH - 40 ? [cd[0] + 8, cd[1] + cd[3] + 14] : [cd[0] + 8, Math.max(0, cd[1] - 14 - nh)];
      } else if (cd) at = [cd[0] + NICK_TOP[0], cd[1] + NICK_TOP[1]];
    } else if (layout === "game") {
      parts.push(part("game", fit(OW / OH, gframe, gf, lk.game_zoom, 0.5), [0, 0, OW, OH]));
      at = NICK_TOP;
    } else if (layout === "top") {
      let share = lk.share;
      if (gbx) share = clampN(1 - OW * gframe[3] / gframe[2] / OH, 0.22, 0.6);  // the game frame sets the game's height
      const ch = even(OH * share);
      parts.push(part("cam", fit(OW / ch, cb, f, lk.cam_zoom), [0, 0, OW, ch]));
      const gh = OH - ch;
      parts.push(part("game", fit(OW / gh, gframe, gf, lk.game_zoom, 0.5), [0, ch, OW, gh]));
      pos = Math.round(1000 * ch / OH) / 10;
      if (lk.divider) divider = [0, ch - 3, OW, 6];
      at = NICK_TOP;
    } else if (layout === "full") {
      // two windows: the webcam (full width on top at first) and the whole game under it, without the webcam's strip
      const fw = lk.full_win || {}, get = (k, d) => (fw[k] === undefined ? d : fw[k]);
      const pw = even(OW * get("cam_w", 1)), ph = even(pw * cb[3] / cb[2]);
      const px = Math.trunc(clampN(get("cam_x", 0) * OW, 0, OW - pw)), py = Math.trunc(clampN(get("cam_y", 0) * OH, 0, OH - ph));
      let gbox = gframe;
      const camL = cam[0], camR = cam[0] + cam[2];
      if (!gbx) {
        if (camR <= 0.4) gbox = [camR * W + 2, 0, W - camR * W - 2, H];
        else if (camL >= 0.6) gbox = [0, 0, camL * W - 2, H];
      }
      const gw0 = get("game_w", 1), gh0 = OW * gw0 * gbox[3] / gbox[2];
      const gl = { ...lk, game_w: gw0, game_cx: get("game_cx", 0.5), game_cy: get("game_cy", (py + ph + gh0 / 2) / OH) };
      const gw = gameWindow(gl, gbox, gf);
      bg = gw.bg;
      parts.push({ ...part("game", gw.src, gw.dst), win: gw.win });
      parts.push(part("cam", fit(cb[2] / cb[3], cb, f, lk.cam_zoom), [px, py, pw, ph]));
      const gd = gw.dst;
      pos = Math.round(10 * Math.min(85, 100 * (Math.max(py + ph, gd[1] + gd[3]) + 150) / OH)) / 10;
      if (lk.divider) divider = [px, py + ph - 3, pw, 6];
      pos = offWindow(pos, py, ph);
      at = [px + NICK_TOP[0], py + NICK_TOP[1]];
    } else {
      const b = color ? PIP_BORDER : 0;
      const pw = Math.min(even(OW * lk.pip_w), OW - 2 * b), ph = even(pw * cb[3] / cb[2]);
      const ow = pw + 2 * b, oh = ph + 2 * b;
      const px = Math.trunc(clampN(lk.pip_x * OW, 0, OW - ow)), py = Math.trunc(clampN(lk.pip_y * OH, 0, OH - oh));
      const gw = gameWindow(lk, gframe, gf);
      bg = gw.bg;
      parts.push({ ...part("game", gw.src, gw.dst), win: gw.win });
      parts.push(part("cam", fit(cb[2] / cb[3], cb, f, lk.cam_zoom), [px, py, ow, oh], b, lk.round ? PIP_RADIUS : 0));
      if (offWindow(PIP_POS, py, oh) !== PIP_POS) pos = offWindow(PIP_POS, py, oh);  // the window was moved down, where the subtitles stand
      if (py < OH * 0.3) hookPos = Math.round(10 * Math.min(80, 100 * (py + oh + 40) / OH)) / 10;
      const nh = nickSize(lk.nick || "x", lk.nick_style)[1];
      at = py + oh + 14 + nh < OH - 40 ? [px + 8, py + oh + 14] : [px + 8, Math.max(0, py - 14 - nh)];
    }
    let blur = null;
    if (cam && !camOff) {
      const mm = m + 4, bx = Math.max(0, cb[0] - mm), by = Math.max(0, cb[1] - mm);
      blur = frac([bx, by, Math.min(W, cb[0] + cb[2] + mm) - bx, Math.min(H, cb[1] + cb[3] + mm) - by]);
    }
    let nick = null;
    if (lk.nick && at && !lk.nick_off) {
      const [nw, nh] = nickSize(lk.nick, lk.nick_style);
      let [x, y] = at;
      if (lk.nick_x !== null && lk.nick_y !== null) { x = lk.nick_x * OW; y = lk.nick_y * OH; }
      nick = { text: lk.nick, style: lk.nick_style, w: nw, h: nh, x: Math.trunc(clampN(x, 0, OW - nw)), y: Math.trunc(clampN(y, 0, OH - nh)) };
    }
    return { layout, bg, parts, blur, pos, hook_pos: hookPos, divider, divider_color: color || "FFFFFF", nick, look: lk };
  }

  // ─── «Обрізка джерела»: twin of vertical_render.crop_px / crop_box / crop_point ───
  const two = (v) => Math.floor(v / 2 + 0.5) * 2;
  /** The crop [x, y, w, h] (fractions) in even pixels of a src_w × src_h frame. */
  function cropPx(c, sw, sh) {
    const w = Math.max(2, Math.min(sw, two(c[2] * sw))), h = Math.max(2, Math.min(sh, two(c[3] * sh)));
    return [Math.max(0, Math.min(sw - w, two(c[0] * sw))), Math.max(0, Math.min(sh - h, two(c[1] * sh))), w, h];
  }
  const r4c = (v) => Math.round(v * 10000) / 10000;
  /** A rectangle of the whole frame as it lies in the trimmed frame; null when most of it is cut off. */
  function cropBox(box, c, sw, sh) {
    if (!box) return null;
    const [x, y, w, h] = cropPx(c, sw, sh), fx = x / sw, fy = y / sh, fw = w / sw, fh = h / sh;
    const x0 = Math.max(box[0], fx), y0 = Math.max(box[1], fy), x1 = Math.min(box[0] + box[2], fx + fw), y1 = Math.min(box[1] + box[3], fy + fh);
    if (x1 <= x0 || y1 <= y0 || (x1 - x0) * (y1 - y0) < 0.5 * box[2] * box[3]) return null;
    return [r4c((x0 - fx) / fw), r4c((y0 - fy) / fh), r4c((x1 - x0) / fw), r4c((y1 - y0) / fh)];
  }
  function cropPoint(pt, c, sw, sh) {
    if (!pt) return null;
    const [x, y, w, h] = cropPx(c, sw, sh), cx = (pt[0] - x / sw) / (w / sw), cy = (pt[1] - y / sh) / (h / sh);
    return cx >= 0 && cx <= 1 && cy >= 0 && cy <= 1 ? [r4c(cx), r4c(cy)] : null;
  }
  /** The look's game_x / game_y (fractions of the whole frame) as the plan on the trimmed frame needs them: twin of crop_look. */
  function cropLook(lk, c, sw, sh) {
    if (!c) return lk;
    const [x, y, w, h] = cropPx(c, sw, sh), out = { ...lk };
    if (out.game_x != null) out.game_x = Math.round(Math.max(0, Math.min(1, (out.game_x * sw - x) / w)) * 10000) / 10000;
    if (out.game_y != null) out.game_y = Math.round(Math.max(0, Math.min(1, (out.game_y * sh - y) / h)) * 10000) / 10000;
    if (out.game_box) out.game_box = cropBox(out.game_box, c, sw, sh);
    if (out.wins) {  // «Моя»: the game's centre, the boxes of the added windows
      const g = out.wins.game, r = (v) => Math.round(Math.max(0, Math.min(1, v)) * 10000) / 10000;
      out.wins = { ...out.wins, extra: (out.wins.extra || []).map((e) => { const b = cropBox(e.b, c, sw, sh); return b ? { ...e, b } : { ...e, off: true }; }) };
      if (g) out.wins.game = { ...g, c: [r((g.c[0] * sw - x) / w), r((g.c[1] * sh - y) / h)] };
    }
    return out;
  }
  /** A point of the trimmed frame as a fraction of the whole frame (what a drag writes into game_x / game_y). */
  function uncropPoint(p, c, sw, sh) {
    if (!c) return p;
    const [x, y, w, h] = cropPx(c, sw, sh);
    return [(x + p[0] * w) / sw, (y + p[1] * h) / sh];
  }
  /** The other way: a box of the trimmed frame as it lies in the whole frame. */
  function uncropBox(b, c, sw, sh) {
    const [x, y, w, h] = cropPx(c, sw, sh);
    return [(x + b[0] * w) / sw, (y + b[1] * h) / sh, (b[2] * w) / sw, (b[3] * h) / sh];
  }
  return { winsOf, winPx, seamOf, camBox, EXTRA_MAX, cropLook, uncropPoint, cropPx, cropBox, cropPoint, uncropBox, OW, LOOK_DEFAULT, SIZE_KEYS, FRAME_COLORS, PIP_BORDER, NICK_STYLES, nickSize, clampN, even, r4, FULL_WIN_RANGES, cleanFullWin, cleanLook, cleanGameBox, fit, WIN_KEEP, gameWindow, streamPlan, OH, PIP_RADIUS };
})();
