/**
 * vertical.js — the «📱 Вертикальні кліпи» screen of the editor.
 * Live preview: draws the editor's own <video> into a 9:16 canvas with the server's crop plan
 * (face tracking / blurred fit / two people stacked) and lays the caption style over it, synced
 * to the playhead. Settings are saved per clip (vertical_opts) and remembered as the template for
 * clips you haven't touched yet. Rendering itself happens on the server (ffmpeg + .ass).
 * «Стрім: вебка + гра» (frame "stream"): the server finds the webcam rectangle once per video (streamer.py);
 * the «Рамки на кадрі» view shows it over the 16:9 frame, where it and the game area can be dragged.
 * The «look» (layout, sizes, zooms, window, styling) is kept per video on the server; one clip may have its own
 * (opts.stream_look). streamPlan() is the twin of streamer.plan(), so sliders and drags on the phone are live.
 * Wired by editor.js through Vertical.attach(ctx).
 */
const Vertical = (() => {
  const $ = (id) => document.getElementById(id);
  const TEMPLATE_KEY = "studio-vertical-template";
  const STYLES = [
    { id: "none", name: "Без субтитрів", chunk: 0 },
    { id: "hl", name: "Хайлайт", chunk: 3, chars: 16, mode: "word", pos: 66 },
    { id: "kar", name: "Караоке", chunk: 6, chars: 22, mode: "fill", pos: 66 },
    { id: "one", name: "Одне слово", chunk: 1, chars: 14, mode: "word", pos: 66 },
    { id: "box", name: "Блок", chunk: 6, chars: 30, mode: "none", pos: 66 },
    { id: "gold", name: "Чорне золото", chunk: 3, chars: 16, mode: "word", pos: 66 },
    { id: "min", name: "Мінімал", chunk: 7, chars: 34, mode: "none", pos: 72 },
    { id: "pop", name: "Двоколір", chunk: 4, chars: 22, mode: "lines", pos: 66, cycle: true },
    { id: "neon", name: "Неон", chunk: 4, chars: 22, mode: "lines", pos: 66 },
    { id: "pod", name: "Подкаст", chunk: 7, chars: 40, mode: "lines", pos: 66, fill: 18 },
  ];
  // Fonts offered for subtitles and the title: [id, name, script]. Same ids as vertical_render.FONT_CHOICES.
  const FONTS = [
    ["montserrat", "Montserrat", "cyr"],
    ["rubik", "Rubik", "cyr"],
    ["unbounded", "Unbounded", "cyr"],
    ["oswald", "Oswald", "cyr"],
    ["russo", "Russo One", "cyr"],
    ["playfair", "Playfair Display", "cyr"],
    ["pacifico", "Pacifico", "cyr"],
    ["lobster", "Lobster", "cyr"],
    ["comfortaa", "Comfortaa", "cyr"],
    ["caveat", "Caveat", "cyr"],
    ["nunito", "Nunito", "cyr"],
    ["fira", "Fira Condensed", "cyr"],
    ["bebas", "Bebas Neue", "lat"],
    ["anton", "Anton", "lat"],
    ["bangers", "Bangers", "lat"],
    ["marker", "Permanent Marker", "lat"],
    ["archivo", "Archivo Black", "lat"],
  ];
  const FONT_SCRIPTS = [["cyr", "Кирилиця"], ["lat", "Латиниця"]];
  let ctx = null;
  const st = { opts: null, plan: null, planKey: "", words: [], loading: false, raf: 0, saveTimer: null, pending: null, selWord: null, zipJob: null, capKey: "",
    half: {}, halfTimer: null, bgImg: null, stream: null, streamPid: "", autoPid: "", sel: null, view: "phone", drag: null, live: null, gesture: null, suppressClick: false, wheelTimer: null, spMemo: null,
    ideasBusy: null, ideasAsked: new Set(), tsel: null, tselTimer: 0, templates: [], status: new Map(), batch: null, listTimer: 0, listZip: null, viewRestored: false };

  // What each style tile shows: one short phrase drawn in that style
  const TILE = { none: "<i>без тексту</i>", hl: "ЦЕ <i>ВОНО</i>", kar: "<i>ЦЕ</i> ВОНО", one: "ВОНО", box: "<i>Це воно</i>", gold: "ЦЕ <i>ВОНО</i>", min: "це воно", pop: "ЦЕ <i>ВОНО</i>", neon: "<i>ЦЕ</i> ВОНО", pod: "<i>ЦЕ</i> ВОНО" };
  const styleOf = (id) => STYLES.find((s) => s.id === id) || STYLES[1];
  // The font a style draws with (when none is picked) and the fonts that have a lighter cut for «Ж» switched off
  const STYLE_FONT = { hl: "montserrat", kar: "rubik", one: "unbounded", box: "rubik", gold: "russo", min: "oswald", neon: "montserrat", pod: "montserrat", pop: "montserrat" };
  const LIGHT_FONTS = ["montserrat", "rubik", "unbounded", "oswald", "playfair", "comfortaa", "caveat", "nunito"];
  const fontIdOf = (o) => (FONTS.some((f) => f[0] === o.font) ? o.font : STYLE_FONT[o.style] || "montserrat");
  const hasLight = (o) => LIGHT_FONTS.includes(fontIdOf(o));
  // «Aa» look presets (same ids as vertical_render.PRESETS): [id, plate colour or "", letter colour, name]
  const PRESETS = [["yel", "FFD400", "111111", "Жовта плашка"], ["pur", "7A00FF", "FFFFFF", "Фіолетова плашка"], ["wpu", "FFFFFF", "7A00FF", "Біла, фіолетовий текст"],
    ["wbk", "FFFFFF", "111111", "Біла плашка"], ["blk", "000000", "FFFFFF", "Чорна плашка"], ["ow", "", "FFFFFF", "Біле з обведенням"], ["oy", "", "FFE14D", "Жовте з обведенням"]];
  function renderPresets(id, cur, withDuo) {
    $(id).innerHTML = `<button type="button" data-v="" aria-pressed="${!cur}" title="${withDuo ? "Біла плашка" : "Як у стилі"}">⊘</button>` +
      (withDuo ? `<button type="button" data-v="duo" aria-pressed="${cur === "duo"}" title="Два кольори: перший рядок кольоровий"><span style="color:#ff9f1c;-webkit-text-stroke:3px #000;paint-order:stroke fill">A</span><span style="color:#fff;-webkit-text-stroke:3px #000;paint-order:stroke fill">a</span></button>` : "") +
      PRESETS.map(([k, bg, fg, n]) => `<button type="button" data-v="${k}" aria-pressed="${k === cur}" title="${n}" style="color:#${fg};${bg ? `background:#${bg}` : "-webkit-text-stroke:3px #000;paint-order:stroke fill"}">Aa</button>`).join("");
  }
  // «🎲 Випадковий вигляд»: what to shuffle, which alphabet the fonts come from, plate or not (remembered between visits)
  // two separate dice: «sub» (the subtitles) and «hook» (the title), each with its own remembered options
  const RND_KEYS = { sub: "studio-random-look", hook: "studio-random-look-hook" };
  const RND_WHAT = { sub: { style: true, font: true, preset: true, color: true }, hook: { font: true, preset: true, caps: true, ital: false, color: true } };
  const rndPrefs = (kind = "sub") => {
    let p = {};
    try { p = JSON.parse(localStorage.getItem(RND_KEYS[kind]) || "{}") || {}; } catch (_) { /* no storage */ }
    return { script: p.script === "lat" ? "lat" : "cyr", plate: ["yes", "no"].includes(p.plate) ? p.plate : "any",
      what: { ...RND_WHAT[kind], ...(p.what || {}) } };
  };
  const rndSave = (p, kind = "sub") => { try { localStorage.setItem(RND_KEYS[kind], JSON.stringify(p)); } catch (_) { /* no storage */ } };
  const pick = (a) => a[Math.floor(Math.random() * a.length)];
  // Readability (WCAG contrast): the letters against what they sit on (plate, or the dark edge when there is none)
  const lum = (h) => { const n = parseInt(h, 16); return [n >> 16, (n >> 8) & 255, n & 255].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }).reduce((a, v, i) => a + v * [0.2126, 0.7152, 0.0722][i], 0); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  /** Lowest contrast ratio of the look's letters (and accent) against their background: >= 4.5 reads well, < 3 is hard to read. */
  function readability(o, kind) {
    if (kind === "hook") {
      if (o.hook_style === "duo") { const bg = "000000"; return Math.min(ratio(o.hook_fg || "FFFFFF", bg), ratio(o.hook_color || "FF9F1C", bg)); }
      const p = presetOf(o.hook_preset), plate = o.hook_plate || (p ? p[1] : "FFFFFF");
      if (!plate) return ratio(o.hook_fg || (p ? p[2] : "FFFFFF"), "000000");
      return ratio(o.hook_fg || (p && !o.hook_plate ? p[2] : contrastFg(plate)), plate);
    }
    const p = presetOf(o.preset), plate = o.plate_bg || (p ? p[1] : ""), bg = plate || "000000";
    const fg = o.text || (p ? p[2] : "FFFFFF"), acc = o.color || DEFAULT_ACCENT[o.style] || "FFE14D";
    return Math.min(ratio(fg, bg), plate ? 99 : ratio(acc, bg) + 1.5);
  }
  function randomLook(kind = "sub") {
    const o = st.opts;
    for (let i = 0; i < 40; i++) { rollLook(kind); if (readability(o, kind) >= 4.5) break; } // an unreadable roll is thrown away
    renderControls(); renderNote(); writeTemplate(o); save();
  }
  function rollLook(kind) {
    const p = rndPrefs(kind), o = st.opts, w = p.what;
    const fonts = FONTS.filter((f) => (p.script === "cyr" ? f[2] === "cyr" : true)).map((f) => f[0]);
    const latinFirst = FONTS.filter((f) => f[2] === "lat").map((f) => f[0]);
    const pool = p.script === "lat" ? [...latinFirst, ...latinFirst, ...fonts] : fonts; // Latin: the display fonts come up more often
    const presetFor = () => {
      const plated = PRESETS.filter((x) => x[1]).map((x) => x[0]), bare = ["", ...PRESETS.filter((x) => !x[1]).map((x) => x[0])];
      return pick(p.plate === "yes" ? plated : p.plate === "no" ? bare : [...plated, ...bare]);
    };
    if (kind === "hook") {
      if (w.font) o.hook_font = pick(pool);
      if (w.preset) {
        // on the title ⊘ is the usual white plate, «Два кольори» has none
        const plated = ["", ...PRESETS.filter((x) => x[1]).map((x) => x[0])], bare = ["duo", ...PRESETS.filter((x) => !x[1]).map((x) => x[0])];
        const v = pick(p.plate === "yes" ? plated : p.plate === "no" ? bare : [...plated, ...bare]);
        o.hook_style = v === "duo" ? "duo" : "white";
        o.hook_preset = v && v !== "duo" ? v : null;
      }
      if (w.caps) o.hook_caps = pick([null, null, "low", "cap"]);
      if (w.ital) o.hook_ital = Math.random() < 0.4;
      if (w.color) {
        o.hook_color = pick(ACCENTS);
        o.hook_fg = pick([null, null, "FFFFFF", "111111", ...ACCENTS]);
      }
      return;
    }
    if (w.style) o.style = pick(STYLES.filter((s) => s.id !== "none")).id;
    if (o.style === "none") o.style = "hl";
    if (w.font) o.font = pick(pool);
    if (w.preset) o.preset = presetFor() || null;
    if (w.color) o.color = pick(ACCENTS);
  }
  const presetOf = (k) => PRESETS.find((p) => p[0] === k);
  const contrastFg = (hex) => { const n = parseInt(hex, 16); return 0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255) > 150 ? "111111" : "FFFFFF"; };
  /** The «Aa» look of a preset with the picked plate and text colours over it (mirrors vertical_render.build_ass): [id, plate, letters, name] */
  function lookOf(presetId, plate, fg) {
    let p = presetOf(presetId);
    if (plate) p = [p ? p[0] : "custom", plate, fg || (p ? p[2] : contrastFg(plate)), ""];
    else if (p && fg) p = [p[0], p[1], fg, p[3]];
    return p;
  }
  const ACCENTS = ["FFE14D", "7CFF4F", "FF4D4D", "4DC3FF", "FF5EC4", "E6C068", "FF9F1C", "3FA0FF", "D4FF00", "FF2D6F"];
  const TEXTS = [["FFFFFF", "Біле"], ["FFE14D", "Жовте"], ["FFF8EC", "Кремове"]];
  // ---- Colour fields (as in CapCut): a square swatch + hex; opens a free picker, «my colours» and a base palette
  const PALETTE = ["FFFFFF", "F2F2F2", "BFBFBF", "808080", "404040", "000000", "FFF8EC", "FFE14D", "FFC400", "FF9F1C", "FF6B35", "FF4D4D",
    "E02020", "FF2D6F", "FF5EC4", "D6249F", "7A00FF", "5B3DF5", "3FA0FF", "4DC3FF", "2BD9A5", "7CFF4F", "D4FF00", "E6C068"];
  const MY_KEY = "studio-my-colours";
  const HEX_RE = /^[0-9A-F]{6}$/;
  const myColors = () => { try { const a = JSON.parse(localStorage.getItem(MY_KEY) || "[]"); return Array.isArray(a) ? a.filter((c) => HEX_RE.test(c)) : []; } catch (_) { return []; } };
  const saveMy = (a) => { try { localStorage.setItem(MY_KEY, JSON.stringify(a.slice(0, 18))); } catch (_) { /* no storage */ } };
  function hexToHsv(hex) {
    const n = parseInt(hex, 16), r = (n >> 16) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
    let h = 0;
    if (d) h = mx === r ? ((g - b) / d + 6) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return [h * 60, mx ? d / mx : 0, mx];
  }
  function hsvToHex(h, s, v) {
    const f = (n) => { const k = (n + h / 60) % 6; return v - v * s * Math.max(0, Math.min(k, 4 - k, 1)); };
    return [f(5), f(3), f(1)].map((x) => Math.round(x * 255).toString(16).padStart(2, "0")).join("").toUpperCase();
  }
  const COLOR_FIELDS = {
    vxSubColors: [["text", "Колір тексту без фокусу", "Авто: колір стилю. Так виглядають слова, які зараз не звучать"], ["color", "Колір фокусу", "Авто: колір стилю. Слово, що звучить, або підсвічені слова"], ["plate_bg", "Колір плашки", "Без власного: за пресетом"]],
    vxHookColors: [["hook_fg", "Колір тексту", "Авто: за пресетом"], ["hook_color", "Колір першого рядка", "Авто: помаранчевий"], ["hook_plate", "Колір плашки", "Без власного: за пресетом"]],
  };
  const cp = { open: "", hsv: [0, 0, 1], drag: false }; // one picker open at a time
  const colorOf = (key) => (st.opts && st.opts[key]) || "";
  const autoOf = (key) => (key === "color" ? DEFAULT_ACCENT[st.opts.style] || "FFE14D" : key === "text" ? "FFFFFF" : "");
  const sqBtn = (c, cls = "") => `<button type="button" class="vx-q ${cls}" data-c="${c}" style="background:#${c}" title="#${c}" aria-label="#${c}"></button>`;
  function buildColorFields() {
    for (const [cid, list] of Object.entries(COLOR_FIELDS)) {
      $(cid).innerHTML = list.map(([key, label, auto]) => `<div class="vx-cf" data-key="${key}">
        <button type="button" class="vx-cfh" aria-expanded="false"><i class="vx-sq"></i><span>${label}</span><em></em></button>
        <div class="vx-cfp" hidden>
          <div class="vx-sv"><i></i></div>
          <div class="vx-hue"><i></i></div>
          <div class="vx-cfrow"><input class="vx-hex" maxlength="7" spellcheck="false" aria-label="${label}: HEX"><button type="button" class="vx-auto ed-btn sm" title="${auto}">Авто</button></div>
          <div class="vx-sub">Мої кольори</div><div class="vx-grid vx-my"></div>
          <div class="vx-sub">Базові</div><div class="vx-grid vx-base">${PALETTE.map((c) => sqBtn(c)).join("")}</div>
        </div></div>`).join("");
    }
  }
  function paintField(f) {
    const key = f.dataset.key, v = colorOf(key), eff = v || autoOf(key), open = cp.open === key;
    const sq = f.querySelector(".vx-sq");
    sq.style.background = eff ? `#${eff}` : "";
    sq.classList.toggle("none", !eff);
    f.querySelector(".vx-cfh em").textContent = v ? `#${v}` : "Авто";
    f.querySelector(".vx-cfh").setAttribute("aria-expanded", String(open));
    const panel = f.querySelector(".vx-cfp");
    panel.hidden = !open;
    if (!open) return;
    const [h, s, b] = cp.hsv;
    const sv = f.querySelector(".vx-sv");
    sv.style.setProperty("--h", Math.round(h));
    sv.firstElementChild.style.left = `${s * 100}%`;
    sv.firstElementChild.style.top = `${(1 - b) * 100}%`;
    f.querySelector(".vx-hue i").style.left = `${(h / 360) * 100}%`;
    const hx = f.querySelector(".vx-hex");
    if (document.activeElement !== hx) hx.value = v ? `#${v}` : "";
    f.querySelectorAll(".vx-base .vx-q").forEach((q) => q.setAttribute("aria-pressed", String(q.dataset.c === v)));
    const cur = hsvToHex(h, s, b);
    const my = f.querySelector(".vx-my");
    const html = `<button type="button" class="vx-q vx-add" title="Додати #${cur} у «Мої кольори»" aria-label="Додати поточний колір">+</button>` +
      myColors().map((c) => `<span class="vx-mq">${sqBtn(c, c === v ? "on" : "")}<button type="button" class="vx-del" data-c="${c}" title="Видалити #${c} зі «Моїх кольорів»" aria-label="Видалити #${c}">×</button></span>`).join("");
    if (my.dataset.h !== html) { my.innerHTML = html; my.dataset.h = html; } // not rebuilt when unchanged, so a click is never lost to a re-render
  }
  // A colour that the current look never draws is hidden instead of sitting there as a button that does nothing
  const fieldShown = (key) => (key === "color" ? !["box", "min"].includes(st.opts.style) : key === "hook_color" ? st.opts.hook_style === "duo" : true);
  function syncColors() {
    document.querySelectorAll(".vx-cf").forEach((f) => { f.hidden = !fieldShown(f.dataset.key); });
    document.querySelectorAll(".vx-cf").forEach(paintField);
    for (const [id, kind] of [["vxSubRead", "sub"], ["vxHookRead", "hook"]]) { const el = $(id); if (el && st.opts) el.hidden = readability(st.opts, kind) >= 3; }
  }
  /** commit = false while dragging (live preview only); true saves the colour like any other option. */
  function applyColor(key, hex, commit) {
    if (key === "hook_plate" && hex && st.opts.hook_style === "duo") st.opts.hook_style = "white"; // «Два кольори» has no plate
    if (commit) { setOpt(key, hex || null); return; }
    st.opts[key] = hex || null;
    st.capKey = "";
    paintPhoneLook(st.opts, parseFloat($("vxCap").style.top) || 66, parseFloat($("vxHook").style.top) || 9.9);
    syncColors();
  }
  function wireColorFields() {
    buildColorFields();
    const field = (e) => e.target.closest(".vx-cf");
    for (const cid of Object.keys(COLOR_FIELDS)) {
      const root = $(cid);
      root.addEventListener("click", (e) => {
        const f = field(e);
        if (!f) return;
        const key = f.dataset.key;
        if (e.target.closest(".vx-cfh")) {
          cp.open = cp.open === key ? "" : key;
          cp.hsv = hexToHsv(colorOf(key) || autoOf(key) || "FFFFFF");
          syncColors();
        } else if (e.target.closest(".vx-del")) {
          const c = e.target.closest(".vx-del").dataset.c;
          saveMy(myColors().filter((x) => x !== c));
          syncColors();
        } else if (e.target.closest(".vx-add")) {
          const c = hsvToHex(...cp.hsv), a = myColors().filter((x) => x !== c);
          saveMy([c, ...a]);
          syncColors();
        } else if (e.target.closest(".vx-q")) {
          const c = e.target.closest(".vx-q").dataset.c;
          cp.hsv = hexToHsv(c);
          applyColor(key, c, true);
        } else if (e.target.closest(".vx-auto")) {
          applyColor(key, null, true);
        }
      });
      root.addEventListener("input", (e) => {
        const f = field(e);
        if (!f || !e.target.classList.contains("vx-hex")) return;
        const c = e.target.value.trim().replace("#", "").toUpperCase();
        if (HEX_RE.test(c)) { cp.hsv = hexToHsv(c); applyColor(f.dataset.key, c, false); }
      });
      root.addEventListener("change", (e) => {
        const f = field(e);
        if (!f || !e.target.classList.contains("vx-hex")) return;
        const c = e.target.value.trim().replace("#", "").toUpperCase();
        if (HEX_RE.test(c)) applyColor(f.dataset.key, c, true); else { e.target.value = colorOf(f.dataset.key) ? `#${colorOf(f.dataset.key)}` : ""; }
      });
      root.addEventListener("keydown", (e) => { e.stopPropagation(); });
      root.addEventListener("pointerdown", (e) => {
        const area = e.target.closest(".vx-sv, .vx-hue"), f = field(e);
        if (!area || !f) return;
        e.preventDefault();
        const key = f.dataset.key, isSv = area.classList.contains("vx-sv");
        const move = (ev) => {
          const r = area.getBoundingClientRect(), x = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width)), y = Math.max(0, Math.min(1, (ev.clientY - r.top) / r.height));
          cp.hsv = isSv ? [cp.hsv[0], x, 1 - y] : [x * 360 % 360 || (x === 1 ? 359.9 : 0), cp.hsv[1], cp.hsv[2]];
          cp.drag = true;
          applyColor(key, hsvToHex(...cp.hsv), false);
        };
        const up = () => {
          window.removeEventListener("pointermove", move);
          window.removeEventListener("pointerup", up);
          cp.drag = false;
          applyColor(key, hsvToHex(...cp.hsv), true);
        };
        window.addEventListener("pointermove", move);
        window.addEventListener("pointerup", up);
        move(e);
      });
    }
  }
  const DEFAULT_ACCENT = { hl: "FFE14D", kar: "7CFF4F", one: "FFCF33", gold: "E6C068", box: "FFE14D", min: "FFE14D", neon: "3FA0FF", pod: "D4FF00", pop: "FF2D6F" };
  const TEMPLATE_FIELDS = ["style", "frame", "pos", "hook", "size", "color", "text", "hook_style", "hook_size", "hook_full",
    "round", "stroke", "hook_round", "hook_stroke", "hook_pos", "font", "hook_font", "caps", "ital", "under", "light", "preset", "hook_preset", "hook_caps", "hook_ital", "hook_under", "hook_light", "fx"];
  const LIGHT = ["FFFFFF", "FFF8EC"];
  // Same rule as the renderer: a white edge on white letters would melt them, so they keep the black one.
  const letterEdge = (stroke, text) => (stroke && !(stroke === "FFFFFF" && LIGHT.includes(text)) ? `#${stroke}` : "#000");

  function readTemplate() {
    try { return JSON.parse(localStorage.getItem(TEMPLATE_KEY) || "{}") || {}; } catch (_) { return {}; }
  }
  // «Стрім» is a property of the video, not a taste: it is remembered per video, other videos keep their own frame.
  const STREAM_KEY = "studio-stream-videos";
  function streamVideos() {
    try { return JSON.parse(localStorage.getItem(STREAM_KEY) || "[]") || []; } catch (_) { return []; }
  }
  function markStreamVideo(on) {
    const pid = ctx.pid();
    const list = streamVideos().filter((x) => x !== pid);
    if (on) list.push(pid);
    try { localStorage.setItem(STREAM_KEY, JSON.stringify(list.slice(-200))); } catch (_) {}
  }
  /** «Стрім» on/off for the whole video, on the server too (the zip and clips nobody opened follow it). */
  function setStreamUse(on) {
    markStreamVideo(on);
    ctx.api(`/api/projects/${ctx.pid()}/stream?detect=false`).then((s) => {
      if (!on && !s.known) return;  // never searched: nothing to switch off
      return ctx.api(`/api/projects/${ctx.pid()}/stream`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ keep_cam: true, use: on }),
      }).then((info) => { if (st.streamPid === ctx.pid() || !st.stream) { st.stream = info; st.streamPid = ctx.pid(); } });
    }).catch(() => {});
  }

  /** A stream recording with a webcam switches clips nobody touched to «Стрім» by itself, and says so in a window
   * («Схоже, це запис стріму») once per video. An older video is searched now, with the window showing the search. */
  const SEEN_KEY = "studio-stream-seen";
  function seenVideos() {
    try { return JSON.parse(localStorage.getItem(SEEN_KEY) || "[]") || []; } catch (_) { return []; }
  }
  function markSeen(pid) {
    try { localStorage.setItem(SEEN_KEY, JSON.stringify([...seenVideos().filter((x) => x !== pid), pid].slice(-300))); } catch (_) {}
  }
  const LAYOUT_NAMES = { top: "вебка зверху", full: "вебка + вся гра", pip: "гра на весь екран" };

  async function autoStream() {
    const pid = ctx.pid();
    if (st.autoPid === pid || $("edVx").hidden) return;
    st.autoPid = pid;
    // «Весь кадр» was chosen when the video was added: no search for a webcam or faces
    if (ctx.framing && ctx.framing() === "blur") return;
    if (ctx.framing && ctx.framing() === "stream" && !streamVideos().includes(pid)) markStreamVideo(true);
    const seen = seenVideos().includes(pid) || streamVideos().includes(pid);
    let info;
    try {
      info = await ctx.api(`/api/projects/${pid}/stream?detect=false`);
      if (!info.known) {
        if (!seen) modalChecking();
        info = await ctx.api(`/api/projects/${pid}/stream`);  // an older video: search now (5-15 s)
      }
    } catch (_) { closeModal(); return; }
    if (ctx.pid() !== pid || !info.cam || info.use === false || seen) { closeModal(); return; }
    if (info.use !== true) {
      try {
        info = await ctx.api(`/api/projects/${pid}/stream`, {
          method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ keep_cam: true, use: true }),
        });
      } catch (_) { closeModal(); return; }
    }
    markStreamVideo(true);
    markSeen(pid);
    if (ctx.pid() !== pid) return;
    st.stream = info;
    st.streamPid = pid;
    const c = ctx.clip();
    if (c && !Object.keys(c.vertical_opts || {}).length && st.opts && st.opts.frame !== "stream") {
      st.opts.frame = "stream";
      loadPlan(true);
      renderControls();
      renderNote();
    }
    if (st.modalSkipped) { st.modalSkipped = false; ctx.toast("Це запис стріму: увімкнула «Стрім: вебка + гра». Повернути можна у вкладці «Кадр»."); return; }
    modalFound(info);
  }

  function showModal(title, steps, mode) {
    const m = $("vxStreamModal");
    $("vxSmTitle").textContent = title;
    $("vxSmSteps").innerHTML = steps.map(([t, wait]) => `<li class="${wait ? "wait" : ""}">${escapeText(t)}</li>`).join("");
    $("vxSmBar").hidden = mode !== "checking";
    $("vxSmThumb").hidden = mode !== "found";
    ["vxSmNo", "vxSmFix", "vxSmOk"].forEach((id) => { $(id).hidden = mode !== "found"; });
    $("vxSmSkip").hidden = mode !== "checking";
    m.dataset.mode = mode;
    if (m.hidden) { st.modalFocus = document.activeElement; m.hidden = false; }
    (mode === "found" ? $("vxSmOk") : $("vxSmSkip")).focus();
  }
  function closeModal() {
    const m = $("vxStreamModal");
    clearInterval(st.modalTimer);
    if (m.hidden) return;
    m.hidden = true;
    if (st.modalFocus && st.modalFocus.focus) st.modalFocus.focus();
  }
  function modalChecking() {
    st.modalSkipped = false;
    showModal("📺 Перевіряю, чи це стрім…", [["Дивлюся кадри з усього відео, шукаю вебку стрімера", true]], "checking");
    const bar = $("vxSmBar").firstElementChild, t0 = Date.now();
    bar.style.width = "4%";
    clearInterval(st.modalTimer);
    st.modalTimer = setInterval(() => { bar.style.width = `${Math.min(95, 4 + ((Date.now() - t0) / 15000) * 91)}%`; }, 500);
  }
  function modalFound(info) {
    clearInterval(st.modalTimer);
    const [x, y, w, h] = info.cam;
    const side = x + w / 2 < 0.4 ? "зліва" : x + w / 2 > 0.6 ? "справа" : "посередині";
    const lk = cleanLook(info.look);
    showModal("📺 Схоже, це запис стріму", [
      ["Переглянула 20 кадрів з усього відео"],
      [`Знайшла вебку стрімера (${side})`],
      [`Вертикальні кліпи: «Стрім: вебка + гра», ${LAYOUT_NAMES[lk.layout]}`],
    ], "found");
    const v = ctx.video(), cv = $("vxSmCanvas");
    if (v.videoWidth) {
      cv.width = 640;
      cv.height = Math.round((640 * v.videoHeight) / v.videoWidth);
      try { cv.getContext("2d").drawImage(v, 0, 0, cv.width, cv.height); } catch (_) {}
    }
    Object.assign($("vxSmBox").style, { left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` });
  }
  function modalNotStream() {
    closeModal();
    setStreamUse(false);
    const c = ctx.clip();
    if (c && !Object.keys(c.vertical_opts || {}).length && st.opts.frame === "stream") {
      st.opts.frame = "auto";
      loadPlan(true);
      renderControls();
      renderNote();
    }
  }

  function writeTemplate(o) {
    const t = {};
    const old = readTemplate();
    TEMPLATE_FIELDS.forEach((k) => { t[k] = o[k]; });
    if (t.fx) t.fx = { ...t.fx, plate: null }; // the plate belongs to one clip
    if (t.frame === "stream") t.frame = old.frame && old.frame !== "stream" ? old.frame : "auto";
    try { localStorage.setItem(TEMPLATE_KEY, JSON.stringify(t)); } catch (_) {}
  }

  function optsFor(clip) {
    const own = clip.vertical_opts || {};
    const base = { style: "hl", frame: "auto", pos: null, hook: false, edits: {}, size: 1, color: null, text: null,
      hook_text: null, hook_style: "white", hook_size: 1, hook_full: false,
      round: false, stroke: null, hook_round: false, hook_stroke: null, hook_pos: null, stream_look: null, focus: [], fx: null };
    const o = Object.keys(own).length ? { ...base, ...own, edits: { ...(own.edits || {}) } } : { ...base, ...readTemplate(), edits: {} };
    if (!Object.keys(own).length && streamVideos().includes(ctx.pid())) o.frame = "stream";
    // the framing picked in the window «Налаштування для цього відео» (only for clips nobody has touched)
    else if (!Object.keys(own).length && ctx.framing && ["auto", "blur", "stream"].includes(ctx.framing())) o.frame = ctx.framing();
    if (o.frame === "track" || o.frame === "split") o.frame = "auto"; // these now live inside «Авто»
    o.stroke = null; o.hook_stroke = null;  // the edge rows are gone: an old saved edge would show with no way to remove it
    return o;
  }

  // ─── Controls ──────────────────────────────────────────────────────────────
  /** Runs a re-render that rebuilds buttons with innerHTML and puts the keyboard back on the same button
   * (same data-v, else the same place in its group), so picking a style with Enter does not drop it to <body>. */
  function holdFocus(render) {
    const a = document.activeElement;
    const box = a && a !== document.body ? a.parentElement?.closest("[id]") : null;
    const v = a?.dataset?.v;
    const i = box ? [...box.querySelectorAll(a.tagName)].indexOf(a) : -1;
    render();
    if (!box || a.isConnected || !box.isConnected) return;
    const same = v !== undefined ? [...box.querySelectorAll("[data-v]")].find((b) => b.dataset.v === v) : null;
    (same || box.querySelectorAll(a.tagName)[i])?.focus({ preventScroll: true });
  }
  /** How low the subtitles may go: with a safe zone picked, until their bottom edge meets the app's bottom panel
   *  (never less than the usual 80). Without a zone: the slider's own limit. */
  function capPosMax() {
    const z = window.VxSafe && window.VxSafe.zone();
    if (!z) return 80;
    const ph = $("vxPhone").getBoundingClientRect(), cap = $("vxCap");
    let half = 3;  // an empty or hidden line: about one line of text; the letter edge (stroke) adds ~0.5% below the measured text
    if (ph.height && !cap.hidden && cap.textContent.trim()) {
      const r = document.createRange(); r.selectNodeContents(cap);
      const h = r.getBoundingClientRect().height;
      if (h) half = (h / 2 / ph.height) * 100;
    }
    half += 0.5;
    return Math.max(80, Math.min(90, Math.floor((1 - z.bottom) * 100 - half)));
  }
  /** The height slider's limit follows the zone; never below the value it holds now (a clip already lower is left where it is). */
  function syncPosMax() {
    const inp = $("vxPos");
    inp.max = Math.max(capPosMax(), Math.ceil(Number(inp.value) || 0));
  }
  /** Puts a look on the phone preview: caption style, fonts, colours, title plate. Used by the panels and by the template preview. */
  function paintPhoneLook(o, capTop, hookPos) {
    const acc = o.color || DEFAULT_ACCENT[o.style] || "FFE14D";
    const ph = $("vxPhone");
    ph.className = `vx-phone vx-s-${o.style}` + (ph.classList.contains("playing") ? " playing" : "");
    for (const [k, attr, v] of [["font", "ff", "--vx-ff"], ["hook_font", "hff", "--vx-hff"]]) {
      if (FONTS.some((f) => f[0] === o[k])) { ph.dataset[attr] = "1"; ph.style.setProperty(v, `"VXF ${o[k]}"`); }
      else { delete ph.dataset[attr]; ph.style.removeProperty(v); }
    }
    ph.style.setProperty("--vx-s", o.size || 1);
    ph.dataset.ital = o.ital ? "1" : "";
    const pp = lookOf(o.preset, o.plate_bg, o.text), hp = o.hook_style === "duo" ? null : lookOf(o.hook_preset, o.hook_plate, o.hook_fg);
    if (pp) ph.dataset.preset = pp[1] ? "plate" : "text"; else delete ph.dataset.preset; // an EMPTY data-preset would still match [data-preset] and hide the picked text colour
    ph.style.setProperty("--vx-pbg", pp && pp[1] ? `#${pp[1]}` : "transparent");
    ph.style.setProperty("--vx-pfg", pp ? `#${pp[2]}` : "inherit");
    ph.style.setProperty("--vx-hpbg", hp && hp[1] ? `#${hp[1]}` : "transparent");
    ph.style.setProperty("--vx-hpfg", hp ? `#${hp[2]}` : "inherit");
    ph.dataset.light = o.light && hasLight(o) ? "1" : "";
    ph.style.setProperty("--vx-lf", `"VXL ${fontIdOf(o)}"`);
    ph.dataset.under = o.under ? "1" : "";
    ph.style.setProperty("--vx-acc", `#${acc}`);
    ph.style.setProperty("--vx-txt", `#${o.text || "FFFFFF"}`);
    ph.style.setProperty("--vx-hs", o.hook_size || 1);
    ph.style.setProperty("--vx-r", o.round ? ".62em" : "0");
    ph.style.setProperty("--vx-hr", o.hook_round ? ".8em" : "0");
    ph.style.setProperty("--vx-edge", o.stroke ? `#${o.stroke}` : "transparent");
    ph.style.setProperty("--vx-hedge", o.hook_stroke ? `#${o.hook_stroke}` : "transparent");
    ph.style.setProperty("--vx-stroke", letterEdge(o.stroke, o.text || "FFFFFF"));
    ph.style.setProperty("--vx-hstroke", letterEdge(o.hook_stroke, o.hook_fg || "FFFFFF"));
    $("vxCap").style.top = `${capTop}%`;
    syncPosMax();
    const hook = $("vxHook");
    hook.style.top = `${hookPos}%`;
    // the title's own colours (else the subtitles' or the preset's): accent = plate / first line, fg = the letters
    hook.style.setProperty("--vx-acc", `#${o.hook_color || (o.hook_style === "duo" ? "FF9F1C" : "FFE14D")}`); // never the subtitles' colours
    hook.style.setProperty("--vx-txt", `#${o.hook_fg || "FFFFFF"}`);
    if (o.hook_fg) { hook.dataset.hfg = "1"; hook.style.setProperty("--vx-hfg", `#${o.hook_fg}`); } else { delete hook.dataset.hfg; hook.style.removeProperty("--vx-hfg"); }
    hook.className = `vx-hook h-${hp ? (hp[1] ? "preset" : "outline") : o.hook_style || "white"}`;
    setHookText(hook, hookCase(o, o.hook_text || ctx.clip().title || ""), !!hp ? !!hp[1] : ["white", "black", "accent"].includes(o.hook_style || "white"));
    ph.dataset.hcase = o.hook_caps === "low" || o.hook_caps === "cap" ? "1" : "";
    ph.dataset.hital = o.hook_ital ? "1" : "";
    ph.style.setProperty("--vx-hlh", o.hook_lh || 1);
    ph.dataset.hunder = o.hook_under ? "1" : "";
    ph.dataset.hlight = o.hook_light && hasLight({ font: o.hook_font, style: "hl" }) ? "1" : "";
    ph.style.setProperty("--vx-hlf", `"VXL ${FONTS.some((f) => f[0] === o.hook_font) ? o.hook_font : "montserrat"}"`);
    paintHookPlates(); // after the font, case and line gap are in
  }
  /** The title in the letter case picked for it (the plain look is all capitals, as the renderer draws it). */
  /** The title text. On a plate it is also drawn by ::after on top (data-t), so a plate of the next line never hides the text of the previous one. */
  function paintHookPlates() {
    const hook = $("vxHook");
    hook.querySelectorAll(".vx-hp, .vx-hpe").forEach((n) => n.remove());
    const span = hook.querySelector("span");
    if (!span || !("t" in hook.dataset) || !span.firstChild) return;
    const range = document.createRange();
    range.selectNodeContents(span);
    const host = hook.getBoundingClientRect(), pad = parseFloat(getComputedStyle(span).fontSize) * 0.47;
    for (const r of range.getClientRects()) {
      if (r.width < 1) continue;
      // two layers, as in the render: all edges first, all fills over them, so neighbouring lines merge into one plate with one outline
      for (const kind of ["vx-hpe", "vx-hp"]) {
        const p = document.createElement("i");
        p.className = kind;
        p.style.cssText = `left:${r.left - host.left - pad}px;top:${r.top - host.top - pad}px;width:${r.width + 2 * pad}px;height:${r.height + 2 * pad}px`;
        hook.insertBefore(p, span);
      }
    }
  }
  function setHookText(hook, text, plated) {
    hook.innerHTML = `<span>${escapeText(text)}</span>`;
    if (plated) hook.dataset.t = "1"; else delete hook.dataset.t;
    paintHookPlates();
  }
  const hookCase = (o, t) => (o.hook_caps === "low" ? t.toLowerCase()
    : o.hook_caps === "cap" ? t.toLowerCase().replace(/(^|[.!?…]\s+)(\S)/g, (m, a, c) => a + c.toUpperCase()) : t);
  const lookPos = (o) => [o.pos ?? (styleOf(o.style).pos || 66), o.hook_pos ?? 9.9];
  function renderControls() { holdFocus(renderControlsNow); }
  function renderControlsNow() {
    const o = st.opts;
    $("vxStyle").innerHTML = STYLES.map((s) => `<button type="button" data-v="${s.id}" aria-pressed="${s.id === o.style}">` +
      `<span class="vx-tile vx-t-${s.id}" aria-hidden="true">${TILE[s.id]}</span><b>${s.name}</b></button>`).join("");
    const frame = ["blur", "stream"].includes(o.frame) ? o.frame : "auto";
    document.querySelectorAll("#vxFrame button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === frame)));
    renderFont("vxFont");
    renderFont("vxHookFont");
    renderStream();
    renderBg();
    const split = st.plan && st.plan.layout.kind === "split";
    const ssp = curSp();
    const streamPos = ssp ? ssp.pos : null;
    // the slider's own range must not move the text: a clip saved lower than its max (safe zone, a template) or
    // higher than its min is shown where the render puts it (a range input clamps the value it is given)
    const capPos = o.pos ?? (split ? 50 : streamPos ?? (styleOf(o.style).pos || 66));
    $("vxPos").max = Math.max(Number($("vxPos").max) || 80, Math.ceil(capPos));
    $("vxPos").min = Math.min(30, Math.floor(capPos));
    $("vxPos").value = capPos;
    $("vxSize").value = Math.round((o.size || 1) * 100);
    $("vxSizeV").textContent = `${Math.round((o.size || 1) * 100)}%`;
    syncColors();
    $("vxHookOn").checked = !!o.hook;
    $("vxHookSet").hidden = !o.hook;
    renderIdeas();
    renderTemplates();
    if (document.activeElement !== $("vxHookText")) $("vxHookText").value = o.hook_text || ctx.clip().title || "";
    $("vxHookLh").value = Math.round((o.hook_lh || 1) * 100);
    document.querySelectorAll("#vxHookDur button").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.v === "all") === !!o.hook_full)));
    $("vxHookSize").value = Math.round((o.hook_size || 1) * 100);
    const streamHook = ssp ? ssp.hook_pos : null;
    const hookPos = o.hook_pos ?? streamHook ?? 9.9;
    $("vxHookPos").value = hookPos;
    const pressed = (id, v) => document.querySelectorAll(`#${id} button`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === v)));
    pressed("vxRound", o.round ? "1" : "0");
    pressed("vxHookRound", o.hook_round ? "1" : "0");
    pressed("vxCaps", o.caps || "");
    renderPresets("vxPreset", o.preset || "");
    renderPresets("vxHookPreset", o.hook_style === "duo" ? "duo" : o.hook_preset || "", true);
    pressed("vxHookCaps", o.hook_caps || "");
    document.querySelectorAll("#vxHookDeco button").forEach((b) => {
      const bold = b.dataset.k === "bold", can = !bold || hasLight({ font: o.hook_font, style: "hl" });
      b.setAttribute("aria-pressed", String(bold ? !o.hook_light || !can : !!o[`hook_${b.dataset.k}`]));
      b.disabled = !can;
      b.title = can ? "" : "У цього шрифту є лише одна товщина";
    });
    document.querySelectorAll("#vxDeco button").forEach((b) => {
      const bold = b.dataset.k === "bold", can = !bold || hasLight(o);
      b.setAttribute("aria-pressed", String(bold ? !o.light || !can : !!o[b.dataset.k]));
      b.disabled = !can;
      b.title = can ? "" : "У цього шрифту є лише одна товщина";
    });
    paintPhoneLook(o, capPos, hookPos);
    $("vxDlSubs").disabled = o.style === "none";
    st.capKey = "";
    renderFx();
    renderMusic();
  }


  // ─── «Унікалізація»: mirror, 4K HDR, vignette, plate ───────────────────────
  const HDR_SL = [["sharp", "Різкість"]];
  const HDR_DEF = { sharp: 30 };
  const COLOR_PRESETS = [["warm", "Тепле"], ["cold", "Холодне"], ["cinema", "Кіно"], ["vivid", "Яскраве"]];
  // CSS look of every preset for strength k = 0..1 (same looks as COLOR_PRESETS in vertical_render.py)
  const COLOR_PREVIEW = {
    warm: (k) => `sepia(${(0.25 * k).toFixed(2)}) hue-rotate(${(-6 * k).toFixed(1)}deg) saturate(${(1 + 0.1 * k).toFixed(2)})`,
    cold: (k) => `hue-rotate(${(14 * k).toFixed(1)}deg) saturate(${(1 - 0.05 * k).toFixed(2)}) contrast(${(1 + 0.04 * k).toFixed(2)})`,
    cinema: (k) => `sepia(${(0.15 * k).toFixed(2)}) hue-rotate(${(-12 * k).toFixed(1)}deg) contrast(${(1 + 0.1 * k).toFixed(2)}) saturate(${(1 - 0.05 * k).toFixed(2)})`,
    vivid: (k) => `saturate(${(1 + 0.45 * k).toFixed(2)}) contrast(${(1 + 0.08 * k).toFixed(2)})`,
  };
  const PLATE_COLORS = ["6A1FD0", "E6C068", "FFFFFF", "111111", "DD3333"];
  const PLATE_DEF = { on: false, text: null, color: "6A1FD0", size: 55, round: 70, x: 50, y: 72, all: true, from: 0, to: 3, img: null, key: false, keysens: 40 };
  const fxOf = (o) => {
    const f = (o && o.fx) || {};
    return { mirror: f.mirror !== false, hdr: { on: !!(f.hdr && f.hdr.on), sharp: f.hdr && Number.isFinite(Number(f.hdr.sharp)) ? Number(f.hdr.sharp) : HDR_DEF.sharp }, vig: { on: false, power: 45, size: 60, ...(f.vig || {}) },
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
  const slider = (id, label, key, min = 0, max = 100) => `<label class="fx-sl"><span>${label}</span><input type="range" data-k="${key}" min="${min}" max="${max}" step="1" aria-label="${label}"><output></output></label>`;
  function buildFx() {
    $("fxHdrSl").innerHTML = HDR_SL.map(([k, n]) => slider("", n, "hdr." + k)).join("");
    $("fxColorSl").innerHTML = slider("", "Сила", "color.power");
    $("fxGrainSl").innerHTML = slider("", "Сила", "grain.power");
    $("fxColorPreset").innerHTML = COLOR_PRESETS.map(([k, n]) => `<button type="button" data-v="${k}">${n}</button>`).join("");
    $("fxColorPreset").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setFx((f) => { f.color.preset = b.dataset.v; f.color.on = true; }); });
    $("fxColorOn").addEventListener("change", (e) => setFx((f) => { f.color.on = e.target.checked; }));
    $("fxGrainOn").addEventListener("change", (e) => setFx((f) => { f.grain.on = e.target.checked; }));
    $("fxVigSl").innerHTML = slider("", "Сила", "vig.power") + slider("", "Розмір", "vig.size");
    $("fxPlateSl").innerHTML = slider("", "Розмір", "plate.size") + slider("", "Заокруглення", "plate.round");
    $("fxKeySl").innerHTML = slider("", "Чутливість", "plate.keysens");
    $("fxPlateColor").innerHTML = PLATE_COLORS.map((c) => `<button type="button" data-v="${c}" style="background:#${c}" title="#${c}"></button>`).join("");
    $("fxPlateWhen").innerHTML = '<button type="button" data-v="all">Увесь кліп</button><button type="button" data-v="part">Від–до</button>';
    const pane = document.querySelector('.vx-pane[data-t="fx"]');
    pane.addEventListener("input", (e) => {
      const r = e.target.closest("input[type=range][data-k]");
      if (!r) return;
      const [g, k] = r.dataset.k.split(".");
      r.nextElementSibling.textContent = r.value;
      setFx((f) => { if (g === "color") f.color.powers[f.color.preset] = Number(r.value); else f[g][k] = Number(r.value); }, true);
    });
    $("fxMirror").addEventListener("change", (e) => setFx((f) => { f.mirror = e.target.checked; }));
    $("fxHdrOn").addEventListener("change", (e) => setFx((f) => { f.hdr.on = e.target.checked; }));
    $("fxVigOn").addEventListener("change", (e) => setFx((f) => { f.vig.on = e.target.checked; }));
    $("fxHdrReset").addEventListener("click", () => setFx((f) => { f.hdr = { on: f.hdr.on, ...HDR_DEF }; }));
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
        const r = await fetch(`/api/projects/${ctx.pid()}/plate-image`, { method: "POST", body: form });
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
  }
  function renderFx() {
    const f = fxOf(st.opts);
    const streamLayout = st.plan && st.plan.layout && st.plan.layout.kind === "stream";
    $("fxMirror").checked = f.mirror;
    $("fxMirror").disabled = !!streamLayout;
    $("fxHdrOn").checked = f.hdr.on;
    $("fxVigOn").checked = f.vig.on;
    $("fxColorOn").checked = f.color.on;
    $("fxGrainOn").checked = f.grain.on;
    document.querySelectorAll("#fxColorPreset button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === f.color.preset)));
    $("fxColorSl").closest(".fx-card").classList.toggle("off", !f.color.on);
    $("fxGrainSl").closest(".fx-card").classList.toggle("off", !f.grain.on);
    const p = f.plate || PLATE_DEF;
    $("fxPlateOn").checked = !!(f.plate && f.plate.on);
    const set = (k, v) => { const r = document.querySelector(`.vx-fx input[data-k="${k}"]`); if (r && document.activeElement !== r) { r.value = v; r.nextElementSibling.textContent = Math.round(v); } };
    HDR_SL.forEach(([k]) => set("hdr." + k, f.hdr[k]));
    set("color.power", f.color.powers[f.color.preset]); set("grain.power", f.grain.power);
    set("vig.power", f.vig.power); set("vig.size", f.vig.size);
    set("plate.size", p.size); set("plate.round", p.round); set("plate.keysens", p.keysens);
    $("fxHdrSl").closest(".fx-card").classList.toggle("off", !f.hdr.on);
    $("fxVigSl").closest(".fx-card").classList.toggle("off", !f.vig.on);
    $("fxPlateSet").classList.toggle("off", !(f.plate && f.plate.on));
    if (document.activeElement !== $("fxPlateText")) $("fxPlateText").value = p.text || "";
    $("fxPlateText").placeholder = `За замовчуванням: ${(st.opts.hook_text || ctx.clip().title || "заголовок кліпу")}`.slice(0, 80);
    $("fxPlateText").disabled = !!p.img;
    document.querySelectorAll("#fxPlateColor button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === p.color)));
    document.querySelectorAll("#fxPlateWhen button").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.v === "all") === !!p.all)));
    $("fxPlateRange").hidden = p.all;
    if (document.activeElement !== $("fxPlateFrom")) $("fxPlateFrom").value = p.from;
    if (document.activeElement !== $("fxPlateTo")) $("fxPlateTo").value = p.to;
    $("fxPlateClear").hidden = !p.img;
    $("fxKeyRow").hidden = !p.img;
    $("fxPlateKey").checked = !!p.key;
    $("fxKeySl").style.display = p.key ? "" : "none";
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
    if (f.vig.on) vg.style.background = `radial-gradient(ellipse at center, transparent ${Math.round(25 + f.vig.size * 0.5)}%, rgb(0 0 0 / ${(f.vig.power / 100 * 0.85).toFixed(2)}) 100%)`;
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
    }
  }

  // ─── «Музика»: a quiet track under the speech ───────────────────────────────
  const MZ_DEF = { on: false, track: null, vol: 25, speed: 100, start: 0, duck: true };
  const mzOf = (o) => ({ ...MZ_DEF, ...((o && o.music) || {}) });
  const mz = { lib: [], mine: [], loaded: false, audio: null, sample: null };
  /** Changes the clip's music through fn(m), then saves. */
  function setMusic(fn) {
    const m = mzOf(st.opts);
    fn(m);
    st.opts.music = m;
    renderMusic();
    save();
  }
  async function loadMusic() {
    try {
      const r = await fetch("/api/music");
      const j = await r.json();
      mz.lib = j.library || [];
      mz.mine = j.mine || [];
      mz.loaded = true;
    } catch (_) { mz.loaded = false; }
    renderMusic();
  }
  const mzName = (id) => ((mz.lib.concat(mz.mine)).find((t) => t.id === id) || {}).name || "";
  const mzTile = (t) => `<button type="button" class="mz-t" role="radio" data-id="${escapeText(t.id)}" aria-checked="false"><span class="mz-play" data-play="${escapeText(t.id)}" title="Послухати" aria-label="Послухати">▶</span><b>${escapeText(t.name)}</b><small>${escapeText(t.mood || (t.id.startsWith("up:") ? "мій трек" : ""))}${t.seconds ? ` · ${Math.floor(t.seconds / 60)}:${String(t.seconds % 60).padStart(2, "0")}` : ""}</small></button>`;
  const mzUrl = (id) => `/api/music/file?id=${encodeURIComponent(id)}`;
  function stopSample() {
    if (mz.sample) { mz.sample.pause(); mz.sample = null; }
    document.querySelectorAll(".mz-play").forEach((e) => { e.textContent = "▶"; });
  }
  function playSample(id) {
    const same = mz.sample && mz.sample.dataset.id === id;
    stopSample();
    if (same) return;
    ctx.video().pause();
    const a = new Audio(mzUrl(id));
    a.dataset.id = id;
    a.volume = Math.max(0.2, mzOf(st.opts).vol / 100);
    a.addEventListener("ended", stopSample);
    a.play().catch(() => ctx.toast("Не вдалося увімкнути трек.", true));
    mz.sample = a;
    const b = document.querySelector(`.mz-play[data-play="${CSS.escape(id)}"]`);
    if (b) b.textContent = "❚❚";
  }
  /** The track under the preview: follows the clip's video (the finished clip also ducks it under speech, here it does not). */
  function syncMusic(force = false) {
    const m = mzOf(st.opts), v = ctx.video();
    const on = m.on && m.track && !$("edVx").hidden;
    if (!on) { if (mz.audio) { mz.audio.pause(); } return; }
    if (!mz.audio || mz.audio.dataset.id !== m.track) {
      if (mz.audio) mz.audio.pause();
      mz.audio = new Audio(mzUrl(m.track));
      mz.audio.dataset.id = m.track;
      mz.audio.loop = true;
      force = true;
    }
    const a = mz.audio;
    a.volume = Math.max(0, Math.min(1, m.vol / 100));
    a.playbackRate = Math.max(0.5, Math.min(2, m.speed / 100));
    if (v.paused) { a.pause(); return; }
    const want = m.start + Math.max(0, v.currentTime - ctx.clip().start_sec) * (m.speed / 100);
    const dur = a.duration || 0;
    const target = dur ? want % dur : want;
    if (force || Math.abs(a.currentTime - target) > 0.6) { try { a.currentTime = target; } catch (_) {} }
    if (a.paused) a.play().catch(() => {});
  }
  function buildMusic() {
    const pane = document.querySelector('.vx-pane[data-t="music"]');
    $("mzOn").addEventListener("change", (e) => setMusic((m) => {
      m.on = e.target.checked;
      if (m.on && !m.track && mz.lib.length) m.track = mz.lib[0].id;
    }));
    $("mzTracks").addEventListener("click", (e) => {
      const play = e.target.closest(".mz-play");
      if (play) { e.stopPropagation(); playSample(play.dataset.play); return; }
      const t = e.target.closest(".mz-t");
      if (t) { stopSample(); setMusic((m) => { m.track = t.dataset.id; m.on = true; }); }
    });
    const sl = (id, key, conv = Number) => $(id).addEventListener("input", (e) => {
      $(id).nextElementSibling.textContent = mzLabel(key, Number(e.target.value));
      setMusic((m) => { m[key] = conv(e.target.value); });
    });
    sl("mzVol", "vol"); sl("mzSpeed", "speed"); sl("mzStart", "start");
    $("mzDuck").addEventListener("change", (e) => setMusic((m) => { m.duck = e.target.checked; }));
    $("mzPick").addEventListener("click", () => $("mzFile").click());
    $("mzFile").addEventListener("change", async (e) => {
      const f = e.target.files[0];
      e.target.value = "";
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      try {
        const r = await fetch("/api/music/upload", { method: "POST", body: fd });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.detail || r.statusText);
        await loadMusic();
        setMusic((m) => { m.track = j.id; m.on = true; });
      } catch (err) { ctx.toast("Не вдалося додати трек: " + err.message, true); }
    });
    $("mzDel").addEventListener("click", async () => {
      const id = mzOf(st.opts).track;
      if (!id || !id.startsWith("up:")) return;
      if (!(await askConfirm(`Видалити твій трек «${mzName(id)}»? Кліпи, де він обраний, лишаться без музики.`, { ok: "Видалити", danger: true }))) return;
      try {
        const r = await fetch("/api/music/" + encodeURIComponent(id), { method: "DELETE" });
        if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail) || r.statusText);
        await loadMusic();
        setMusic((m) => { m.track = null; m.on = false; });
      } catch (err) { ctx.toast("Не вдалося видалити: " + err.message, true); }
    });
    ["play", "pause", "seeked", "timeupdate"].forEach((ev) => ctx.video().addEventListener(ev, () => syncMusic(ev === "seeked")));
    loadMusic();
  }
  const mzLabel = (key, v) => (key === "vol" ? `${v}%` : key === "speed" ? `${(v / 100).toFixed(2).replace(".", ",")}×` : `${Math.floor(v / 60)}:${String(v % 60).padStart(2, "0")}`);
  function renderMusic() {
    if (!st.opts || !$("mzOn")) return;
    const m = mzOf(st.opts);
    $("mzOn").checked = !!(m.on && m.track);
    const all = mz.lib.concat(mz.mine);
    $("mzTracks").innerHTML = all.length ? all.map(mzTile).join("") : `<div class="mz-empty">${mz.loaded ? "Немає треків. Додай свій кнопкою нижче." : "Завантажую треки…"}</div>`;
    document.querySelectorAll(".mz-t").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.id === m.track)));
    $("mzTracks").classList.toggle("off", !m.on);
    $("mzSet").classList.toggle("off", !m.on);
    const set = (id, key) => { const r = $(id); if (document.activeElement !== r) r.value = m[key]; r.nextElementSibling.textContent = mzLabel(key, Number(m[key])); };
    set("mzVol", "vol"); set("mzSpeed", "speed"); set("mzStart", "start");
    $("mzDuck").checked = m.duck !== false;
    $("mzDel").hidden = !(m.track || "").startsWith("up:");
    const badge = $("vxMusicBadge");
    badge.hidden = !(m.on && m.track);
    badge.textContent = `♪ ${mzName(m.track) || "музика"} · ${m.vol}%`;
    syncMusic();
  }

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
    $("vxFitReset").disabled = !st.opts.fit;
    $("vxFitBox").dataset.key = "";
  }
  /** The picture's rectangle on the 1080×1920 phone. */
  function fitRect() {
    const v = ctx.video(), [fx, fy, fz] = fitOf();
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
    try { ph.setPointerCapture(e.pointerId); } catch (_) {}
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
    try { ph.setPointerCapture(e.pointerId); } catch (_) {}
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

  // ─── «Весь кадр»: the background behind the picture ─────────────────────────
  const BG_SOLID = ["000000", "FFFFFF", "1C3B7A", "7A1C3B"];
  const BG_GRAD = [["5B2A86", "1C3B7A", "Ніч"], ["D4552E", "7A1C3B", "Захід"], ["1C7A5E", "0C2C3B", "Море"], ["444444", "111111", "Графіт"]];
  const bgOf = () => (st.opts && st.opts.bg) || { mode: "blur", dim: 0 };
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
  function drawBg(g, v, W, H, vw, vh) {
    const bg = bgOf();
    const pic = bg.mode === "image" && bg.image ? bgPicture(bg.image) : null;
    if (bg.mode === "color" || bg.mode === "gradient") {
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
      // blur = a tiny copy stretched back up (a canvas blur filter on every frame made the preview stutter)
      const s = Math.max(W / vw, H / vh);
      const sm = st.blurCv || (st.blurCv = document.createElement("canvas"));
      const sw = Math.max(8, Math.round(W / 24)), sh = Math.max(8, Math.round(H / 24));
      if (sm.width !== sw || sm.height !== sh) { sm.width = sw; sm.height = sh; }
      const sg = sm.getContext("2d");
      sg.drawImage(v, (sw - vw * s / 24) / 2, (sh - vh * s / 24) / 2, vw * s / 24, vh * s / 24);
      g.imageSmoothingEnabled = true;
      g.drawImage(sm, 0, 0, W, H);
      g.fillStyle = "rgba(0,0,0,0.15)"; g.fillRect(0, 0, W, H);
    }
    if (bg.dim) { g.fillStyle = `rgba(0,0,0,${bg.dim / 100})`; g.fillRect(0, 0, W, H); }
  }
  function renderBg() {
    const o = st.opts, box = $("vxBg");
    const on = !!o && o.frame === "blur";
    if (box.hidden === on) box.hidden = !on;
    if (!on) return;
    renderFit();
    const bg = bgOf();
    const pressed = (id, v) => document.querySelectorAll(`#${id} button`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === String(v))));
    pressed("vxBgMode", bg.mode);
    pressed("vxBgDim", bg.dim || 0);
    const sw = $("vxBgSw");
    sw.hidden = !["color", "gradient"].includes(bg.mode);
    sw.innerHTML = bg.mode === "color"
      ? BG_SOLID.map((c) => `<button type="button" data-c1="${c}" aria-pressed="${bg.c1 === c}" style="background:#${c}" title="#${c}"></button>`).join("")
      : bg.mode === "gradient"
        ? BG_GRAD.map(([a, b, n]) => `<button type="button" class="grad" data-c1="${a}" data-c2="${b}" aria-pressed="${bg.c1 === a && bg.c2 === b}" style="background:linear-gradient(#${a},#${b})" title="${n}"></button>`).join("")
        : "";
    $("vxBgImg").hidden = bg.mode !== "image";
    const has = bg.mode === "image" && !!bg.image;
    const thumb = $("vxBgThumb");
    thumb.hidden = !has;
    const src = has ? `/api/projects/${ctx.pid()}/vertical-bg/${bg.image}` : "";
    if (has && thumb.getAttribute("src") !== src) thumb.src = src;
    $("vxBgUp").textContent = has ? "Змінити картинку" : "＋ Завантажити картинку";
    $("vxBgDel").hidden = !has;
    $("vxBgName").textContent = bg.mode === "image" && !bg.image ? "Обери картинку: JPG, PNG або WEBP до 12 МБ." : "";
  }
  /** Changes the background; «blur» with no dimming is the default and is stored as nothing. */
  function setBg(patch) {
    const bg = { ...bgOf(), ...patch };
    if (patch.mode === "color") { bg.c1 = bg.c1 || BG_SOLID[0]; }
    if (patch.mode === "gradient") { bg.c1 = BG_GRAD[0][0]; bg.c2 = BG_GRAD[0][1]; }
    if (bg.mode === "blur" && !bg.dim) delete st.opts.bg; else st.opts.bg = bg;
    renderBg();
    save();
  }
  async function uploadBg(file) {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const r = await fetch(`/api/projects/${ctx.pid()}/vertical-bg`, { method: "POST", body: fd });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || r.statusText);
      setBg({ mode: "image", image: j.name });
    } catch (e) {
      ctx.toast("Не вдалося завантажити картинку: " + e.message, true);
    }
  }

  // ─── Split screen: move the two halves by hand ──────────────────────────────
  const HALF_KEYS = ["top", "bot"];
  /** The split boxes at this moment of the clip (the part of «Авто», or the whole plan), or null when it is not a split now. */
  function splitNow() {
    const plan = st.plan && st.opts.frame !== "stream" ? st.plan.layout : null;
    if (!plan) return null;
    let lay = plan;
    if (plan.kind === "mix") {
      const t = Math.max(0, ctx.video().currentTime - ctx.clip().start_sec);
      lay = plan.parts.find((p) => t < p.t1) || plan.parts[plan.parts.length - 1];
    }
    return lay && lay.kind === "split" && lay.split && lay.split.length === 2 ? lay.split : null;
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
    const ph = $("vxPhone"), pr = ph.getBoundingClientRect(), v = ctx.video();
    const k = e.clientY - pr.top < pr.height / 2 ? 0 : 1, key = HALF_KEYS[k];
    const x0 = e.clientX, y0 = e.clientY;
    const start = st.half[key] ? [...st.half[key]] : [0, 0, 1];
    const { cw, ch } = halfCrop(boxes[k], v.videoWidth, v.videoHeight, start);
    let moved = false;
    try { ph.setPointerCapture(e.pointerId); } catch (_) {}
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
    const ph = $("vxPhone"), pr = ph.getBoundingClientRect(), v = ctx.video();
    const x0 = e.clientX, y0 = e.clientY;
    const start = st.half.one ? [...st.half.one] : [0, 0, 1];
    const { cw, ch } = oneCrop(v.videoWidth, v.videoHeight, oneOf()[2]);
    let moved = false;
    try { ph.setPointerCapture(e.pointerId); } catch (_) {}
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
    const key = HALF_KEYS[e.clientY - pr.top < pr.height / 2 ? 0 : 1];
    const cur = st.half[key] || [0, 0, 1];
    const saved = (st.opts.halves && st.opts.halves[key]) || [0, 0, 1];
    const z = Math.min(3 / saved[2], Math.max(1 / saved[2], cur[2] * (e.deltaY < 0 ? 1.1 : 1 / 1.1)));
    st.half[key] = [cur[0], cur[1], Math.round(z * 1000) / 1000];
    clearTimeout(st.halfTimer);
    st.halfTimer = setTimeout(commitHalves, 500);
  }

  // ─── «Кого показувати» (Авто, two people in a shot) ─────────────────────────
  const FOCUS_NAMES = { auto: "Хто говорить", left: "Лівого", right: "Правого", both: "Обох навпіл" };
  const focusAt = (list, t) => { let w = "auto"; for (const [ft, fw] of list) { if (ft <= t + 1e-6) w = fw; else break; } return w; };
  /** The choices row: shown for «Авто» when some shot has two people; the pressed button is what plays now. */
  function renderHand() {
    const box = $("vxHand");
    const on = !!(st.opts && st.opts.frame === "auto" && st.plan);
    if (box.hidden === on) box.hidden = !on;
    const acts = $("vxFrameActs");
    if (acts.hidden === on) acts.hidden = !on;
    if (!on) return;
    const hv =!!(st.opts.halves && Object.keys(st.opts.halves).length);
    if ($("vxHalvesReset").disabled === hv) $("vxHalvesReset").disabled = !hv;
  }
  function renderFocus(t) {
    renderHand();
    renderSec(t);
    const box = $("vxFocus");
    const on = !!(st.opts && st.opts.frame === "auto" && st.plan);
    if (box.hidden === on) box.hidden = !on;
    if (!on) return;
    const two = !!st.plan.layout.two;
    const nt = $("vxFocusNone");
    if (nt.hidden !== two) nt.hidden = two;  // the hint is for ONE person in the clip
    $("vxFocusPick").classList.toggle("quiet", !two);
    const list = st.opts.focus || [];
    const now = focusAt(list, t);
    const at = `з ${fmtT(t)}`;
    if ($("vxFocusAt").textContent !== at) $("vxFocusAt").textContent = at;
    const dur = Math.max(0.1, ctx.clip().end_sec - ctx.clip().start_sec);
    $("vxTlPh").style.left = `${Math.min(100, (t / dur) * 100)}%`;
    const key = now + JSON.stringify(list) + dur.toFixed(1) + two;
    if (st.focusKey === key) return;
    st.focusKey = key;
    $("vxTlEnd").textContent = fmtT(dur);
    const segs = [[0, "auto"], ...list.filter(([ft]) => ft > 0.05)];
    if (list.length && list[0][0] <= 0.05) segs[0] = [0, list[0][1]];
    $("vxTl").innerHTML = segs.map(([ft, fw], i) => {
      const end = i + 1 < segs.length ? segs[i + 1][0] : dur;
      return `<i class="w-${fw}" style="flex:${Math.max(0.01, end - ft)}" title="${FOCUS_NAMES[fw]} з ${fmtT(ft)}">${FOCUS_NAMES[fw]}</i>`;
    }).join("");
    document.querySelectorAll("#vxFocusPick button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === now)));
    $("vxFocusList").innerHTML = list.map(([ft, fw], i) =>
      `<button type="button" data-i="${i}" title="Прибрати цю позначку">${fmtT(ft)} · ${FOCUS_NAMES[fw]} ✕</button>`).join("");
  }
  /** From the playhead on, show who (until the next mark). Marks that change nothing are dropped. */
  function setFocus(who) {
    const c = ctx.clip();
    const t = Math.round(Math.max(0, ctx.video().currentTime - c.start_sec) * 10) / 10;
    let list = (st.opts.focus || []).filter(([ft]) => Math.abs(ft - t) > 0.3);
    list.push([t < 0.3 ? 0 : t, who]);
    list.sort((a, b) => a[0] - b[0]);
    const out = [];
    for (const m of list) if (focusAt(out, m[0]) !== m[1]) out.push(m);
    setFocusList(out);
  }
  function setFocusList(list) {
    st.opts.focus = list;
    st.focusKey = "";
    save();
    loadPlan(true);
  }

  function renderNote() {
    const n = $("vxNote");
    const p = st.plan;
    let text = "", warn = "";
    if (p) {
      const kind = { track: p.layout.two ? "Кадр показує того, хто говорить." : "Кадр слідкує за обличчям.", split: "У кадрі двоє: ділю екран навпіл.",
        mix: "Кадр показує того, хто говорить; коли говорять обоє, екран ділиться навпіл.",
        blur: "Показую весь кадр на розмитому тлі.", center: "Кадр по центру.", stream: "" }[p.layout.kind] || "";
      text = p.layout.note || (st.opts.frame === "auto" ? `Авто: ${kind.toLowerCase()}` : "");
      if (!p.words.length && st.opts.style !== "none") warn = "Тексту для цього відео немає, субтитрів не буде.";
    }
    n.textContent = text;
    n.hidden = !text;  // lives in the «Довідник» pop-up; it only shows while that is open
    $("vxWarn").textContent = warn;
    $("vxWarn").hidden = !warn;
  }

  function renderWordChips() {
    const W = $("vxWords");
    const edits = st.opts.edits || {};
    if (!st.words.length) { W.innerHTML = `<span class="ed-small">Тексту для цього кліпу не знайдено.</span>`; return; }
    let html = "", line = "", n = 0, t0 = null;
    const flushLine = () => { if (line) html += `<div class="vx-ln"><span class="t">${fmtLine(t0)}</span><div>${line}</div></div>`; line = ""; n = 0; t0 = null; };
    st.words.forEach((w, i) => {
      const e = edits[w.id] || {};
      const gone = e.w === "";
      const cls = [w.key && !gone ? "key" : "", e.w !== undefined || e.k !== undefined ? "edited" : "", gone ? "gone" : "", st.selWord === w.id ? "sel" : ""].join(" ");
      if (t0 === null) t0 = w.start;
      line += `<button type="button" class="${cls}" data-i="${i}">${escapeText(gone ? w.orig : w.word)}</button>`;
      n++;
      if (/[.!?…]$/.test(w.orig || w.word) || n >= 8) flushLine();
    });
    flushLine();
    W.innerHTML = html;
    const tab = document.getElementById("vxTabText");
    if (tab) tab.classList.toggle("dot", Object.keys(edits).length > 0);
    const sub = document.querySelector('#vxSubs button[data-t="text"]');
    if (sub) sub.classList.toggle("dot", Object.keys(edits).length > 0);
  }

  function fmtLine(t) { t = Math.max(0, t || 0); return `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`; }
  function escapeText(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

  /** Words from the plan exclude deleted ones; keep them visible (struck through) so they can be restored. */
  function mergeWords(planWords) {
    const edits = st.opts.edits || {};
    const list = planWords.map((w) => ({ ...w, orig: w.word }));
    for (const [id, e] of Object.entries(edits)) {
      if (e.w === "" && !list.some((w) => w.id === id)) {
        const t = parseFloat(id) - ctx.clip().start_sec;
        list.push({ id, start: t, end: t + 0.3, word: "", orig: e.orig || "…", key: false });
      }
    }
    return list.sort((a, b) => a.start - b.start);
  }

  function openWordEdit(i) {
    const w = st.words[i];
    st.selWord = w.id;
    const e = (st.opts.edits || {})[w.id] || {};
    $("vxWinput").value = e.w === "" ? w.orig : w.word;
    $("vxWkey").checked = e.k !== undefined ? e.k : w.key;
    $("vxWedit").hidden = false;
    renderWordChips();
    $("vxWinput").focus();
    $("vxWinput").select();
    const c = ctx.clip();
    ctx.seek(c.start_sec + w.start);
  }

  function closeWordEdit() { st.selWord = null; $("vxWedit").hidden = true; renderWordChips(); }

  function applyWordEdit(kind) {
    const w = st.words.find((x) => x.id === st.selWord);
    if (!w) return;
    const edits = { ...(st.opts.edits || {}) };
    if (kind === "reset") delete edits[w.id];
    else if (kind === "del") edits[w.id] = { w: "", orig: w.orig };
    else {
      const text = $("vxWinput").value.trim();
      if (!text) { applyWordEdit("del"); return; }
      edits[w.id] = { w: text, k: $("vxWkey").checked };
    }
    st.opts.edits = edits;
    // reflect locally right away
    const e = edits[w.id];
    w.word = !e ? w.orig : e.w === "" ? "" : e.w;
    if (e && e.k !== undefined) w.key = e.k;
    st.capKey = "";
    closeWordEdit();
    save();
  }

  // ─── Font picker ───────────────────────────────────────────────────────────
  /** A closed field with the current font; opens a list with a Кирилиця / Латиниця switch. Remembers the open state while re-rendering. */
  function renderFont(boxId) {
    const box = $(boxId);
    if (!box) return;
    const key = box.dataset.key;
    const cur = FONTS.find((f) => f[0] === st.opts[key]);
    const open = st.fontOpen === boxId;
    const script = st.fontScript || (cur ? cur[2] : "cyr");
    const own = cur ? `font-family:'VXF ${cur[0]}',sans-serif` : "";
    box.innerHTML = `<button type="button" class="vx-fsel" aria-haspopup="listbox" aria-expanded="${open}" style="${own}"><span>${cur ? cur[1] : "Як у стилі"}</span><i aria-hidden="true">▾</i></button>` +
      `<div class="vx-fpop" ${open ? "" : "hidden"}><div class="vx-seg" role="group" aria-label="Мова шрифту">` +
      FONT_SCRIPTS.map(([s, n]) => `<button type="button" data-s="${s}" aria-pressed="${s === script}">${n}</button>`).join("") +
      `</div><div class="vx-flist" role="listbox">` +
      `<button type="button" class="plain" role="option" data-v="" aria-pressed="${!cur}">Як у стилі</button>` +
      FONTS.filter((f) => f[2] === script).map((f) => `<button type="button" role="option" data-v="${f[0]}" aria-pressed="${f[0] === st.opts[key]}" style="font-family:'VXF ${f[0]}',sans-serif">${f[1]}</button>`).join("") +
      `</div>` + (script === "lat" ? `<p class="vx-fnote">Тільки для латинського тексту: українських літер тут немає.</p>` : "") + `</div>`;
  }
  function wireFont(boxId) {
    const box = $(boxId);
    if (!box) return;
    box.addEventListener("click", (e) => {
      const key = box.dataset.key;
      if (e.target.closest(".vx-fsel")) {
        st.fontOpen = st.fontOpen === boxId ? "" : boxId;
        const cur = FONTS.find((f) => f[0] === st.opts[key]);
        if (st.fontOpen && cur) st.fontScript = cur[2];  // opens on the list the chosen font belongs to
        renderFont(boxId);
        return;
      }
      const sc = e.target.closest("[data-s]");
      if (sc) { st.fontScript = sc.dataset.s; renderFont(boxId); return; }
      const b = e.target.closest(".vx-flist button");
      if (b) { st.fontOpen = ""; setOpt(key, b.dataset.v || null); }
    });
    box.addEventListener("keydown", (e) => { if (e.key === "Escape" && st.fontOpen) { st.fontOpen = ""; renderFont(boxId); box.querySelector(".vx-fsel")?.focus(); } });
  }
  document.addEventListener("click", (e) => {
    // composedPath: the clicked button may already have been re-rendered away
    if (!st.fontOpen || e.composedPath().some((n) => n.classList && n.classList.contains("vx-font"))) return;
    const id = st.fontOpen; st.fontOpen = ""; renderFont(id);
  });

  document.addEventListener("vxsafe", (e) => { if (st.opts) setOpt("safe", e.detail.net); syncPosMax(); });

  function setOpt(k, v) {
    st.opts[k] = v;
    if (k === "frame") setStreamUse(v === "stream");
    if (k === "frame") {
      if (k === "frame" && v !== "stream") st.view = "phone";
      loadPlan(true);
    }
    renderControls();
    renderNote();
    writeTemplate(st.opts);
    save();
  }

  function save() {
    const c = ctx.clip();
    const opts = JSON.parse(JSON.stringify(st.opts));
    c.vertical_opts = opts;
    uhQueue();
    clearTimeout(st.saveTimer);
    st.pending = async () => { st.pending = null; await ctx.patch({ vertical_opts: opts }, true, c); };
    st.saveTimer = setTimeout(() => { st.saveTimer = null; if (st.pending) st.pending(); }, 400);
  }
  /** Sends a pending settings save now (before rendering, or when leaving the clip). */
  async function flush() {
    clearTimeout(st.saveTimer);
    st.saveTimer = null;
    if (st.pending) await st.pending();
  }

  // ─── Plan (faces + words) ──────────────────────────────────────────────────
  async function loadPlan(force = false) {
    const c = ctx.clip();
    if (!c) return;
    const o = st.opts;
    const stream = o.frame === "stream";
    const focus = JSON.stringify(o.focus || []);
    const halves = JSON.stringify(o.halves || {});
    const frames = JSON.stringify(o.seg_frames || []);
    const key = `${c.clip_index}:${c.start_sec}:${c.end_sec}:${o.frame}:${focus}:${halves}:${frames}`;
    if (!force && key === st.planKey && st.plan) return;
    st.planKey = key;
    $("vxBusy").hidden = false;
    const busyText = stream && !st.stream ? "Шукаю вебку на стрімі…"
      : (o.frame === "blur" || o.frame === "center") ? "Готую кадр…" : "Шукаю обличчя…";
    $("vxBusy").textContent = busyText;
    // a long 4K clip can take half a minute: show that the studio is working, not stuck
    const t0 = Date.now();
    clearInterval(st.busyTick);
    st.busyTick = setInterval(() => {
      if (st.planKey !== key || $("vxBusy").hidden) { clearInterval(st.busyTick); return; }
      const sec = Math.round((Date.now() - t0) / 1000);
      if (sec >= 3) $("vxBusy").textContent = `${busyText} ${sec} с${sec >= 10 ? " · у довгому 4K-кліпі це до хвилини, решта студії працює" : ""}`;
    }, 1000);
    try {
      const url = `/api/projects/${ctx.pid()}/clips/${c.clip_index}/vertical-plan?frame=${o.frame}&focus=${encodeURIComponent(focus)}&halves=${encodeURIComponent(halves)}&seg_frames=${encodeURIComponent(frames)}`;
      const plan = await ctx.api(url);
      if (st.planKey !== key) return;
      if (stream && (!st.stream || st.streamPid !== ctx.pid())) {
        st.stream = await ctx.api(`/api/projects/${ctx.pid()}/stream`);
        st.streamPid = ctx.pid();
      }
      st.plan = plan;
      st.words = mergeWords(plan.words || []);
      $("vxBusy").hidden = true;
      clearInterval(st.busyTick);
    } catch (e) {
      if (st.planKey !== key) return;
      st.plan = null;
      st.words = [];
      clearInterval(st.busyTick);
      $("vxBusy").textContent = e.message === "Not Found"
        ? "Студію запущено зі старою версією. Закрий вікно студії, запусти її знову й онови сторінку (Ctrl+F5)."
        : "Попередній вигляд недоступний: " + e.message;
    }
    renderControls();
    renderNote();
    renderWordChips();
  }

  // ─── Preview drawing ───────────────────────────────────────────────────────
  function cropX(keys, t) {
    if (!keys || !keys.length) return 0.5;
    if (t <= keys[0][0]) return keys[0][1];
    for (let i = 1; i < keys.length; i++) {
      if (t < keys[i][0]) {
        const [t0, x0] = keys[i - 1], [t1, x1] = keys[i];
        const u = Math.min(1, Math.max(0, (t - t0) / Math.max(0.001, t1 - t0)));
        return x0 + (x1 - x0) * u * u * (3 - 2 * u); // same ease in/out as the render
      }
    }
    return keys[keys.length - 1][1];
  }

  /** The vertical picture at clip time t from video v onto g (W×H): the phone and the filmstrip tiles draw with this. */
  function paintFrame(g, v, W, H, t) {
    const vw = v.videoWidth, vh = v.videoHeight;
    const plan = st.plan ? st.plan.layout : { kind: "center", keyframes: [[0, 0.5]] };
    // «Авто» that changes along the clip: the part of the plan at this moment
    const part = plan.kind === "mix" ? (plan.parts.find((p) => t < p.t1) || plan.parts[plan.parts.length - 1]) : null;
    const lay = part ? { kind: part.kind === "one" ? "track" : part.kind, split: part.split, keyframes: plan.keyframes } : plan;
    g.filter = "none";
    if (lay.kind === "blur") {
      drawBg(g, v, W, H, vw, vh);
      const [fx, fy, fz] = fitOf();  // moved and zoomed by hand; the render does the same (_blur_chain)
      const fw = W * fz, h = (W / vw) * vh * fz;
      const px = (W - fw) / 2 + fx * W, py = (H - h) / 2 + fy * H;
      g.drawImage(v, px, py, fw, h);
      st.fitDrawn = [px / W * OW, py / H * OH, fw / W * OW, h / H * OH];  // the frame on the phone is taken from what was drawn
    } else if (lay.kind === "stream" && curSp()) {
      const sc = sceneAt(t);
      if (sc && sc.kind === "chat") g.drawImage(v, sc.src[0] * vw, 0, sc.src[2] * vw, vh, 0, 0, W, H);
      else drawStream(g, v, sc ? scenePlan(sc) : curSp(), W, H);
    } else if (lay.kind === "split" && lay.split.length === 2) {
      lay.split.forEach(([cx0, cy0, hf0], k) => {
        const [ddx, ddy, dz] = st.half[HALF_KEYS[k]] || [0, 0, 1];  // a drag in progress, over what the server planned
        const cx = cx0 + ddx, cy = cy0 + ddy, hf = Math.max(0.08, hf0 / dz);
        let ch = vh * hf, cw = Math.min(vw, ch * (W / (H / 2)));
        ch = Math.min(ch, cw * (H / 2) / W);
        const sx = Math.max(0, Math.min(vw - cw, cx * vw - cw / 2));
        const sy = Math.max(0, Math.min(vh - ch, cy * vh - ch * 0.42));
        g.drawImage(v, sx, sy, cw, ch, 0, k * H / 2, W, H / 2);
      });
    } else {
      const [dx, dy, z] = oneOf(t);  // moved and zoomed by hand (saved + a drag in progress)
      const { cw, ch } = oneCrop(vw, vh, z);
      const sx = Math.max(0, Math.min(vw - cw, (cropX(lay.keyframes, t) + dx) * vw - cw / 2));
      const sy = Math.max(0, Math.min(vh - ch, (0.5 + dy) * vh - ch / 2));
      g.drawImage(v, sx, sy, cw, ch, 0, 0, W, H);
    }
  }

  function draw() {
    const cv = $("vxCanvas");
    const g = cv.getContext("2d");
    const v = ctx.video();
    const W = cv.width, H = cv.height;
    const vw = v.videoWidth, vh = v.videoHeight;
    if (!vw || !vh || v.readyState < 2) return;
    // playing: the video shows ~30 new frames a second, the loop runs 60; the repeats only cost 4K decoding
    if (!v.paused && st.lastDrawT === v.currentTime) return;
    st.lastDrawT = v.currentTime;
    const c = ctx.clip();
    const t = Math.max(0, v.currentTime - c.start_sec);
    paintFrame(g, v, W, H, t);
    renderFitBox();
    renderFocus(t);
    drawCaption(t, v.paused);
    const tc = `${fmtT(t)} / ${fmtT(c.end_sec - c.start_sec)}`;
    if ($("vxTc").textContent !== tc) { $("vxTc").textContent = tc; $("vxStrip").setAttribute("aria-valuetext", tc); }
    const dur = c.end_sec - c.start_sec;
    if (!st.scrubbing) setPlayhead(t, dur);
    if (st.fs) fsProgress(t, dur);
    const now = performance.now();
    if (now - (st.stripChk || 0) > 400) { st.stripChk = now; stripSync(); }
  }

  // ─── Filmstrip under the phone ─────────────────────────────────────────────
  function setPlayhead(t, dur) {
    const sp = $("vxSph"), strip = $("vxStrip");
    sp.style.left = `${Math.min(100, Math.max(0, (t / Math.max(0.1, dur)) * 100))}%`;
    strip.setAttribute("aria-valuemax", dur.toFixed(1));
    strip.setAttribute("aria-valuenow", t.toFixed(1));
  }
  /** Who is shown, along the clip (Авто): [{t0, t1, who: left|right|both|whole|one}] from the plan the phone uses. */
  function laneSegs(dur) {
    const lay = st.plan && st.plan.layout;
    if (!lay || !st.opts || st.opts.frame !== "auto") return [];
    const parts = lay.kind === "mix" && lay.parts && lay.parts.length ? lay.parts
      : [{ t0: 0, t1: dur, kind: { split: "split", blur: "blur" }[lay.kind] || "one" }];
    const out = [];
    const add = (t0, t1, who) => {
      if (t1 - t0 <= 0.01) return;
      const last = out[out.length - 1];
      if (last && last.who === who) last.t1 = t1; else out.push({ t0, t1, who });
    };
    for (const p of parts) {
      const t0 = Math.max(0, p.t0), t1 = Math.min(dur, p.t1);
      if (p.kind === "split") add(t0, t1, "both");
      else if (p.kind === "blur") add(t0, t1, "whole");
      else if (!lay.two) add(t0, t1, "one");
      else {  // two people in the clip: the crop follows one of them, so the side it sits on says who
        let who = null, from = t0;
        for (let t = t0; t < t1; t += 0.2) {
          const w = cropX(lay.keyframes, t) < 0.5 ? "left" : "right";
          if (who && w !== who) { add(from, t, who); from = t; }
          who = w;
        }
        if (who) add(from, t1, who);
      }
    }
    // a flicker shorter than 0.6 s joins the shot before it
    const res = [];
    for (const s of out) {
      const last = res[res.length - 1];
      if (last && s.t1 - s.t0 < 0.6) last.t1 = s.t1;
      else if (last && last.who === s.who) last.t1 = s.t1;
      else res.push({ ...s });
    }
    if (res.length) { res[0].t0 = 0; res[res.length - 1].t1 = dur; }
    return res;
  }
  const WHO_NAMES = { left: "Лівий", right: "Правий", both: "Обидва", whole: "Весь кадр", one: "Один" };
  function stripSync() {
    const c = ctx.clip(), v = ctx.video();
    if (!c || !st.plan || !st.opts || $("edVx").hidden) return;
    const dur = c.end_sec - c.start_sec;
    const segs = laneSegs(dur);
    const lane = $("vxLane");
    const lkey = JSON.stringify(segs.map((s) => [s.t0.toFixed(2), s.t1.toFixed(2), s.who]));
    if (lane.dataset.key !== lkey) {
      lane.dataset.key = lkey;
      lane.hidden = !segs.length || !!st.sec;
      lane.innerHTML = segs.map((s) => `<span class="w-${s.who}" style="flex:${Math.max(0.01, s.t1 - s.t0)}" title="${WHO_NAMES[s.who]} з ${fmtT(s.t0)}"><b>${WHO_NAMES[s.who]}</b></span>`).join("");
    }
    const key = JSON.stringify([ctx.pid(), c.clip_index, c.start_sec, c.end_sec, st.plan.layout, st.half, oneOf(), st.opts.frame, bgOf(), fitOf(), st.live, st.opts.stream_look]);
    if (key === st.tilesKey) return;
    st.tilesKey = key;
    clearTimeout(st.tilesTimer);
    st.tilesTimer = setTimeout(() => buildTiles(key, dur), 350);  // once the picture has settled (a drag or slider in progress)
  }
  /** One small canvas per tile, painted by the phone's own crop logic from a second, hidden copy of the video (the player is not moved). */
  async function buildTiles(key, dur) {
    const box = $("vxTiles"), c = ctx.clip(), main = ctx.video();
    const n = Math.max(12, Math.min(24, Math.round(($("vxStrip").getBoundingClientRect().width || 640) / 22.5)));  // 40 px tall tiles, 9:16
    if (box.children.length !== n) { box.innerHTML = ""; for (let i = 0; i < n; i++) { const cv = document.createElement("canvas"); cv.width = 54; cv.height = 96; box.appendChild(cv); } }
    let tv = st.thumbV;
    if (!tv) { tv = st.thumbV = document.createElement("video"); tv.muted = true; tv.preload = "auto"; tv.playsInline = true; }
    const src = main.currentSrc || main.src;
    if (!src) return;
    if (tv.src !== src) { tv.src = src; }
    const token = (st.tilesTok = (st.tilesTok || 0) + 1);
    const seekTo = (x) => new Promise((res) => {
      const done = () => { tv.removeEventListener("seeked", done); clearTimeout(to); res(); };
      const to = setTimeout(done, 4000);
      tv.addEventListener("seeked", done);
      tv.currentTime = x;
    });
    if (tv.readyState < 1) await new Promise((res) => { tv.addEventListener("loadedmetadata", res, { once: true }); setTimeout(res, 6000); });
    for (let i = 0; i < n; i++) {
      if (token !== st.tilesTok) return;
      const t = ((i + 0.5) / n) * dur;
      await seekTo(c.start_sec + t);
      if (token !== st.tilesTok || !tv.videoWidth) return;
      const cv = box.children[i];
      paintFrame(cv.getContext("2d"), tv, cv.width, cv.height, t);
    }
    st.tilesDone = key;
  }
  function stripSeek(e) {
    const r = $("vxStrip").getBoundingClientRect();
    const c = ctx.clip();
    const dur = c.end_sec - c.start_sec;
    const t = Math.min(1, Math.max(0, (e.clientX - r.left) / Math.max(1, r.width))) * dur;
    setPlayhead(t, dur);
    ctx.seek(c.start_sec + t);
  }
  // ─── «Кадр по секундах»: who is shown, second by second ────────────────────
  // The data stay the marks of opts.focus ([[t, who], ...], each one until the next). A segment is what lies
  // between two marks (or two cuts the user made); editing a segment writes the marks that give exactly that.
  const SEC_MIN = 0.3;
  const r1 = (x) => Math.round(x * 10) / 10;
  const SEC_NAMES = { auto: "Авто", left: "Лівий", right: "Правий", both: "Обидва" };
  function normMarks(list) {
    const sorted = list.map(([t, w]) => [t < SEC_MIN ? 0 : r1(t), w]).sort((a, b) => a[0] - b[0]);
    const uniq = [];
    for (const m of sorted) { if (uniq.length && Math.abs(uniq[uniq.length - 1][0] - m[0]) < 0.05) uniq[uniq.length - 1] = m; else uniq.push(m); }
    const out = [];
    for (const m of uniq) if (focusAt(out, m[0]) !== m[1]) out.push(m);
    return out;
  }
  /** Marks that show `who` from a to b and leave everything after b as it was. */
  function paintRange(list, a, b, who, dur) {
    const after = b < dur - 0.05 ? focusAt(list, b) : null;
    const keep = list.filter(([t]) => t < a - 0.05 || t > b + 0.05);
    keep.push([a, who]);
    if (after !== null) keep.push([b, after]);
    return normMarks(keep);
  }
  /** Segments [{t0, t1, who}] from the marks and the cuts the user made inside one choice. */
  function secSegs(list, dur, cuts, frames = []) {
    const pts = [0];
    for (const t of [...list.map((m) => m[0]), ...cuts, ...frames.flatMap((f) => [f.t0, f.t1])]) if (t > 0.05 && t < dur - 0.05) pts.push(t);
    pts.sort((a, b) => a - b);
    const bounds = pts.filter((t, i) => i === 0 || t - pts[i - 1] >= 0.05);
    return bounds.map((t0, i) => ({ t0, t1: i + 1 < bounds.length ? bounds[i + 1] : dur, who: focusAt(list, t0 + 1e-3) }));
  }
  const secDur = () => { const c = ctx.clip(); return c.end_sec - c.start_sec; };
  const secList = () => (st.opts && st.opts.focus) || [];
  const secCuts = () => st.secCuts || (st.secCuts = []);
  const secFrames = () => ((st.opts && st.opts.seg_frames) || []).map((f) => ({ t0: f.t0, t1: f.t1, halves: JSON.parse(JSON.stringify(f.halves)) }));
  const frameOf = (frames, s) => frames.find((f) => Math.abs(f.t0 - s.t0) < 0.06 && Math.abs(f.t1 - s.t1) < 0.06);
  function secCurSegs() { return secSegs(secList(), secDur(), secCuts(), (st.opts && st.opts.seg_frames) || []); }
  const r4s = (n) => Math.round(n * 10000) / 10000;
  /** The frame the stretch under the red line shows: moved/zoomed on the whole frame or on the phone → this stretch only. */
  async function commitSegHalves(live) {
    const segs = secCurSegs();
    let i = segs.findIndex((x) => st.lastT >= x.t0 && st.lastT < x.t1);
    if (i < 0) i = secSel(segs);
    const s = segs[i], frames = secFrames();
    let e = frameOf(frames, s);
    if (!e) { e = { t0: Math.round(s.t0 * 100) / 100, t1: Math.round(s.t1 * 100) / 100, halves: {} }; frames.push(e); }
    for (const k of Object.keys(live)) e.halves[k] = composeHalf(e.halves[k] || (st.opts.halves && st.opts.halves[k]) || [0, 0, 1], live[k]).map(r4s);
    frames.sort((a, b) => a.t0 - b.t0);
    st.opts.seg_frames = frames;
    st.secSel = i;
    st.secKey = "";
    save();
    await loadPlan(true);
    st.half = {};
    renderControls();
  }
  function secSel(segs) {
    if (st.secSel == null || st.secSel >= segs.length) st.secSel = Math.max(0, segs.findIndex((s) => st.lastT >= s.t0 && st.lastT < s.t1));
    return segs[st.secSel] ? st.secSel : 0;
  }
  // ONE undo / redo for everything on every tab: the whole settings object of the clip, the cuts of the panel and the
  // video's shared stream look. Each change is noticed by comparing with the last state (see uhNote), so a tab needs no code of its own.
  const uh = { undo: [], redo: [], last: null, t: 0, timer: null };
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const uhSnap = () => ({ o: clone(st.opts), c: clone(secCuts()), l: !st.opts.stream_look && st.stream && st.stream.look ? cleanLook(st.stream.look) : null });
  function uhReset() {
    clearTimeout(uh.timer); uh.timer = null;
    uh.undo = []; uh.redo = []; uh.t = 0;
    uh.last = st.opts ? JSON.stringify(uhSnap()) : null;
    renderHist();
  }
  /** Compares the clip with its last known state; a difference becomes a step (quick changes in a row, like a slider drag, are one step). */
  function uhNote() {
    clearTimeout(uh.timer); uh.timer = null;
    if (!st.opts || uh.last == null) return;
    const cur = JSON.stringify(uhSnap());
    if (cur === uh.last) return;
    const prev = JSON.parse(uh.last), next = JSON.parse(cur);
    if (prev.l === null && JSON.stringify({ ...next, l: null }) === uh.last) { uh.last = cur; return; }  // the video's look just arrived from the server: not a user step
    const now = Date.now();
    const keys = Object.keys(next.o).filter((k) => JSON.stringify(next.o[k]) !== JSON.stringify(prev.o[k])).sort().join() + (JSON.stringify(next.c) !== JSON.stringify(prev.c) ? ",cuts" : "");
    // only a drag in progress (button held) joins the previous step; separate clicks are always separate steps
    if (!uh.undo.length || !uh.down || now - uh.t > 500 || uh.keys !== keys) {
      uh.undo.push(JSON.parse(uh.last));
      if (uh.undo.length > 100) uh.undo.shift();
    }
    uh.t = now;
    uh.keys = keys;
    uh.redo.length = 0;
    uh.last = cur;
    renderHist();
  }
  document.addEventListener("pointerdown", () => { uh.down = true; }, true);
  for (const ev of ["pointerup", "pointercancel"]) document.addEventListener(ev, () => { uh.down = false; }, true);
  const uhQueue = () => { if (!uh.timer) uh.timer = setTimeout(uhNote, 0); };
  function uhGo(back) {
    uhNote();
    const from = back ? uh.undo : uh.redo, to = back ? uh.redo : uh.undo;
    if (!from.length || !st.opts) return false;
    to.push(JSON.parse(uh.last));
    const s = from.pop(), wasFrame = st.opts.frame;
    st.opts = s.o;
    st.secCuts = s.c;
    st.half = {}; st.live = null; st.secKey = ""; st.focusKey = "";
    if (!st.opts.stream_look && s.l && st.stream && JSON.stringify(cleanLook(st.stream.look)) !== JSON.stringify(s.l)) commitLook(s.l, { keepHistory: true });
    if (wasFrame !== st.opts.frame) { setStreamUse(st.opts.frame === "stream"); if (st.opts.frame !== "stream") st.view = "phone"; }
    uh.last = JSON.stringify(uhSnap());
    uh.t = 0;
    save();
    renderControls();
    renderNote();
    renderWordChips();
    if (hookPaneOpen()) onHookPane();
    afterLook();
    loadPlan(true).then(() => { renderControls(); st.secKey = ""; });
    renderHist();
    ctx.toast(back ? "↶ Скасовано" : "↷ Повернуто");
    return true;
  }
  const secPush = () => { uhNote(); uhQueue(); };
  const secUndo = uhGo;
  function secCommit(list, cuts, frames) {
    secPush();
    if (frames) { if (frames.length) st.opts.seg_frames = frames; else delete st.opts.seg_frames; }
    st.secCuts = cuts;
    st.secKey = "";
    setFocusList(list);
  }
  function secSetWho(i, who) {
    const segs = secCurSegs(), s = segs[i];
    if (!s) return;
    const cuts = secCuts().filter((t) => Math.abs(t - s.t0) > 0.05 && Math.abs(t - s.t1) > 0.05);
    if (s.t0 > 0.05) cuts.push(s.t0);
    if (s.t1 < secDur() - 0.05) cuts.push(s.t1);
    secCommit(paintRange(secList(), s.t0, s.t1, who, secDur()), cuts);
  }
  /** Moves the border between segment i and the next. */
  function secMoveBorder(i, tNew) {
    const segs = secCurSegs(), a = segs[i], b = segs[i + 1];
    if (!a || !b) return;
    const t = r1(Math.min(b.t1 - SEC_MIN, Math.max(a.t0 + SEC_MIN, tNew)));
    if (Math.abs(t - a.t1) < 0.05) return;
    const cuts = secCuts().filter((c) => Math.abs(c - a.t1) > 0.05);
    cuts.push(t);
    const frames = secFrames().map((f) => ({ ...f, t0: Math.abs(f.t0 - a.t1) < 0.06 ? t : f.t0, t1: Math.abs(f.t1 - a.t1) < 0.06 ? t : f.t1 }));
    const hadFrames = frames.some((f, k) => f.t0 !== secFrames()[k].t0 || f.t1 !== secFrames()[k].t1);
    if (a.who === b.who) {
      if (hadFrames) { secCommit(secList(), cuts, frames); return; }
      secPush(); st.secCuts = cuts; st.secKey = ""; return;
    }
    secCommit(t > a.t1 ? paintRange(secList(), a.t1, t, a.who, secDur()) : paintRange(secList(), t, a.t1, b.who, secDur()), cuts, hadFrames ? frames : undefined);
  }
  function secSplit(t) {
    const segs = secCurSegs(), i = segs.findIndex((s) => t > s.t0 + SEC_MIN && t < s.t1 - SEC_MIN);
    if (i < 0) { ctx.toast("Постав червону лінію всередину відрізка, не ближче ніж за 0,3 с до краю.", true); return; }
    secPush();
    st.secCuts = [...secCuts(), r1(t)];
    const frames = secFrames(), own = frameOf(frames, segs[i]);
    if (own) {  // both pieces keep the frame the stretch had
      const at = r1(t);
      st.opts.seg_frames = [...frames.filter((f) => f !== own), { ...own, t1: at, halves: JSON.parse(JSON.stringify(own.halves)) },
        { ...own, t0: at, halves: JSON.parse(JSON.stringify(own.halves)) }].sort((x, y) => x.t0 - y.t0);
      save();
      loadPlan(true);
    }
    st.secSel = i + 1;
    st.secKey = "";
  }
  function secRemove(i) {
    const segs = secCurSegs(), s = segs[i];
    if (!s || segs.length < 2) return;
    const who = i > 0 ? segs[i - 1].who : segs[i + 1].who;
    const cuts = secCuts().filter((t) => t < s.t0 - 0.05 || t > s.t1 + 0.05);
    st.secSel = Math.max(0, i - 1);
    secCommit(paintRange(secList(), s.t0, s.t1, who, secDur()), cuts, secFrames().filter((f) => !(f.t0 >= s.t0 - 0.06 && f.t1 <= s.t1 + 0.06)));
  }
  function secOpen(on) {
    st.sec = on;
    st.secKey = "";
    $("vxSecSrc").hidden = !on;
    $("vxSecEd").hidden = !on;
    $("vxSecOpen").setAttribute("aria-expanded", String(on));
    document.querySelector(".vx-screen").classList.toggle("sec", on);
    $("edVx").classList.toggle("sec-open", on); // hides «Скачати із субтитрами» and «Інші формати» until «Готово»
    $("vxLane").hidden = on || $("vxLane").hidden;
    if (on) { st.secSel = null; st.secHere = null; st.secDraw = ""; }
    else { $("vxLane").dataset.key = ""; stripSync(); }
  }
  /** What the plan really shows at clip time t: one | split | blur. */
  function layKindAt(t) {
    const plan = st.plan && st.plan.layout;
    if (!plan) return "one";
    if (plan.kind === "mix") return (plan.parts.find((p) => t < p.t1) || plan.parts[plan.parts.length - 1]).kind;
    return { split: "split", blur: "blur" }[plan.kind] || "one";
  }
  /** Parts [a, b] of a segment where its choice changes nothing: the shot has only one person on screen. */
  function secGaps(s) {
    if (s.who === "auto" || !st.plan) return [];
    const runs = [];
    let from = null;
    for (let t = s.t0; t < s.t1 - 1e-6; t += 0.25) {
      const two = peopleAt(t).length >= 2;
      const ok = s.who === "both" ? layKindAt(t + 0.01) === "split" || two : two;
      if (!ok && from === null) from = t;
      if (ok && from !== null) { runs.push([from, t]); from = null; }
    }
    if (from !== null) runs.push([from, s.t1]);
    return runs;
  }
  const fmtDur = (x) => `${x.toFixed(1).replace(".", ",")} с`;
  function renderRuler(dur) {
    const box = $("vxSecRuler");
    if (box.dataset.dur === String(dur)) return;
    box.dataset.dur = String(dur);
    const step = [1, 2, 5, 10, 15, 30, 60].find((x) => dur / x <= 8) || 60;
    let html = "";
    for (let x = 0; x <= dur + 1e-6; x += step) html += `<i style="left:${(x / dur) * 100}%">${fmtLine(x)}</i>`;
    box.innerHTML = html;
  }
  function renderSec(t) {
    if (!st.sec) return;
    if (!st.opts || st.opts.frame !== "auto") { secOpen(false); return; }
    st.lastT = t;
    const dur = secDur(), segs = secCurSegs();
    const here = segs.findIndex((x, i) => t >= x.t0 - 0.06 && (t < x.t1 - 0.06 || i === segs.length - 1));  // the selection follows the red line (a click on a stretch seeks to it)
    if (here >= 0 && here !== st.secHere) { st.secHere = here; st.secSel = here; }
    const sel = secSel(segs);
    const frames0 = (st.opts.seg_frames || []);
    const moved = !!(st.opts.halves && Object.keys(st.opts.halves).length) || frames0.length > 0;
    if ($("vxSecReset").disabled === moved) $("vxSecReset").disabled = !moved;
    const live = st.secLive;
    const shown = live ? segs.map((s, i) => i === live.i ? { ...s, t1: live.t } : i === live.i + 1 ? { ...s, t0: live.t } : s) : segs;
    const phEl = $("vxSecLane").querySelector(".ph");
    if (phEl) { phEl.style.left = `${Math.min(100, (t / dur) * 100)}%`; phEl.dataset.t = fmtT(t); }
    renderHist();
    renderRuler(dur);
    {
      const n = peopleAt(t).length, kind = layKindAt(t + 0.01);
      const text = n >= 2 ? "В кадрі двоє" : n === 1 ? "Тут одна людина: кадр стежить за нею" : kind === "blur" ? "Облич не видно: показую весь кадр" : "Облич не видно";
      const badge = $("vxSecBadge");
      if (badge.textContent !== text) { badge.textContent = text; badge.dataset.n = String(Math.min(2, n)); }
      const here = segs.find((x) => t >= x.t0 && t < x.t1) || segs[segs.length - 1];
      const ok = t > here.t0 + SEC_MIN && t < here.t1 - SEC_MIN;
      const sp = $("vxSecSplit");
      if (sp.disabled === ok) { sp.disabled = !ok; sp.title = ok ? "Розрізати відрізок там, де стоїть лінія" : "Постав червону лінію всередину відрізка"; }
      const frames = (st.opts.seg_frames || []).length;
      const steps = frames ? "1 Постав лінію й розріж · 2 Обери, кого показати · 3 Готово · ✋ свій кадр" : "1 Постав лінію й розріж · 2 Обери, кого показати · 3 Готово";
      if ($("vxSecSteps").textContent !== steps) $("vxSecSteps").textContent = steps;
    }
    const frames = secFrames();
    const key = JSON.stringify([shown.map((s) => [s.t0, s.t1, s.who]), sel, dur, st.planKey, st.plan && st.plan.layout.two, frames]);
    if (st.secKey === key) return;
    st.secKey = key;
    const lane = $("vxSecLane");
    lane.innerHTML = shown.map((s, i) => `<button type="button" class="seg w-${s.who}${i === sel ? " sel" : ""}${frameOf(frames, s) ? " own" : ""}" data-i="${i}" style="flex:${Math.max(0.01, s.t1 - s.t0)}" title="${SEC_NAMES[s.who]} з ${fmtT(s.t0)} по ${fmtT(s.t1)}${frameOf(frames, s) ? " · свій кадр" : ""}">${s.t1 - s.t0 > 3.2 ? `${SEC_NAMES[s.who]} · ${fmtDur(s.t1 - s.t0)}` : s.t1 - s.t0 > 1.6 ? SEC_NAMES[s.who] : ""}</button>`).join("")
      + (live ? "" : shown.map((s) => secGaps(s).map(([a, b]) => `<i class="gap" style="left:${(a / dur) * 100}%;width:${((b - a) / dur) * 100}%" title="Тут в кадрі одна людина"></i>`).join("")).join(""))
      + shown.slice(0, -1).map((s, i) => `<i class="hd" data-i="${i}" style="left:${(s.t1 / dur) * 100}%" role="separator" aria-label="Межа між відрізками"></i>`).join("")
      + `<i class="ph" style="left:${Math.min(100, (t / dur) * 100)}%"></i>`;
    const s = shown[sel];
    $("vxSecWho").textContent = `Хто на екрані з ${fmtT(s.t0)} по ${fmtT(s.t1)}`;
    document.querySelectorAll("#vxSecTiles button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === s.who)));
    if (!live) {
      const f = $("vxSecFrom"), to = $("vxSecTo");
      if (document.activeElement !== f) f.value = fmtT(s.t0);
      if (document.activeElement !== to) to.value = fmtT(s.t1);
    }
    $("vxSecFrom").disabled = sel === 0;
    $("vxSecTo").disabled = sel === shown.length - 1;
    $("vxSecDel").disabled = shown.length < 2;
    const gaps = secGaps(s), lost = gaps.reduce((x, [a, b]) => x + (b - a), 0), len = s.t1 - s.t0;
    const nm = s.who === "both" ? "«Обидва»" : "вибір";
    let twoAny = false;
    for (let x = s.t0; x < s.t1 - 1e-6 && !twoAny; x += 0.25) twoAny = peopleAt(x).length >= 2;
    st.secOneOnly = !twoAny;  // nobody to choose between in this stretch: Лівий / Правий / Обидва are off
    document.querySelectorAll("#vxSecTiles button").forEach((b) => {
      const off = !twoAny && b.dataset.v !== "auto";
      b.classList.toggle("off", off);
      b.setAttribute("aria-disabled", String(off));
      b.title = off ? "Тут одна людина: вибір недоступний" : "";
    });
    $("vxSecNote").textContent = !twoAny ? "Тут одна людина, тому Лівий/Правий/Обидва недоступні. Щоб зсунути кадр, перетягни жовту рамку на кадрі."
      : !gaps.length || lost < 0.3 ? ""
        : lost >= len - 0.3 ? `Тут я бачу одну людину, тому ${nm} нічого не змінить.`
          : `Тут ${nm} діє не скрізь: ${fmtDur(lost)} з ${fmtDur(len)} у кадрі одна людина (смужки на доріжці).`;
    $("vxSecNote").hidden = !$("vxSecNote").textContent;
  }
  /** The crop the phone shows at clip time t, as rectangles in fractions of the source frame (twin of paintFrame). */
  function cropRects(t, vw, vh) {
    const plan = st.plan ? st.plan.layout : null;
    if (!plan) return [];
    const part = plan.kind === "mix" ? (plan.parts.find((p) => t < p.t1) || plan.parts[plan.parts.length - 1]) : null;
    const lay = part ? { kind: part.kind === "one" ? "track" : part.kind, split: part.split, keyframes: plan.keyframes } : plan;
    const cv = $("vxCanvas"), W = cv.width, H = cv.height;
    if (lay.kind === "blur") return [[0, 0, 1, 1]];
    if (lay.kind === "split" && lay.split.length === 2) {
      return lay.split.map(([cx0, cy0, hf0], k) => {
        const [ddx, ddy, dz] = st.half[HALF_KEYS[k]] || [0, 0, 1];
        const cx = cx0 + ddx, cy = cy0 + ddy, hf = Math.max(0.08, hf0 / dz);
        let ch = vh * hf, cw = Math.min(vw, ch * (W / (H / 2)));
        ch = Math.min(ch, cw * (H / 2) / W);
        const sx = Math.max(0, Math.min(vw - cw, cx * vw - cw / 2)), sy = Math.max(0, Math.min(vh - ch, cy * vh - ch * 0.42));
        return [sx / vw, sy / vh, cw / vw, ch / vh, HALF_KEYS[k]];
      });
    }
    if (lay.kind === "stream") return [];
    const [dx, dy, z] = oneOf(t);
    const { cw, ch } = oneCrop(vw, vh, z);
    const sx = Math.max(0, Math.min(vw - cw, (cropX(lay.keyframes, t) + dx) * vw - cw / 2));
    const sy = Math.max(0, Math.min(vh - ch, (0.5 + dy) * vh - ch / 2));
    return [[sx / vw, sy / vh, cw / vw, ch / vh, "one"]];
  }
  /** Faces at clip time t from the plan's samples: left to right. */
  function peopleAt(t) {
    const list = (st.plan && st.plan.people) || [];
    let best = null;
    for (const s of list) if (!best || Math.abs(s[0] - t) < Math.abs(best[0] - t)) best = s;
    return best && Math.abs(best[0] - t) < 1 ? [...best[1]].sort((a, b) => a[0] - b[0]) : [];
  }
  function drawSec() {
    const v = ctx.video(), cv = $("vxSecCv");
    if (!v.videoWidth || v.readyState < 2) return;
    const t = Math.max(0, v.currentTime - ctx.clip().start_sec);
    const key = `${v.currentTime}|${st.secKey}|${st.plan && st.plan.layout.kind}|${JSON.stringify(st.half)}`;
    if (st.secDraw === key) return;
    st.secDraw = key;
    cv.getContext("2d").drawImage(v, 0, 0, cv.width, cv.height);
    const box = (r, cls, label, i) => `<${i == null ? "div" : "button type=\"button\" data-p=\"" + i + "\""} class="${cls}" style="left:${r[0] * 100}%;top:${r[1] * 100}%;width:${r[2] * 100}%;height:${r[3] * 100}%">${label ? `<span>${label}</span>` : ""}</${i == null ? "div" : "button"}>`;
    const people = peopleAt(t), two = people.length === 2;
    const segs = secCurSegs(), s = segs[secSel(segs)];
    const html = cropRects(t, v.videoWidth, v.videoHeight).map((r) => box(r, "crop").replace("class=\"crop\"", `class="crop${r[4] ? " drag" : ""}" data-k="${r[4] || ""}"`).replace("</div>", r[4] ? "<i data-h=\"se\"></i></div>" : "</div>")).join("")
      + people.map(([cx, cy, w, h], i) => {
        const side = two ? (i === 0 ? "left" : "right") : "one";
        const r = [Math.max(0, cx - w / 2), Math.max(0, cy - h / 2), w, h];
        return box(r, `person ${side}${s && s.who === side ? " on" : ""}`, two ? SEC_NAMES[side] : "Людина", two ? side : null).replace("<button", `<button aria-label="${SEC_NAMES[side] || "Людина"}"`);
      }).join("");
    $("vxSecBx").innerHTML = html;
  }
  /** The yellow rectangle is the phone's crop: move it (the picture shifts) or pull its corner (zoom), as on the phone. */
  function secCropDown(e) {
    const el = e.target.closest(".crop.drag");
    if (!el || !el.dataset.k || e.button) return;
    e.preventDefault();
    const key = el.dataset.k, corner = !!e.target.closest("i[data-h]");
    const src = $("vxSecSrc"), sr = src.getBoundingClientRect(), er = el.getBoundingClientRect();
    const x0 = e.clientX, y0 = e.clientY, start = st.half[key] ? [...st.half[key]] : [0, 0, 1];
    const segsNow = secCurSegs(), segNow = segsNow.find((x) => st.lastT >= x.t0 && st.lastT < x.t1), ownNow = segNow && frameOf(secFrames(), segNow);
    const saved = (ownNow && ownNow.halves[key]) || (st.opts.halves && st.opts.halves[key]) || [0, 0, 1];
    const cap = $("vxSecCap");
    cap.hidden = false;
    clearTimeout(st.capTimer);
    try { src.setPointerCapture(e.pointerId); } catch (_) {}
    const move = (ev) => {
      if (corner) {
        const s = 1 + ((ev.clientX - x0) / Math.max(1, er.width) + (ev.clientY - y0) / Math.max(1, er.height)) / 2;
        const z = Math.min(3 / saved[2], Math.max(1 / saved[2], start[2] / Math.max(0.2, s)));
        st.half[key] = [start[0], start[1], Math.round(z * 1000) / 1000];
      } else st.half[key] = [start[0] + (ev.clientX - x0) / sr.width, start[1] + (ev.clientY - y0) / sr.height, start[2]];
    };
    const up = () => {
      src.removeEventListener("pointermove", move);
      src.removeEventListener("pointerup", up);
      src.removeEventListener("pointercancel", up);
      if (JSON.stringify(st.half[key] || null) !== JSON.stringify(start)) secPush();
      st.capTimer = setTimeout(() => { $("vxSecCap").hidden = true; }, 2500);
      commitHalves();
    };
    src.addEventListener("pointermove", move);
    src.addEventListener("pointerup", up);
    src.addEventListener("pointercancel", up);
  }
  function wireSec() {
    $("vxSecSrc").addEventListener("pointerdown", secCropDown);
    $("vxSecReset").addEventListener("click", () => {
      const segs = secCurSegs(), s = segs[secSel(segs)], frames = secFrames(), own = s && frameOf(frames, s);
      if (own) {  // this stretch goes back to the whole clip's frame
        secPush();
        st.opts.seg_frames = frames.filter((f) => f !== own);
        if (!st.opts.seg_frames.length) delete st.opts.seg_frames;
        st.half = {};
        st.secKey = "";
        save();
        loadPlan(true).then(() => renderControls());
      } else { secPush(); resetHalves(); }
    });
    $("vxSecOpen").addEventListener("click", () => secOpen(!st.sec));
    $("vxSecDone").addEventListener("click", () => { secOpen(false); $("vxSecOpen").focus(); });
    $("vxSecAuto").addEventListener("click", () => { st.secSel = 0; secCommit([], []); });
    $("vxSecUndo").addEventListener("click", () => secUndo(true));
    $("vxSecRedo").addEventListener("click", () => secUndo(false));
    $("vxSecTiles").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.getAttribute("aria-disabled") === "true") {  // nobody to choose here: show what can be done instead
        const bx = $("vxSecBx");
        bx.classList.remove("pulse");
        void bx.offsetWidth;
        bx.classList.add("pulse");
        return;
      }
      secSetWho(secSel(secCurSegs()), b.dataset.v);
    });
    $("vxSecBx").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-p]");
      if (b) secSetWho(secSel(secCurSegs()), b.dataset.p);
    });
    $("vxSecSplit").addEventListener("click", () => secSplit(Math.max(0, ctx.video().currentTime - ctx.clip().start_sec)));
    $("vxSecDel").addEventListener("click", () => secRemove(secSel(secCurSegs())));
    const lane = $("vxSecLane");
    const timeAt = (e) => { const r = lane.getBoundingClientRect(); return Math.min(1, Math.max(0, (e.clientX - r.left) / Math.max(1, r.width))) * secDur(); };
    lane.addEventListener("click", (e) => {
      const b = e.target.closest("button.seg");
      if (!b) return;
      const s = secCurSegs()[Number(b.dataset.i)];
      st.secSel = Number(b.dataset.i);
      st.secKey = "";
      ctx.seek(ctx.clip().start_sec + s.t0);  // only goes there: nothing is changed
    });
    lane.addEventListener("pointerdown", (e) => {
      const h = e.target.closest(".hd");
      if (!h) return;
      e.preventDefault();
      st.secLive = { i: Number(h.dataset.i), t: secCurSegs()[Number(h.dataset.i)].t1 };
      try { h.setPointerCapture(e.pointerId); } catch (_) {}
    });
    lane.addEventListener("pointermove", (e) => {
      if (!st.secLive) return;
      const segs = secCurSegs(), i = st.secLive.i;
      st.secLive.t = Math.min(segs[i + 1].t1 - SEC_MIN, Math.max(segs[i].t0 + SEC_MIN, timeAt(e)));
      st.secKey = "";
    });
    const up = () => {
      const l = st.secLive;
      if (!l) return;
      st.secLive = null;
      secMoveBorder(l.i, l.t);
      st.secKey = "";
    };
    lane.addEventListener("pointerup", up);
    lane.addEventListener("pointercancel", up);
    const parse = (s) => { const m = String(s).trim().replace(",", ".").match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/); return m ? (m[1] ? Number(m[1]) * 60 : 0) + Number(m[2]) : NaN; };
    const field = (id, which) => $(id).addEventListener("change", () => {
      const v = parse($(id).value), i = secSel(secCurSegs());
      if (Number.isNaN(v)) { st.secKey = ""; return; }
      secMoveBorder(which === "from" ? i - 1 : i, v);
      st.secKey = "";
    });
    field("vxSecFrom", "from");
    field("vxSecTo", "to");
    document.querySelector(".vx-secrow").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-n]");
      if (!b) return;
      const segs = secCurSegs(), i = secSel(segs), d = b.dataset.n.endsWith("+") ? 0.1 : -0.1;
      if (b.dataset.n.startsWith("from")) { if (i > 0) secMoveBorder(i - 1, segs[i].t0 + d); }
      else if (i < segs.length - 1) secMoveBorder(i, segs[i].t1 + d);
    });
  }

  function wireStrip() {
    const el = $("vxStrip");
    el.addEventListener("pointerdown", (e) => {
      if (e.button) return;
      st.scrubbing = true;
      try { el.setPointerCapture(e.pointerId); } catch (_) {}
      stripSeek(e);
    });
    el.addEventListener("pointermove", (e) => { if (st.scrubbing) stripSeek(e); });
    const end = () => { st.scrubbing = false; };
    el.addEventListener("pointerup", end);
    el.addEventListener("pointercancel", end);
    el.addEventListener("keydown", (e) => {
      const c = ctx.clip();
      const step = { ArrowLeft: -1, ArrowRight: 1, ArrowDown: -1, ArrowUp: 1 }[e.key];
      const cur = Math.max(0, ctx.video().currentTime - c.start_sec), dur = c.end_sec - c.start_sec;
      let t = null;
      if (step) t = cur + step * (e.shiftKey ? 5 : 1);
      else if (e.key === "Home") t = 0;
      else if (e.key === "End") t = dur;
      if (t === null) return;
      e.preventDefault(); e.stopPropagation();
      t = Math.min(dur, Math.max(0, t));
      setPlayhead(t, dur);
      ctx.seek(c.start_sec + t);
    });
  }
  const fmtT = (s) => { s = Math.max(0, s); const m = Math.floor(s / 60); const x = s - m * 60; return `${m}:${x < 10 ? "0" : ""}${x.toFixed(1).replace(".", ",")}`; }; // Ukrainian decimal comma

  function chunks(words, n, maxChars) {
    const out = [];
    let cur = [];
    for (const w of words) {
      if (cur.length) {
        const gap = w.start - cur[cur.length - 1].end;
        const chars = cur.reduce((a, x) => a + x.word.length + 1, 0) + w.word.length;
        if (cur.length >= n || chars > maxChars || gap > 0.7) { out.push(cur); cur = []; }
      }
      cur.push(w);
      if (n > 1 && /[.!?…]$/.test(w.word) && cur.length >= 2) { out.push(cur); cur = []; }
    }
    if (cur.length) out.push(cur);
    return out;
  }

  /** paused: show the nearest subtitle line even in a gap, so a still preview looks like the finished clip. */
  function drawCaption(t, paused = false) {
    const el = $("vxCap");
    const s = styleOf(st.opts.style);
    $("vxHook").hidden = !(st.opts.hook && (st.opts.hook_full || t < 3));
    // a long story in «2 частини»: each part gets «Частина N/2» in the corner (the render draws it the same)
    const c = ctx.clip();
    const parts = c && c.kind === "story" && c.story_view === "parts";
    const pl = parts ? `Частина ${c.start_sec + t < ctx.splitOf(c) ? 1 : 2}/2` : "";
    const pe = $("vxPart");
    if (pe.hidden !== !parts) pe.hidden = !parts;
    if (pe.textContent !== pl) pe.textContent = pl;
    if (s.id === "none") { el.innerHTML = ""; return; }
    const words = st.words.filter((w) => w.word);
    const cs = chunks(words, s.chunk, s.chars);
    let ci = -1;
    cs.forEach((ch, i) => { if (t >= ch[0].start - 0.02) ci = i; });
    if (ci < 0 && paused && cs.length) ci = 0;
    if (ci < 0) { if (st.capKey !== "") { el.innerHTML = ""; st.capKey = ""; } return; }
    const ch = cs[ci];
    const next = cs[ci + 1];
    const end = Math.min(next ? next[0].start : 1e9, ch[ch.length - 1].end + 0.35);
    if (t > end && !paused) { if (st.capKey !== "") { el.innerHTML = ""; st.capKey = ""; } return; }
    let wi = 0;
    ch.forEach((w, i) => { if (t >= w.start - 0.02) wi = i; });
    const key = `${ci}:${wi}:${s.id}`;
    if (key === st.capKey) return;
    st.capKey = key;
    const co = st.opts.caps;
    const starts = new Set();  // «З великої»: a capital only for the first word of a sentence
    words.forEach((x, n) => { if (!n || /[.!?…]$/.test(words[n - 1].word)) starts.add(x); });
    const up = (x, w) => (co === "up" ? x.toUpperCase() : co === "low" ? x.toLowerCase() : co === "cap" ? (starts.has(w) ? x.charAt(0).toUpperCase() + x.slice(1).toLowerCase() : x.toLowerCase())
      : ["hl", "one", "gold", "neon", "pod", "pop"].includes(s.id) ? x.toUpperCase() : x);
    if (s.mode === "none") {
      el.innerHTML = s.id === "box" ? `<span class="boxed">${escapeText(ch.map((w) => up(w.word, w)).join(" "))}</span>` : escapeText(ch.map((w) => up(w.word, w)).join(" "));
      return;
    }
    if (s.mode === "lines") {
      // «Неон»: two lines of about equal length; «Подкаст»: lines filled up to `fill` letters. The first line is
      // in the accent colour, a key word of a later line too (the renderer breaks lines by real widths)
      const len = (ws) => ws.reduce((n, w) => n + w.word.length + 1, 0);
      const rows = [];
      if (s.fill) {
        let cur = [];
        ch.forEach((w) => { if (cur.length && len(cur) + w.word.length > s.fill) { rows.push(cur); cur = []; } cur.push(w); });
        if (cur.length) rows.push(cur);
      } else {
        let k = 1, best = 1e9;
        for (let n = 1; n < ch.length; n++) { const m = Math.max(len(ch.slice(0, n)), len(ch.slice(n))); if (m < best) { best = m; k = n; } }
        rows.push(ch.slice(0, k));
        if (ch.length > 1) rows.push(ch.slice(k));
      }
      el.dataset.alt = s.cycle && ci % 2 ? "1" : "";
      el.innerHTML = rows.map((ws, r) => `<span class="ln">${ws.map((w) => `<span class="w${s.cycle ? (ch.indexOf(w) === wi ? " on" : "") : r === 0 || w.key ? " hot" : ""}">${escapeText(up(w.word, w))}</span>`).join(" ")}</span>`).join("");
      return;
    }
    el.innerHTML = ch.map((w, i) => {
      let c = "w";
      if (i === wi) c += " on"; else if (i < wi) c += " past";
      if (w.key) c += " k";
      return `<span class="${c}">${escapeText(up(w.word, w))}</span>`;
    }).join("");
  }

  // ─── «Стрім: вебка + гра» ──────────────────────────────────────────────────
  const { OW, LOOK_DEFAULT, SIZE_KEYS, FRAME_COLORS, PIP_BORDER, NICK_STYLES, nickSize, clampN, even, r4, FULL_WIN_RANGES, cleanFullWin, cleanLook, fit, WIN_KEEP, gameWindow, streamPlan, OH, PIP_RADIUS } = window.VerticalGeometry;

  const streamOn = () => st.opts && st.opts.frame === "stream" && st.plan && st.plan.layout.kind === "stream" && st.stream;
  /** The look in effect: being dragged → this clip's own → the video's. */
  const look = () => cleanLook(st.live || (st.opts && st.opts.stream_look) || (st.stream && st.stream.look));
  /** The stream plan for the preview (memoised: draw() asks every frame). */
  function curSp() {
    if (!streamOn()) return null;
    const src = st.plan.src || { w: st.stream.w, h: st.stream.h };
    const lk = look();
    const key = JSON.stringify([st.stream.cam, st.stream.face, src.w, src.h, lk]);
    if (!st.spMemo || st.spMemo.key !== key) st.spMemo = { key, sp: streamPlan(st.stream.cam, st.stream.face, src.w, src.h, lk) };
    return st.spMemo.sp;
  }

  /** A part of the clip with its own picture (streamer on the whole screen, webcam moved), from the server. */
  function sceneAt(t) {
    const list = st.live || !st.plan || !st.plan.layout.stream ? null : st.plan.layout.stream.scenes;
    return list ? list.find((sc) => t >= sc.start && t < sc.end) || null : null;
  }
  function scenePlan(sc) {
    const lk = look(), src = st.plan.src;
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
    let html = "";
    if (on && !s) html = "Шукаю вебку на стрімі…";
    else if (s && s.cam) html = s.auto === false ? "<b>✓ Рамку вебки виставлено вручну.</b> Одна на всі кліпи цього відео."
      : "<b>✓ Вебку знайдено.</b> Перевір рамку на кадрі; одна на всі кліпи цього відео.";
    else if (s) html = s.auto === false ? "<b class=\"no\">Вебку вимкнено:</b> на телефоні лише гра."
      : `<b class="no">Вебку не знайдено.</b> ${escapeText(s.note || "")} Натисни «Рамка вебки» і познач її на кадрі.`;
    $("vxCamSt").innerHTML = html;
    $("vxCamOff").disabled = !(s && s.cam);
    renderLook();
    placeBoxes();
  }

  /** Sliders and styling controls show the look in effect (the clip's own or the video's). */
  function renderLook() {
    const lk = look(), hasCam = !!(st.stream && st.stream.cam), pip = lk.layout === "pip";
    $("vxLay").hidden = !hasCam;
    document.querySelectorAll("#vxLay button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === lk.layout)));
    $("vxRoundRow").hidden = !hasCam || !pip;
    $("vxDivRow").hidden = !hasCam || pip;
    $("vxFrameRow").hidden = !hasCam || (!pip && !lk.divider);
    $("vxFrameLbl").textContent = pip ? "Рамка вікна" : "Колір лінії";
    document.querySelectorAll("#vxCamRound button").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.v === "1") === lk.round)));
    document.querySelectorAll("#vxCamFrame button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === lk.frame)));
    document.querySelectorAll("#vxNickStyle button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === lk.nick_style)));
    $("vxCamDiv").checked = lk.divider;
    if (document.activeElement !== $("vxNick")) $("vxNick").value = lk.nick;
    $("vxLookOwn").checked = !!st.opts.stream_look;
    renderSel();
  }

  /** Corner handles of a box on the phone; at the phone's edge they move in, past its rounded corners. */
  const HANDLE_IN = 52;
  function handlePoints([px, py, pw, ph]) {
    const cx = (v) => clampN(v, HANDLE_IN, OW - HANDLE_IN), cy = (v) => clampN(v, HANDLE_IN, OH - HANDLE_IN);
    return [["nw", cx(px), cy(py)], ["ne", cx(px + pw), cy(py)], ["sw", cx(px), cy(py + ph)], ["se", cx(px + pw), cy(py + ph)]];
  }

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
      commitLook(st.sel === "cam" ? { cam_zoom: 1, cam_fx: null, cam_fy: null, full_win: fw } : { game_zoom: 1, game_x: 0.5, game_y: 0.5, full_win: fw });
      return;
    }
    if (st.sel === "cam") commitLook({ cam_zoom: 1, cam_fx: null, cam_fy: null, share: d.share, pip_x: d.pip_x, pip_y: d.pip_y, pip_w: d.pip_w });
    else if (st.sel === "game") commitLook({ game_zoom: 1, game_x: 0.5, game_y: 0.5, game_w: null, game_cx: 0.5, game_cy: 0.5 });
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

  /** Keeps the change: in this clip (own look) or in the video (every clip without its own). */
  async function commitLook(patch, { keepHistory = false } = {}) {
    const lk = cleanLook({ ...look(), ...patch });
    if (!keepHistory) uhNote();
    SIZE_KEYS.forEach((k) => { if (typeof lk[k] === "number") lk[k] = r4(lk[k]); });
    st.live = null;
    if (st.opts.stream_look) {
      st.opts.stream_look = lk;
      save();
      afterLook();
      return;
    }
    if (st.stream) st.stream = { ...st.stream, look: lk }; // show it right away; the server answer replaces it
    if (!keepHistory) uhNote();
    afterLook();
    const seq = (st.lookSeq = (st.lookSeq || 0) + 1);
    try {
      const got = await ctx.api(`/api/projects/${ctx.pid()}/stream`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ keep_cam: true, look: lk }),
      });
      if (seq !== st.lookSeq) return; // a newer change is on its way: its answer wins
      st.stream = got;
      st.streamPid = ctx.pid();
    } catch (e) {
      if (seq === st.lookSeq) ctx.toast("Не вдалося зберегти вигляд стріму: " + e.message, true);
    }
    afterLook();
  }
  function afterLook() {
    renderLook();
    renderHist();
    const sp = curSp();
    if (sp && st.opts.pos == null && sp.pos != null) { $("vxPos").value = sp.pos; $("vxCap").style.top = `${sp.pos}%`; }
    if (sp && st.opts.hook_pos == null) { const hp = sp.hook_pos ?? 9.9; $("vxHookPos").value = hp; $("vxHook").style.top = `${hp}%`; }
    placeBoxes();
  }

  function setOwnLook(on) {
    st.opts.stream_look = on ? look() : null;
    save();
    renderStream();
  }

  /** Puts the webcam frame and the game area over the 16:9 picture (percentages of the frame). */
  function placeBoxes() {
    if ($("vxFed").hidden) return;
    const s = st.stream, cb = $("vxCamB"), gb = $("vxGameB");
    const put = (el, r) => { el.style.left = `${r[0] * 100}%`; el.style.top = `${r[1] * 100}%`; el.style.width = `${r[2] * 100}%`; el.style.height = `${r[3] * 100}%`; };
    const cam = st.drag && st.drag.cam ? st.drag.cam : s && s.cam;
    cb.hidden = !cam;
    if (cam) { put(cb, cam); cb.classList.toggle("low", cam[1] < 0.08); }
    const sp = curSp();
    const game = sp && sp.parts.find((p) => p.role === "game");
    const whole = !game || (game.src[2] > 0.99 && game.src[3] > 0.99);
    gb.hidden = whole;
    if (!whole) put(gb, game.src);
  }

  function drawSource() {
    const cv = $("vxSrc"), v = ctx.video();
    if (!v.videoWidth || v.readyState < 2) return;
    const g = cv.getContext("2d");
    g.drawImage(v, 0, 0, cv.width, cv.height);
  }

  async function saveStream(body) {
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
    $("vxCamSt").textContent = "Шукаю вебку на стрімі… (до 10 с)";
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

  /** «Рамки на кадрі»: dragging the webcam frame (move or a corner) and the game area. */
  function startDrag(e) {
    const fed = $("vxFed");
    const r = fed.getBoundingClientRect();
    const handle = e.target.closest("i[data-h]");
    const onCam = e.target.closest("#vxCamB");
    const onGame = e.target.closest("#vxGameB");
    if (!onCam && !onGame) return;
    e.preventDefault();
    const x0 = (e.clientX - r.left) / r.width, y0 = (e.clientY - r.top) / r.height;
    const cam0 = st.stream && st.stream.cam ? [...st.stream.cam] : null;
    const sp = curSp();
    const game = sp && sp.parts.find((p) => p.role === "game");
    const g0 = game ? [game.src[0] + game.src[2] / 2, game.src[1] + game.src[3] / 2] : [0.5, 0.5];
    const mode = onCam ? (handle ? handle.dataset.h : "move") : "game";
    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    const move = (ev) => {
      const dx = (ev.clientX - r.left) / r.width - x0, dy = (ev.clientY - r.top) / r.height - y0;
      if (mode === "game") { liveLook({ game_x: clamp(g0[0] + dx, 0, 1), game_y: clamp(g0[1] + dy, 0, 1) }); return; }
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
      st.drag = { cam: [x, y, w, h] };
      placeBoxes();
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      if (mode === "game") { if (st.live) commitLook({ game_x: st.live.game_x, game_y: st.live.game_y }); return; }
      const d = st.drag;
      if (d && d.cam) saveStream({ cam: d.cam.map(r4) });
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }

  // ─── Direct manipulation on the phone ──────────────────────────────────────
  // Click the webcam or the game → a box with handles. A corner: bigger / smaller (the window in «Гра на весь екран»,
  // the zoom elsewhere); inside: move what is shown; the edge between webcam and game: the webcam's height; the nick: drag it.
  const HANDLE = 48;  // px of the 1080×1920 phone around a corner handle

  /** What is under the pointer on the phone (1080×1920 coordinates). */
  function phoneHit(x, y) {
    const sp = curSp();
    if (!sp || st.view !== "phone") return null;
    // grab areas are set in screen pixels, so a small phone does not make the targets tiny
    const k = OW / Math.max(120, $("vxCanvas").getBoundingClientRect().width);
    const grab = Math.max(HANDLE, GRAB_PX * k), seamTol = Math.max(30, 12 * k), nickPad = Math.max(10, 8 * k);
    const cam = sp.parts.find((p) => p.role === "cam"), game = sp.parts.find((p) => p.role === "game");
    const inside = (r) => r && x >= r[0] && x <= r[0] + r[2] && y >= r[1] && y <= r[1] + r[3];
    const nk = sp.nick;
    if (nk && inside([nk.x - nickPad, nk.y - nickPad, nk.w + 2 * nickPad, nk.h + 2 * nickPad])) return { mode: "nick" };
    const sel = st.sel && sp.parts.find((p) => p.role === st.sel);
    if (sel) {
      const [px, py, pw, ph] = sel.dst;
      for (const [h, hx, hy] of handlePoints(sel.dst)) {
        if (Math.abs(x - hx) < grab && Math.abs(y - hy) < grab) return { mode: "corner", h, part: sel };
      }
    }
    const free = sp.layout === "pip" || sp.layout === "full";  // pictures are windows: move them, resize by a corner
    if (cam && sp.layout === "top" && Math.abs(y - cam.dst[3]) < seamTol) return { mode: "seam", part: cam };
    if (cam && free && inside(cam.dst)) return { mode: "pipmove", part: cam };
    if (inside(cam && cam.dst)) return { mode: "cam", part: cam };
    if (inside(game && game.dst)) return { mode: free ? "gamemove" : "game", part: game };
    return null;
  }
  const CURSOR = { seam: "ns-resize", corner: "nwse-resize", pipmove: "move", gamemove: "move", cam: "grab", game: "grab", nick: "move" };
  function phoneXY(e) {
    const r = $("vxCanvas").getBoundingClientRect();
    return [((e.clientX - r.left) / r.width) * OW, ((e.clientY - r.top) / r.height) * OH];
  }

  /** CapCut-like snapping while moving a window or the nick: to the phone's middle and edges and to the other
   *  picture's edges, with guide lines; Alt held = no snapping. Returns the snapped top-left. */
  const SNAP = 24;
  function snapRect(x, y, w, h, other, off) {
    const gx = [], gy = [];
    const pick = (v, size, cands, guides) => {
      if (off) return v;
      let best = null;
      for (const [line, aligned] of cands) {
        for (const [pos, edge] of [[line, "a"], [line - size / 2, "m"], [line - size, "b"]]) {
          if (aligned !== edge && !(aligned === "*" && edge !== "m")) continue;
          if (Math.abs(v - pos) < SNAP && (!best || Math.abs(v - pos) < Math.abs(v - best[0]))) best = [pos, line];
        }
      }
      if (!best) return v;
      guides.push(best[1]);
      return best[0];
    };
    // [line, which edge of the moved box meets it]: a = its start, m = its middle, b = its end, * = start or end
    const xs = [[OW / 2, "m"], [0, "a"], [OW, "b"]], ys = [[OH / 2, "m"], [0, "a"], [OH, "b"]];
    if (other) {
      const [ox, oy, ow, oh] = other;
      xs.push([ox, "*"], [ox + ow, "*"]);
      ys.push([oy, "*"], [oy + oh, "*"]);
    }
    const nx = pick(x, w, xs, gx), ny = pick(y, h, ys, gy);
    showGuides(gx, gy);
    return [nx, ny];
  }
  function showGuides(xs, ys) {
    const box = $("vxGuides");
    box.innerHTML = xs.map((v) => `<i class="v" style="left:${(v / OW) * 100}%"></i>`).join("")
      + ys.map((v) => `<i class="h" style="top:${(v / OH) * 100}%"></i>`).join("");
  }

  const fullNowOrPip = (sp) => sp.layout === "pip" || sp.layout === "full";
  /** «Вебка + вся гра»: where both windows are now, as full_win keys (so moving one keeps the other in place). */
  function fullWinOf(sp) {
    const cam = sp.parts.find((p) => p.role === "cam"), game = sp.parts.find((p) => p.role === "game");
    const [wx, wy, ww, wh] = game.win;
    return { cam_w: cam.dst[2] / OW, cam_x: cam.dst[0] / OW, cam_y: cam.dst[1] / OH,
      game_w: ww / OW, game_cx: (wx + ww / 2) / OW, game_cy: (wy + wh / 2) / OH };
  }

  function phoneDown(e) {
    if (e.button !== 0) return;
    // a stream's seam, corners and nick keep their grip even under the text; elsewhere the text wins
    const sh = streamOn() ? phoneHit(...phoneXY(e)) : null;
    const th = sh && ["seam", "corner", "nick"].includes(sh.mode) ? null : textHit(e);
    if (th) { st.sel = null; if (streamOn()) renderSel(); textDown(e, th); return; }
    if (st.tsel) { selectText(null); st.suppressClick = true; return; }
    const sb = splitNow();
    if (sb) { splitDown(e, sb); return; }
    if (oneNow()) { oneDown(e); return; }
    if (fitNow()) { fitDown(e); return; }
    if (!streamOn()) return;
    const [x0, y0] = phoneXY(e);
    const hit = phoneHit(x0, y0);
    const before = st.sel;
    if (!hit) { st.sel = null; renderSel(); return; }
    if (hit.part) st.sel = hit.part.role;
    const picked = st.sel !== before;  // the first click only selects; a click on the selected picture plays/pauses
    renderSel();
    const ph = $("vxPhone");
    try { ph.setPointerCapture(e.pointerId); } catch (_) {}
    const sp = curSp(), lk = look(), cam = st.stream.cam;
    const p = hit.part;
    const start = { dst: p ? [...p.dst] : null, src: p ? [...p.src] : null, nick: sp.nick ? [sp.nick.x, sp.nick.y, sp.nick.w, sp.nick.h] : null,
      zoom: p ? (p.role === "cam" ? lk.cam_zoom : lk.game_zoom) : 1 };
    if (p) {
      const [sx, sy, sw, sh] = p.src;
      start.fx = cam ? (sx + sw / 2 - cam[0]) / cam[2] : 0.5;
      start.fy = cam ? (sy + sh * 0.45 - cam[1]) / cam[3] : 0.5;
      start.gx = sx + sw / 2; start.gy = sy + sh / 2;
    }
    st.gesture = { moved: false };
    // «Вебка + вся гра» keeps its windows apart from «Гра на весь екран»: the same moves, written into full_win
    const fullNow = sp.layout === "full" ? fullWinOf(sp) : null;
    const liveWin = (patch) => {
      if (!fullNow) return liveLook(patch);
      const names = { pip_w: "cam_w", pip_x: "cam_x", pip_y: "cam_y", game_w: "game_w", game_cx: "game_cx", game_cy: "game_cy" };
      const fw = { ...fullNow };
      for (const [k, v] of Object.entries(patch)) fw[names[k]] = v;
      liveLook({ full_win: fw });
    };
    const other = p && sp.parts.find((q) => q.role !== p.role);
    const otherDst = other ? other.dst : null;
    const move = (ev) => {
      const [x, y] = phoneXY(ev);
      const dx = x - x0, dy = y - y0;
      if (!st.gesture.moved && Math.hypot(dx, dy) < 12) return;
      st.gesture.moved = true;
      ph.style.cursor = hit.mode === "cam" || hit.mode === "game" ? "grabbing" : CURSOR[hit.mode];
      const [px, py, pw, phh] = start.dst || [0, 0, 1, 1];
      if (hit.mode === "nick") {
        const [nx, ny, nw, nh] = start.nick;
        const [sx, sy] = snapRect(clampN(nx + dx, 0, OW - nw), clampN(ny + dy, 0, OH - nh), nw, nh, null, ev.altKey);
        liveLook({ nick_x: sx / OW, nick_y: sy / OH });
      } else if (hit.mode === "seam") liveLook({ share: clampN(y / OH, 0.22, 0.6) });
      else if (hit.mode === "cam") {
        const [, , sw, sh] = start.src;
        liveLook({ cam_fx: clampN(start.fx - (dx / pw) * sw / cam[2], 0, 1), cam_fy: clampN(start.fy - (dy / phh) * sh / cam[3], 0, 1) });
      } else if (hit.mode === "game") {
        const [, , sw, sh] = start.src;
        liveLook({ game_x: clampN(start.gx - (dx / pw) * sw, 0, 1), game_y: clampN(start.gy - (dy / phh) * sh, 0, 1) });
      } else if (hit.mode === "gamemove") {
        const [wx, wy, ww, wh] = p.win;
        const [sx, sy] = snapRect(wx + dx, wy + dy, ww, wh, otherDst, ev.altKey);
        liveWin({ game_w: ww / OW, game_cx: (sx + ww / 2) / OW, game_cy: (sy + wh / 2) / OH });
      } else if (hit.mode === "corner" && p.role === "game" && fullNowOrPip(sp)) {
        // the game window grows or shrinks around the opposite corner of what is seen of it
        const [wx, wy, ww, wh] = p.win;
        const ax = hit.h.includes("e") ? px : px + pw, ay = hit.h.includes("s") ? py : py + phh;
        const k = clampN(Math.hypot(x - ax, y - ay) / Math.max(1, Math.hypot(x0 - ax, y0 - ay)), (0.2 * OW) / ww, (4 * OW) / ww);
        const nx = ax + (wx - ax) * k, ny = ay + (wy - ay) * k;
        liveWin({ game_w: (ww * k) / OW, game_cx: (nx + ww * k / 2) / OW, game_cy: (ny + wh * k / 2) / OH });
      } else if (hit.mode === "pipmove") {
        const [sx, sy] = snapRect(clampN(px + dx, 0, OW - pw), clampN(py + dy, 0, OH - phh), pw, phh, otherDst, ev.altKey);
        liveWin({ pip_x: sx / OW, pip_y: sy / OH });
      }
      else if (hit.mode === "corner" && p.role === "cam" && fullNowOrPip(sp)) {
        const b = (p.border || 0) * 2, east = hit.h.includes("e"), south = hit.h.includes("s");
        const ow = clampN(pw + (east ? dx : -dx), OW * 0.25 + b, OW);
        const oh = b + (ow - b) * (phh - b) / (pw - b);
        liveWin({ pip_w: (ow - b) / OW, pip_x: clampN(east ? px : px + pw - ow, 0, OW - ow) / OW, pip_y: clampN(south ? py : py + phh - oh, 0, OH - oh) / OH });
      } else if (hit.mode === "corner") {
        // a corner pulled away from the middle of the picture zooms in, towards it zooms out
        const cx = px + pw / 2, cy = py + phh / 2;
        const z = clampN(start.zoom * Math.hypot(x - cx, y - cy) / Math.max(1, Math.hypot(x0 - cx, y0 - cy)), 1, 3);
        liveLook({ [p.role === "cam" ? "cam_zoom" : "game_zoom"]: Math.round(z * 100) / 100 });
      }
    };
    const up = () => {
      ph.removeEventListener("pointermove", move);
      ph.removeEventListener("pointerup", up);
      ph.removeEventListener("pointercancel", up);
      ph.style.cursor = "";
      showGuides([], []);
      const moved = st.gesture && st.gesture.moved;
      st.gesture = null;
      if (moved || picked) st.suppressClick = true;
      if (moved) {
        const lk2 = st.live;
        st.live = null;
        if (lk2) commitLook(lk2);
      }
      renderSel();
    };
    ph.addEventListener("pointermove", move);
    ph.addEventListener("pointerup", up);
    ph.addEventListener("pointercancel", up);
  }

  // ─── Subtitles and the title on the phone: drag up-down, a corner = size (CapCut-like); the sliders follow ───
  // which → [element, its slider for the height, its slider for the size, the settings tab]
  const TEXT_EL = { cap: ["vxCap", "vxPos", "vxSize", "style"], hook: ["vxHook", "vxHookPos", "vxHookSize", "hook"] };
  function textRect(which) {
    const el = $(TEXT_EL[which][0]);
    if (el.hidden || !el.textContent.trim() || getComputedStyle(el).display === "none") return null;
    let r;
    if (which === "hook") r = el.querySelector("span").getBoundingClientRect();
    else { const rg = document.createRange(); rg.selectNodeContents(el); r = rg.getBoundingClientRect(); }
    return r.width && r.height ? r : null;
  }
  /** What is under the pointer: the title or the subtitles, and a corner of the selected one (= size). */
  function textHit(e) {
    for (const which of ["hook", "cap"]) {
      const r = textRect(which);
      if (!r) continue;
      const pad = 10;
      if (e.clientX < r.left - pad || e.clientX > r.right + pad || e.clientY < r.top - pad || e.clientY > r.bottom + pad) continue;
      const nearX = Math.min(Math.abs(e.clientX - r.left), Math.abs(e.clientX - r.right)) < 14;
      const nearY = Math.min(Math.abs(e.clientY - r.top), Math.abs(e.clientY - r.bottom)) < 14;
      return { which, rect: r, mode: st.tsel === which && nearX && nearY ? "size" : "move" };
    }
    return null;
  }
  function placeTSel() {
    const box = $("vxTSel");
    const r = st.tsel && !$("edVx").hidden ? textRect(st.tsel) : null;
    if (!r) { box.hidden = true; return; }
    const pr = $("vxPhone").getBoundingClientRect(), pad = 6;
    Object.assign(box.style, { left: `${r.left - pr.left - pad}px`, top: `${r.top - pr.top - pad}px`, width: `${r.width + 2 * pad}px`, height: `${r.height + 2 * pad}px` });
    box.hidden = false;
  }
  function selectText(which) {
    st.tsel = which;
    clearInterval(st.tselTimer);
    if (which) {
      const tab = document.querySelector(`#vxTabs button[data-t="${TEXT_EL[which][3]}"]`);
      if (tab && tab.getAttribute("aria-selected") !== "true") tab.click();
      st.tselTimer = setInterval(placeTSel, 200);  // the subtitle line changes while the clip plays
    }
    placeTSel();
  }
  function textDown(e, hit) {
    const [, posId, sizeId] = TEXT_EL[hit.which];
    selectText(hit.which);
    if (hit.which === "cap") syncPosMax();
    const ph = $("vxPhone"), pr = ph.getBoundingClientRect();
    const inp = $(hit.mode === "size" ? sizeId : posId);
    const v0 = Number(inp.value), cx = hit.rect.left + hit.rect.width / 2, d0 = Math.max(20, Math.abs(e.clientX - cx));
    const lo = Number(inp.min), hi = Number(inp.max);
    let moved = false;
    try { ph.setPointerCapture(e.pointerId); } catch (_) {}
    ph.style.cursor = hit.mode === "size" ? "nwse-resize" : "grabbing";
    const move = (ev) => {
      if (!moved && Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < 4) return;
      moved = true;
      const v = hit.mode === "size" ? Math.round((v0 * Math.abs(ev.clientX - cx)) / d0 / 5) * 5 : Math.round(v0 + ((ev.clientY - e.clientY) / pr.height) * 100);
      inp.value = Math.min(hi, Math.max(lo, v));
      inp.dispatchEvent(new Event("input"));
      placeTSel();
    };
    const up = () => {
      ph.removeEventListener("pointermove", move);
      ph.removeEventListener("pointerup", up);
      ph.removeEventListener("pointercancel", up);
      ph.style.cursor = "";
      st.suppressClick = true;  // a click on the text selects it, it doesn't play the clip
      if (moved) inp.dispatchEvent(new Event("change"));
    };
    ph.addEventListener("pointermove", move);
    ph.addEventListener("pointerup", up);
    ph.addEventListener("pointercancel", up);
  }

  function phoneHover(e) {
    if (st.gesture) return;
    const ph = $("vxPhone");
    const sh = streamOn() && e.buttons === 0 ? phoneHit(...phoneXY(e)) : null;
    const th = e.buttons === 0 && !(sh && ["seam", "corner", "nick"].includes(sh.mode)) ? textHit(e) : null;
    if (th) { ph.style.cursor = th.mode === "size" ? "nwse-resize" : "grab"; return; }
    if (e.buttons === 0 && fitNow()) { ph.style.cursor = fitCornerAt(e) ? "nwse-resize" : "grab"; return; }
    if (e.buttons === 0 && (splitNow() || oneNow())) { ph.style.cursor = "grab"; return; }
    const hit = streamOn() && e.buttons === 0 ? phoneHit(...phoneXY(e)) : null;
    let c = hit ? CURSOR[hit.mode] : "";
    if (hit && hit.mode === "corner") c = hit.h === "nw" || hit.h === "se" ? "nwse-resize" : "nesw-resize";
    if (hit && (hit.mode === "cam" || hit.mode === "game" || hit.mode === "gamemove") && hit.part.role !== st.sel) c = "pointer";
    ph.style.cursor = c;
  }

  /** Mouse wheel over the webcam or the game: zoom (kept 0.5 s after the last notch). */
  function phoneWheel(e) {
    const sb = splitNow();
    if (sb) { e.preventDefault(); splitWheel(e, sb); return; }
    if (oneNow()) { e.preventDefault(); oneWheel(e); return; }
    if (fitNow()) { e.preventDefault(); fitWheel(e); return; }
    if (!streamOn()) return;
    const hit = phoneHit(...phoneXY(e));
    if (!hit || !hit.part) return;
    e.preventDefault();
    st.sel = hit.part.role;
    const key = hit.part.role === "cam" ? "cam_zoom" : "game_zoom";
    const lk = look();
    liveLook({ [key]: clampN(Math.round((lk[key] + (e.deltaY < 0 ? 0.1 : -0.1)) * 100) / 100, 1, 3) });
    clearTimeout(st.wheelTimer);
    st.wheelTimer = setTimeout(() => { const l = st.live; st.live = null; if (l) commitLook(l); }, 500);
  }

  function loop() {
    st.raf = 0;
    if ($("edVx").hidden || $("editor").hidden) return;
    if (st.view === "frame") drawSource(); else { draw(); if (st.sec) drawSec(); }
    st.raf = requestAnimationFrame(loop);
  }
  function startLoop() { if (!st.raf) st.raf = requestAnimationFrame(loop); }

  // ─── Rendering & downloads ─────────────────────────────────────────────────
  async function renderAndDownload(btn, subs) {
    if (btn.classList.contains("busy")) return;
    const c = ctx.clip();
    const label = btn.innerHTML;
    btn.classList.add("busy");
    const t0 = Date.now();
    const tick = () => { btn.innerHTML = `⏳ Збираю відео… ${Math.round((Date.now() - t0) / 1000)} с`; };
    tick();
    if (!subs) ctx.toast("Збираю чисте 9:16, це може тривати хвилину…"); // the button sits in a closed menu: say it somewhere visible
    const h = setInterval(tick, 1000);
    try {
      if (!Object.keys(c.vertical_opts || {}).length) save();  // a clip nobody touched: render what the phone shows
      await flush();
      // a long story in «2 частини» gives two files
      const parts = c.kind === "story" && c.story_view === "parts" ? [1, 2] : [0];
      for (const p of parts) {
        const q = `subs=${subs}${p ? `&part=${p}` : ""}`;
        if (p) btn.innerHTML = `⏳ Частина ${p} з 2…`;
        await ctx.api(`/api/projects/${ctx.pid()}/clips/${c.clip_index}/vertical?${q}`, { method: "POST" });
        ctx.download(`/api/projects/${ctx.pid()}/clips/${c.clip_index}/vertical?${q}`);
      }
      ctx.toast(parts.length > 1 ? "Готово, скачую обидві частини" : "Готово, скачую");
    } catch (e) {
      ctx.toast("Не вдалося зібрати відео: " + e.message, true);
    } finally {
      clearInterval(h);
      btn.classList.remove("busy");
      btn.innerHTML = label;
    }
  }

  async function startZip() {
    const btn = $("vxZip");
    if (st.zipJob) return;
    try {
      await flush();
      const job = await ctx.api(`/api/projects/${ctx.pid()}/export-vertical-zip`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ subs: true }),
      });
      st.zipJob = job.id;
      btn.classList.add("busy");
      $("vxProg").hidden = false;
      pollZip();
    } catch (e) {
      ctx.toast(e.message, true);
    }
  }

  async function pollZip() {
    const id = st.zipJob;
    if (!id) return;
    try {
      const j = await ctx.api(`/api/vertical-jobs/${id}`);
      $("vxProgBar").style.width = `${Math.round((j.done / Math.max(1, j.total)) * 100)}%`;
      $("vxZipInfo").textContent = `${j.done} з ${j.total}`;
      if (j.status === "running") { setTimeout(pollZip, 1500); return; }
      if (j.status === "completed") { ctx.download(`/api/vertical-jobs/${id}/file`); ctx.toast("Архів готовий"); }
      else ctx.toast("Архів не вдалося зібрати: " + (j.error || ""), true);
    } catch (e) {
      ctx.toast(e.message, true);
    }
    st.zipJob = null;
    $("vxZip").classList.remove("busy");
    setTimeout(() => { $("vxProg").hidden = true; $("vxProgBar").style.width = "0"; $("vxZipInfo").textContent = ""; }, 1500);
  }

  // ─── Title ideas: three hooks from the AI, the author's pick teaches it ──────
  const ideaKey = (c) => `${ctx.pid()}:${c.clip_index}`;
  function renderIdeas() {
    const c = ctx && ctx.clip();
    if (!c) return;
    const list = Array.isArray(c.title_variants) ? c.title_variants : [];
    const cur = (st.opts && st.opts.hook && (st.opts.hook_text || c.title)) || "";
    $("vxIdeaList").innerHTML = list.map((v, i) => {
      const on = cur.trim() === v.text.trim();
      return `<button type="button" role="radio" class="vx-idea" data-i="${i}" aria-checked="${on}">` +
        `<span class="vx-idea-t">${escapeText(v.text)}${v.uk ? `<small class="vx-idea-u">${escapeText(v.uk)}</small>` : ""}</span><span class="vx-idea-k">${escapeText(v.kind)}</span></button>`;
    }).join("");
    $("vxIdeaMore").textContent = list.length ? "↻ Ще 3 варіанти" : "Запропонувати 3 заголовки";
    $("vxIdeaMore").disabled = st.ideasBusy === ideaKey(c);
  }
  async function fetchIdeas() {
    const c = ctx.clip();
    if (!c || st.ideasBusy) return;
    const key = ideaKey(c);
    st.ideasBusy = key;
    st.ideasAsked.add(key);
    $("vxIdeaNote").textContent = "ШІ придумує заголовки…";
    renderIdeas();
    try {
      const r = await ctx.api(`/api/projects/${ctx.pid()}/clips/${c.clip_index}/title-ideas`, { method: "POST" });
      c.title_variants = r.variants;
      $("vxIdeaNote").textContent = r.taste ? `ШІ враховує твої вибори: ${r.taste}` : "";
    } catch (e) {
      $("vxIdeaNote").textContent = e.message;
    } finally {
      st.ideasBusy = null;
      if (ctx.clip() === c) renderIdeas();
    }
  }
  function rememberTitle(kind, text) {
    const c = ctx.clip();
    if (!c || !text) return;
    ctx.api(`/api/projects/${ctx.pid()}/clips/${c.clip_index}/title-choice`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind, text }),
    }).catch(() => {}); // learning is a bonus: a failed save must not bother the author
  }
  function pickIdea(i) {
    const v = (ctx.clip().title_variants || [])[i];
    if (!v) return;
    st.opts.hook = true;
    setOpt("hook_text", v.text);
    rememberTitle(v.kind, v.text);
  }
  /** The «Заголовок» tab was opened: ask the AI once per clip if it has no ideas yet. */
  function onHookPane() {
    const c = ctx && ctx.clip();
    if (!c || $("edVx").hidden) return;
    renderIdeas();
    if (!(c.title_variants || []).length && !st.ideasAsked.has(ideaKey(c))) fetchIdeas();
  }
  const hookPaneOpen = () => { const p = document.querySelector('#edVx .vx-pane[data-t="hook"]'); return p && !p.hidden; };

  // ─── Named templates («Подкаст», «Стрім») ───────────────────────────────────
  // a template never carries the framing (Авто / Весь кадр / Стрім): it is offered only for clips in the same family
  const frameGroup = (f) => (f === "stream" ? "stream" : f === "blur" || f === "center" ? "blur" : "auto");
  const tplMode = (t) => { const o = (t && t.opts) || {}; return ["auto", "blur", "stream"].includes(o.mode) ? o.mode : "frame" in o ? frameGroup(o.frame) : "stream"; };
  /** Framing family of a clip: its saved one, else the video's stream choice (same fallback as optsFor). */
  const clipMode = (c) => {
    const own = c.vertical_opts || {};
    if (own.frame) return frameGroup(own.frame);
    if (Object.keys(own).length) return "auto";
    if (streamVideos().includes(ctx.pid())) return "stream";
    return ctx.framing && ["auto", "blur", "stream"].includes(ctx.framing()) ? frameGroup(ctx.framing()) : "auto";
  };
  const curMode = () => frameGroup(st.opts && st.opts.frame);
  const tplFor = (mode) => st.templates.filter((t) => tplMode(t) === mode);
  const tplLook = (o, t) => JSON.stringify(TEMPLATE_FIELDS.filter((k) => k !== "frame" && (k !== "fx" || !t || t.fx))
    .map((k) => (k === "fx" ? { ...fxOf(o), plate: null } : o && o[k] !== undefined ? o[k] : null)));
  const NORM = (o) => ({ preset: null, hook_preset: null, hook_caps: null, hook_ital: false, hook_under: false, hook_light: false, caps: null, ital: false, under: false, light: false, preset: null, hook_preset: null, hook_caps: null, hook_ital: false, hook_under: false, hook_light: false, pos: null, color: null, text: null, stroke: null, hook_stroke: null, hook_pos: null, ...o });
  const tplMatch = (o) => (tplFor(frameGroup(o && o.frame)).find((t) => tplLook(NORM(t.opts), t.opts) === tplLook(NORM(o), t.opts)) || {}).name || "";
  const tplOptions = (sel, empty, mode) => (empty ? `<option value="">${empty}</option>` : "") +
    (mode ? tplFor(mode) : st.templates).map((t) => `<option value="${escapeText(t.name)}"${t.name === sel ? " selected" : ""}>${escapeText(t.name)}</option>`).join("");

  async function loadTemplates() {
    try { st.templates = (await ctx.api("/api/vertical-templates")).templates || []; } catch (_) { st.templates = []; }
    renderTemplates();
  }
  function renderTemplates() {
    if (!st.opts) return;
    const cur = tplMatch(st.opts);
    $("vxTplCur").textContent = cur;
    const keepSel = $("vxLTpl").value;
    const mine = tplFor(curMode());
    $("vxLTpl").innerHTML = tplOptions(keepSel || (mine[0] || {}).name, mine.length ? "" : "— немає шаблонів для цього режиму —", curMode());
    $("vxLApply").disabled = !mine.length;
  }
  /** Puts a template on clips (the server keeps each clip's word edits and title text) and refreshes them here. */
  async function applyTemplate(name, indexes) {
    tplPreviewEnd();
    await flush();
    const tpl = st.templates.find((t) => t.name === name);
    // only clips in the template's own framing family; the framing itself is never changed
    let mine = indexes.length ? ctx.clips().filter((c) => indexes.includes(c.clip_index)) : kept();
    if (tpl) mine = mine.filter((c) => (ctx.clip() && c.clip_index === ctx.clip().clip_index ? curMode() : clipMode(c)) === tplMode(tpl));
    if (!mine.length) throw new Error("Цей шаблон для іншого режиму кадру («Авто», «Весь кадр» чи «Стрім»).");
    const frames = {};
    mine.forEach((c) => { frames[c.clip_index] = ctx.clip() && c.clip_index === ctx.clip().clip_index && st.opts ? st.opts.frame : (c.vertical_opts || {}).frame || (clipMode(c) === "stream" ? "stream" : clipMode(c) === "blur" ? "blur" : "auto"); });
    const r = await ctx.api(`/api/projects/${ctx.pid()}/apply-template`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, clips: mine.map((c) => c.clip_index), frames }),
    });
    const byIdx = new Map(r.clips.filter(Boolean).map((c) => [c.clip_index, c]));
    ctx.clips().forEach((c) => { const u = byIdx.get(c.clip_index); if (u) c.vertical_opts = u.vertical_opts; });
    const cur = ctx.clip();
    if (cur && byIdx.has(cur.clip_index)) { onClip(); writeTemplate(st.opts); }
    return byIdx.size;
  }
  async function saveTemplate() {
    let name = $("vxTplName").value.trim();
    if (!name) { // no name typed: a readable one from the look itself, never a clash
      const base = [styleOf(st.opts.style).name, st.opts.frame === "auto" ? "Авто" : st.opts.frame === "stream" ? "Стрім" : ""].filter(Boolean).join(" · ").slice(0, 34);
      name = base; for (let i = 2; st.templates.some((t) => t.name === name); i++) name = `${base} ${i}`;
    }
    try {
      const exists = st.templates.some((t) => t.name === name);
      await flush();
      st.templates = (await ctx.api("/api/vertical-templates", {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, opts: st.opts }),
      })).templates;
      renderTemplates();
      saveFormOpen(false);
      renderTplMine();
      ctx.toast(exists ? `Шаблон «${name}» оновлено` : `Шаблон «${name}» збережено`);
    } catch (e) { ctx.toast(e.message, true); }
  }

  async function deleteTemplate(name) {
    if (!name) return;
    if (!(await askConfirm(`Видалити шаблон «${name}»? Кліпи, де він застосований, не зміняться.`, { ok: "Видалити", danger: true }))) return;
    try {
      st.templates = (await ctx.api(`/api/vertical-templates/${encodeURIComponent(name)}`, { method: "DELETE" })).templates;
      renderTemplates();
      ctx.toast(`Шаблон «${name}» видалено. Кліпи не змінились.`);
    } catch (e) { ctx.toast(e.message, true); }
  }
  /** Small look of a template: the sample word in its font and colour. */
  /** Thumbnail of a template: its caption style on a still of the clip (also used in Налаштування → Шаблони). */
  function tplPrev(t) {
    const o = t.opts || {};
    const font = FONTS.find((f) => f[0] === o.font);
    const col = typeof o.color === "string" && /^#[0-9a-f]{3,8}$/i.test(o.color) ? `color:${o.color};` : "";
    const ff = font ? `font-family:'VXF ${font[0]}',sans-serif;` : "";
    const sid = STYLES.some((s) => s.id === o.style) ? o.style : "hl";
    // the thumbnail is the template's own caption style (same tiles as in «Стиль»), in its colour and font
    const inner = ff ? TILE[sid].replace(/<i>/g, `<i style="${ff}">`) : TILE[sid];
    return `<span class="vx-tprev"><span class="vx-tile vx-t-${sid}" style="${ff}${col ? `--tc:${o.color};` : ""}">${inner}</span></span>`;
  }
  function tplCard(t, cur) {
    const n = escapeText(t.name), o = t.opts || {}, on = t.name === cur;
    const font = FONTS.find((f) => f[0] === o.font);
    const sid = STYLES.some((s) => s.id === o.style) ? o.style : "hl";
    const chips = [o.style ? styleOf(sid).name : "", { auto: "Авто", blur: "Весь кадр", stream: "Стрім" }[tplMode(t)], font ? font[1] : "", (o.fx || {}).mirror === false ? "" : "дзеркало"].filter(Boolean);
    return `<div class="vx-tcard${on ? " on" : ""}"><button type="button" class="vx-tpick" data-use="${n}" aria-pressed="${on}" title="Застосувати до цього кліпу">` +
      `${tplPrev(t)}<b>${n}${on ? " ✓" : ""}</b>` +
      `<span class="vx-tchips">${chips.map((c) => `<span class="vx-tchip">${escapeText(c)}</span>`).join("")}</span></button>` +
      `<button type="button" class="vx-tdel" data-del="${n}" aria-label="Видалити шаблон «${n}»" title="Видалити">✕</button></div>`;
  }
  function renderTplMine() {
    tplPreviewEnd();
    const cur = st.opts ? tplMatch(st.opts) : "";
    const mode = curMode(), mine = tplFor(mode), other = st.templates.length - mine.length;
    const modeName = { auto: "Авто", blur: "Весь кадр", stream: "Стрім" }[mode];
    $("vxTmMine").innerHTML = mine.length ? mine.map((t) => tplCard(t, cur)).join("") : `<p class="vx-lead">Для режиму «${modeName}» шаблонів ще немає. Налаштуй кліп і збережи вигляд.</p>`;
    $("vxTplCount").textContent = `${mine.length} для «${modeName}»` + (other ? ` · ще ${other} для інших режимів` : "");
    tplPvName();
    const all = $("vxTmAll");
    all.disabled = !cur;
    all.textContent = cur ? `Застосувати «${cur}» до всіх кліпів` : "Застосувати цей шаблон до всіх кліпів";
    all.title = cur ? "Усі кліпи «В роботі» отримають цей вигляд" : "Спершу застосуй шаблон до цього кліпу";
  }
  const saveFormOpen = (open) => {
    $("vxTplNew").hidden = open; $("vxTplForm").hidden = !open;
    if (open) $("vxTplName").focus(); else $("vxTplName").value = "";
  };
  // «Шаблони» window: the real phone moves into it while it is open, so hovering a card shows the look on the real clip
  function openTplModal() {
    renderTplMine();
    st.tmFocus = document.activeElement;
    // a still of the clip as the background of every thumbnail (cheap: one copy of what the phone shows now)
    try {
      const still = $("vxCanvas").toDataURL("image/jpeg", 0.6);
      document.documentElement.style.setProperty("--still", `url(${still})`);
      try { localStorage.setItem("studio-tpl-still", still); } catch (_) { /* no storage */ } // the settings list reuses it
    } catch (_) { document.documentElement.style.removeProperty("--still"); }
    const ph = $("vxPhone");
    st.phHome = document.createComment("vxPhone");
    ph.parentNode.insertBefore(st.phHome, ph);
    $("vxTplScreen").appendChild(ph);
    $("vxTplModal").hidden = false;
    tplPvName();
    $("vxTmClose").focus();
  }
  function closeTplModal() {
    const m = $("vxTplModal");
    if (m.hidden) return;
    tplPreviewEnd();
    saveFormOpen(false);
    m.hidden = true;
    if (st.phHome && st.phHome.parentNode) { st.phHome.parentNode.insertBefore($("vxPhone"), st.phHome); st.phHome.remove(); }
    st.phHome = null;
    startLoop();
    if (st.tmFocus && st.tmFocus.focus) st.tmFocus.focus();
  }
  const tplPvName = (n) => { $("vxTplPvName").textContent = n || tplMatch(st.opts || {}) || "Поточний вигляд"; };
  /** Hover on a template: show its look on the phone without saving anything (frame and effects stay as they are). */
  function tplPreview(name) {
    const t = st.templates.find((x) => x.name === name);
    if (!t || !st.opts) return;
    if (!st.pv) st.pv = st.opts;
    const o = { ...st.pv };
    TEMPLATE_FIELDS.forEach((k) => { if (k !== "frame" && k !== "fx" && t.opts && k in t.opts) o[k] = t.opts[k]; });
    st.opts = o;
    paintPhoneLook(o, ...lookPos(o));
    tplPvName(name);
    startLoop();
  }
  function tplPreviewEnd() {
    if (!st.pv) return;
    st.opts = st.pv; st.pv = null;
    paintPhoneLook(st.opts, ...lookPos(st.opts));
    tplPvName();
    startLoop();
  }

  // ─── «Усі разом»: every clip «В роботі» as a row ───────────────────────────
  const kept = () => ctx.clips().filter((c) => c.review_status === "keep").sort((a, b) => (b.rank_score ?? 0) - (a.rank_score ?? 0));
  const isList = () => !$("vxList").hidden;
  function setListView(list, remember = true) {
    $("vxList").hidden = !list;
    $("edVx").classList.toggle("is-list", list);
    $("vxToOne").setAttribute("aria-pressed", String(!list));
    $("vxToList").setAttribute("aria-pressed", String(list));
    $("vxViewHint").textContent = list ? "Клік по кліпу відкриває його «По одному»." : "Налаштовуєш кліп за кліпом. «Усі разом»: таблиця всіх кліпів.";
    if (remember) { try { localStorage.setItem("studio-vx-view", list ? "all" : "one"); } catch (_) {} }
    if (list) { flush(); refreshList(); } else { clearTimeout(st.listTimer); onShow(); }
  }
  async function refreshList() {
    clearTimeout(st.listTimer);
    if (!isList() || $("edVx").hidden) return;
    try {
      const r = await ctx.api(`/api/projects/${ctx.pid()}/vertical-status`);
      st.status = new Map(r.clips.map((x) => [x.clip_index, x]));
      st.batch = r.job;
    } catch (e) { ctx.toast(e.message, true); }
    renderList();
    if (st.batch && st.batch.status === "running") st.listTimer = setTimeout(refreshList, 1500);
  }
  /** «1 кліп», «3 кліпи», «7 кліпів» */
  const undoneWord = (n) => (n % 10 === 1 && n % 100 !== 11 ? "кліп"
    : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? "кліпи" : "кліпів");
  function renderList() {
    const rows = kept();
    const ready = rows.filter((c) => (st.status.get(c.clip_index) || {}).ready);
    const todo = rows.length - ready.length;
    const job = st.batch && st.batch.status === "running" ? st.batch : null;
    $("vxLSum").innerHTML = `В роботі: <b>${rows.length}</b> · готово ${ready.length}`;
    $("vxLMake").disabled = !!job || !todo;
    $("vxLMake").textContent = job ? `Роблю ${Math.min(job.done + 1, job.total)} з ${job.total}…` : todo ? `Зробити ${todo} ${undoneWord(todo)}` : "Усі зроблені";
    $("vxLZip").disabled = !ready.length || !!st.listZip;
    $("vxLProg").hidden = !job;
    if (job) $("vxLProgBar").style.width = `${Math.round((job.done / Math.max(1, job.total)) * 100)}%`;
    const fmt = (sec) => `${Math.floor(sec / 60)}:${String(Math.round(sec % 60)).padStart(2, "0")}`;
    $("vxLRows").innerHTML = rows.map((c) => {
      const s = st.status.get(c.clip_index) || {};
      const o = c.vertical_opts || {};
      const hook = o.hook ? (o.hook_text || c.title) : "";
      const ideas = (c.title_variants || []).length;
      let state;
      if (s.ready) state = `<span class="vx-lok">✓ Готово</span><button type="button" class="ed-btn sm" data-dl="${c.clip_index}" aria-label="Скачати №${c.num}">⬇</button>`;
      else if (job && job.current_index === c.clip_index) state = `<span class="vx-lbusy">Роблю…</span>`;
      else if (job && !(job.ready || []).includes(c.clip_index)) state = `<span class="vx-lmuted">У черзі</span>`;
      else state = `<span class="vx-lmuted">Не зроблено</span>`;
      return `<div class="vx-lrow" role="row" data-i="${c.clip_index}">` +
        `<span role="cell"><img class="vx-lthumb" alt="" loading="lazy" src="/api/projects/${ctx.pid()}/clips/${c.clip_index}/thumbnail"></span>` +
        `<span role="cell"><button type="button" class="vx-lname" data-open="${c.clip_index}">№${c.num} ${escapeText(c.title || "")}<small>з ${fmt(c.start_sec)}</small></button></span>` +
        `<span role="cell" class="vx-lmuted">${fmt(c.end_sec - c.start_sec)}</span>` +
        `<span role="cell" class="vx-lhook">${hook ? escapeText(hook) : `<button type="button" data-hook="${c.clip_index}">${ideas ? "обрати з 3" : "обрати заголовок"}</button>`}</span>` +
        `<span role="cell"><select data-tpl="${c.clip_index}" aria-label="Шаблон для №${c.num}">${tplOptions(s.template || "", "— свій —", clipMode(c))}</select></span>` +
        `<span role="cell" class="vx-lstate">${state}</span></div>`;
    }).join("");
  }
  async function makeAll() {
    try {
      await flush();
      st.batch = await ctx.api(`/api/projects/${ctx.pid()}/render-vertical`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ clips: [] }),
      });
      renderList();
      st.listTimer = setTimeout(refreshList, 800);
    } catch (e) { ctx.toast(e.message, true); }
  }
  async function listZip() {
    const ready = kept().filter((c) => (st.status.get(c.clip_index) || {}).ready).map((c) => c.clip_index);
    if (!ready.length || st.listZip) return;
    try {
      const job = await ctx.api(`/api/projects/${ctx.pid()}/export-vertical-zip`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ subs: true, clips: ready }),
      });
      st.listZip = job.id;
      renderList();
      for (;;) {
        const j = await ctx.api(`/api/vertical-jobs/${job.id}`);
        if (j.status === "completed") { ctx.download(`/api/vertical-jobs/${job.id}/file`); ctx.toast("Архів готовий"); break; }
        if (j.status !== "running") { ctx.toast("Архів не вдалося зібрати: " + (j.error || ""), true); break; }
        await new Promise((res) => setTimeout(res, 1000));
      }
    } catch (e) { ctx.toast(e.message, true); }
    st.listZip = null;
    renderList();
  }
  function openFromList(idx, tab) {
    setListView(false);
    ctx.openClip(idx);
    if (tab) { const b = document.querySelector(`#vxTabs button[data-t="${tab}"]`); if (b) b.click(); }
  }

  // ─── Public ────────────────────────────────────────────────────────────────
  /** Called when the selected clip changes or its bounds change. */
  function onClip() {
    const c = ctx && ctx.clip();
    if (!c) return;
    flush();
    st.opts = optsFor(c);
    { const net = window.VxSafe && window.VxSafe.get(); if ((st.opts.safe || null) !== net) { st.opts.safe = net; save(); } }  // the remembered safe zone (or «Вимк») applies to every clip you open
    st.plan = null;
    st.planKey = "";
    st.words = [];
    st.selWord = null;
    st.secCuts = [];
    st.secSel = null;
    if (st.sec) secOpen(false);
    if (st.streamPid !== ctx.pid()) { st.stream = null; st.streamPid = ""; }
    st.live = null;
    uhReset();
    autoStream();
    $("vxWedit").hidden = true;
    renderControls();
    renderNote();
    renderWordChips();
    $("vxIdeaNote").textContent = "";
    if (!$("edVx").hidden) { loadPlan(); startLoop(); }
    if (hookPaneOpen()) onHookPane();
  }

  function onShow() {
    if ($("edVx").hidden || !ctx.clip()) return;
    if (!st.viewRestored) {
      st.viewRestored = true;
      let v = "one";
      try { v = localStorage.getItem("studio-vx-view") || "one"; } catch (_) {}
      if (v === "all") { setListView(true, false); return; }
    }
    if (isList()) { refreshList(); return; }
    if (!st.opts) onClip();
    autoStream();
    loadPlan();
    startLoop();
    if (hookPaneOpen()) onHookPane();
  }

  /** Preview speed 1× / 2× / 3× next to the play button (same preview-only setting as step 1: shares the video and the saved choice). */
  function wireSpeed() {
    const row = $("vxTc").parentElement;
    const box = document.createElement("div");
    box.className = "ed-speed";
    box.id = "vxSpeed";
    box.style.marginLeft = "auto";
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", "Швидкість перегляду");
    [[1, "Звичайна швидкість"], [2, "Дивитися вдвічі швидше"], [3, "Дивитися втричі швидше"]].forEach(([r, title]) => {
      const b = document.createElement("button");
      b.type = "button"; b.dataset.r = String(r); b.title = title; b.textContent = `${r}×`;
      b.setAttribute("aria-pressed", String(r === 1));
      box.appendChild(b);
    });
    row.appendChild(box);
    const sync = () => {
      const cur = ctx.video().playbackRate;
      box.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.r) === cur)));
    };
    box.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      const r = Number(b.dataset.r);
      const v = ctx.video();
      v.defaultPlaybackRate = r; // another clip keeps it
      v.playbackRate = r;
      try { localStorage.setItem("studio-speed", String(r)); } catch (_) { /* private window */ }
    });
    ctx.video().addEventListener("ratechange", sync);
    sync();
  }

  // the settings panel's width: drag the handle on its left edge, double-click to reset, remembered
  function wireSideResize() {
    const h = $("vxResize"), studio = h && h.parentElement;
    if (!h || !studio) return;
    const KEY = "studio-vx-side", MIN = 360;
    const maxW = () => Math.max(MIN, Math.min(820, Math.round(studio.clientWidth * 0.6)));
    const apply = (w) => {
      if (w == null) studio.style.removeProperty("--vx-side");
      else studio.style.setProperty("--vx-side", Math.max(MIN, Math.min(maxW(), Math.round(w))) + "px");
    };
    const save = () => { try { const v = studio.style.getPropertyValue("--vx-side"); v ? localStorage.setItem(KEY, parseInt(v, 10)) : localStorage.removeItem(KEY); } catch (_) {} };
    try { const w = parseInt(localStorage.getItem(KEY), 10); if (w) apply(w); } catch (_) {}
    // until the first drag, the grip pulses a few times so it is clear it can be taken
    try { if (!localStorage.getItem("studio-vx-side-seen")) h.classList.add("hint"); } catch (_) {}
    const seen = () => { h.classList.remove("hint"); try { localStorage.setItem("studio-vx-side-seen", "1"); } catch (_) {} };
    h.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      h.setPointerCapture(e.pointerId);
      h.classList.add("drag");
      seen();
    });
    h.addEventListener("pointermove", (e) => {
      if (!h.classList.contains("drag")) return;
      apply(studio.getBoundingClientRect().right - e.clientX);
    });
    const end = () => { if (h.classList.contains("drag")) { h.classList.remove("drag"); save(); } };
    h.addEventListener("pointerup", end);
    h.addEventListener("pointercancel", end);
    h.addEventListener("dblclick", () => { apply(null); save(); });
    h.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      apply(h.parentElement.querySelector(".vx-tp").getBoundingClientRect().width + (e.key === "ArrowLeft" ? 24 : -24));
      save();
    });
    window.addEventListener("resize", () => { const v = parseInt(studio.style.getPropertyValue("--vx-side"), 10); if (v) apply(v); });
  }

  function attach(context) {
    ctx = context;
    wireSideResize();
    // the nick is measured with the same fonts the render uses: load them before the first measure
    if (document.fonts && document.fonts.load) {
      Promise.all(Object.values(NICK_STYLES).map(([wt, font, size]) => document.fonts.load(`${wt} ${size}px "${font}"`).catch(() => null)))
        .then(() => { st.spMemo = null; st.fontsReady = true; });
    }
    wireFont("vxFont");
    wireFont("vxHookFont");
    wireSpeed();
    $("vxStyle").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setOpt("style", b.dataset.v); });
    $("vxFrame").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setOpt("frame", b.dataset.v); });
    $("vxFocusPick").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setFocus(b.dataset.v); });
    $("vxTl").addEventListener("click", (e) => {
      const r = $("vxTl").getBoundingClientRect(), c = ctx.clip();
      ctx.video().currentTime = c.start_sec + Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * (c.end_sec - c.start_sec);
    });
    $("vxHalvesReset").addEventListener("click", resetHalves);
    const helpPop = (on) => { $("vxHelpPop").hidden = !on; $("vxHelpBtn").setAttribute("aria-expanded", String(on)); };
    $("vxHelpBtn").addEventListener("click", (e) => { e.stopPropagation(); helpPop($("vxHelpPop").hidden); });
    document.addEventListener("click", (e) => { if (!$("vxHelpPop").hidden && !e.target.closest("#vxHelpPop")) helpPop(false); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("vxHelpPop").hidden) { helpPop(false); $("vxHelpBtn").focus(); } });
    $("vxBgMode").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.v === "image" && !bgOf().image) $("vxBgFile").click();
      setBg({ mode: b.dataset.v });
    });
    $("vxBgSw").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (b) setBg(b.dataset.c2 ? { c1: b.dataset.c1, c2: b.dataset.c2 } : { c1: b.dataset.c1 });
    });
    $("vxBgDim").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setBg({ dim: Number(b.dataset.v) }); });
    $("vxFitZoom").addEventListener("input", (e) => { const f = fitOf(); setFit([f[0], f[1], Number(e.target.value) / 100], true); });
    $("vxFitBoxReset").addEventListener("pointerdown", (e) => e.stopPropagation());
    $("vxFitBoxReset").addEventListener("click", () => { delete st.opts.fit; renderFit(); save(); });
    $("vxFitReset").addEventListener("click", () => { delete st.opts.fit; renderFit(); save(); });
    $("vxBgUp").addEventListener("click", () => $("vxBgFile").click());
    $("vxBgDel").addEventListener("click", async () => {
      if (!(await askConfirm("Прибрати свою картинку з фону цього кліпу? Фоном знову стане розмите відео.", { ok: "Прибрати", danger: true }))) return;
      const { image, ...rest } = bgOf();
      st.opts.bg = { ...rest, mode: "blur" };
      setBg({ mode: "blur" });
    });
    $("vxBgFile").addEventListener("change", (e) => { uploadBg(e.target.files[0]); e.target.value = ""; });
    $("vxFocusList").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-i]");
      if (b) setFocusList((st.opts.focus || []).filter((_, i) => i !== +b.dataset.i));
    });
    $("vxLay").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) commitLook({ layout: b.dataset.v }); });
    $("vxCamRound").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) commitLook({ round: b.dataset.v === "1" }); });
    $("vxCamFrame").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) commitLook({ frame: b.dataset.v }); });
    $("vxCamDiv").addEventListener("change", (e) => commitLook({ divider: e.target.checked }));
    $("vxNick").addEventListener("input", (e) => liveLook({ nick: e.target.value }));
    $("vxNick").addEventListener("change", (e) => commitLook({ nick: e.target.value }));
    $("vxSmOk").addEventListener("click", closeModal);
    $("vxSmNo").addEventListener("click", modalNotStream);
    $("vxSmFix").addEventListener("click", () => { closeModal(); document.querySelector("#vxTabs button[data-t='frame']")?.click(); setView("frame"); });
    $("vxSmSkip").addEventListener("click", () => { st.modalSkipped = true; closeModal(); });
    $("vxStreamModal").addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Escape") { e.preventDefault(); if ($("vxStreamModal").dataset.mode === "checking") st.modalSkipped = true; closeModal(); }
    });
    $("vxNickStyle").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) commitLook({ nick_style: b.dataset.v }); });
    $("vxSelReset").addEventListener("click", (e) => { e.stopPropagation(); resetSel(); });
    $("vxSelReset").addEventListener("pointerdown", (e) => e.stopPropagation());
    $("vxNick").addEventListener("keydown", (e) => { if (e.key === "Enter") e.target.blur(); e.stopPropagation(); });
    $("vxLookOwn").addEventListener("change", (e) => setOwnLook(e.target.checked));
    $("vxUndo").addEventListener("click", () => undoLook(true));
    $("vxRedo").addEventListener("click", () => undoLook(false));
    document.addEventListener("keydown", (e) => {
      // Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y everywhere in the vertical editor (by key position, so it works with the Ukrainian layout too);
      // inside a text field the browser's own text undo stays
      if (!(e.ctrlKey || e.metaKey) || e.altKey || $("edVx").hidden || $("editor").hidden) return;
      if (e.code !== "KeyZ" && e.code !== "KeyY") return;
      const t = e.target;
      if (t.isContentEditable || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || (t.tagName === "INPUT" && !/^(range|checkbox|radio|color|button)$/.test(t.type))) return;
      const redo = e.code === "KeyY" || e.shiftKey;
      if (uhGo(!redo)) { e.preventDefault(); e.stopImmediatePropagation(); }
    }, true);
    // «Скинути до початкового»: everything the user tuned on top of the chosen style goes back to how the style looks by default
    const RESET_KEYS = {
      sub: { font: null, caps: null, ital: false, under: false, light: false, preset: null, color: null, text: null, plate_bg: null, round: false, stroke: null, size: 1, pos: null },
      hook: { hook_font: null, hook_caps: null, hook_ital: false, hook_under: false, hook_light: false, hook_preset: null, hook_color: null, hook_fg: null, hook_plate: null,
        hook_lh: null, hook_round: false, hook_stroke: null, hook_size: 1, hook_pos: null, hook_style: "white" },
    };
    for (const [id, kind] of [["vxSubReset", "sub"], ["vxHookReset", "hook"]]) {
      $(id).addEventListener("click", () => {
        for (const [k, v] of Object.entries(RESET_KEYS[kind])) { if (v === null) delete st.opts[k]; else st.opts[k] = v; }
        if (kind === "sub") st.opts.pos = null;
        st.capKey = "";
        renderControls(); renderNote(); writeTemplate(st.opts); save();
      });
    }
    $("vxLookReset").addEventListener("click", () => {
      const d = {};
      SIZE_KEYS.forEach((k) => { d[k] = LOOK_DEFAULT[k]; });
      commitLook(d);
    });
    $("vxPhone").addEventListener("pointerdown", phoneDown);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && st.tsel) selectText(null); });
    $("vxPhone").addEventListener("pointermove", phoneHover);
    $("vxPhone").addEventListener("wheel", phoneWheel, { passive: false });
    $("vxView").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setView(b.dataset.v); });
    $("vxCamFind").addEventListener("click", redetect);
    $("vxCamOff").addEventListener("click", () => saveStream({ cam: null }));
    $("vxCamMark").addEventListener("click", () => {
      if (st.stream && !st.stream.cam) saveStream({ cam: [0.02, 0.66, 0.26, 0.3] });
      setView("frame");
    });
    $("vxFed").addEventListener("pointerdown", startDrag);
    $("vxPos").addEventListener("pointerdown", syncPosMax);
    $("vxPos").addEventListener("input", (e) => { $("vxCap").style.top = `${e.target.value}%`; });
    $("vxPos").addEventListener("change", (e) => setOpt("pos", Number(e.target.value)));
    $("vxHookOn").addEventListener("change", (e) => setOpt("hook", e.target.checked));
    $("vxSize").addEventListener("input", (e) => { $("vxPhone").style.setProperty("--vx-s", e.target.value / 100); $("vxSizeV").textContent = `${e.target.value}%`; st.capKey = ""; });
    $("vxSize").addEventListener("change", (e) => setOpt("size", Number(e.target.value) / 100));
    $("vxHookSize").addEventListener("input", (e) => { $("vxPhone").style.setProperty("--vx-hs", e.target.value / 100); paintHookPlates(); });
    $("vxHookLh").addEventListener("input", () => requestAnimationFrame(paintHookPlates));
    if (window.ResizeObserver) { const ro = new ResizeObserver(() => paintHookPlates()); ro.observe($("vxPhone")); ro.observe($("vxHook")); } // the phone is scaled with the window
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(paintHookPlates);
    $("vxHookPos").addEventListener("input", (e) => { $("vxHook").style.top = `${e.target.value}%`; });
    $("vxHookPos").addEventListener("change", (e) => setOpt("hook_pos", Number(e.target.value)));
    $("vxHookSize").addEventListener("change", (e) => setOpt("hook_size", Number(e.target.value) / 100));
    wireColorFields();
    // ready-made titles: one click sets style, font, preset, slant and case together
    const READY = {
      yellow: { hook_style: "outline", hook_preset: "oy", hook_font: "fira", hook_size: 1.5, hook_ital: true, hook_light: false, hook_caps: null },
      duo: { hook_style: "duo", hook_preset: null, hook_font: "oswald", hook_size: 1.5, hook_ital: false, hook_light: false, hook_caps: null, hook_color: "FF9F1C" },
      bold: { hook_style: "outline", hook_preset: "ow", hook_font: "montserrat", hook_size: 1.2, hook_ital: false, hook_light: false, hook_caps: null },
    };
    $("vxHookReady").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b || !READY[b.dataset.v]) return;
      Object.assign(st.opts, READY[b.dataset.v], { hook: true });
      renderControls(); renderNote(); writeTemplate(st.opts); save();
    });
    $("vxHookLh").addEventListener("input", (e) => $("vxPhone").style.setProperty("--vx-hlh", e.target.value / 100));
    $("vxHookLh").addEventListener("change", (e) => { const v = Number(e.target.value) / 100; setOpt("hook_lh", Math.abs(v - 1) < 0.01 ? null : v); });
    const seg = (id, key, conv) => $(id).addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setOpt(key, conv(b.dataset.v)); });
    buildFx();
    buildMusic();
    seg("vxRound", "round", (v) => v === "1");
    seg("vxHookRound", "hook_round", (v) => v === "1");
    seg("vxCaps", "caps", (v) => v || null);
    seg("vxPreset", "preset", (v) => v || null);
    // the two dice (subtitles / title) share the same panel code, each with its own element ids and remembered options
    for (const [kind, pre] of [["sub", "vxRnd"], ["hook", "vxHRnd"]]) {
      const paint = () => {
        const p = rndPrefs(kind);
        document.querySelectorAll(`#${pre}Script button`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === p.script)));
        document.querySelectorAll(`#${pre}Plate button`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === p.plate)));
        document.querySelectorAll(`#${pre}What input`).forEach((i) => { i.checked = !!p.what[i.dataset.k]; });
      };
      paint();
      $(`${pre}Script`).addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { const p = rndPrefs(kind); p.script = b.dataset.v; rndSave(p, kind); paint(); } });
      $(`${pre}Plate`).addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { const p = rndPrefs(kind); p.plate = b.dataset.v; rndSave(p, kind); paint(); } });
      $(`${pre}What`).addEventListener("change", (e) => { const i = e.target.closest("input"); if (i) { const p = rndPrefs(kind); p.what[i.dataset.k] = i.checked; rndSave(p, kind); } });
      $(`${pre}Go`).addEventListener("click", () => randomLook(kind));
    }
    $("vxHookPreset").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      // «Два кольори» is a look of its own; every other tile (or ⊘) is a plate / letter-colour preset on the usual plated title
      if (b.dataset.v === "duo") { st.opts.hook_style = "duo"; st.opts.hook_preset = null; }
      else { st.opts.hook_style = "white"; st.opts.hook_preset = b.dataset.v || null; } // ⊘ = the usual white plate, also after a ready-made «outline» title
      setOpt("hook_style", st.opts.hook_style);
    });
    seg("vxHookCaps", "hook_caps", (v) => v || null);
    $("vxHookDeco").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b && !b.disabled) { const k = b.dataset.k === "bold" ? "hook_light" : `hook_${b.dataset.k}`; setOpt(k, !st.opts[k]); } });
    $("vxDeco").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b && !b.disabled) { const k = b.dataset.k === "bold" ? "light" : b.dataset.k; setOpt(k, !st.opts[k]); } });
    $("vxHookDur").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setOpt("hook_full", b.dataset.v === "all"); });
    $("vxHookText").addEventListener("input", (e) => { const h = $("vxHook"); setHookText(h, hookCase(st.opts, e.target.value), "t" in h.dataset); });
    $("vxHookText").addEventListener("change", (e) => {
      const v = e.target.value.trim();
      setOpt("hook_text", v && v !== (ctx.clip().title || "") ? v : null);
      if (v && !(ctx.clip().title_variants || []).some((x) => x.text === v)) rememberTitle("свій", v);
    });
    $("vxTplBtn").addEventListener("click", openTplModal);
    $("vxTmClose").addEventListener("click", closeTplModal);
    $("vxTplModal").addEventListener("click", (e) => { if (e.target === e.currentTarget) closeTplModal(); });
    // Escape works even after the grid was redrawn and the focus fell to the page; a question dialog on top gets it first
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape" || $("vxTplModal").hidden || document.querySelector(".ask-dialog")) return;
      e.stopPropagation(); closeTplModal();
    }, true);
    $("vxTmManage").addEventListener("click", () => { closeTplModal(); Settings.open("tpl"); });
    const tray = $("vxTmMine");
    const pickOf = (e) => e.target.closest && e.target.closest("button[data-use]");
    tray.addEventListener("mouseover", (e) => { const b = pickOf(e); if (b) tplPreview(b.dataset.use); });
    tray.addEventListener("focusin", (e) => { const b = pickOf(e); if (b) tplPreview(b.dataset.use); });
    tray.addEventListener("mouseout", (e) => { if (pickOf(e) && !(e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest("button[data-use]"))) tplPreviewEnd(); });
    tray.addEventListener("focusout", (e) => { if (pickOf(e)) tplPreviewEnd(); });
    $("vxTplNew").addEventListener("click", () => saveFormOpen(true));
    $("vxTplOk").addEventListener("click", saveTemplate);
    $("vxTplCancel").addEventListener("click", () => saveFormOpen(false));
    $("vxTplName").addEventListener("keydown", (e) => { if (e.key === "Enter") saveTemplate(); e.stopPropagation(); });
    $("vxTmAll").addEventListener("click", async () => {
      const name = tplMatch(st.opts);
      if (!name) return;
      if (!(await askConfirm(`Застосувати шаблон «${name}» до всіх кліпів «В роботі»?`, { ok: "Застосувати" }))) return;
      try { const n = await applyTemplate(name, []); ctx.toast(`«${name}» на ${n} кліпах`); renderTplMine(); } catch (err) { ctx.toast(err.message, true); }
    });
    $("vxTmMine").addEventListener("click", async (e) => {
      const use = e.target.closest("button[data-use]"), del = e.target.closest("button[data-del]");
      if (use) {
        try { await applyTemplate(use.dataset.use, [ctx.clip().clip_index]); ctx.toast(`Кліп тепер у шаблоні «${use.dataset.use}»`); closeTplModal(); } catch (err) { ctx.toast(err.message, true); }
        renderTplMine();
      }
      if (del) { await deleteTemplate(del.dataset.del); renderTplMine(); }
    });
    $("vxToList").addEventListener("click", () => setListView(true));
    $("vxToOne").addEventListener("click", () => setListView(false));
    $("vxLMake").addEventListener("click", makeAll);
    $("vxLZip").addEventListener("click", listZip);
    $("vxLApply").addEventListener("click", async () => {
      const name = $("vxLTpl").value;
      if (!name) return;
      try { const n = await applyTemplate(name, []); ctx.toast(`«${name}» на ${n} кліпах`); refreshList(); } catch (e) { ctx.toast(e.message, true); }
    });
    $("vxLRows").addEventListener("change", async (e) => {
      const sel = e.target.closest("select[data-tpl]");
      if (!sel || !sel.value) return;
      try { await applyTemplate(sel.value, [Number(sel.dataset.tpl)]); refreshList(); } catch (err) { ctx.toast(err.message, true); }
    });
    $("vxLRows").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.open) openFromList(Number(b.dataset.open));
      else if (b.dataset.hook) openFromList(Number(b.dataset.hook), "hook");
      else if (b.dataset.dl) {
        const c = ctx.clips().find((x) => x.clip_index === Number(b.dataset.dl));
        if (c && c.kind === "story" && c.story_view === "parts") {
          ctx.download(`/api/projects/${ctx.pid()}/clips/${b.dataset.dl}/vertical?subs=true&part=1`);
          setTimeout(() => ctx.download(`/api/projects/${ctx.pid()}/clips/${b.dataset.dl}/vertical?subs=true&part=2`), 800);
        } else ctx.download(`/api/projects/${ctx.pid()}/clips/${b.dataset.dl}/vertical?subs=true`);
      }
    });
    loadTemplates();
    $("vxIdeaList").addEventListener("click", (e) => { const b = e.target.closest("button[data-i]"); if (b) pickIdea(Number(b.dataset.i)); });
    $("vxIdeaMore").addEventListener("click", () => fetchIdeas());
    $("vxHookText").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.target.blur(); } e.stopPropagation(); });
    // Scrub through the clip under the preview
    wireStrip();
    wireSec();
    $("vxWords").addEventListener("click", (e) => { const b = e.target.closest("button[data-i]"); if (b) openWordEdit(Number(b.dataset.i)); });
    $("vxWsave").addEventListener("click", () => applyWordEdit("save"));
    $("vxWdel").addEventListener("click", () => applyWordEdit("del"));
    $("vxWreset").addEventListener("click", () => applyWordEdit("reset"));
    $("vxWinput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); applyWordEdit("save"); }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeWordEdit(); }
    });
    $("vxDlSubs").addEventListener("click", (e) => renderAndDownload(e.currentTarget, true));
    $("vxDlClean").addEventListener("click", (e) => renderAndDownload(e.currentTarget, false));
    $("vxZip").addEventListener("click", startZip);
    $("vxZipClean").addEventListener("click", () => {
      if (!ctx.keptCount()) { ctx.toast("Спершу познач кліпи «В роботі».", true); return; }
      ctx.toast("Готуємо архів… Великі архіви можуть зайняти хвилину.");
      ctx.download(`/api/projects/${ctx.pid()}/export-zip`);
    });
    const toggle = () => { if (st.suppressClick) { st.suppressClick = false; return; } ctx.togglePlay(); };
    $("vxPhone").addEventListener("click", toggle);
    $("vxPhone").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); toggle(); } });
    $("vxPlay").addEventListener("click", toggle);
    const onPlay = () => {
      const paused = ctx.video().paused;
      $("vxPlay").textContent = paused ? "▶" : "❚❚";
      $("vxPlay").setAttribute("aria-label", paused ? "Грати" : "Пауза");
      $("vxFsPlay").textContent = paused ? "▶" : "❚❚";
      $("vxFsPlay").setAttribute("aria-label", paused ? "Грати" : "Пауза");
      fsWake();
      $("vxPhone").classList.toggle("playing", !paused);
      renderSel();
    };
    ctx.video().addEventListener("play", onPlay);
    ctx.video().addEventListener("pause", onPlay);
    initFullscreen(toggle);
  }

  /** Full-screen preview: the vertical frame alone on black; controls fade after 2 s without movement (while playing). */
  function fsProgress(t, dur) {
    $("vxFsFill").style.width = (dur > 0 ? Math.min(100, (t / dur) * 100) : 0) + "%";
    const tc = `${fmtT(t)} / ${fmtT(dur)}`;
    if ($("vxFsTc").textContent !== tc) $("vxFsTc").textContent = tc;
  }
  function fsWake() {
    const sc = document.querySelector(".vx-screen");
    if (!sc || !st.fs) return;
    sc.classList.remove("idle");
    clearTimeout(st.fsIdle);
    if (!ctx.video().paused) st.fsIdle = setTimeout(() => sc.classList.add("idle"), 2000);
  }
  function fsSet(on) {
    const sc = document.querySelector(".vx-screen");
    if (!sc || !!st.fs === on) return;
    st.fs = on;
    // the frame-editing view («Рамки на кадрі») has no phone: show the phone while full screen, then bring the view back
    if (on && st.view === "frame") { st.fsView = "frame"; setView("phone"); }
    else if (!on && st.fsView) { const v = st.fsView; st.fsView = ""; setView(v); }
    sc.classList.toggle("fs", on);
    clearTimeout(st.fsIdle);
    sc.classList.remove("idle");
    if (on) {
      st.lastDrawT = -1;
      const c = ctx.clip();
      fsProgress(Math.max(0, ctx.video().currentTime - c.start_sec), c.end_sec - c.start_sec);
      fsWake();
      $("vxFsClose").focus({ preventScroll: true });
    } else {
      $("vxFsBtn").focus({ preventScroll: true });
    }
  }
  function initFullscreen(toggle) {
    const sc = document.querySelector(".vx-screen");
    $("vxFsBtn").addEventListener("click", (e) => { e.stopPropagation(); fsSet(true); });
    ["pointerdown", "pointerup", "mousedown"].forEach((ev) => $("vxFsBtn").addEventListener(ev, (e) => e.stopPropagation()));
    $("vxFsClose").addEventListener("click", () => fsSet(false));
    $("vxFsPlay").addEventListener("click", () => ctx.togglePlay());
    sc.addEventListener("click", (e) => { if (st.fs && e.target === sc) fsSet(false); });  // a click on the black backdrop leaves
    sc.addEventListener("mousemove", fsWake);
    sc.addEventListener("pointerdown", fsWake);
    const trk = $("vxFsTrk");
    const seekAt = (e) => {
      const r = trk.getBoundingClientRect(), c = ctx.clip();
      const f = Math.min(1, Math.max(0, (e.clientX - r.left) / Math.max(1, r.width)));
      ctx.seek(c.start_sec + f * (c.end_sec - c.start_sec));
      st.lastDrawT = -1;
    };
    trk.addEventListener("pointerdown", (e) => { trk.setPointerCapture(e.pointerId); st.fsScrub = true; seekAt(e); });
    trk.addEventListener("pointermove", (e) => { if (st.fsScrub) seekAt(e); });
    trk.addEventListener("pointerup", () => { st.fsScrub = false; });
    trk.addEventListener("pointercancel", () => { st.fsScrub = false; });
    document.addEventListener("keydown", (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey || $("edVx").hidden || $("editor").hidden) return;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable) return;
      if (!st.fs) {
        if (e.code === "KeyF" && !e.repeat) { e.preventDefault(); fsSet(true); }
        return;
      }
      const stop = () => { e.preventDefault(); e.stopImmediatePropagation(); fsWake(); };
      if (e.key === "Escape" || e.code === "KeyF") { stop(); fsSet(false); }
      else if (e.code === "Space") { stop(); ctx.togglePlay(); }
      else if (e.key === "ArrowLeft" || e.key === "ArrowUp") { stop(); const b = $("vxPrev"); if (!b.disabled) b.click(); }
      else if (e.key === "ArrowRight" || e.key === "ArrowDown") { stop(); const b = $("vxNext"); if (!b.disabled) b.click(); }
    }, true);
    // leaving step 2 or the editor must not leave the black layer behind
    new MutationObserver(() => { if (st.fs && ($("edVx").hidden || $("editor").hidden)) fsSet(false); })
      .observe($("edVx"), { attributes: true, attributeFilter: ["hidden"] });
  }

  /** Read-only snapshot for UI tests. */
  function state() {
    return { opts: st.opts, layout: st.plan && st.plan.layout.kind, words: st.words.length, cap: $("vxCap").textContent,
      stream: curSp(), server: st.plan && st.plan.layout.stream, cam: st.stream && st.stream.cam, view: st.view,
      look: st.opts && st.opts.frame === "stream" ? look() : null,
      sec: { open: !!st.sec, segs: st.opts ? secCurSegs().map((x) => [x.t0, x.t1, x.who]) : [], marks: st.opts ? st.opts.focus : [] },
      strip: { tiles: $("vxTiles").children.length, done: !!st.tilesKey && st.tilesDone === st.tilesKey, lane: [...$("vxLane").children].map((e) => e.textContent), laneHidden: $("vxLane").hidden } };
  }

  /** The preview's plan for a look (tests compare it with streamer.plan). */
  function twin(lk) { return st.stream ? streamPlan(st.stream.cam, st.stream.face, st.plan.src.w, st.plan.src.h, lk) : null; }

  /** Another settings tab: the frame on the phone stays only on the text that tab is about. */
  function onTab(t) { if (st.tsel && TEXT_EL[st.tsel][3] !== t) selectText(null); }

  return { paintRange, normMarks, secSegs, attach, onClip, onShow, onHookPane, onTab, state, plan: () => st.plan && st.plan.layout, twin, setListView, tplPrev };
})();
