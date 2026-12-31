/* vx/bg.js — «Весь кадр»: the background behind the picture
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.bg = (K) => {
  const ctx = K.ctx;
  const { st, $, save } = K;
  const { renderFit } = K;  // built before this part
  // this tab's own state: bgImg, blurCv
  // ─── «Весь кадр»: the background behind the picture ─────────────────────────
  // two rows of eight each; any other colour comes from the picker under them
  const BG_SOLID = [["000000", "Чорний"], ["3A3A3A", "Графіт"], ["BDBDBD", "Сірий"], ["FFFFFF", "Білий"], ["F3E7D3", "Кремовий"], ["E6C068", "Золотий"], ["D4552E", "Помаранчевий"], ["B3261E", "Червоний"],
    ["7A1C3B", "Винний"], ["D6548F", "Рожевий"], ["8E7CC3", "Лавандовий"], ["5B2A86", "Фіолетовий"], ["1C3B7A", "Синій"], ["4A9BD9", "Блакитний"], ["1C7A5E", "Смарагдовий"], ["7FB069", "Зелений"]];
  const BG_GRAD = [["5B2A86", "1C3B7A", "Ніч"], ["D4552E", "7A1C3B", "Захід"], ["1C7A5E", "0C2C3B", "Море"], ["444444", "111111", "Графіт"],
    ["3A2C10", "000000", "Чорне золото"], ["E6C068", "7A4B12", "Золото"], ["F3E7D3", "B98E5E", "Пісок"], ["FFFFFF", "C2C8D2", "Світлий"],
    ["FFB02E", "B3261E", "Вогонь"], ["B3261E", "2A0A14", "Вино"], ["F7A1B5", "5B2A86", "Світанок"], ["FF2D8A", "3A1CFF", "Неон"],
    ["C9B6F2", "6B5BB5", "Лаванда"], ["9BD4F5", "3B6FB5", "Небо"], ["2BB3C0", "0B3C5D", "Океан"], ["7FB069", "1E3D2F", "Ліс"]];
  /** {mode: none (black) | blur | color | gradient | image, …}. No saved background is the blur of the clips made before the
   *  switch «Фон», and of the whole-frame pieces of «Авто». */
  const bgOf = () => (st.opts && st.opts.frame === "blur" && st.opts.bg) || { mode: "blur", dim: 0 };
  let before = null; // {key, bg}: what this clip had when the switch went off
  /** The picture of an «image» background, loaded once (null while it loads or when it is missing). */
  function bgPicture(name) {
    const key = `${ctx.pid()}/${name}`;
    if (!st.bgImg || st.bgImg.key !== key) {
      const img = new Image();
      st.bgImg = { key, img, ok: false };
      img.onload = () => { st.bgImg.ok = true; };
      img.src = `/api/projects/${ctx.pid()}/vertical-bg/${name}`;
    }
    return st.bgImg.ok ? st.bgImg.img : null;
  }
  /** The blurred video behind the picture. minus: how much of 255 the clip takes off every channel. */
  function drawBlur(g, v, W, H, vw, vh, minus = 24) {
    // blur = a tiny copy stretched back up (a canvas blur filter on every frame made the preview stutter)
    const s = Math.max(W / vw, H / vh);
    const cvs = st.blurCv || (st.blurCv = [0, 1, 2, 3].map(() => document.createElement("canvas"))), sm = cvs[0];
    const sw = Math.max(8, Math.round(W / 14.4)), sh = Math.max(8, Math.round(H / 14.4));  // 25 columns: as soft as the clip's blur
    cvs.forEach((c, i) => { if (c.width !== sw << i || c.height !== sh << i) { c.width = sw << i; c.height = sh << i; } });
    const step = (from, to) => { const c = to.getContext("2d"); c.imageSmoothingEnabled = true; c.drawImage(from, 0, 0, to.width, to.height); };
    const kw = vw * s * sw / W, kh = vh * s * sh / H;  // by the copy's own size: on a tiny filmstrip tile it is not exactly 1/14.4 of it
    // down and up by halves: in one jump a graphics card takes single pixels of the frame and shows the copy's grid as squares
    cvs[3].getContext("2d").drawImage(v, (sw - kw) * 4, (sh - kh) * 4, kw * 8, kh * 8);
    for (let i = 3; i > 0; i--) step(cvs[i], cvs[i - 1]);
    const sg = sm.getContext("2d");
    // the clip takes 24 of 255 off every channel (vertical_render.blurred_fill(-0.08); «Стрім» 36, streamer._bg_chain), black stays black: inverted, that much added, inverted
    for (const [op, c] of [["difference", "#fff"], ["lighter", `rgb(${minus},${minus},${minus})`], ["difference", "#fff"]]) { sg.globalCompositeOperation = op; sg.fillStyle = c; sg.fillRect(0, 0, sw, sh); }
    sg.globalCompositeOperation = "source-over";
    for (let i = 0; i < 3; i++) step(cvs[i], cvs[i + 1]);
    g.imageSmoothingEnabled = true;
    g.drawImage(cvs[3], 0, 0, W, H);
  }
  function drawBg(g, v, W, H, vw, vh) {
    const bg = bgOf();
    const pic = bg.mode === "image" && bg.image ? bgPicture(bg.image) : null;
    if (bg.mode === "none") { g.fillStyle = "#000"; g.fillRect(0, 0, W, H); } else if (bg.mode === "color" || bg.mode === "gradient") {
      if (bg.mode === "gradient") {
        const gr = g.createLinearGradient(0, 0, 0, H);
        gr.addColorStop(0, `#${bg.c1}`); gr.addColorStop(1, `#${bg.c2 || bg.c1}`);
        g.fillStyle = gr;
      } else g.fillStyle = `#${bg.c1}`;
      g.fillRect(0, 0, W, H);
    } else if (pic) {
      const s = Math.max(W / pic.width, H / pic.height);
      g.drawImage(pic, (W - pic.width * s) / 2, (H - pic.height * s) / 2, pic.width * s, pic.height * s);
    } else {
      drawBlur(g, v, W, H, vw, vh);
    }
    if (bg.dim) { g.fillStyle = `rgba(0,0,0,${bg.dim / 100})`; g.fillRect(0, 0, W, H); }
  }
  function renderBg() {
    const o = st.opts, box = $("vxBg");
    const on = !!o && o.frame === "blur";
    if (box.hidden === on) box.hidden = !on;
    $("vxAutoNote").hidden = !(o && o.frame === "auto");
    if (!on) return;
    renderFit();
    const bg = bgOf();
    const pressed = (id, v) => document.querySelectorAll(`#${id} button`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === String(v))));
    const off = bg.mode === "none";
    $("vxBgOn").checked = !off;
    $("vxBgOpts").hidden = off;
    $("vxBgOnNote").textContent = off ? "Зараз чорний" : "";
    if (off) return;
    pressed("vxBgMode", bg.mode);
    pressed("vxBgDim", bg.dim || 0);
    const [cc, cg] = bg.mode === "color" ? [bg.c1] : bg.mode === "gradient" ? [null, [bg.c1, bg.c2 || bg.c1]] : [];
    const tile = (m) => document.querySelector(`#vxBgMode button[data-v="${m}"] .vx-bgp`).style;
    const v = ctx.video();
    if (v && v.videoWidth && v.readyState >= 2) {  // «Розмитий» shows this very clip, tiny and stretched
      const cv = document.createElement("canvas");
      cv.width = 16; cv.height = 5;
      try { cv.getContext("2d").drawImage(v, 0, 0, 16, 5); tile("blur").background = `center / 100% 100% url(${cv.toDataURL()})`; } catch (_) { /* the plain sample stays */ }
    }
    tile("color").background = `#${cc || "1C3B7A"}`;
    tile("gradient").background = `linear-gradient(#${(cg || BG_GRAD[0])[0]}, #${(cg || BG_GRAD[0])[1]})`;
    const sw = $("vxBgSw");
    sw.hidden = !["color", "gradient"].includes(bg.mode);
    const html = bg.mode === "color"
      ? BG_SOLID.map(([c, n]) => `<button type="button" data-c1="${c}" aria-pressed="${bg.c1 === c}" style="background:#${c}" title="${n}" aria-label="${n}"></button>`).join("")
      : bg.mode === "gradient"
        ? BG_GRAD.map(([a, b, n]) => `<button type="button" data-c1="${a}" data-c2="${b}" aria-pressed="${bg.c1 === a && bg.c2 === b}" style="background:linear-gradient(#${a},#${b})" title="${n}" aria-label="${n}"></button>`).join("")
        : "";
    if (sw.dataset.h !== html) { sw.innerHTML = html; sw.dataset.h = html; }
    $("vxBgColors").hidden = sw.hidden;
    const own = document.querySelector('#vxBgColors .vx-cf[data-key="bg_c1"] .vx-cfh span');
    if (own) own.textContent = bg.mode === "gradient" ? "Верх" : "Свій колір";
    K.syncColors();
    $("vxBgImg").hidden = bg.mode !== "image";
    const has = bg.mode === "image" && !!bg.image;
    const thumb = $("vxBgThumb");
    thumb.hidden = !has;
    const src = has ? `/api/projects/${ctx.pid()}/vertical-bg/${bg.image}` : "";
    if (has && thumb.getAttribute("src") !== src) thumb.src = src;
    $("vxBgUp").textContent = has ? "Змінити картинку" : "＋ Завантажити картинку";
    $("vxBgDel").hidden = !has;
    $("vxBgName").textContent = bg.mode === "image" && !bg.image ? "JPG, PNG або WEBP до 12 МБ" : "";
  }
  function setBg(patch) {
    const bg = { ...bgOf(), ...patch };
    if (patch.mode === "color") { bg.c1 = bg.c1 || BG_SOLID[0][0]; }
    if (patch.mode === "gradient" && bgOf().mode !== "gradient") { bg.c1 = BG_GRAD[0][0]; bg.c2 = BG_GRAD[0][1]; }
    st.opts.bg = bg;
    renderBg();
    save();
  }
  /** «Фон»: off is black, on brings back what this clip had (at first the blur). */
  function bgSwitch(on) {
    const key = `${ctx.pid()}/${ctx.clip().clip_index}`;
    if (!on) { before = { key, bg: bgOf() }; st.opts.bg = { mode: "none", dim: 0 }; }
    else st.opts.bg = before && before.key === key ? before.bg : { mode: "blur", dim: 0 };
    renderBg();
    save();
  }
  async function uploadBg(file) {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const r = await Api.fetch(`/api/projects/${ctx.pid()}/vertical-bg`, { method: "POST", body: fd });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || r.statusText);
      setBg({ mode: "image", image: j.name });
    } catch (e) {
      ctx.toast("Не вдалося завантажити картинку: " + e.message, true);
    }
  }

  K.drawBlur = drawBlur;
  return { bgOf, drawBg, renderBg, setBg, bgSwitch, uploadBg };
};
