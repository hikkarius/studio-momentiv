/* vx/crop.js — «Обрізка джерела»: the frame is trimmed before «Авто», «Весь кадр» or «Стрім» work on it
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab (opts.crop = [x, y, w, h], fractions of the frame).
 * The render trims first (vertical_render.render_vertical), the server plans on the trimmed frame, and the preview
 * draws from pix(video): a canvas with just the kept part. */
window.VxParts = window.VxParts || {};
VxParts.crop = (K) => {
  const ctx = K.ctx;
  const { st, $, save, flush, loadPlan, uhNote } = K;
  const G = window.VerticalGeometry;
  const MIN = 0.15;  // the kept part is at least this share of the width and height (same as vertical_render.CROP_MIN)
  const cropOf = () => (st.opts && st.opts.crop && st.opts.crop.length === 4 ? st.opts.crop : null);

  // ─── the preview's picture source ─────────────────────────────────────────────
  const cuts = new WeakMap();
  /** What the preview draws from: the video itself, or (when the clip is trimmed) a canvas with the kept part that
   *  looks like a video to the drawing code (videoWidth / videoHeight). */
  function pix(v) {
    const c = cropOf();
    if (!c || !v.videoWidth || !v.videoHeight) return v;
    const [x, y, w, h] = G.cropPx(c, v.videoWidth, v.videoHeight);
    let cv = cuts.get(v);
    if (!cv) { cv = document.createElement("canvas"); cuts.set(v, cv); }
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    try { cv.getContext("2d").drawImage(v, x, y, w, h, 0, 0, w, h); } catch (_) { return v; }
    cv.videoWidth = w; cv.videoHeight = h; cv.readyState = v.readyState;
    return cv;
  }

  // ─── the card in the «Кадр» tab ───────────────────────────────────────────────
  function renderCrop() {
    const c = cropOf(), card = $("vxCrop");
    if (!card || !st.opts) return;
    $("vxCropSt").textContent = c ? `Обрізано: лишилось ${Math.round(c[2] * 100)}% ширини, ${Math.round(c[3] * 100)}% висоти` : "Логотип, чужі субтитри";
    const row = st.opts.frame === "stream";  // «Стрім» has no card for it, only a button in the bottom row
    $("vxCropOpen").textContent = row ? (c ? "Змінити обрізку" : "Обрізати краї") : c ? "Змінити" : "Обрізати";
    $("vxCropOpen").title = row ? $("vxCropSt").textContent : "";
    $("vxCropReset").hidden = !c;
    card.classList.toggle("on", !!c);
    // a webcam frame that fell into the trimmed part is not shown
    const cam = st.opts.frame === "stream" && K.camOf ? K.camOf() : null;
    const lost = !!(c && cam && st.stream && !G.cropBox(cam, c, st.stream.w, st.stream.h));
    $("vxCropWarn").hidden = !lost;
  }

  // ─── the dialog ───────────────────────────────────────────────────────────────
  const dlg = { box: null, ratio: 0 };  // ratio: pixel width / height of the kept part, 0 = free
  const RATIOS = { free: 0, "16:9": 16 / 9, "4:3": 4 / 3, "1:1": 1, "9:16": 9 / 16 };
  const vdims = () => { const v = ctx.video(); return [v.videoWidth || 16, v.videoHeight || 9]; };
  const fracW = (hf) => { const [vw, vh] = vdims(); return (r) => r * hf * vh / vw; };

  function paintStage() {
    const v = ctx.video(), cv = $("vxCropCv");
    if (v.videoWidth && v.readyState >= 2) {
      const [vw, vh] = vdims();
      if (cv.width !== 960) { cv.width = 960; }
      cv.height = Math.round(960 * vh / vw);
      try { cv.getContext("2d").drawImage(v, 0, 0, cv.width, cv.height); } catch (_) { /* no picture yet */ }
    }
    const [w, h] = vdims();
    $("vxCropStage").style.aspectRatio = `${w} / ${h}`;
    $("vxCropStage").parentElement.style.setProperty("--ar", (w / h).toFixed(4));
  }
  function placeBox() {
    const [x, y, w, h] = dlg.box;
    const el = $("vxCropBox");
    Object.assign(el.style, { left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` });
    for (const [id, a, b, c, d] of [["vxCropSh0", 0, 0, 1, y], ["vxCropSh1", 0, y + h, 1, 1 - y - h], ["vxCropSh2", 0, y, x, h], ["vxCropSh3", x + w, y, 1 - x - w, h]]) {
      Object.assign($(id).style, { left: `${a * 100}%`, top: `${b * 100}%`, width: `${c * 100}%`, height: `${d * 100}%` });
    }
    const [vw, vh] = vdims();
    const [, , pw, ph] = G.cropPx(dlg.box, vw, vh);
    $("vxCropInfo").textContent = `${pw}×${ph}`;
    $("vxCropBox").classList.toggle("fixed", !!dlg.ratio);
  }
  /** Largest box of the ratio that fits in the current one, kept at the same centre. */
  function fitRatio(r) {
    const [vw, vh] = vdims();
    let [x, y, w, h] = dlg.box;
    const cx = x + w / 2, cy = y + h / 2;
    let nw = w, nh = (w * vw) / (r * vh);
    if (nh > h) { nh = h; nw = (h * vh * r) / vw; }
    nw = Math.max(MIN, nw); nh = Math.max(MIN, nh);
    x = Math.max(0, Math.min(1 - nw, cx - nw / 2)); y = Math.max(0, Math.min(1 - nh, cy - nh / 2));
    dlg.box = [x, y, nw, nh];
  }
  function setRatio(name) {
    dlg.ratio = RATIOS[name];
    document.querySelectorAll("#vxCropRatio button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.r === name)));
    if (dlg.ratio) fitRatio(dlg.ratio);
    placeBox();
  }
  function down(e) {
    const hnd = e.target.closest("[data-h]");
    const inside = e.target.closest("#vxCropBox");
    if (!inside || e.button) return;
    e.preventDefault();
    const mode = hnd ? hnd.dataset.h : "move";
    const stage = $("vxCropStage").getBoundingClientRect();
    const x0 = e.clientX, y0 = e.clientY, [bx, by, bw, bh] = dlg.box, [vw, vh] = vdims();
    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    const move = (ev) => {
      const dx = (ev.clientX - x0) / stage.width, dy = (ev.clientY - y0) / stage.height;
      if (mode === "move") { dlg.box = [clamp(bx + dx, 0, 1 - bw), clamp(by + dy, 0, 1 - bh), bw, bh]; placeBox(); return; }
      let x = bx, y = by, x1 = bx + bw, y1 = by + bh;
      if (dlg.ratio && mode.length === 2) {  // a corner of a fixed shape: the opposite corner stays
        const k = (dlg.ratio * vh) / vw;  // width fraction per height fraction
        const ax = mode.includes("w") ? x1 : x, ay = mode.includes("n") ? y1 : y;  // the anchored corner
        let w = mode.includes("w") ? ax - (x + dx) : (x1 + dx) - ax;
        let h = mode.includes("n") ? ay - (y + dy) : (y1 + dy) - ay;
        w = Math.max(w, h * k);  // follow whichever the pointer pulled further
        const maxW = mode.includes("w") ? ax : 1 - ax, maxH = mode.includes("n") ? ay : 1 - ay;
        w = clamp(w, MIN, Math.min(maxW, maxH * k)); h = w / k;
        if (h < MIN) { h = MIN; w = h * k; }
        x = mode.includes("w") ? ax - w : ax; y = mode.includes("n") ? ay - h : ay;
        dlg.box = [x, y, w, h]; placeBox(); return;
      }
      if (dlg.ratio) return;  // edges are for the free shape
      if (mode.includes("w")) x = clamp(x + dx, 0, x1 - MIN);
      if (mode.includes("e")) x1 = clamp(x1 + dx, x + MIN, 1);
      if (mode.includes("n")) y = clamp(y + dy, 0, y1 - MIN);
      if (mode.includes("s")) y1 = clamp(y1 + dy, y + MIN, 1);
      dlg.box = [x, y, x1 - x, y1 - y]; placeBox();
    };
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }
  function key(e) {
    if ($("vxCropModal").hidden) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); return; }
    const arrows = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (arrows && e.target.closest && !e.target.closest("input,select")) {  // fine moves of the whole box
      e.preventDefault();
      const s = e.shiftKey ? 0.02 : 0.005, [x, y, w, h] = dlg.box;
      dlg.box = [Math.max(0, Math.min(1 - w, x + arrows[0] * s)), Math.max(0, Math.min(1 - h, y + arrows[1] * s)), w, h];
      placeBox();
    }
  }
  function open() {
    const v = ctx.video();
    v.pause();
    dlg.box = cropOf() ? [...cropOf()] : [0, 0, 1, 1];
    dlg.ratio = 0;
    dlg.from = document.activeElement;
    const c = ctx.clip();
    const sl = $("vxCropT");
    sl.max = String(Math.max(1, Math.round((c.end_sec - c.start_sec) * 10)));
    sl.value = String(Math.round(Math.max(0, Math.min(c.end_sec - c.start_sec, v.currentTime - c.start_sec)) * 10));
    $("vxCropAll").checked = false;
    const n = ctx.clips().length;
    $("vxCropAllRow").hidden = n < 2;
    document.querySelectorAll("#vxCropRatio button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.r === "free")));
    $("vxCropModal").hidden = false;
    paintStage();
    placeBox();
    $("vxCropOk").focus();
  }
  function close() { $("vxCropModal").hidden = true; if (dlg.from && dlg.from.focus) dlg.from.focus(); }
  const same = (a) => !a || (a[0] < 0.003 && a[1] < 0.003 && a[2] > 0.994 && a[3] > 0.994);
  /** Writes the crop into this clip (and into the other clips of the video when asked). */
  async function apply(all) {
    const c = same(dlg.box) ? null : dlg.box.map((n) => Math.round(n * 10000) / 10000);
    uhNote();
    if (c) st.opts.crop = c; else delete st.opts.crop;
    st.spMemo = null; st.tilesKey = "";
    save();
    if (all) {
      const me = ctx.clip().clip_index;
      for (const o of ctx.clips().filter((x) => x.clip_index !== me)) {
        const next = { ...(o.vertical_opts || {}) };
        if (c) next.crop = c; else delete next.crop;
        await ctx.patch({ vertical_opts: next }, true, o);
      }
    }
    K.renderControls();
    await flush();
    await loadPlan(true);
    uhNote();
    renderCrop();
  }
  function wire() {
    $("vxCropOpen").addEventListener("click", open);
    $("vxCropReset").addEventListener("click", () => { dlg.box = [0, 0, 1, 1]; apply(false); });
    $("vxCropOk").addEventListener("click", () => { const all = $("vxCropAll").checked && !$("vxCropAllRow").hidden; close(); apply(all); });
    $("vxCropCancel").addEventListener("click", close);
    $("vxCropX").addEventListener("click", close);
    $("vxCropModal").addEventListener("pointerdown", (e) => { if (e.target === $("vxCropModal")) close(); });
    $("vxCropClear").addEventListener("click", () => { dlg.box = [0, 0, 1, 1]; setRatio("free"); });
    $("vxCropRatio").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setRatio(b.dataset.r); });
    $("vxCropStage").addEventListener("pointerdown", down);
    $("vxCropT").addEventListener("input", () => { ctx.video().currentTime = ctx.clip().start_sec + Number($("vxCropT").value) / 10; });
    ctx.video().addEventListener("seeked", () => { if (!$("vxCropModal").hidden) paintStage(); });
    document.addEventListener("keydown", key, true);
  }
  return { cropOf, pix, renderCrop, wireCrop: wire };
};
