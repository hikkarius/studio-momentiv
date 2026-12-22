/* vx/halves.js — «Авто»: split screen, the two halves moved by hand
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.halves = (K) => {
  const ctx = K.ctx;
  const { st, save, loadPlan, renderControls, $ } = K;
  const commitSegHalves = (...a) => K.commitSegHalves(...a);  // built after this part
  // this tab's own state: halfTimer
  // ─── Split screen: move the two halves by hand ──────────────────────────────
  const HALF_KEYS = ["top", "bot"];
  /** The key of the half drawn at place k (0 top, 1 bottom). The keys belong to the people («top» = the left one), so a half
   * moved by hand keeps its frame when «Поміняти місцями» puts it on the other side. */
  const halfKey = (lay, k) => HALF_KEYS[lay && lay.swapped ? 1 - k : k];
  /** The split boxes at this moment of the clip (the part of «Авто», or the whole plan), or null when it is not a split now. */
  function splitNow() { const lay = splitLay(); return lay ? lay.split : null; }
  function splitLay() {
    const plan = st.plan && st.opts.frame !== "stream" ? st.plan.layout : null;
    if (!plan) return null;
    let lay = plan;
    if (plan.kind === "mix") {
      const t = Math.max(0, ctx.video().currentTime - ctx.clip().start_sec);
      lay = plan.parts.find((p) => t < p.t1) || plan.parts[plan.parts.length - 1];
    }
    return lay && lay.kind === "split" && lay.split && lay.split.length === 2 ? lay : null;
  }
  /** What one half shows, in source pixels: the same maths as the render's _split_chain and draw(). */
  function halfCrop(box, vw, vh, delta) {
    const [cx0, cy0, hf0] = box, [dx, dy, dz] = delta;
    const cx = cx0 + dx, cy = cy0 + dy, hf = Math.max(0.08, hf0 / dz);
    let ch = vh * hf, cw = Math.min(vw, ch * (360 / 320));
    ch = Math.min(ch, cw * 320 / 360);
    return { cw, ch };
  }
  const composeHalf = (saved, d) => [saved[0] + d[0], saved[1] + d[1], Math.min(3, saved[2] * d[2])];
  /** Writes the live changes into the clip's settings and asks for the plan again. */
  async function commitHalves() {
    clearTimeout(st.halfTimer);
    const live = st.half;
    if (!Object.keys(live).length) return;
    if (st.sec && st.opts.frame === "auto") return commitSegHalves(live);
    const saved = st.opts.halves || {};
    const next = { ...saved };
    for (const k of Object.keys(live)) next[k] = composeHalf(saved[k] || [0, 0, 1], live[k]).map((n) => Math.round(n * 10000) / 10000);
    st.opts.halves = next;
    save();
    await loadPlan(true);
    st.half = {};
    renderControls();
  }
  async function resetHalves() {
    st.half = {};
    delete st.opts.halves;
    save();
    await loadPlan(true);
    renderControls();
  }
  function splitDown(e, boxes) {
    const ph = $("vxPhone"), pr = ph.getBoundingClientRect(), v = K.pix(ctx.video());
    const k = e.clientY - pr.top < pr.height / 2 ? 0 : 1, key = halfKey(splitLay(), k);
    const x0 = e.clientX, y0 = e.clientY;
    const start = st.half[key] ? [...st.half[key]] : [0, 0, 1];
    const { cw, ch } = halfCrop(boxes[k], v.videoWidth, v.videoHeight, start);
    let moved = false;
    try { ph.setPointerCapture(e.pointerId); } catch (_) { /* pointer already released */ }
    const move = (ev) => {
      if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 4) return;
      moved = true;
      ph.style.cursor = "grabbing";
      // the picture follows the finger: the crop window moves the other way
      st.half[key] = [start[0] - ((ev.clientX - x0) * cw / pr.width) / v.videoWidth,
        start[1] - ((ev.clientY - y0) * ch / (pr.height / 2)) / v.videoHeight, start[2]];
    };
    const up = () => {
      ph.removeEventListener("pointermove", move);
      ph.removeEventListener("pointerup", up);
      ph.removeEventListener("pointercancel", up);
      ph.style.cursor = "";
      if (moved) { st.suppressClick = true; commitHalves(); }
    };
    ph.addEventListener("pointermove", move);
    ph.addEventListener("pointerup", up);
    ph.addEventListener("pointercancel", up);
  }
  /** «Авто» shows one crop at this moment (one person): it can be moved and zoomed by hand too. */
  function oneNow() {
    const plan = st.plan && st.opts && st.opts.frame === "auto" ? st.plan.layout : null;
    if (!plan) return false;
    if (plan.kind === "mix") {
      const t = Math.max(0, ctx.video().currentTime - ctx.clip().start_sec);
      const p = plan.parts.find((q) => t < q.t1) || plan.parts[plan.parts.length - 1];
      return !!p && p.kind === "one";
    }
    return plan.kind === "track" || plan.kind === "center";
  }
  /** The single crop in source pixels: the same maths as the render's _one_crop and draw(). */
  function oneCrop(vw, vh, z) {
    const cw = Math.min(vw, vh * 9 / 16) / Math.max(1, z);
    return { cw, ch: Math.min(vh, cw * 16 / 9) };
  }
  /** The single crop's hand frame [dx, dy, zoom] at clip time t (a stretch's own frame, else the whole clip's), plus a drag in progress. */
  const oneOf = (t) => {
    const lay = st.plan && st.plan.layout;
    let saved = (lay && lay.one) || [0, 0, 1];
    if (lay && lay.kind === "mix" && lay.parts.length) {
      if (t === undefined) t = Math.max(0, ctx.video().currentTime - ctx.clip().start_sec);
      const p = lay.parts.find((q) => t < q.t1) || lay.parts[lay.parts.length - 1];
      if (p && p.one) saved = p.one;
    }
    const live = st.half.one;
    return live ? composeHalf(saved, live) : saved;
  };
  function oneDown(e) {
    const ph = $("vxPhone"), pr = ph.getBoundingClientRect(), v = K.pix(ctx.video());
    const x0 = e.clientX, y0 = e.clientY;
    const start = st.half.one ? [...st.half.one] : [0, 0, 1];
    const { cw, ch } = oneCrop(v.videoWidth, v.videoHeight, oneOf()[2]);
    let moved = false;
    try { ph.setPointerCapture(e.pointerId); } catch (_) { /* pointer already released */ }
    const move = (ev) => {
      if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 4) return;
      moved = true;
      ph.style.cursor = "grabbing";
      st.half.one = [start[0] - ((ev.clientX - x0) * cw / pr.width) / v.videoWidth,
        start[1] - ((ev.clientY - y0) * ch / pr.height) / v.videoHeight, start[2]];
    };
    const up = () => {
      ph.removeEventListener("pointermove", move);
      ph.removeEventListener("pointerup", up);
      ph.removeEventListener("pointercancel", up);
      ph.style.cursor = "";
      if (moved) { st.suppressClick = true; commitHalves(); }
    };
    ph.addEventListener("pointermove", move);
    ph.addEventListener("pointerup", up);
    ph.addEventListener("pointercancel", up);
  }
  function oneWheel(e) {
    const cur = st.half.one || [0, 0, 1];
    const saved = (st.opts.halves && st.opts.halves.one) || [0, 0, 1];
    const z = Math.min(3 / saved[2], Math.max(1 / saved[2], cur[2] * (e.deltaY < 0 ? 1.1 : 1 / 1.1)));
    st.half.one = [cur[0], cur[1], Math.round(z * 1000) / 1000];
    clearTimeout(st.halfTimer);
    st.halfTimer = setTimeout(commitHalves, 500);
  }
  function splitWheel(e, boxes) {
    const ph = $("vxPhone"), pr = ph.getBoundingClientRect();
    const key = halfKey(splitLay(), e.clientY - pr.top < pr.height / 2 ? 0 : 1);
    const cur = st.half[key] || [0, 0, 1];
    const saved = (st.opts.halves && st.opts.halves[key]) || [0, 0, 1];
    const z = Math.min(3 / saved[2], Math.max(1 / saved[2], cur[2] * (e.deltaY < 0 ? 1.1 : 1 / 1.1)));
    st.half[key] = [cur[0], cur[1], Math.round(z * 1000) / 1000];
    clearTimeout(st.halfTimer);
    st.halfTimer = setTimeout(commitHalves, 500);
  }

  /** «Поміняти місцями»: the top person goes down and the bottom one up, wherever this clip splits the screen. */
  function swapHalves() {
    if (st.opts.swap) delete st.opts.swap; else st.opts.swap = true;
    st.half = {};
    save();
    renderSwap();
    loadPlan(true);
  }
  function renderSwap() {
    const b = $("vxSwap"), lay = st.plan && st.plan.layout;
    const any = !!lay && (lay.kind === "split" || (lay.parts || []).some((p) => p.kind === "split"));
    if (b.disabled === any) b.disabled = !any;
    const on = String(!!(st.opts && st.opts.swap));
    if (b.getAttribute("aria-pressed") !== on) b.setAttribute("aria-pressed", on);
    const title = any ? "Верхнього вниз, нижнього вгору: у всьому кліпі, де екран поділено навпіл" : "У цьому кліпі екран ніде не ділиться навпіл";
    if (b.title !== title) b.title = title;
  }

  return { HALF_KEYS, halfKey, swapHalves, renderSwap, splitNow, composeHalf, commitHalves, resetHalves, splitDown, oneNow, oneCrop, oneOf, oneDown, oneWheel, splitWheel };
};
