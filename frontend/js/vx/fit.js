/* vx/fit.js — «Весь кадр»: the picture moved and zoomed by hand
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.fit = (K) => {
  const ctx = K.ctx;
  const { st, save, $, OW, OH, fxOf, handlePoints, snapRect, showGuides } = K;
  // this tab's own state: fitTimer
  // ─── «Весь кадр»: the picture moved and zoomed by hand ──────────────────────
  const FIT_MIN = 0.5, FIT_MAX = 4;
  const GRAB_PX = 22;  // screen pixels: how close the mouse must be to a handle to take it
  const fitOf = () => (st.opts && st.opts.fit) || [0, 0, 1];
  const fitNow = () => !!(st.opts && st.opts.frame === "blur" && st.plan && st.plan.layout.kind === "blur");
  /** Stores [dx, dy, zoom] (the default is stored as nothing, like the render's normalize_fit). */
  function setFit(f, saveNow) {
    const dx = Math.max(-1, Math.min(1, f[0])), dy = Math.max(-1, Math.min(1, f[1]));
    const z = Math.max(FIT_MIN, Math.min(FIT_MAX, f[2]));
    const r = (n, k) => Math.round(n * k) / k;
    const next = [r(dx, 10000), r(dy, 10000), r(z, 1000)];
    if (Math.abs(next[0]) < 0.0005 && Math.abs(next[1]) < 0.0005 && Math.abs(next[2] - 1) < 0.0005) delete st.opts.fit;
    else st.opts.fit = next;
    renderFit();
    if (saveNow) save();
  }
  function renderFit() {
    const z = fitOf()[2], zr = $("vxFitZoom");
    if (document.activeElement !== zr) zr.value = String(Math.round(z * 100));
    if (document.activeElement !== $("vxFitZoomV")) $("vxFitZoomV").value = `${Math.round(z * 100)}%`;
    $("vxFitReset").disabled = !st.opts.fit;
    $("vxFitBox").dataset.key = "";
  }
  /** The picture's rectangle on the 1080×1920 phone. */
  function fitRect() {
    const v = K.pix(ctx.video()), [fx, fy, fz] = fitOf();
    const w = OW * fz, h = (OW / (v.videoWidth || 16)) * (v.videoHeight || 9) * fz;
    return [(OW - w) / 2 + fx * OW, (OH - h) / 2 + fy * OH, w, h];
  }
  /** The picture is drawn on a canvas that «Дзеркало» flips on screen (and in the render, after the picture is placed), so the frame
   *  that sits on top and every mouse move have to be mirrored too, or the picture would go the other way from the mouse. */
  const fitFlip = () => fxOf(st.opts).mirror;
  const onScreen = (r) => (fitFlip() ? [OW - r[0] - r[2], r[1], r[2], r[3]] : r);
  /** The frame with corner handles over the picture (like the stream's boxes): drag a corner to zoom. */
  function renderFitBox() {
    const el = $("vxFitBox");
    const on = fitNow() && st.view === "phone" && ctx.video().paused && ctx.video().videoWidth > 0;
    if (el.hidden === on) el.hidden = !on;
    if (!on) return;
    const r = onScreen(st.fitDrawn || fitRect()), [x, y, w, h] = r;
    const key = r.map((n) => Math.round(n)).join();
    if (el.dataset.key === key) return;
    el.dataset.key = key;
    Object.assign(el.style, { left: `${(x / OW) * 100}%`, top: `${(y / OH) * 100}%`, width: `${(w / OW) * 100}%`, height: `${(h / OH) * 100}%` });
    for (const [name, hx, hy] of handlePoints(r)) {
      const i = el.querySelector(`i[data-h="${name}"]`);
      i.style.left = `calc(${((hx - x) / Math.max(1, w)) * 100}% - 8px)`;
      i.style.top = `calc(${((hy - y) / Math.max(1, h)) * 100}% - 8px)`;
    }
    el.classList.toggle("attop", y <= 0);
    $("vxFitPct").textContent = `${Math.round(fitOf()[2] * 100)}%`;
  }
  /** A corner under the pointer (a generous grab area, in screen pixels, so it does not take aiming). */
  function fitCornerAt(e) {
    if ($("vxFitBox").hidden) return null;
    const pr = $("vxPhone").getBoundingClientRect(), k = pr.width / OW;
    for (const [name, hx, hy] of handlePoints(onScreen(fitRect()))) {
      if (Math.hypot(e.clientX - (pr.left + hx * k), e.clientY - (pr.top + hy * k)) < GRAB_PX) return name;
    }
    return null;
  }
  /** Dragging a corner: the picture grows or shrinks around its centre, the corner follows the mouse. */
  function fitCornerDown(e) {
    const ph = $("vxPhone"), pr = ph.getBoundingClientRect(), k = pr.width / OW;
    const [rx, ry, rw, rh] = onScreen(fitRect());
    const cx = pr.left + (rx + rw / 2) * k, cy = pr.top + (ry + rh / 2) * k;
    const d0 = Math.max(10, Math.hypot(e.clientX - cx, e.clientY - cy)), start = [...fitOf()];
    try { ph.setPointerCapture(e.pointerId); } catch (_) { /* pointer already released */ }
    const move = (ev) => setFit([start[0], start[1], start[2] * Math.hypot(ev.clientX - cx, ev.clientY - cy) / d0], false);
    const up = () => {
      ph.removeEventListener("pointermove", move);
      ph.removeEventListener("pointerup", up);
      ph.removeEventListener("pointercancel", up);
      st.suppressClick = true;
      save();
    };
    ph.addEventListener("pointermove", move);
    ph.addEventListener("pointerup", up);
    ph.addEventListener("pointercancel", up);
  }
  /** Dragging the picture: it sticks to the phone's middle and edges (guide lines show it); Alt = no snapping. */
  function fitDown(e) {
    if (fitCornerAt(e)) { fitCornerDown(e); return; }
    const ph = $("vxPhone"), pr = ph.getBoundingClientRect(), k = OW / pr.width;
    const x0 = e.clientX, y0 = e.clientY, start = [...fitOf()];
    const [rx, ry, rw, rh] = onScreen(fitRect()), flip = fitFlip() ? -1 : 1;
    let moved = false;
    try { ph.setPointerCapture(e.pointerId); } catch (_) { /* pointer already released */ }
    const move = (ev) => {
      if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 4) return;
      moved = true;
      ph.style.cursor = "grabbing";
      const [sx, sy] = snapRect(rx + (ev.clientX - x0) * k, ry + (ev.clientY - y0) * k, rw, rh, null, ev.altKey);
      $("vxFitBox").classList.toggle("snap", $("vxGuides").children.length > 0);  // stuck to the middle or an edge: the frame lights up
      setFit([start[0] + flip * (sx - rx) / OW, start[1] + (sy - ry) / OH, start[2]], false);
    };
    const up = () => {
      ph.removeEventListener("pointermove", move);
      ph.removeEventListener("pointerup", up);
      ph.removeEventListener("pointercancel", up);
      ph.style.cursor = "";
      showGuides([], []);
      $("vxFitBox").classList.remove("snap");
      if (moved) { st.suppressClick = true; save(); }
    };
    ph.addEventListener("pointermove", move);
    ph.addEventListener("pointerup", up);
    ph.addEventListener("pointercancel", up);
  }
  function fitWheel(e) {
    const f = fitOf();
    setFit([f[0], f[1], f[2] * (e.deltaY < 0 ? 1.1 : 1 / 1.1)], false);
    clearTimeout(st.fitTimer);
    st.fitTimer = setTimeout(save, 500);
  }


  return { GRAB_PX, fitOf, fitNow, setFit, renderFit, renderFitBox, fitCornerAt, fitDown, fitWheel };
};
