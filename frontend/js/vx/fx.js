/* vx/fx.js — «Ефекти»: mirror, 4K HDR, vignette, colour, grain, plate
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.fx = (K) => {
  const ctx = K.ctx;
  const { st, writeTemplate, save, $ } = K;
  // ─── «Унікалізація»: mirror, 4K HDR, vignette, plate ───────────────────────
  const HDR_DEF = { sharp: 30 }, VIG_DEF = 100, GRAIN_DEF = 25, COLOR_DEF = 60;
  const COLOR_PRESETS = [["warm", "Тепле"], ["cold", "Холодне"], ["cinema", "Кіно"], ["vivid", "Яскраве"]];
  // CSS look of every preset for strength k = 0..1 (same looks as COLOR_PRESETS in vertical_render.py)
  const COLOR_PREVIEW = {
    warm: (k) => `sepia(${(0.25 * k).toFixed(2)}) hue-rotate(${(-6 * k).toFixed(1)}deg) saturate(${(1 + 0.1 * k).toFixed(2)})`,
    cold: (k) => `hue-rotate(${(14 * k).toFixed(1)}deg) saturate(${(1 - 0.05 * k).toFixed(2)}) contrast(${(1 + 0.04 * k).toFixed(2)})`,
    cinema: (k) => `sepia(${(0.15 * k).toFixed(2)}) hue-rotate(${(-12 * k).toFixed(1)}deg) contrast(${(1 + 0.1 * k).toFixed(2)}) saturate(${(1 - 0.05 * k).toFixed(2)})`,
    vivid: (k) => `saturate(${(1 + 0.45 * k).toFixed(2)}) contrast(${(1 + 0.08 * k).toFixed(2)})`,
  };
  // same points as vertical_render.VIG_CURVE: [distance from the centre (1 = middle of an edge), alpha 0..255 at 100 %]
  const VIG_CURVE = [[0.56, 0], [0.65, 11.5], [0.75, 27.1], [0.85, 47.2], [0.95, 72.5], [1.05, 99.3], [1.15, 125.9], [1.25, 155.3], [1.35, 186.7], [1.414, 203.3]];
  const vigGradient = (power) => `radial-gradient(ellipse closest-side, ${VIG_CURVE.map(([r, a]) => `rgb(0 0 0 / ${((a / 255) * power / 100).toFixed(4)}) ${(r * 100).toFixed(1)}%`).join(", ")})`;
  const PLATE_COLORS = ["6A1FD0", "E6C068", "FFFFFF", "111111", "DD3333"];
  const PLATE_DEF = { on: false, text: null, color: "6A1FD0", size: 55, round: 70, x: 50, y: 72, all: true, from: 0, to: 3, img: null, key: false, keysens: 40 };
  const fxOf = (o) => {
    const f = (o && o.fx) || {};
    return { mirror: f.mirror !== false, hdr: { on: !!(f.hdr && f.hdr.on), sharp: f.hdr && Number.isFinite(Number(f.hdr.sharp)) ? Number(f.hdr.sharp) : HDR_DEF.sharp }, vig: { on: !!(f.vig && f.vig.on), strength: f.vig && Number.isFinite(Number(f.vig.strength)) ? Number(f.vig.strength) : 100 },
      color: { on: false, preset: "warm", ...(f.color || {}), powers: { warm: 60, cold: 60, cinema: 60, vivid: 60, ...((f.color && f.color.powers) || {}) } }, grain: { on: false, power: 25, ...(f.grain || {}) },
      plate: f.plate ? { ...PLATE_DEF, ...f.plate } : null };
  };
  /** Changes the clip's effects through fn(fx), then saves; the phone is redrawn right away. */
  function setFx(fn, redraw = true) {
    const f = fxOf(st.opts);
    fn(f);
    st.opts.fx = f;
    if (redraw) renderFx();
    writeTemplate(st.opts);
    save();
  }
  /** A row «name · slider · number»; key = group.setting of opts.fx. */
  const slider = (label, key) => `<div class="vx-r" data-r="${key}"><span>${label}</span><input type="range" data-k="${key}" min="0" max="100" step="1" aria-label="${label}"><input type="text" class="vx-num" inputmode="numeric" aria-label="${label}, число"></div>`;
  const row = (key) => document.querySelector(`.vx-fx [data-r="${key}"]`);
  /** The tiles show this very clip: one small frame per clip, taken from the video that is open. */
  function paintSamples() {
    const v = ctx.video(), key = `${ctx.pid()}/${ctx.clip().clip_index}`;
    if (st.fxShot === key || !v || !v.videoWidth || v.readyState < 2 || v.seeking) return;
    const cv = document.createElement("canvas");
    cv.width = 320; cv.height = 180;
    const k = Math.max(320 / v.videoWidth, 180 / v.videoHeight), w = v.videoWidth * k, h = v.videoHeight * k;
    try {
      cv.getContext("2d").drawImage(v, (320 - w) / 2, (180 - h) / 3, w, h);
      document.querySelector(".vx-fx").style.setProperty("--fx-im", `url(${cv.toDataURL("image/jpeg", 0.85)})`);
      st.fxShot = key;
    } catch (_) { /* the plain sample stays */ }
  }
  function buildFx() {
    $("fxPicSet").innerHTML = slider("4K HDR", "hdr.sharp") + slider("Віньєтка", "vig.strength") + slider("Зерно", "grain.power");
    $("fxColorSet").innerHTML = slider("Сила", "color.power");
    $("fxPlateSl").innerHTML = slider("Розмір", "plate.size") + slider("Кути", "plate.round");
    $("fxKeySl").innerHTML = slider("Чутливість", "plate.keysens");
    $("fxColorPreset").innerHTML = COLOR_PRESETS.map(([k, n]) => `<button type="button" data-v="${k}"><i class="vx-fxs" style="filter:${COLOR_PREVIEW[k](1)}"></i>${n}</button>`).join("");
    // the chosen colour again = off
    $("fxColorPreset").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setFx((f) => { f.color.on = !(f.color.on && f.color.preset === b.dataset.v); f.color.preset = b.dataset.v; }); });
    $("fxColorReset").addEventListener("click", () => setFx((f) => { f.color.powers[f.color.preset] = COLOR_DEF; }));
    $("fxPicReset").addEventListener("click", () => setFx((f) => { Object.assign(f.hdr, HDR_DEF); f.vig.strength = VIG_DEF; f.grain.power = GRAIN_DEF; }));
    $("fxPlateColor").innerHTML = PLATE_COLORS.map((c) => `<button type="button" data-v="${c}" style="background:#${c}" title="#${c}"></button>`).join("");
    $("fxPic").querySelector(".vig").style.setProperty("--fx-vig", vigGradient(70));
    const pane = document.querySelector('.vx-pane[data-t="fx"]');
    pane.addEventListener("input", (e) => {
      const r = e.target.closest("input[type=range][data-k]");
      if (!r) return;
      const [g, k] = r.dataset.k.split(".");
      setFx((f) => { if (g === "color") f.color.powers[f.color.preset] = Number(r.value); else f[g][k] = Number(r.value); }, true);
    });
    pane.addEventListener("focusin", (e) => { if (e.target.classList.contains("vx-num")) e.target.select(); });
    pane.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.classList.contains("vx-num")) e.target.blur(); });
    pane.addEventListener("change", (e) => {  // a typed number goes through its slider, so the limits are the slider's own
      if (!e.target.classList.contains("vx-num")) return;
      const r = e.target.previousElementSibling, n = parseFloat(e.target.value.replace(",", "."));
      if (Number.isFinite(n)) { r.value = n; r.dispatchEvent(new Event("input", { bubbles: true })); }
      e.target.value = r.value;
    });
    $("fxMirror").addEventListener("click", () => setFx((f) => { f.mirror = !f.mirror; }));
    [["fxHdrOn", "hdr"], ["fxVigOn", "vig"], ["fxGrainOn", "grain"]].forEach(([id, k]) => $(id).addEventListener("click", () => setFx((f) => { f[k].on = !f[k].on; })));
    ["loadeddata", "seeked"].forEach((ev) => ctx.video().addEventListener(ev, () => { if (!$("edVx").hidden && st.opts) paintSamples(); }));
    $("fxPlateOn").addEventListener("change", (e) => setFx((f) => { f.plate = { ...(f.plate || PLATE_DEF), on: e.target.checked }; }));
    $("fxPlateText").addEventListener("input", (e) => setFx((f) => { f.plate = { ...(f.plate || PLATE_DEF), text: e.target.value.trim() || null }; }));
    $("fxPlateColor").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setFx((f) => { f.plate = { ...(f.plate || PLATE_DEF), color: b.dataset.v }; }); });
    $("fxPlateWhen").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      const len = Math.max(1, (ctx.clip().end_sec || 0) - (ctx.clip().start_sec || 0));
      setFx((f) => {
        const p = f.plate = { ...(f.plate || PLATE_DEF), all: b.dataset.v === "all" };
        if (!p.all && !(p.to > p.from)) { p.from = 0; p.to = Math.min(3, len); }
      });
    });
    const range = () => setFx((f) => { f.plate = { ...(f.plate || PLATE_DEF), from: Number($("fxPlateFrom").value) || 0, to: Number($("fxPlateTo").value) || 0 }; }, false);
    $("fxPlateFrom").addEventListener("change", range);
    $("fxPlateTo").addEventListener("change", range);
    $("fxPlateKey").addEventListener("change", (e) => setFx((f) => { f.plate = { ...(f.plate || PLATE_DEF), key: e.target.checked }; }));
    $("fxPlatePick").addEventListener("click", () => $("fxPlateFile").click());
    $("fxPlateClear").addEventListener("click", () => setFx((f) => { f.plate = { ...(f.plate || PLATE_DEF), img: null, key: false }; }));
    $("fxPlateFile").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      e.target.value = "";
      if (!file) return;
      try {
        const form = new FormData();
        form.append("file", file);
        const r = await Api.fetch(`/api/projects/${ctx.pid()}/plate-image`, { method: "POST", body: form });
        const j = await r.json();
        if (!r.ok) throw new Error(j.detail || "Не вдалося завантажити картинку.");
        setFx((f) => { f.plate = { ...(f.plate || PLATE_DEF), on: true, img: j.img }; });
      } catch (err) { ctx.toast(err.message, true); }
    });
    // drag the plate on the phone
    const pl = $("vxPlate");
    pl.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      e.stopPropagation();
      const box = $("vxPhone").getBoundingClientRect();
      pl.setPointerCapture(e.pointerId);
      const move = (ev) => {
        const x = Math.max(0, Math.min(100, ((ev.clientX - box.left) / box.width) * 100));
        const y = Math.max(0, Math.min(100, ((ev.clientY - box.top) / box.height) * 100));
        pl.style.left = `${x}%`;
        pl.style.top = `${y}%`;
        pl._xy = [Math.round(x * 10) / 10, Math.round(y * 10) / 10];
      };
      const up = () => {
        pl.removeEventListener("pointermove", move);
        pl.removeEventListener("pointerup", up);
        if (pl._xy) setFx((f) => { f.plate = { ...(f.plate || PLATE_DEF), x: pl._xy[0], y: pl._xy[1] }; });
        pl._xy = null;
      };
      pl.addEventListener("pointermove", move);
      pl.addEventListener("pointerup", up);
    });
    pl.addEventListener("click", (e) => e.stopPropagation());
    if (document.fonts) document.fonts.addEventListener("loadingdone", hugPlate);
  }
  /** The plate hugs its longest line, as in the clip: a browser box whose text wraps stays as wide as it is allowed to be. */
  function hugPlate() {
    const pl = $("vxPlate");
    if (pl.hidden || pl.classList.contains("pic")) return;
    pl.style.width = "";
    const r = document.createRange();
    r.selectNodeContents(pl);
    const lines = [...r.getClientRects()], em = parseFloat(getComputedStyle(pl).fontSize), k = pl.offsetWidth / (pl.getBoundingClientRect().width || 1);
    if (lines.length > 1 && em) pl.style.width = `${(Math.max(...lines.map((l) => l.width)) * k / em + 1.02).toFixed(3)}em`;  // 1 em = the padding on both sides
  }
  function renderFx() {
    const f = fxOf(st.opts);
    const streamLayout = st.plan && st.plan.layout && st.plan.layout.kind === "stream";
    paintSamples();
    const press = (el, on) => el.setAttribute("aria-pressed", String(on));
    press($("fxMirror"), f.mirror && !streamLayout);
    $("fxMirror").disabled = !!streamLayout;
    $("fxMirror").title = streamLayout ? "Не діє на записі стріму" : "Міняє ліво і право";
    press($("fxHdrOn"), f.hdr.on); press($("fxVigOn"), f.vig.on); press($("fxGrainOn"), f.grain.on);
    document.querySelectorAll("#fxColorPreset button").forEach((b) => press(b, f.color.on && b.dataset.v === f.color.preset));
    const p = f.plate || PLATE_DEF, plateOn = !!(f.plate && f.plate.on);
    $("fxPlateOn").checked = plateOn;
    const set = (k, v) => { const [r, n] = row(k).querySelectorAll("input"); if (document.activeElement !== r) r.value = v; if (document.activeElement !== n) n.value = Math.round(v); };
    set("hdr.sharp", f.hdr.sharp); set("vig.strength", f.vig.strength); set("grain.power", f.grain.power);
    set("color.power", f.color.powers[f.color.preset]);
    set("plate.size", p.size); set("plate.round", p.round); set("plate.keysens", p.keysens);
    // only what is on has settings
    row("hdr.sharp").hidden = !f.hdr.on; row("vig.strength").hidden = !f.vig.on; row("grain.power").hidden = !f.grain.on;
    $("fxPicSet").hidden = !(f.hdr.on || f.vig.on || f.grain.on);
    $("fxColorSet").hidden = !f.color.on;
    row("color.power").firstElementChild.textContent = (COLOR_PRESETS.find(([k]) => k === f.color.preset) || ["", "Сила"])[1];
    $("fxPicReset").disabled = f.hdr.sharp === HDR_DEF.sharp && f.vig.strength === VIG_DEF && f.grain.power === GRAIN_DEF;
    $("fxColorReset").disabled = !f.color.on || f.color.powers[f.color.preset] === COLOR_DEF;
    $("fxPlateSet").hidden = !plateOn;
    $("fxPlateOff").hidden = plateOn;
    // a picture replaces the text with everything that belongs to it
    $("fxPlateText").hidden = $("fxPlateColorRow").hidden = row("plate.round").hidden = !!p.img;
    if (document.activeElement !== $("fxPlateText")) $("fxPlateText").value = p.text || "";
    $("fxPlateText").placeholder = `За замовчуванням: ${(st.opts.hook_text || ctx.clip().title || "заголовок кліпу")}`.slice(0, 80);
    document.querySelectorAll("#fxPlateColor button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === p.color)));
    document.querySelectorAll("#fxPlateWhen button").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.v === "all") === !!p.all)));
    $("fxPlateRange").hidden = p.all;
    if (document.activeElement !== $("fxPlateFrom")) $("fxPlateFrom").value = p.from;
    if (document.activeElement !== $("fxPlateTo")) $("fxPlateTo").value = p.to;
    $("fxPlateClear").hidden = !p.img;
    $("fxKeyRow").hidden = !p.img;
    $("fxPlateKey").checked = !!p.key;
    $("fxKeySl").hidden = !p.key;
    $("fxPlatePick").textContent = p.img ? "Змінити" : "Вибрати файл";
    // the phone
    const cv = $("vxCanvas");
    const h = f.hdr, v = (k) => (h.on ? h[k] / 100 : 0);
    cv.style.transform = f.mirror && !streamLayout ? "scaleX(-1)" : "";
    const bits = [];
    if (h.on) {
      // same maths as vertical_render.fx_graph (HDR_AMOUNT, HDR_SIGMA); the radius follows the preview's width
      const t = v("sharp"), a = 2.1 * t;
      const blur = $("fxSharpBlur"), mix = $("fxSharpMix");
      if (blur && mix) {
        blur.setAttribute("stdDeviation", (12.34 * t * (cv.clientWidth || 360)) / 1080);
        mix.setAttribute("k2", 1 + a);
        mix.setAttribute("k3", -a);
      }
      if (t > 0) bits.push("url(#fxSharp)");
    }
    if (f.color.on && COLOR_PREVIEW[f.color.preset]) bits.push(COLOR_PREVIEW[f.color.preset](f.color.powers[f.color.preset] / 100));
    cv.style.filter = bits.join(" ");
    const gn = $("vxGrain");
    gn.hidden = !f.grain.on;
    gn.style.opacity = (f.grain.power / 100 * 0.6).toFixed(2);
    const vg = $("vxVig");
    vg.hidden = !f.vig.on;
    if (f.vig.on) vg.style.background = vigGradient(f.vig.strength);
    const pl = $("vxPlate");
    const show = !!(f.plate && f.plate.on);
    pl.hidden = !show;
    if (!show) return;
    pl.style.left = `${p.x}%`;
    pl.style.top = `${p.y}%`;
    const bg = `#${p.color}`;
    if (p.img) {
      pl.className = "vx-plate pic";
      pl.style.width = `${20 + p.size * 0.8}%`;
      const url = `/api/projects/${ctx.pid()}/plates/${encodeURIComponent(p.img)}`;
      if (pl.dataset.src !== url) {
        pl.dataset.src = url;
        pl.innerHTML = /\.(mp4|mov|webm)$/i.test(p.img) ? `<video src="${url}" muted loop autoplay playsinline></video>` : `<img src="${url}" alt="" draggable="false">`;
      }
    } else {
      pl.className = "vx-plate";
      pl.dataset.src = "";
      pl.style.width = "";
      pl.style.setProperty("--vx-ps", 0.6 + p.size / 100 * 1.2);
      pl.style.background = bg;
      pl.style.color = ["FFFFFF", "E6C068"].includes(p.color) ? "#111" : "#fff";
      pl.style.borderRadius = `${(p.round / 100 * 1.1).toFixed(2)}em`;
      pl.textContent = p.text || st.opts.hook_text || ctx.clip().title || "Текст плашки";
      hugPlate();
    }
  }

  return { fxOf, buildFx, renderFx };
};
