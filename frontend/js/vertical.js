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
    { id: "hl", name: "Хайлайт", chunk: 3, chars: 16, mode: "word", pos: 80 },
    { id: "kar", name: "Караоке", chunk: 6, chars: 22, mode: "fill", pos: 80 },
    { id: "one", name: "Одне слово", chunk: 1, chars: 14, mode: "word", pos: 80 },
    { id: "box", name: "Блок", chunk: 6, chars: 30, mode: "none", pos: 80 },
    { id: "gold", name: "Чорне золото", chunk: 3, chars: 16, mode: "word", pos: 80 },
    { id: "min", name: "Мінімал", chunk: 7, chars: 34, mode: "none", pos: 80 },
    { id: "pop", name: "Двоколір", chunk: 4, chars: 22, mode: "lines", pos: 80, cycle: true },
    { id: "neon", name: "Неон", chunk: 4, chars: 22, mode: "lines", pos: 80 },
    { id: "pod", name: "Подкаст", chunk: 7, chars: 40, mode: "lines", pos: 80, full: true },
    { id: "classic", name: "Classic", chunk: 4, chars: 22, mode: "reveal", pos: 80 },
    { id: "yellow", name: "Жовте слово", chunk: 3, chars: 20, mode: "word", pos: 80 },
    { id: "ylow", name: "Жовті малі", chunk: 3, chars: 18, mode: "word", pos: 80 },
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
  // Which settings belong to which tab. A tab changes only its own keys: «Субтитри» never touches the title's,
  // «Заголовок» never the subtitles'. tests/test_vertical_tabs.py checks every saved key has exactly one owner;
  // tests/e2e/test_tab_isolation.py changes each tab's controls and checks nothing else moved.
  const TAB_KEYS = {
    frame: ["frame", "focus", "halves", "swap", "solo", "seg_frames", "fit", "bg", "stream_look", "stream_cam", "chat", "crop"],
    style: ["style", "pos", "size", "color", "text", "round", "stroke", "font", "caps", "ital", "under", "light", "preset", "plate_bg", "edits"],
    hook: ["hook", "hook_text", "hook_style", "hook_size", "hook_full", "hook_sec", "hook_round", "hook_stroke", "hook_pos", "hook_font", "hook_caps", "hook_ital",
      "hook_under", "hook_light", "hook_preset", "hook_lh", "hook_color", "hook_fg", "hook_plate"],
    fx: ["fx"],
    music: ["music"],
    stage: ["safe"],  // «Безпечна зона» above the phone
  };
  let ctx = null;
  const st = { opts: null, plan: null, planKey: "", words: [], loading: false, raf: 0, saveTimer: null, pending: null, selWord: null, capKey: "",
    half: {}, halfTimer: null, bgImg: null, stream: null, streamPid: "", autoPid: "", sel: null, view: "phone", drag: null, live: null, gesture: null, suppressClick: false, wheelTimer: null, spMemo: null,
    ideasBusy: null, ideasAsked: new Set(), wishDrafts: new Map(), wishStep: new Map(), tsel: null, tselTimer: 0, templates: [] };

  // What each style tile shows: one short phrase drawn in that style
  const TILE = { none: "<i>без тексту</i>", hl: "ЦЕ <i>ВОНО</i>", kar: "<i>ЦЕ</i> ВОНО", one: "ВОНО", box: "<i>Це воно</i>", gold: "ЦЕ <i>ВОНО</i>", min: "це воно", pop: "ЦЕ <i>ВОНО</i>", neon: "<i>ЦЕ</i> ВОНО", pod: "<i>ЦЕ</i> ВОНО", classic: "<i>Це <u>воно</u></i>", yellow: "ЦЕ <i>ВОНО</i>", ylow: "це <i>воно</i>" };
  const styleOf = (id) => STYLES.find((s) => s.id === id) || STYLES[1];
  // The font a style draws with (when none is picked) and the fonts that have a lighter cut for «Ж» switched off
  const STYLE_FONT = { hl: "montserrat", kar: "rubik", one: "unbounded", box: "rubik", gold: "russo", min: "oswald", neon: "montserrat", pod: "montserrat", pop: "montserrat", classic: "arial", yellow: "rubik", ylow: "montserrat" };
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
    vxSubColors: [["text", "Колір тексту без фокусу", "Авто: колір стилю. Так виглядають слова, які зараз не звучать", "Текст"], ["color", "Колір фокусу", "Авто: колір стилю. Слово, що звучить, або підсвічені слова", "Слово"], ["plate_bg", "Колір плашки", "Без власного: за кольорами стилю", "Плашка"]],
    vxHookColors: [["hook_fg", "Колір тексту", "Авто: за кольорами стилю", "Текст"], ["hook_color", "Колір першого рядка", "Авто: помаранчевий", "Рядок 1"], ["hook_plate", "Колір плашки", "Без власного: за кольорами стилю", "Плашка"]],
    vxBgColors: [["bg_c1", "Колір фону", "", "Свій колір"], ["bg_c2", "Нижній колір градієнта", "", "Низ"]], // «Весь кадр», kept in opts.bg
  };
  const cp = { open: "", hsv: [0, 0, 1], drag: false }; // one picker open at a time
  const bgKey = (key) => (key.startsWith("bg_") ? key.slice(3) : ""); // «bg_c1» → «c1» of opts.bg
  const colorOf = (key) => (bgKey(key) ? (bgOf()[bgKey(key)] || "") : (st.opts && st.opts[key]) || "");
  const autoOf = (key) => (key === "color" ? DEFAULT_ACCENT[st.opts.style] || "FFE14D" : key === "text" ? "FFFFFF"
    : key === "hook_color" ? "FF9F1C" : key === "hook_fg" ? (st.opts.hook_style === "duo" ? "FFFFFF" : hookColors(st.opts)[1])
    : key === "hook_plate" && st.opts.hook_style !== "duo" ? hookColors(st.opts)[0] : "");
  const sqBtn = (c, cls = "") => `<button type="button" class="vx-q ${cls}" data-c="${c}" style="background:#${c}" title="#${c}" aria-label="#${c}"></button>`;
  function buildColorFields() {
    for (const [cid, list] of Object.entries(COLOR_FIELDS)) {
      $(cid).innerHTML = list.map(([key, label, auto, short]) => `<div class="vx-cf" data-key="${key}">
        <button type="button" class="vx-cfh" aria-expanded="false" title="${label}"><i class="vx-sq"></i><span>${short || label}</span><em></em></button>
        <div class="vx-cfp" hidden>
          <div class="vx-sv"><i></i></div>
          <div class="vx-hue"><i></i></div>
          <div class="vx-cfrow"><input class="vx-hex" maxlength="7" spellcheck="false" aria-label="${label}: HEX">${auto ? `<button type="button" class="vx-auto ed-btn sm" title="${auto}">Авто</button>` : ""}</div>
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
  const fieldShown = (key) => (key === "color" ? !["box", "min", "classic"].includes(st.opts.style) : key === "hook_color" ? st.opts.hook_style === "duo"
    : key === "bg_c1" ? ["color", "gradient"].includes(bgOf().mode) : key === "bg_c2" ? bgOf().mode === "gradient" : true);
  function syncColors() {
    document.querySelectorAll(".vx-cf").forEach((f) => { f.hidden = !fieldShown(f.dataset.key); });
    document.querySelectorAll(".vx-cf").forEach(paintField);
    for (const [id, kind] of [["vxSubRead", "sub"], ["vxHookRead", "hook"]]) { const el = $(id); if (el && st.opts) el.hidden = readability(st.opts, kind) >= 3; }
  }
  /** commit = false while dragging (live preview only); true saves the colour like any other option. */
  function applyColor(key, hex, commit) {
    if (bgKey(key)) {
      if (commit) setBg({ [bgKey(key)]: hex });
      else { st.opts.bg = { ...bgOf(), [bgKey(key)]: hex }; renderBg(); }
      return;
    }
    if (key === "hook_plate" && hex && st.opts.hook_style === "duo") st.opts.hook_style = "white"; // «Два кольори» has no plate
    if (commit) { setOpt(key, hex || null); return; }
    st.opts[key] = hex || null;
    st.capKey = "";
    paintPhoneLook(st.opts, parseFloat($("vxCap").style.top) || 80, parseFloat($("vxHook").style.top) || 9.9);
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
  const DEFAULT_ACCENT = { hl: "FFE14D", kar: "7CFF4F", one: "FFCF33", gold: "E6C068", box: "FFE14D", min: "FFE14D", neon: "3FA0FF", pod: "D4FF00", pop: "FF2D6F", classic: "FFFFFF", yellow: "FFFB00", ylow: "F4FC00" };
  const TEMPLATE_FIELDS = ["style", "frame", "pos", "hook", "size", "color", "text", "hook_style", "hook_size", "hook_full", "hook_sec",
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
    try { localStorage.setItem(STREAM_KEY, JSON.stringify(list.slice(-200))); } catch (_) { /* no storage */ }
  }
  /** «Стрім» on/off for the whole video, on the server too (the zip and clips nobody opened follow it). */
  function setStreamUse(on) {
    markStreamVideo(on);
    ctx.api(`/api/projects/${ctx.pid()}/stream?detect=false`).then((s) => {
      if (!on && !s.known) return;  // never searched: nothing to switch off
      return ctx.api(`/api/projects/${ctx.pid()}/stream`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ keep_cam: true, use: on }),
      }).then((info) => { if (st.streamPid === ctx.pid() || !st.stream) { st.stream = info; st.streamPid = ctx.pid(); } });
    }).catch((e) => { ctx.toast("Не вдалося запам’ятати «Стрім» для цього відео: " + e.message, true); });
  }

  /** A stream recording with a webcam switches clips nobody touched to «Стрім» by itself, and says so in a window
   * («Схоже, це запис стріму») once per video. An older video is searched now, with the window showing the search. */
  const SEEN_KEY = "studio-stream-seen";
  function seenVideos() {
    try { return JSON.parse(localStorage.getItem(SEEN_KEY) || "[]") || []; } catch (_) { return []; }
  }
  function markSeen(pid) {
    try { localStorage.setItem(SEEN_KEY, JSON.stringify([...seenVideos().filter((x) => x !== pid), pid].slice(-300))); } catch (_) { /* no storage */ }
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
        // marked as a stream by an older search that took a talk for one: untouched clips get their own framing back
        if (!info.cam && info.use === false && ctx.pid() === pid && streamVideos().includes(pid) && !(ctx.framing && ctx.framing() === "stream")) {
          markStreamVideo(false);
          const c = ctx.clip();
          if (c && !Object.keys(c.vertical_opts || {}).length) onClip();
        }
      }
    } catch (e) { Api.note("Webcam search failed", e); closeModal(); return; }
    if (ctx.pid() !== pid || !info.cam || info.use === false || seen) { closeModal(); return; }
    if (info.use !== true) {
      try {
        info = await ctx.api(`/api/projects/${pid}/stream`, {
          method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ keep_cam: true, use: true }),
        });
      } catch (e) { Api.note("«Стрім» was not saved", e); closeModal(); return; }
    }
    markStreamVideo(true);
    markSeen(pid);
    if (ctx.pid() !== pid) return;
    st.stream = info;
    st.streamPid = pid;
    const c = ctx.clip();
    if (c && !Object.keys(c.vertical_opts || {}).length && st.opts && st.opts.frame !== "stream") {
      uhNote();
      st.opts.frame = "stream";
      uh.last = JSON.stringify(uhSnap());  // the studio's own step: Ctrl+Z of the next click must come back here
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
      try { cv.getContext("2d").drawImage(v, 0, 0, cv.width, cv.height); } catch (_) { /* no picture yet */ }
    }
    Object.assign($("vxSmBox").style, { left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` });
  }
  function modalNotStream() {
    closeModal();
    setStreamUse(false);
    const c = ctx.clip();
    if (c && !Object.keys(c.vertical_opts || {}).length && st.opts.frame === "stream") {
      uhNote();
      st.opts.frame = "auto";
      uh.last = JSON.stringify(uhSnap());  // the studio's own step: Ctrl+Z of the next click must come back here
      loadPlan(true);
      renderControls();
      renderNote();
    }
  }

  function writeTemplate(o, keepHook = false) {
    const t = {};
    const old = readTemplate();
    TEMPLATE_FIELDS.forEach((k) => { t[k] = o[k]; });
    // «Показувати заголовок» is a choice of this clip: switching it here must not switch it for clips nobody opened.
    // Only the button «Для всіх кліпів» (hookForAll) changes what the other and new clips get.
    if (!keepHook) { if (old.hook === undefined) delete t.hook; else t.hook = old.hook; }
    if (t.fx) t.fx = { ...t.fx, plate: null }; // the plate belongs to one clip
    if (t.frame === "stream") t.frame = old.frame && old.frame !== "stream" ? old.frame : "auto";
    try { localStorage.setItem(TEMPLATE_KEY, JSON.stringify(t)); } catch (_) { /* no storage */ }
  }

  function optsFor(clip) {
    const own = clip.vertical_opts || {};
    const base = { style: "hl", frame: "auto", pos: null, hook: false, edits: {}, size: 1, color: null, text: null,
      hook_text: null, hook_style: "white", hook_size: 1, hook_full: false,
      round: false, stroke: null, hook_round: false, hook_stroke: null, hook_pos: null, stream_look: null, stream_cam: null, focus: [], fx: null };
    const o = Object.keys(own).length ? { ...base, ...own, edits: { ...(own.edits || {}) } } : { ...base, ...readTemplate(), edits: {} };
    if (!Object.keys(own).length && streamVideos().includes(ctx.pid())) o.frame = "stream";
    // the framing picked in the window «Налаштування для цього відео» (only for clips nobody has touched)
    else if (!Object.keys(own).length && ctx.framing && ["auto", "blur", "stream"].includes(ctx.framing())) o.frame = ctx.framing();
    if (o.frame === "track" || o.frame === "split") o.frame = "auto"; // these now live inside «Авто»
    if (!Object.keys(own).length && allFrame) allFrame.fillDefault(o);  // a new clip in «Весь кадр» gets the remembered look
    if (!Object.keys(own).length && soloDefault && soloDefault()) o.solo = true;  // «Не ділити екран» picked for new clips too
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
  // ready-made titles: one click sets style, font, preset, slant and case together
  const PLAIN = { hook_plate: null, hook_fg: null, hook_color: null, hook_round: false, hook_under: false, hook_light: false, hook_caps: null, hook_ital: false };
  const READY = {
    yellow: { hook_style: "outline", hook_preset: "oy", hook_font: "fira", hook_size: 1.5, hook_ital: true, hook_light: false, hook_caps: null },
    duo: { hook_style: "duo", hook_preset: null, hook_font: "oswald", hook_size: 1.5, hook_ital: false, hook_light: false, hook_caps: null, hook_color: "FF9F1C" },
    bold: { hook_style: "outline", hook_preset: "ow", hook_font: "montserrat", hook_size: 1.2, hook_ital: false, hook_light: false, hook_caps: null },
    sun: { hook_style: "white", hook_preset: "yel", hook_font: "montserrat", hook_size: 1.1 },
    paper: { hook_style: "white", hook_preset: "wbk", hook_font: "oswald", hook_size: 1.35, hook_round: true },
    flame: { hook_style: "white", hook_preset: "blk", hook_font: "russo", hook_size: 1.15, hook_plate: "E0261F", hook_fg: "FFFFFF" },
    red: { hook_style: "duo", hook_preset: null, hook_font: "fira", hook_size: 1.6, hook_color: "FF3B30" },
    lime: { hook_style: "duo", hook_preset: null, hook_font: "montserrat", hook_size: 1.15, hook_color: "B6FF2E" },
    hand: { hook_style: "outline", hook_preset: "ow", hook_font: "caveat", hook_size: 1.5 },
  };
  Object.keys(READY).forEach((k) => { READY[k] = { ...PLAIN, ...READY[k] }; }); // nothing is left from the title before it
  /** The chosen ready-made title («» once anything of it but the size is changed). */
  const readyOf = (o) => Object.keys(READY).find((k) => Object.entries(READY[k]).every(([f, v]) => f === "hook_size" || (o[f] || null) === (v || null))) || "";
  /** The number next to a slider («Розмір 100%»): shows its value… */
  function showNum(id) {
    const box = $(`${id}V`);
    if (document.activeElement !== box) box.value = `${$(id).value}%`;
  }
  /** …and takes a typed one: it goes through the slider, so the limits and the saving are the slider's own. */
  function wireNum(id) {
    const box = $(`${id}V`), inp = $(id);
    inp.addEventListener("input", () => showNum(id));
    box.addEventListener("focus", () => box.select());
    box.addEventListener("change", () => {
      const v = parseFloat(box.value.replace(",", "."));
      if (Number.isFinite(v)) {
        if (id === "vxPos") syncPosMax();
        inp.value = v;
        inp.dispatchEvent(new Event("input"));
        inp.dispatchEvent(new Event("change"));
      }
      box.value = `${inp.value}%`;
    });
    box.addEventListener("keydown", (e) => { if (e.key === "Enter") box.blur(); });
  }
  /** The height slider's limit follows the zone; never below the value it holds now (a clip already lower is left where it is). */
  function syncPosMax() {
    const inp = $("vxPos");
    inp.max = Math.max(capPosMax(), Math.ceil(Number(inp.value) || 0));
  }
  /** [plate or "", letters] of the title: the ready «Aa» preset, else the plain white / black / coloured plate. */
  function hookColors(o) {
    const p = lookOf(o.hook_preset, o.hook_plate, o.hook_fg);
    if (p) return [p[1], p[2]];
    if (o.hook_style === "outline") return ["", o.hook_fg || "FFFFFF"];
    const plate = o.hook_style === "black" ? "000000" : o.hook_style === "accent" ? o.hook_color || "FFE14D" : "FFFFFF";
    return [plate, o.hook_fg || (o.hook_style === "black" ? "FFFFFF" : "111111")];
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
    // «Неон»: the two halos of the clip (vertical_render._deep and st.glow): colour and see-through
    const deep = (k, a) => { const n = parseInt(acc, 16); return `rgb(${Math.floor((n >> 16) * k * 0.8)} ${Math.floor(((n >> 8) & 255) * k * 0.9)} ${Math.min(255, Math.floor((n & 255) * (k + 0.5)))} / ${a})`; };
    ph.style.setProperty("--vx-halo", deep(0.6, 0.75));
    ph.style.setProperty("--vx-halow", deep(0.5, 0.56));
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
    syncHookWrap(o, o.hook_text || ctx.clip().title || "", hookPos);
  }
  /** The title in the letter case picked for it (the plain look is all capitals, as the renderer draws it). */
  /** The title text. On a plate it is also drawn by ::after on top (data-t), so a plate of the next line never hides the text of the previous one. */
  function paintHookPlates() {
    const hook = $("vxHook");
    hook.querySelectorAll(".vx-hp, .vx-hpe, .vx-hu, .vx-hue").forEach((n) => n.remove());
    const span = hook.querySelector("span");
    if (span && !("t" in hook.dataset) && $("vxPhone").dataset.hunder) paintHookUnder(hook, span);
    if (!span || !("t" in hook.dataset) || !span.firstChild) return;
    const range = document.createRange();
    range.selectNodeContents(span);
    const host = hook.getBoundingClientRect(), em = parseFloat(getComputedStyle(span).fontSize), pad = em * 0.47;
    // one plate per LINE: a line with an emoji comes as several pieces, and each piece's own round corners left a notch between them
    const lines = [];
    for (const r of range.getClientRects()) {
      if (r.width < 1) continue;
      const l = lines.find((x) => Math.min(x.bottom, r.bottom) - Math.max(x.top, r.top) > Math.min(x.bottom - x.top, r.height) / 2);
      if (l) Object.assign(l, { left: Math.min(l.left, r.left), right: Math.max(l.right, r.right), top: Math.min(l.top, r.top), bottom: Math.max(l.bottom, r.bottom) });
      else lines.push({ left: r.left, right: r.right, top: r.top, bottom: r.bottom });
    }
    for (const r of lines) {
      const h = Number(hook.dataset.ph) * em || r.bottom - r.top; // as high as in the clip (hook_fit): there the plates of two lines touch
      [r.top, r.bottom] = [(r.top + r.bottom - h) / 2, (r.top + r.bottom + h) / 2];
      // two layers, as in the render: all edges first, all fills over them, so neighbouring lines merge into one plate with one outline
      for (const kind of ["vx-hpe", "vx-hp"]) {
        const p = document.createElement("i");
        p.className = kind;
        p.style.cssText = `left:${r.left - host.left - pad}px;top:${r.top - host.top - pad}px;width:${r.right - r.left + 2 * pad}px;height:${r.bottom - r.top + 2 * pad}px`;
        hook.insertBefore(p, span);
      }
    }
  }
  /** «Підкреслений» for a title without a plate: the letters' dark edge covered the browser's own underline, so it was in the clip but not here. */
  function paintHookUnder(hook, span) {
    const host = hook.getBoundingClientRect(), em = parseFloat(getComputedStyle(span).fontSize), range = document.createRange(), lines = [];
    const walk = document.createTreeWalker(span, NodeFilter.SHOW_TEXT); // letters only: the clip draws no line under an emoji
    while (walk.nextNode()) {
      if (!walk.currentNode.data.trim()) continue;
      range.selectNodeContents(walk.currentNode);
      for (const r of range.getClientRects()) if (r.width > 1) lines.push(r);
    }
    const first = Math.min(...lines.map((r) => r.top)) + em / 2;
    for (const kind of ["vx-hue", "vx-hu"]) for (const r of lines) {
      const u = document.createElement("i");
      u.className = r.top < first ? `${kind} first` : kind;
      u.style.cssText = `left:${r.left - host.left}px;top:${(r.top + r.bottom) / 2 - host.top + em * 0.42}px;width:${r.width}px;height:${em * 0.07}px`;
      hook.appendChild(u);
    }
  }
  function setHookText(hook, text, plated) {
    hook.innerHTML = `<span>${emojiHtml(text)}</span>`;
    hookWrapSeq++; // an answer still on its way was for the old text
    delete hook.dataset.brk; // the browser's own wrap until the renderer's lines are put in (syncHookWrap)
    if (plated) hook.dataset.t = "1"; else delete hook.dataset.t;
    paintHookPlates();
  }
  /** The title breaks into lines where the RENDER breaks it, not where the browser would: the two measure letters a little
   *  differently, and a line between ~900 and ~945 px fitted in the clip but not in the preview (a different wrap, a different block).
   *  The server (vertical_render.hook_lines) says how many words each line holds; the preview puts a break there. */
  const hookWrapCache = new Map();
  let hookWrapSeq = 0;
  const HOOK_WRAP_KEYS = ["hook_style", "hook_size", "hook_font", "hook_caps", "hook_light", "hook_ital", "hook_under", "hook_preset", "hook_plate", "safe"];
  function breakHookLines(hook, lines) {
    const span = hook.querySelector("span");
    if (!span || !lines || !lines.length) return;
    for (const br of span.querySelectorAll("br")) br.replaceWith(" "); // breaks put in earlier (another size or position) are redone from scratch
    span.normalize();
    const starts = new Set();
    let n = 0;
    for (const k of lines.slice(0, -1)) { n += k; starts.add(n); }
    let tok = 0, inTok = false; // words are told apart by a plain space or a new line; a picture (emoji) is a part of its word
    for (const node of [...span.childNodes]) {
      if (node.nodeType !== 3) { inTok = true; continue; }
      const frag = document.createDocumentFragment();
      let buf = "", lastBr = false;
      for (const ch of node.data) {
        if (ch === " " || ch === "\n" || ch === "\t") {
          if (inTok) { tok++; inTok = false; }
          if (starts.has(tok)) {
            if (buf) frag.append(buf);
            buf = "";
            if (!lastBr) frag.append(document.createElement("br"));
            lastBr = true;
          } else if (!lastBr && !buf.endsWith(" ")) buf += " ";
        } else { buf += ch; inTok = true; lastBr = false; }
      }
      if (buf) frag.append(buf);
      node.replaceWith(frag);
    }
    hook.dataset.brk = "1";
    paintHookPlates();
  }
  function syncHookWrap(o, text, pos) {
    const hook = $("vxHook");
    if (!hook || !o || !o.hook || !String(text || "").trim()) return;
    const sub = {};
    for (const k of HOOK_WRAP_KEYS) if (o[k] != null && o[k] !== false) sub[k] = o[k];
    const body = { text: String(text), opts: sub, hook_pos: Number.isFinite(pos) ? pos : null };
    const key = JSON.stringify(body);
    const fit = (r) => { if (Number(r.scale) > 0) $("vxPhone").style.setProperty("--vx-hs", r.scale); hook.dataset.ph = r.plate_h || ""; breakHookLines(hook, r.lines); };  // the render shrinks a big title to the frame: so does the preview
    if (hookWrapCache.has(key)) { fit(hookWrapCache.get(key)); return; }
    const seq = ++hookWrapSeq;
    ctx.api("/api/vertical-hook-lines", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then((r) => {
        if (hookWrapCache.size > 200) hookWrapCache.clear();
        hookWrapCache.set(key, r);
        if (seq === hookWrapSeq) fit(r);
      })
      .catch((e) => Api.note("Title lines did not load", e)); // no answer: the browser's own wrap stays
  }
  const hookCase = (o, t) => (o.hook_caps === "low" ? t.toLowerCase()
    : o.hook_caps === "cap" ? t.toLowerCase().replace(/(^|[.!?…]\s+)(\S)/g, (m, a, c) => a + c.toUpperCase()) : t);
  /** Where the subtitles of look `o` stand on this clip (twin of vertical_render.caption_pos): its own height, else a place
   *  off the faces: the seam of a split screen, the place the stream layout leaves, or the style's default above the app's panel. */
  function autoPos(o) {
    if (o.pos !== null && o.pos !== undefined) return o.pos;
    const lay = st.plan && st.plan.layout, sp = curSp();
    if (lay && (lay.kind === "split" || (lay.kind === "mix" && (lay.parts || []).length && lay.parts.every((p) => p.kind === "split")))) return 50;
    const pos = (sp && sp.pos) ?? (styleOf(o.style).pos || 80), z = window.VxSafe && window.VxSafe.of(o.safe);
    return z ? Math.min(pos, Math.floor((1 - z.bottom) * 100 - 7 + 1e-6)) : pos;
  }
  const lookPos = (o) => { const sp = curSp(); return [autoPos(o), o.hook_pos ?? (sp ? sp.hook_pos : null) ?? 9.9]; };
  function renderControls() { holdFocus(renderControlsNow); }
  function renderControlsNow() {
    const o = st.opts;
    renderCrop();
    $("vxStyle").innerHTML = STYLES.map((s) => `<button type="button" data-v="${s.id}" aria-pressed="${s.id === o.style}">` +
      `<span class="vx-tile vx-t-${s.id}" aria-hidden="true">${TILE[s.id]}</span><b>${s.name}</b></button>`).join("");
    const frame = ["blur", "stream"].includes(o.frame) ? o.frame : "auto";
    document.querySelectorAll("#vxFrame button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === frame)));
    $("vxFrameFoot").dataset.f = frame;  // the bottom row speaks about the chosen framing
    renderFont("vxFont");
    renderFont("vxHookFont");
    renderStream();
    renderBg();
    if (allFrame) allFrame.renderAll();
    const ssp = curSp();
    // the slider's own range must not move the text: a clip saved lower than its max (safe zone, a template) or
    // higher than its min is shown where the render puts it (a range input clamps the value it is given)
    const capPos = autoPos(o);
    $("vxPos").max = Math.max(Number($("vxPos").max) || 80, Math.ceil(capPos));
    $("vxPos").min = Math.min(30, Math.floor(capPos));
    $("vxPos").value = capPos;
    showNum("vxPos");
    $("vxSize").value = Math.round((o.size || 1) * 100);
    showNum("vxSize");
    syncColors();
    $("vxHookOn").checked = !!o.hook;
    $("vxHookSet").hidden = !o.hook;
    $("vxHookOff").hidden = !!o.hook;
    renderIdeas();
    renderTemplates();
    if (document.activeElement !== $("vxHookText")) $("vxHookText").value = o.hook_text || ctx.clip().title || "";
    $("vxHookLh").value = Math.round((o.hook_lh || 1) * 100);
    document.querySelectorAll("#vxHookDur button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === (o.hook_full ? "all" : o.hook_sec === 5 ? "5" : "3"))));
    $("vxHookSize").value = Math.round((o.hook_size || 1) * 100);
    const streamHook = ssp ? ssp.hook_pos : null;
    const hookPos = o.hook_pos ?? streamHook ?? 9.9;
    $("vxHookPos").value = hookPos;
    ["vxHookSize", "vxHookPos", "vxHookLh"].forEach(showNum);
    const pressed = (id, v) => document.querySelectorAll(`#${id} button`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === v)));
    pressed("vxRound", o.round ? "1" : "0");
    pressed("vxHookRound", o.hook_round ? "1" : "0");
    pressed("vxCaps", o.caps || "");
    renderPresets("vxPreset", o.preset || "");
    renderPresets("vxHookPreset", o.hook_style === "duo" ? "duo" : o.hook_preset || "", true);
    pressed("vxHookReady", readyOf(o));
    pressed("vxHookCaps", o.hook_caps || "");
    document.querySelectorAll("#vxHookDeco button").forEach((b) => {
      const bold = b.dataset.k === "bold", can = !bold || hasLight({ font: o.hook_font, style: "hl" });
      b.setAttribute("aria-pressed", String(bold ? !o.hook_light || !can : !!o[`hook_${b.dataset.k}`]));
      b.disabled = !can;
      b.title = can ? b.getAttribute("aria-label") : "У цього шрифту є лише одна товщина";
    });
    document.querySelectorAll("#vxDeco button").forEach((b) => {
      const bold = b.dataset.k === "bold", can = !bold || hasLight(o);
      b.setAttribute("aria-pressed", String(bold ? !o.light || !can : !!o[b.dataset.k]));
      b.disabled = !can;
      b.title = can ? b.getAttribute("aria-label") : "У цього шрифту є лише одна товщина";
    });
    paintPhoneLook(o, capPos, hookPos);
    paintDl();
    renderQuick();
    st.capKey = "";
    renderFx();
    renderMusic();
  }


  // ─── «Ефекти»: mirror, 4K HDR, vignette, colour, grain, plate: frontend/js/vx/fx.js ───
  let fxOf, buildFx, renderFx, platePaint;
  // ─── «Музика»: a quiet track under the speech: frontend/js/vx/music.js ───
  let buildMusic, renderMusic;
  // ─── «Весь кадр»: the picture moved and zoomed by hand: frontend/js/vx/fit.js ───
  let GRAB_PX, fitOf, fitNow, setFit, renderFit, renderFitBox, fitCornerAt, fitDown, fitWheel;
  // ─── «Весь кадр»: the background behind the picture: frontend/js/vx/bg.js ───
  let bgOf, drawBg, renderBg, setBg, bgSwitch, uploadBg;
  // ─── «Авто»: split screen, the two halves moved by hand: frontend/js/vx/halves.js ───
  let HALF_KEYS, halfKey, swapHalves, renderSwap, splitNow, composeHalf, commitHalves, resetHalves, splitDown, oneNow, oneCrop, oneOf, oneDown, oneWheel, splitWheel;
  // ─── «Авто»: «Кого показувати» when two people share a shot: frontend/js/vx/focus.js ───
  let focusAt, renderFocus, setFocus, setFocusList, soloDefault;
  // ─── «Слова»: the author's own SRT replaces the clip's text: frontend/js/vx/srt.js ───
  let wireSrt, resetClean;
  // ─── «Швидко»: ready looks beside the phone: frontend/js/vx/quick.js ───
  let renderQuick, wireQuick;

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
    wsCompute();
    const wsHit = new Set(wsList), wsCurNow = wsList[wsCur];
    let html = "", line = "", n = 0, t0 = null;
    const flushLine = () => { if (line) html += `<div class="vx-ln"><span class="t">${fmtLine(t0)}</span><div>${line}</div></div>`; line = ""; n = 0; t0 = null; };
    st.words.forEach((w, i) => {
      const e = edits[w.id] || {};
      const gone = e.w === "";
      const swear = !gone && (w.muted || w.star);
      const cls = [w.key && !gone ? "key" : "", swear ? "swear" : "", e.w !== undefined || e.k !== undefined ? "edited" : "", gone ? "gone" : "", st.selWord === w.id ? "sel" : "", wsHit.has(i) ? "hit" : "", i === wsCurNow ? "cur" : ""].join(" ");
      if (t0 === null) t0 = w.start;
      const tip = swear ? ` title="${w.muted ? "Мат: заглушено у звуці, у субтитрах зірочки" : "Мат: у субтитрах зірочки, звук лишається"}"` : "";
      line += `<button type="button" class="${cls}" data-i="${i}"${tip}>${escapeText(gone ? w.orig : w.word)}</button>`;
      n++;
      if (/[.!?…]$/.test(w.orig || w.word) || n >= 8) flushLine();
    });
    flushLine();
    W.innerHTML = html;
    const nm = st.words.filter((w) => w.muted).length, ns = st.words.filter((w) => w.star && !w.muted).length;
    const sn = $("vxSwearNote");
    sn.hidden = !(nm || ns);
    sn.textContent = [nm ? `Заглушено слів: ${nm} (звук і субтитри)` : "", ns ? `Лише в субтитрах: ${ns}` : ""].filter(Boolean).join(". ") + ". У субтитрах вони зірочками.";
    wsUpdateUi();
    const tab = document.getElementById("vxTabText");
    if (tab) tab.classList.toggle("dot", Object.keys(edits).length > 0);
    const sub = document.querySelector('#vxSubs button[data-t="text"]');
    if (sub) sub.classList.toggle("dot", Object.keys(edits).length > 0);
  }

  // Search in the word list: matches are marked in place, Enter / ↑↓ jump between them (the video follows)
  let wsList = [], wsCur = 0;
  function wsCompute() {
    const q = (($("vxWq") || {}).value || "").trim().toLowerCase();
    wsList = q ? st.words.map((w, i) => [w, i]).filter(([w]) => w.word && w.word.toLowerCase().includes(q)).map(([, i]) => i) : [];
    if (wsCur >= wsList.length) wsCur = 0;
  }
  function wsUpdateUi() {
    const q = $("vxWq"); if (!q) return;
    const has = q.value.trim() !== "", cnt = $("vxWcnt");
    cnt.hidden = !has;
    cnt.textContent = wsList.length ? `${wsCur + 1} з ${wsList.length}` : "немає";
    cnt.classList.toggle("none", has && !wsList.length);
    $("vxWprev").disabled = $("vxWnext").disabled = wsList.length < 2;
    $("vxWclr").disabled = !q.value;
    $("vxWhint").hidden = !has;
  }
  /** Go to a match: scroll to it and let the video jump there, without opening the word menu. */
  function wsGo(step, seek = true) {
    if (!wsList.length) return;
    wsCur = (wsCur + step + wsList.length) % wsList.length;
    renderWordChips();
    const i = wsList[wsCur], b = $("vxWords").querySelector(`button[data-i="${i}"]`);
    if (b) b.scrollIntoView({ block: "nearest" });
    if (seek) ctx.seek(ctx.clip().start_sec + st.words[i].start);
  }
  function wireWordSearch() {
    const q = $("vxWq"); if (!q) return;
    q.addEventListener("input", () => { wsCur = 0; renderWordChips(); wsGo(0); });
    q.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Enter") { e.preventDefault(); wsGo(e.shiftKey ? -1 : 1); }
      else if (e.key === "Escape") { e.preventDefault(); q.value = ""; wsCur = 0; renderWordChips(); }
    });
    $("vxWnext").addEventListener("click", () => wsGo(1));
    $("vxWprev").addEventListener("click", () => wsGo(-1));
    $("vxWclr").addEventListener("click", () => { q.value = ""; wsCur = 0; renderWordChips(); q.focus(); });
  }

  function fmtLine(t) { t = Math.max(0, t || 0); return `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`; }
  function escapeText(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

  /** Words from the plan exclude deleted ones; keep them visible (struck through) so they can be restored. */
  function mergeWords(planWords) {
    const edits = st.opts.edits || {};
    const list = planWords.map((w) => ({ ...w, orig: w.raw !== undefined ? w.raw : w.word }));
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
    $("vxWinput").value = e.w === "" ? w.orig : (w.raw !== undefined ? w.raw : w.word);
    $("vxWkey").checked = e.k !== undefined ? e.k : w.key;
    st.wMode = w.muted ? "both" : w.star ? "subs" : null;
    renderWordMode();
    $("vxWedit").hidden = false;
    renderWordChips();
    placeWordEdit();
    $("vxWinput").focus({ preventScroll: true });
    $("vxWinput").select();
    const c = ctx.clip();
    ctx.seek(c.start_sec + w.start);
  }

  function renderWordMode() {
    for (const b of document.querySelectorAll("#vxWedit .vx-wseg button")) b.classList.toggle("on", b.dataset.m === st.wMode);
  }

  /** The menu sits at the chosen word (below it, or above when there is no room), so the text never jumps. */
  function placeWordEdit() {
    const pop = $("vxWedit"), chip = $("vxWords").querySelector(`button[data-i="${st.words.findIndex((x) => x.id === st.selWord)}"]`);
    if (!chip || pop.hidden) return;
    const wrap = pop.parentElement.getBoundingClientRect(), r = chip.getBoundingClientRect();
    const ph = pop.offsetHeight, pw = pop.offsetWidth;
    let top = r.bottom - wrap.top + 8;
    const roomBelow = window.innerHeight - r.bottom, roomAbove = r.top;
    if (roomBelow < ph + 16 && roomAbove > roomBelow) top = r.top - wrap.top - ph - 8;
    pop.style.top = `${Math.max(0, top)}px`;
    pop.style.left = `${Math.max(0, Math.min(r.left - wrap.left - 10, wrap.width - pw))}px`;
    const pr = pop.getBoundingClientRect();
    if (pr.bottom > window.innerHeight || pr.top < 0) pop.scrollIntoView({ block: "nearest" });
  }

  function closeWordEdit() { st.selWord = null; $("vxWedit").hidden = true; renderWordChips(); }

  /** «Це мат»: «both» = silence the middle of the word in the sound (a mute of the clip) and star it in the captions;
   *  «subs» = only star it in the captions; null = a normal word. Returns true when the clip's mutes changed. */
  async function setSwearMode(w, mode, edits) {
    const c = ctx.clip();
    const a = c.start_sec + w.start, b = c.start_sec + w.end, mid = (a + b) / 2;
    const cur = (c.mutes || []).map((m) => [...m]);
    const hit = (m) => mid >= m[0] && mid <= m[1];
    let next = cur;
    if (mode === "both") {
      if (!cur.some(hit) || c.mutes_off) {
        const d = b - a;
        let x = a + d * 0.25, y = b - d * 0.25;
        if (y - x < 0.12) { x = mid - 0.06; y = mid + 0.06; }
        next = [...cur.filter((m) => !hit(m)), [Math.max(c.start_sec, x), Math.min(c.end_sec, y), "swear"]].sort((p, q) => p[0] - q[0]);
      }
    } else {
      next = cur.filter((m) => !hit(m));
    }
    const e = { ...(edits[w.id] || {}) };
    if (mode === "subs") e.s = true; else delete e.s;
    if (Object.keys(e).length) edits[w.id] = e; else delete edits[w.id];
    const changed = JSON.stringify(next) !== JSON.stringify(cur) || (mode === "both" && c.mutes_off);
    if (changed) await ctx.patch({ mutes: next, mutes_off: false }, true, c);
    return changed;
  }

  async function applyWordEdit(kind) {
    const w = st.words.find((x) => x.id === st.selWord);
    if (!w) return;
    const edits = { ...(st.opts.edits || {}) };
    let mode = st.wMode;
    if (kind === "reset") { delete edits[w.id]; mode = null; }
    else if (kind === "del") { edits[w.id] = { w: "", orig: w.orig }; mode = null; }
    else {
      const text = $("vxWinput").value.trim();
      if (!text) { await applyWordEdit("del"); return; }
      edits[w.id] = { w: text, k: $("vxWkey").checked };
    }
    const wasSwear = !!(w.muted || w.star);
    if (wasSwear || mode) await setSwearMode(w, mode, edits);
    st.opts.edits = edits;
    const e = edits[w.id];
    w.word = !e ? w.orig : e.w === "" ? "" : e.w;
    if (!wasSwear && !mode) delete w.raw;   // the shown text is the edited one now (Ctrl+Z compares with it)
    if (e && e.k !== undefined) w.key = e.k;
    st.capKey = "";
    closeWordEdit();
    save();
    if (wasSwear || mode) { await flush(); loadPlan(true); }
  }

  // ─── Font picker (Субтитри and Заголовок): frontend/js/vx/fonts.js ───
  let renderFont, wireFont;
  // «Однаково для всіх» (frontend/js/vx/allframe.js): one «Весь кадр» look for many clips and for new ones
  let allFrame = null;

  document.addEventListener("vxsafe", (e) => { if (st.opts) setOpt("safe", e.detail.net); syncPosMax(); });

  function setOpt(k, v) {
    st.opts[k] = v;
    if (k === "frame") setStreamUse(v === "stream");
    if (k === "frame" && v === "blur" && allFrame) { allFrame.fillDefault(st.opts); allFrame.adoptImage(); }  // the remembered look, if this clip has none of its own
    if (k === "frame") {
      if (k === "frame" && v !== "stream") st.view = "phone";
      loadPlan(true);
    }
    renderControls();
    renderNote();
    writeTemplate(st.opts);
    save();
  }

  /** «Для всіх кліпів»: this clip's «Показувати заголовок» (on or off) goes to every clip «В роботі» of the video and to new clips. */
  async function hookForAll() {
    if (!st.opts) return;
    const on = !!st.opts.hook;
    const rest = kept().filter((c) => c.clip_index !== ctx.clip().clip_index);
    const text = `${on ? "Показувати" : "Прибрати"} заголовок на ${rest.length} ${rest.length === 1 ? "іншому кліпі" : "інших кліпах"} «В роботі»? Нові кліпи теж ${on ? "матимуть його" : "будуть без нього"}.`;
    if (!(await window.askConfirm(text, { ok: "Для всіх", title: "Заголовок на відео" }))) return;
    await flush();
    writeTemplate(st.opts, true);
    for (const c of rest) {
      const next = JSON.parse(JSON.stringify(optsFor(c)));
      next.hook = on;
      await ctx.patch({ vertical_opts: next }, true, c);
    }
    ctx.toast(`Готово: заголовок ${on ? "увімкнено" : "вимкнено"} для всіх кліпів «В роботі»`);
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

  /** The message over the phone, with a short «why» under it; run = a spinner instead of ▶ («» hides everything). */
  function setBusy(text, why = "", run = false) {
    const el = $("vxBusy"), small = document.createElement("small");
    small.textContent = why;
    el.replaceChildren(text, ...(why ? [small] : []));
    el.hidden = !text;
    el.classList.toggle("run", run);
    clearTimeout(st.busyBtn);
    // a cached answer comes at once: the small ▶ must not blink then
    if (run) st.busyBtn = setTimeout(() => $("editor").classList.add("vx-loading"), 300);
    else $("editor").classList.remove("vx-loading");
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
    const crop = JSON.stringify(o.crop || []);
    const key = `${c.clip_index}:${c.start_sec}:${c.end_sec}:${o.frame}:${focus}:${halves}:${frames}:${crop}:${o.swap ? 1 : 0}:${o.solo ? 1 : 0}`;
    if (!force && key === st.planKey && st.plan) return;
    st.planKey = key;
    const busyText = stream && !st.stream ? "Шукаю вебку на стрімі…"
      : (o.frame === "blur" || o.frame === "center") ? "Готую кадр…" : "Шукаю обличчя…";
    const why = busyText.startsWith("Шукаю обличчя") ? "щоб людина завжди була в кадрі" : "";
    setBusy(busyText, why, true);
    // a long 4K clip can take half a minute: show that the studio is working, not stuck
    const t0 = Date.now();
    clearInterval(st.busyTick);
    st.busyTick = setInterval(() => {
      if (st.planKey !== key || $("vxBusy").hidden) { clearInterval(st.busyTick); return; }
      const sec = Math.round((Date.now() - t0) / 1000);
      if (sec >= 3) setBusy(`${busyText} ${sec} с`, sec >= 10 ? "У довгому 4K-кліпі це до двох хвилин. Можна працювати далі" : why, true);
    }, 1000);
    try {
      const url = `/api/projects/${ctx.pid()}/clips/${c.clip_index}/vertical-plan?frame=${o.frame}&focus=${encodeURIComponent(focus)}&halves=${encodeURIComponent(halves)}&seg_frames=${encodeURIComponent(frames)}&crop=${encodeURIComponent(crop)}&swap=${o.swap ? 1 : 0}&solo=${o.solo ? 1 : 0}`;
      const plan = await ctx.api(url);
      if (st.planKey !== key) return;
      if (stream && (!st.stream || st.streamPid !== ctx.pid())) {
        st.stream = await ctx.api(`/api/projects/${ctx.pid()}/stream`);
        st.streamPid = ctx.pid();
      }
      st.plan = plan;
      st.words = mergeWords(plan.words || []);
      setBusy("");
      clearInterval(st.busyTick);
    } catch (e) {
      if (st.planKey !== key) return;
      st.plan = null;
      st.words = [];
      clearInterval(st.busyTick);
      setBusy(e.message === "Not Found"
        ? "Студію запущено зі старою версією. Закрий вікно студії, запусти її знову й онови сторінку (Ctrl+F5)."
        : "Попередній вигляд недоступний: " + e.message);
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
        if (t1 - t0 <= 0.0255) return x0;  // an instant switch, never half way (JUMP_SPAN in vertical_render.py)
        const u = Math.min(1, Math.max(0, (t - t0) / Math.max(0.001, t1 - t0)));
        return x0 + (x1 - x0) * u * u * (3 - 2 * u); // same ease in/out as the render
      }
    }
    return keys[keys.length - 1][1];
  }

  /** The vertical picture at clip time t from video v onto g (W×H): the phone and the filmstrip tiles draw with this. */
  function paintFrame(g, v, W, H, t) {
    v = pix(v);  // trimmed clip: only the kept part of the picture
    const vw = v.videoWidth, vh = v.videoHeight;
    const plan = st.plan ? st.plan.layout : { kind: "center", keyframes: [[0, 0.5]] };
    // «Авто» that changes along the clip: the part of the plan at this moment
    const part = plan.kind === "mix" ? (plan.parts.find((p) => t < p.t1) || plan.parts[plan.parts.length - 1]) : null;
    const lay = part ? { kind: part.kind === "one" ? "track" : part.kind, split: part.split, swapped: part.swapped, keyframes: plan.keyframes } : plan;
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
      drawChat(g, v, W, t);
    } else if (lay.kind === "split" && lay.split.length === 2) {
      lay.split.forEach(([cx0, cy0, hf0], k) => {
        const [ddx, ddy, dz] = st.half[halfKey(lay, k)] || [0, 0, 1];  // a drag in progress, over what the server planned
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

  const IDLE_DRAW_MS = 200;
  for (const ev of ["pointerdown", "keydown", "wheel", "input", "change"]) {
    document.addEventListener(ev, () => { st.touchedAt = performance.now(); }, { capture: true, passive: true });
  }
  document.addEventListener("pointermove", (e) => { if (e.buttons) st.touchedAt = performance.now(); }, { capture: true, passive: true });

  function draw() {
    const cv = $("vxCanvas");
    const g = cv.getContext("2d");
    const v = ctx.video();
    const W = cv.width, H = cv.height;
    const vw = v.videoWidth, vh = v.videoHeight;
    if (!vw || !vh || v.readyState < 2) return;
    const now = performance.now();
    if (st.lastDrawT === v.currentTime) {
      if (!v.paused) return;
      // paused and nobody touches anything: a few times a second is enough (a picture or a plan that arrives still shows);
      // drawing every frame of the screen kept the GPU busy with the effects all the time the clip stood still
      if (v.seeking) st.touchedAt = now;
      if (now - (st.touchedAt || 0) > 1000 && now - (st.drawnAt || 0) < IDLE_DRAW_MS) return;
    } else if (v.paused) st.touchedAt = now;
    st.drawnAt = now;
    st.lastDrawT = v.currentTime;
    const c = ctx.clip();
    const t = Math.max(0, v.currentTime - c.start_sec);
    paintFrame(g, v, W, H, t);
    renderFitBox();
    renderFocus(t);
    drawCaption(t, v.paused);
    const tc = `${fmtT(Editor.playPos(c, t))} / ${fmtT(Editor.playLen(c))}`;
    if ($("vxTc").textContent !== tc) { $("vxTc").textContent = tc; $("vxStrip").setAttribute("aria-valuetext", tc); }
    const dur = c.end_sec - c.start_sec;
    if (!st.scrubbing) setPlayhead(t, dur);
    if (st.fs) fsProgress(t, dur);
    if (now - (st.stripChk || 0) > 400) { st.stripChk = now; stripSync(); }
  }

  // ─── Filmstrip under the phone ─────────────────────────────────────────────
  /** A ⛓ mark on the scrub strip where a glued clip jumps to its next piece (the clip's saved cuts longer than 10 s). */
  /** The strip shows what plays: a glued clip's pieces one after another, the video between them folded away
   *  (else the strip, its tiles and the lane stretch over the whole span of the pieces, minutes of video). */
  function stripFold(c) {
    const pcs = Editor.gluePieces(c);
    const list = pcs.length > 1 ? pcs.map((p) => [p.start - c.start_sec, p.end - c.start_sec]) : [[0, c.end_sec - c.start_sec]];
    const total = Math.max(0.1, list.reduce((a, [x, y]) => a + y - x, 0));
    const pos = (t) => { let o = 0; for (const [x, y] of list) { if (t <= x) return o; if (t < y) return o + t - x; o += y - x; } return o; };
    const src = (q) => { let o = 0; for (const [x, y] of list) { if (q <= o + y - x) return x + Math.max(0, q - o); o += y - x; } return list[list.length - 1][1]; };
    return { total, pos, src };
  }
  function seamMarks(strip, dur) {
    const c = ctx.clip(), pcs = c ? Editor.gluePieces(c) : [];
    const key = pcs.length > 1 ? `${c.clip_index}:${pcs.map((p) => p.end.toFixed(1)).join()}:${dur.toFixed(1)}` : "";
    if (strip.dataset.seams === key) return;
    strip.dataset.seams = key;
    strip.querySelectorAll(".vx-seam").forEach((e) => e.remove());
    const fold = c ? stripFold(c) : null;
    pcs.slice(0, -1).forEach((p) => {
      const e = document.createElement("i");
      e.className = "vx-seam";
      e.textContent = "⛓";
      e.title = "Тут кліп переходить до наступної частини";
      e.style.left = `${Math.min(100, Math.max(0, (fold.pos(p.end - c.start_sec) / fold.total) * 100))}%`;
      strip.append(e);
    });
  }
  function setPlayhead(t, dur) {
    const sp = $("vxSph"), strip = $("vxStrip");
    const c = ctx.clip(), f = c ? stripFold(c) : null;
    sp.style.left = `${Math.min(100, Math.max(0, f ? (f.pos(t) / f.total) * 100 : 0))}%`;
    seamMarks(strip, dur);
    strip.setAttribute("aria-valuemax", dur.toFixed(1));
    strip.setAttribute("aria-valuenow", t.toFixed(1));
  }
  /** Who is shown, along the clip (Авто): [{t0, t1, who: left|right|both|swap|whole|one}] from the plan the phone uses. */
  function laneSegs(dur) {
    const lay = st.plan && st.plan.layout;
    if (!lay || !st.opts || st.opts.frame !== "auto") return [];
    // the user's marks at the moments where they really act: a stretch picked by hand stays a stretch of its own,
    // also next to one that shows the same person, so it can be picked again
    const marks = (st.opts.focus || []).map(([t, w]) => { const e = (lay.edges || []).find((x) => Math.abs(x[1] - t) < 0.01); return [e ? e[0] : t, w]; });
    const plain = lay.kind === "mix" && lay.parts && lay.parts.length ? lay.parts
      : [{ t0: 0, t1: dur, kind: { split: "split", blur: "blur" }[lay.kind] || "one", swap: lay.swap }];
    const parts = plain.flatMap((p) => {
      const pts = [p.t0, ...marks.map((m) => m[0]).filter((t) => t > p.t0 + 0.05 && t < p.t1 - 0.05), p.t1];
      return pts.slice(1).map((t1, i) => ({ ...p, t0: pts[i], t1 }));
    });
    const out = [];
    const add = (t0, t1, who) => {
      const pick = focusAt(marks, (t0 + t1) / 2);
      if (t1 - t0 <= 0.01) return;
      const last = out[out.length - 1];
      if (last && last.who === who && last.pick === pick) last.t1 = t1; else out.push({ t0, t1, who, pick });
    };
    for (const p of parts) {
      const t0 = Math.max(0, p.t0), t1 = Math.min(dur, p.t1);
      if (p.kind === "split") add(t0, t1, p.swap ? "swap" : "both");
      else if (p.kind === "blur") add(t0, t1, "whole");
      else if (!lay.two) add(t0, t1, "one");
      else {  // two people in the clip: the crop follows one of them, so the side it sits on says who
        let who = null, from = t0;
        for (let t = t0; t < t1; t += 0.2) {
          const f = focusAt(marks, t + 0.01);  // the user's own choice says it better than the side of the crop
          const ppl = peopleAt(t), x = cropX(lay.keyframes, t);
          let w = x < 0.5 ? "left" : "right";
          if (f !== "auto" && ppl.length >= 2) w = f === "swap" ? "both" : f;
          else if (ppl.length >= 3) {  // three or four people: the one nearest to the middle of the crop
            let k = 0;
            ppl.forEach((p, i) => { if (Math.abs(p[0] - x) < Math.abs(ppl[k][0] - x)) k = i; });
            w = k === 0 ? "left" : k === ppl.length - 1 ? "right" : `p${k}`;
          }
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
      else if (last && last.who === s.who && last.pick === s.pick) last.t1 = s.t1;
      else res.push({ ...s });
    }
    if (res.length) { res[0].t0 = 0; res[res.length - 1].t1 = dur; }
    return res;
  }
  const WHO_NAMES = { left: "Лівий", p1: "Середній", p2: "Третій", right: "Правий", both: "Обидва", swap: "Обидва ⇅", whole: "Весь кадр", one: "Один" };
  function stripSync() {
    const c = ctx.clip(), v = ctx.video();
    if (!c || !st.plan || !st.opts || $("edVx").hidden) return;
    const dur = c.end_sec - c.start_sec;
    const fold = stripFold(c);
    const segs = laneSegs(dur).map((s) => ({ ...s, w: fold.pos(s.t1) - fold.pos(s.t0) })).filter((s) => s.w > 0.01);  // a stretch inside the cut-out video between glued pieces is not on the strip
    const lane = $("vxLane");
    const lkey = JSON.stringify(segs.map((s) => [s.t0.toFixed(2), s.t1.toFixed(2), s.who, s.pick]));
    if (lane.dataset.key !== lkey) {
      lane.dataset.key = lkey;
      laneClose();
      st.laneSegs = segs;
      lane.hidden = !segs.length || !!st.sec;
      lane.innerHTML = segs.map((s, i) => `<button type="button" data-i="${i}" class="w-${s.who}" aria-haspopup="true" style="flex:${Math.max(0.01, s.w)}" title="${WHO_NAMES[s.who]} з ${fmtT(s.t0)} по ${fmtT(s.t1)}. Натисни, щоб змінити"><b>${WHO_NAMES[s.who]}</b></button>`).join("");
    }
    const key = JSON.stringify([ctx.pid(), c.clip_index, c.start_sec, c.end_sec, st.plan.layout, st.half, oneOf(), st.opts.frame, bgOf(), fitOf(), st.live, st.opts.stream_look, st.opts.stream_cam, st.opts.crop]);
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
    const fold = stripFold(c);
    for (let i = 0; i < n; i++) {
      if (token !== st.tilesTok) return;
      const t = fold.src(((i + 0.5) / n) * fold.total);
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
    const dur = c.end_sec - c.start_sec, f = stripFold(c);
    const t = f.src(Math.min(1, Math.max(0, (e.clientX - r.left) / Math.max(1, r.width))) * f.total);
    setPlayhead(t, dur);
    ctx.seek(c.start_sec + t);
  }
  // ─── «Кадр по секундах»: who is shown, second by second: frontend/js/vx/seconds.js ───
  let normMarks, paintRange, secSegs, secCuts, secCurSegs, commitSegHalves, secOpen, renderSec, drawSec, wireSec, wireStrip, peopleAt, laneClose;
  // ONE undo / redo for everything on every tab: the whole settings object of the clip, the cuts of the panel and the
  // video's shared stream look. Each change is noticed by comparing with the last state (see uhNote), so a tab needs no code of its own.
  const uh = { undo: [], redo: [], last: null, t: 0, timer: null };
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const uhSnap = () => ({ o: clone(st.opts), c: clone(secCuts()), l: null });
  function uhReset(keep) {
    clearTimeout(uh.timer); uh.timer = null;
    const key = `${ctx.pid()}:${ctx.clip()?.clip_index}`, same = keep && uh.key === key && !!st.opts;
    uh.key = key;
    if (same) { uh.last = JSON.stringify(uhSnap()); return; }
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
      uh.undo.push({ ...JSON.parse(uh.last), at: now });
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
    const s = from.pop(), wasFrame = st.opts.frame;
    to.push({ ...JSON.parse(uh.last), at: s.at });
    st.opts = s.o;
    st.secCuts = s.c;
    st.half = {}; st.live = null; st.secKey = ""; st.focusKey = "";
    // the word list follows the restored edits at once (the plan reload below may be slow or fail)
    const ed = st.opts.edits || {};
    for (const w of st.words) {
      const e = ed[w.id], want = e && "w" in e ? e.w : w.orig, have = w.raw !== undefined ? w.raw : w.word;
      if (want !== have) { w.word = want; delete w.raw; }
    }
    st.capKey = "";
    if (wasFrame !== st.opts.frame) { setStreamUse(st.opts.frame === "stream"); if (st.opts.frame !== "stream") st.view = "phone"; }
    uh.last = JSON.stringify(uhSnap());
    uh.t = 0;
    save();
    renderControls();
    renderNote();
    renderWordChips();
    if (hookPaneOpen()) onHookPane();
    afterLook();
    // the restored settings are saved first: the plan's words carry the saved edits (else the undone text comes back)
    flush().then(() => loadPlan(true)).then(() => { renderControls(); st.secKey = ""; });
    renderHist();
    ctx.toast(back ? "↶ Скасовано" : "↷ Повернуто");
    return true;
  }
  /** Ctrl+Z / Ctrl+Y goes through the look of the clip and the words silenced in «Перевірка» in the order they were made. */
  function stepGo(back) {
    uhNote();
    const top = (back ? uh.undo : uh.redo).slice(-1)[0], mute = Editor.muteStep(back);
    if (mute !== null && (!top || (back ? mute >= top.at : mute <= top.at))) return Editor.muteKey(back);
    return uhGo(back);
  }
  // (more of «Кадр по секундах»: who is shown, second by second: frontend/js/vx/seconds.js)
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

  /** The words on the time of the finished clip, without what is cut out (twin of pauses.remap_words): the lines must break
   *  as in the file, where words around a removed pause stand side by side. */
  function playedWords(c) {
    const cuts = Editor.cutsOf(c).map(([a, b]) => [a - c.start_sec, b - c.start_sec]), words = st.words.filter((w) => w.word);
    if (!cuts.length) return words;
    const inCut = (t) => cuts.some(([a, b]) => t > a && t < b), at = (t) => Editor.playPos(c, t);
    return words.filter((w) => !(inCut(w.start) && inCut(w.end)))
      .map((w) => ({ ...w, start: at(w.start), end: Math.max(at(w.start) + 0.05, at(w.end)) }));
  }

  /** paused: show the nearest subtitle line even in a gap, so a still preview looks like the finished clip. */
  function drawCaption(t, paused = false) {
    const el = $("vxCap");
    const s = styleOf(st.opts.style);
    platePaint(t);
    // a long story in «2 частини»: each part gets «Частина N/2» in the corner (the render draws it the same)
    const c = ctx.clip(), source = t;
    t = Editor.playPos(c, t);  // from here on: the time of the finished clip
    $("vxHook").hidden = !(st.opts.hook && (st.opts.hook_full || t < (st.opts.hook_sec === 5 ? 5 : 3)));
    const parts = c && c.kind === "story" && c.story_view === "parts";
    const pl = parts ? `Частина ${c.start_sec + source < ctx.splitOf(c) ? 1 : 2}/2` : "";
    const pe = $("vxPart");
    if (pe.hidden !== !parts) pe.hidden = !parts;
    if (pe.textContent !== pl) pe.textContent = pl;
    if (s.id === "none") { el.innerHTML = ""; return; }
    const words = playedWords(c);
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
    // «Classic»: the phrase is built once and the words only get a class, so each one can fade in
    const reveal = s.mode === "reveal";
    const said = () => el.querySelectorAll(".w").forEach((e, i) => e.classList.toggle("said", t >= ch[i].start - 0.02));
    const key = `${ci}:${reveal ? "" : wi}:${s.id}`;
    if (key === st.capKey) { if (reveal) said(); return; }
    st.capKey = key;
    buildCaption(el, s, ch, ci, wi, words);
    if (reveal) {
      void el.offsetWidth;  // the dim state is applied first, so the first word fades in too
      said();
    }
    paintCapPlates(el, s);
  }
  /** Width of words in the caption's own font, in shares of the longest line the clip allows (vertical_render.MAX_LINE_W). */
  let capMeter = null;
  function capWidths(el, texts) {
    const cs = getComputedStyle(el), max = el.clientWidth || 1;
    capMeter = capMeter || document.createElement("canvas").getContext("2d");
    capMeter.font = `${cs.fontWeight} 100px ${cs.fontFamily}`;
    const k = parseFloat(cs.fontSize) / 100 / max;
    return { w: texts.map((x) => capMeter.measureText(x).width * k), space: capMeter.measureText(" ").width * k };
  }
  /** Lines of a phrase as the clip breaks them (vertical_render.wrap_lines / balanced_lines): how many words each line holds. */
  function capRows(widths, space, balance) {
    const sum = (a) => a.reduce((x, y) => x + y, 0) + space * (a.length - 1);
    if (balance) {
      let k = 0, best = 1;
      for (let n = 1; n < widths.length; n++) { const m = Math.max(sum(widths.slice(0, n)), sum(widths.slice(n))); if (m <= 1 && (!k || m < best)) { best = m; k = n; } }
      if (k) return [k, widths.length - k];
    }
    const rows = [];
    let cur = [];
    for (const w of widths) { if (cur.length && sum([...cur, w]) > 1) { rows.push(cur.length); cur = []; } cur.push(w); }
    return [...rows, cur.length];
  }
  /** A plate of a picked colour: one per line, square or round, as in the clip (`plates` in vertical_render.build_ass).
   *  In em, so they grow with the phone. «Блок» and «Classic» without a picked colour draw their own plates in CSS. */
  function paintCapPlates(el, s) {
    if ($("vxPhone").dataset.preset !== "plate") return;
    // the letters' own boxes only: a word's yellow plate or the padding of «Блок» must not widen the plate
    const range = document.createRange(), rects = [], walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) { if (walk.currentNode.data.trim()) { range.selectNodeContents(walk.currentNode); rects.push(...range.getClientRects()); } }
    const host = el.getBoundingClientRect(), cs = getComputedStyle(el), em = parseFloat(cs.fontSize), lh = parseFloat(cs.lineHeight) / em;
    const lines = [];
    for (const r of rects.filter((x) => x.width > 1)) {
      const mid = (r.top + r.bottom) / 2, l = lines.find((x) => Math.abs(x.mid - mid) < (lh * em) / 2);
      if (l) { l.left = Math.min(l.left, r.left); l.right = Math.max(l.right, r.right); } else lines.push({ mid, left: r.left, right: r.right });
    }
    const pad = s.id === "box" ? (16 / 72) * lh : 0.16 * lh;
    const px = s.id === "classic" ? 0.44 : pad, py = s.id === "classic" ? Math.max(0.12, (1.96 - lh) / 2) : pad * 0.55;
    const radius = Math.max(s.id === "classic" ? 0.1 : 0, st.opts.round ? (lh + 2 * py) * 0.32 : 0), e = (v) => `${v.toFixed(3)}em`;
    for (const r of lines) for (const kind of ["vx-cpe", "vx-cp"]) {  // all edges under all fills: neighbouring lines are one shape
      const p = document.createElement("i");
      p.className = kind;
      p.style.cssText = `left:${e((r.left - host.left) / em - px)};top:${e((r.mid - host.top) / em - lh / 2 - py)};width:${e((r.right - r.left) / em + 2 * px)};height:${e(lh + 2 * py)};border-radius:${e(radius)}`;
      el.append(p);
    }
  }
  function buildCaption(el, s, ch, ci, wi, words) {
    const reveal = s.mode === "reveal", co = st.opts.caps;
    const starts = new Set();  // «З великої»: a capital only for the first word of a sentence
    words.forEach((x, n) => { if (!n || /[.!?…]$/.test(words[n - 1].word)) starts.add(x); });
    const up = (x, w) => (co === "up" ? x.toUpperCase() : co === "low" ? x.toLowerCase() : co === "cap" ? (starts.has(w) ? x.charAt(0).toUpperCase() + x.slice(1).toLowerCase() : x.toLowerCase())
      : ["hl", "one", "gold", "neon", "pod", "pop", "yellow"].includes(s.id) ? x.toUpperCase() : x);
    if (reveal) {
      el.innerHTML = `<span class="boxed">${ch.map((w) => `<span class="w">${escapeText(up(w.word, w))}</span>`).join(" ")}</span>`;
      return;
    }
    if (s.mode === "none") {
      el.innerHTML = s.id === "box" ? `<span class="boxed">${escapeText(ch.map((w) => up(w.word, w)).join(" "))}</span>` : escapeText(ch.map((w) => up(w.word, w)).join(" "));
      return;
    }
    if (s.mode === "lines") {
      // «Неон», «Двоколір»: two lines of about equal width; «Подкаст»: lines filled up. The first line is in the
      // accent colour, a key word of a later line too. Lines break by real letter widths, as in the renderer.
      const m = capWidths(el, ch.map((w) => up(w.word, w))), rows = [];
      let at = 0;
      for (const n of capRows(m.w, m.space, !s.full)) { rows.push(ch.slice(at, at + n)); at += n; }
      el.dataset.alt = s.cycle && ci % 2 ? "1" : "";
      el.innerHTML = rows.map((ws, r) => `<span class="ln">${ws.map((w) => `<span class="w${s.cycle ? (ch.indexOf(w) === wi ? " on" : "") : r === 0 || w.key ? " hot" : ""}">${escapeText(up(w.word, w))}</span>`).join(" ")}</span>`).join("");
      if (s.id === "neon" && $("vxPhone").dataset.preset !== "plate") {  // the clip's two halos under the letters: thick blurred edges of the same words
        const lines = el.innerHTML;
        el.insertAdjacentHTML("beforeend", `<b class="halo wide" aria-hidden="true">${lines}</b><b class="halo" aria-hidden="true">${lines}</b>`);
      }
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

  // ─── «Стрім: вебка + гра»: frontend/js/vx/stream.js ───
  let cropOf, pix, renderCrop, wireCrop;  // «Обрізка джерела»: frontend/js/vx/crop.js
  let streamOn, look, curSp, sceneAt, scenePlan, drawStream, renderStream, renderSel, resetSel, liveLook, undoLook, renderHist, commitLook, afterLook, applyToAll, dropOwn, camOf, faceOf, camC, faceC, lookC, fullPt, drawSource, saveStream, redetect, setView, startDrag, placeBoxes;
  let drawChat, renderChat, wireChat, chatBox, saveChatBox;  // «Чат» on a stream clip: frontend/js/vx/chat.js
  const HANDLE_IN = 52;
  function handlePoints([px, py, pw, ph]) {
    const cx = (v) => clampN(v, HANDLE_IN, OW - HANDLE_IN), cy = (v) => clampN(v, HANDLE_IN, OH - HANDLE_IN);
    return [["nw", cx(px), cy(py)], ["ne", cx(px + pw), cy(py)], ["sw", cx(px), cy(py + ph)], ["se", cx(px + pw), cy(py + ph)]];
  }
  // (more of «Стрім: вебка + гра»: frontend/js/vx/stream.js)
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
    try { ph.setPointerCapture(e.pointerId); } catch (_) { /* pointer already released */ }
    const sp = curSp(), lk = look(), cam = camC();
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
        { const [gx, gy] = fullPt([clampN(start.gx - (dx / pw) * sw, 0, 1), clampN(start.gy - (dy / phh) * sh, 0, 1)]); liveLook({ game_x: clampN(gx, 0, 1), game_y: clampN(gy, 0, 1) }); }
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
    try { ph.setPointerCapture(e.pointerId); } catch (_) { /* pointer already released */ }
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

  /** Playing: is there anything new to draw? The video has 24-60 pictures a second, the screen may ask 144 times. */
  function nothingNew(v) {
    if (!v.requestVideoFrameCallback) return false;
    if (!st.frameWatch) {
      const seen = () => { st.newFrame = true; v.requestVideoFrameCallback(seen); };
      st.frameWatch = st.newFrame = true;
      v.requestVideoFrameCallback(seen);
    }
    const now = performance.now();
    // a drag or a setting answers on every screen frame; 100 ms: never frozen, even if the browser reports no frames
    const rest = !v.paused && !st.newFrame && now - (st.touchedAt || 0) > 1000 && now - (st.loopAt || 0) < 100;
    if (!rest) { st.newFrame = false; st.loopAt = now; }
    return rest;
  }

  function loop() {
    st.raf = 0;
    if ($("edVx").hidden || $("editor").hidden) return;
    if (nothingNew(ctx.video())) { startLoop(); return; }
    if (st.view === "frame") drawSource(); else { draw(); if (st.sec) drawSec(); }
    st.raf = requestAnimationFrame(loop);
  }
  function startLoop() { if (!st.raf) st.raf = requestAnimationFrame(loop); }

  // ─── Rendering & downloads ─────────────────────────────────────────────────
  // «Скачати … ▾», the menu and the progress of every download: frontend/js/vx/dl.js
  let paintDl, wireDl;
  // «Вибрати кілька»: pick clips on the strip or in the list and download them together: frontend/js/vx/pick.js
  let paintReady = () => {}, paintPick = () => {}, pickState = () => false, pickMenu = () => false;

  // ─── «Заголовок»: three title ideas from the AI: frontend/js/vx/ideas.js ───
  let renderIdeas, fetchIdeas, sendWish, wishTyped, showStep, rememberTitle, pickIdea, onHookPane, hookPaneOpen;
  // ─── Emoji in the title: the same pictures as the render, and the picker: frontend/js/vx/emoji.js ───
  let emojiHtml = escapeText;
  // ─── «Шаблони»: named looks, offered per framing: frontend/js/vx/tpl.js ───
  let clipMode, tplMode, tplMatch, loadTemplates, renderTemplates, applyTemplate, saveTemplate, deleteTemplate, tplPrev, renderTplMine, saveFormOpen, openTplModal, closeTplModal, tplPreview, tplPreviewEnd;
  // ─── Several clips «В роботі» at once ──────────────────────────────────────
  const kept = () => ctx.clips().filter((c) => c.review_status === "keep").sort((a, b) => (b.rank_score ?? 0) - (a.rank_score ?? 0));
  /** «1 кліп», «3 кліпи», «7 кліпів» */
  const undoneWord = (n) => (n % 10 === 1 && n % 100 !== 11 ? "кліп"
    : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? "кліпи" : "кліпів");
  /** «Не вдалося зробити 1 кліп: «Назва» — причина» (the others were made): the first two by name. */
  function failedNote(failed) {
    const n = failed.length;
    const named = failed.slice(0, 2).map((f) => `«${f.title || "Кліп " + f.clip_index}» — ${f.error}`).join("; ");
    return `Не вдалося зробити ${n} ${undoneWord(n)}: ${named}${n > 2 ? `; і ще ${n - 2}` : ""}`;
  }
  function zipDoneToast(j) {
    const failed = j.failed || [];
    if (failed.length) ctx.toast(`Архів готовий, але без частини кліпів. ${failedNote(failed)}`, true);
    else ctx.toast("Архів готовий");
  }
  /** Clips nobody touched yet get, before they are rendered all together, the look the phone would show for them (style, height,
   *  title): else the archive would hold the studio's plain look and one clip downloaded by itself another one. */
  async function saveUntouched(list = kept()) {
    const bare = list.filter((c) => !Object.keys(c.vertical_opts || {}).length);
    if (!bare.length) return;
    const s = await ctx.api(`/api/projects/${ctx.pid()}/stream?detect=false`).catch(() => ({}));
    const net = window.VxSafe && window.VxSafe.get();
    for (const c of bare) {
      const o = JSON.parse(JSON.stringify(optsFor(c)));
      if (s.known && s.use && s.cam && o.frame === "auto") o.frame = "stream";  // the server knows it is a stream, this browser does not
      o.safe = net || null;
      await ctx.patch({ vertical_opts: o }, true, c);
    }
  }
  // ─── Public ────────────────────────────────────────────────────────────────
  /** Called when the selected clip changes or its bounds change. */
  /** sound: only the silenced words of the open clip changed, so the steps of Ctrl+Z stay. */
  function onClip(sound = false) {
    const c = ctx && ctx.clip();
    if (!c) return;
    flush();
    st.opts = optsFor(c);
    if (allFrame) allFrame.adoptImage();
    { const net = window.VxSafe && window.VxSafe.get(); if ((st.opts.safe || null) !== net) { st.opts.safe = net; save(); } }  // the remembered safe zone (or «Вимк») applies to every clip you open
    st.plan = null;
    st.planKey = "";
    st.words = [];
    st.selWord = null;
    st.secCuts = [];
    st.secSel = null;
    if (st.sec) secOpen(false);
    laneClose();
    if (st.streamPid !== ctx.pid()) { st.stream = null; st.streamPid = ""; }
    st.live = null;
    uhReset(sound === true);
    autoStream();
    if (resetClean) resetClean();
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
    // step 2 may still be hidden when the saved width is read (no size yet): then the window without the left rail counts
    const maxW = () => Math.max(MIN, Math.min(820, Math.round((studio.clientWidth || window.innerWidth - 230) * 0.6)));
    const apply = (w) => {
      if (w == null) studio.style.removeProperty("--vx-side");
      else studio.style.setProperty("--vx-side", Math.max(MIN, Math.min(maxW(), Math.round(w))) + "px");
    };
    const save = () => { try { const v = studio.style.getPropertyValue("--vx-side"); v ? localStorage.setItem(KEY, parseInt(v, 10)) : localStorage.removeItem(KEY); } catch (_) { /* no storage */ } };
    try { const w = parseInt(localStorage.getItem(KEY), 10); if (w) apply(w); } catch (_) { /* no storage */ }
    // until the first drag, the grip pulses a few times so it is clear it can be taken
    try { if (!localStorage.getItem("studio-vx-side-seen")) h.classList.add("hint"); } catch (_) { /* no storage */ }
    const seen = () => { h.classList.remove("hint"); try { localStorage.setItem("studio-vx-side-seen", "1"); } catch (_) { /* no storage */ } };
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
    // the tabs' own parts (frontend/js/vx/*.js): built once, with the kit of shared state and helpers
    const K = { ctx, syncColors };
    Object.assign(K, { $, FONTS, STYLES, TEMPLATE_FIELDS, TILE, escapeText, flush, kept, lookPos, onClip, paintPhoneLook, renderWordChips, save, setOpt, st, startLoop, streamVideos, styleOf, writeTemplate});
    ({ fxOf, buildFx, renderFx, platePaint } = VxParts.fx(K));
    Object.assign(K, { fxOf, buildFx, renderFx });
    ({ buildMusic, renderMusic } = VxParts.music(K));
    Object.assign(K, { buildMusic, renderMusic });
    Object.assign(K, { repaintHook: () => { if (st.opts) { setHookText($("vxHook"), hookCase(st.opts, st.opts.hook_text || ctx.clip().title || ""), "t" in $("vxHook").dataset); syncHookWrap(st.opts, st.opts.hook_text || ctx.clip().title || "", parseFloat($("vxHook").style.top) || 9.9); } renderIdeas && renderIdeas(); } });
    ({ emojiHtml } = VxParts.emoji(K));
    Object.assign(K, { emojiHtml });
    ({ renderIdeas, fetchIdeas, sendWish, wishTyped, showStep, rememberTitle, pickIdea, onHookPane, hookPaneOpen } = VxParts.ideas(K));
    Object.assign(K, { renderIdeas, fetchIdeas, rememberTitle, pickIdea, onHookPane, hookPaneOpen });
    ({ clipMode, tplMode, tplMatch, loadTemplates, renderTemplates, applyTemplate, saveTemplate, deleteTemplate, tplPrev, renderTplMine, saveFormOpen, openTplModal, closeTplModal, tplPreview, tplPreviewEnd } = VxParts.tpl(K));
    Object.assign(K, { clipMode, tplMode, tplMatch, loadTemplates, renderTemplates, applyTemplate, saveTemplate, deleteTemplate, tplPrev, renderTplMine, saveFormOpen, openTplModal, closeTplModal, tplPreview, tplPreviewEnd });
    Object.assign(K, { ctx, $, FONTS, FONT_SCRIPTS, LOOK_DEFAULT, NICK_STYLES, OH, OW, SIZE_KEYS, cleanLook, cropX, escapeText, fmtLine, fmtT, fxOf, handlePoints, loadPlan, r4, renderControls, save, setOpt, setPlayhead, showGuides, snapRect, st, streamPlan, stripSeek, stripSync, uh, uhGo, uhNote, uhQueue });
    ({ cropOf, pix, renderCrop, wireCrop } = VxParts.crop(K));
    Object.assign(K, { cropOf, pix, renderCrop, wireCrop });
    ({ wireSrt, resetClean } = VxParts.srt(K));
    Object.assign(K, { hookColors });
    Object.assign(K, { zipDoneToast, undoneWord, saveUntouched, failedNote });
    ({ paintDl, wireDl, dlKind: K.dlKind } = VxParts.dl(K));
    Object.assign(K, { paintDl });
    Object.assign(K, VxParts.ready(K));
    paintReady = K.paintReady;
    wireDl();
    ({ paintPick, pickState, pickMenu } = VxParts.pick(K));
    ({ renderQuick, wireQuick } = VxParts.quick(K));
    wireQuick();
    ({ GRAB_PX, fitOf, fitNow, setFit, renderFit, renderFitBox, fitCornerAt, fitDown, fitWheel } = VxParts.fit(K));
    Object.assign(K, { GRAB_PX, fitOf, fitNow, setFit, renderFit, renderFitBox, fitCornerAt, fitDown, fitWheel });
    ({ bgOf, drawBg, renderBg, setBg, bgSwitch, uploadBg } = VxParts.bg(K));
    Object.assign(K, { bgOf, drawBg, renderBg, setBg, uploadBg });
    Object.assign(K, { optsFor });
    allFrame = VxParts.allframe(K);
    VxParts.allfx(K);
    ({ HALF_KEYS, halfKey, swapHalves, renderSwap, splitNow, composeHalf, commitHalves, resetHalves, splitDown, oneNow, oneCrop, oneOf, oneDown, oneWheel, splitWheel } = VxParts.halves(K));
    Object.assign(K, { HALF_KEYS, halfKey, swapHalves, renderSwap, splitNow, composeHalf, commitHalves, resetHalves, splitDown, oneNow, oneCrop, oneOf, oneDown, oneWheel, splitWheel });
    ({ focusAt, renderFocus, setFocus, setFocusList, soloDefault } = VxParts.focus(K));
    Object.assign(K, { focusAt, renderFocus, setFocus, setFocusList });
    ({ renderFont, wireFont } = VxParts.fonts(K));
    Object.assign(K, { renderFont, wireFont });
    ({ streamOn, look, curSp, sceneAt, scenePlan, drawStream, renderStream, renderSel, resetSel, liveLook, undoLook, renderHist, commitLook, afterLook, applyToAll, dropOwn, camOf, faceOf, camC, faceC, lookC, fullPt, drawSource, saveStream, redetect, setView, startDrag, placeBoxes } = VxParts.stream(K));
    Object.assign(K, { streamOn, look, curSp, sceneAt, scenePlan, drawStream, renderStream, renderSel, resetSel, liveLook, undoLook, renderHist, commitLook, afterLook, applyToAll, dropOwn, camOf, faceOf, camC, faceC, lookC, fullPt, drawSource, saveStream, redetect, setView, startDrag, placeBoxes });
    ({ drawChat, renderChat, wireChat, chatBox, saveChatBox } = VxParts.chat(K));
    Object.assign(K, { renderChat, chatBox, saveChatBox });
    wireChat();
    ({ normMarks, paintRange, secSegs, secCuts, secCurSegs, commitSegHalves, secOpen, renderSec, drawSec, wireSec, wireStrip, peopleAt, laneClose } = VxParts.seconds(K));
    Object.assign(K, { normMarks, paintRange, secSegs, secCuts, secCurSegs, commitSegHalves, secOpen, renderSec, drawSec, wireSec, wireStrip, peopleAt, laneClose });
    wireSideResize();
    // the nick is measured with the same fonts the render uses: load them before the first measure
    if (document.fonts && document.fonts.load) {
      Promise.all(Object.values(NICK_STYLES).map(([wt, font, size]) => document.fonts.load(`${wt} ${size}px "${font}"`).catch(() => null)))
        .then(() => { st.spMemo = null; st.fontsReady = true; });
    }
    wireFont("vxFont");
    wireFont("vxHookFont");
    wireSpeed();
    $("vxStyle").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      // «Classic» and «Жовте слово» are whole looks copied from samples: a font, colours or lettering left from
      // another style would break them. Size and height stay; each of these can be changed again afterwards.
      if (["classic", "yellow", "ylow"].includes(b.dataset.v) && st.opts.style !== b.dataset.v) Object.assign(st.opts, { font: null, color: null, text: null, preset: null, plate_bg: null, stroke: null, round: false, caps: null, light: false, ital: false, under: false });
      setOpt("style", b.dataset.v);
    });
    $("vxFrame").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setOpt("frame", b.dataset.v); });
    $("vxFocusPick").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setFocus(b.dataset.v); });
    $("vxTl").addEventListener("click", (e) => {
      const r = $("vxTl").getBoundingClientRect(), c = ctx.clip();
      ctx.video().currentTime = c.start_sec + Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * (c.end_sec - c.start_sec);
    });
    $("vxHalvesReset").addEventListener("click", resetHalves);
    $("vxSwap").addEventListener("click", swapHalves);
    const helpPop = (on) => { $("vxHelpPop").hidden = !on; $("vxHelpBtn").setAttribute("aria-expanded", String(on)); };
    $("vxHelpBtn").addEventListener("click", (e) => { e.stopPropagation(); helpPop($("vxHelpPop").hidden); });
    document.addEventListener("click", (e) => { if (!$("vxHelpPop").hidden && !e.target.closest("#vxHelpPop")) helpPop(false); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("vxHelpPop").hidden) { helpPop(false); $("vxHelpBtn").focus(); } });
    $("vxBgMode").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.v === "image" && !(st.opts.bg || {}).image) $("vxBgFile").click();
      setBg({ mode: b.dataset.v });
    });
    $("vxBgOn").addEventListener("change", (e) => bgSwitch(e.target.checked));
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
    $("vxNick").addEventListener("input", (e) => { $("vxNickStyle").hidden = !e.target.value.trim(); liveLook({ nick: e.target.value }); });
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
    $("vxLookAll").addEventListener("click", applyToAll);
    $("vxLookDrop").addEventListener("click", dropOwn);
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
      if (stepGo(!redo) || Editor.shapeKey(!redo)) { e.preventDefault(); e.stopImmediatePropagation(); }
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
    $("vxGameB").addEventListener("wheel", (e) => {
      e.preventDefault();
      liveLook({ game_zoom: clampN(Math.round((look().game_zoom + (e.deltaY < 0 ? 0.1 : -0.1)) * 100) / 100, 1, 3) });
      clearTimeout(st.wheelTimer);
      st.wheelTimer = setTimeout(() => { const l = st.live; st.live = null; if (l) commitLook(l); }, 500);
    }, { passive: false });
    $("vxView").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setView(b.dataset.v); });
    $("vxCamFind").addEventListener("click", redetect);
    $("vxCamOff").addEventListener("click", () => saveStream({ cam: null }));
    $("vxCamMark").addEventListener("click", () => {
      if (st.stream && !camOf()) saveStream({ cam: [0.02, 0.66, 0.26, 0.3] });
      setView("frame");
    });
    $("vxFed").addEventListener("pointerdown", startDrag);
    $("vxPos").addEventListener("pointerdown", syncPosMax);
    $("vxPos").addEventListener("input", (e) => { $("vxCap").style.top = `${e.target.value}%`; });
    $("vxPos").addEventListener("change", (e) => setOpt("pos", Number(e.target.value)));
    $("vxHookOn").addEventListener("change", (e) => setOpt("hook", e.target.checked));
    $("vxHookAll").addEventListener("click", hookForAll);
    $("vxSize").addEventListener("input", (e) => { $("vxPhone").style.setProperty("--vx-s", e.target.value / 100); st.capKey = ""; });
    ["vxPos", "vxSize", "vxHookPos", "vxHookSize", "vxHookLh", "vxFitZoom"].forEach(wireNum);
    $("vxSize").addEventListener("change", (e) => setOpt("size", Number(e.target.value) / 100));
    $("vxHookSize").addEventListener("input", (e) => { $("vxPhone").style.setProperty("--vx-hs", e.target.value / 100); paintHookPlates(); if (st.opts) syncHookWrap({ ...st.opts, hook_size: e.target.value / 100 }, st.opts.hook_text || ctx.clip().title || "", parseFloat($("vxHook").style.top) || 9.9); });
    $("vxHookLh").addEventListener("input", () => requestAnimationFrame(paintHookPlates));
    if (window.ResizeObserver) { const ro = new ResizeObserver(() => paintHookPlates()); ro.observe($("vxPhone")); ro.observe($("vxHook")); } // the phone is scaled with the window
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(paintHookPlates);
    if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener("loadingdone", () => { st.capKey = ""; paintHookPlates(); }); // lines are measured in the real font
    $("vxHookPos").addEventListener("input", (e) => { $("vxHook").style.top = `${e.target.value}%`; if (st.opts) syncHookWrap(st.opts, st.opts.hook_text || ctx.clip().title || "", Number(e.target.value)); });
    $("vxHookPos").addEventListener("change", (e) => setOpt("hook_pos", Number(e.target.value)));
    $("vxHookSize").addEventListener("change", (e) => setOpt("hook_size", Number(e.target.value) / 100));
    wireColorFields();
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
      $(`${pre}Cfg`).addEventListener("click", () => {
        const box = $(`${pre}Opts`);
        box.hidden = !box.hidden;
        $(`${pre}Cfg`).setAttribute("aria-expanded", String(!box.hidden));
      });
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
    $("vxHookDur").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { if (b.dataset.v === "5") st.opts.hook_sec = 5; else delete st.opts.hook_sec; setOpt("hook_full", b.dataset.v === "all"); } });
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
    loadTemplates();
    $("vxIdeaList").addEventListener("click", (e) => { const b = e.target.closest("button[data-i]"); if (b) pickIdea(Number(b.dataset.i)); });
    $("vxIdeaMore").addEventListener("click", () => fetchIdeas());
    $("vxWish").addEventListener("submit", (e) => { e.preventDefault(); sendWish(); });
    $("vxWishText").addEventListener("input", wishTyped);
    $("vxWishQuick").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) fetchIdeas(b.textContent.trim()); });
    $("vxWishSteps").addEventListener("click", (e) => { const b = e.target.closest("button[data-s]"); if (b) showStep(Number(b.dataset.s)); });
    $("vxHookText").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.target.blur(); } e.stopPropagation(); });
    // Scrub through the clip under the preview
    wireStrip();
    wireSec();
    wireCrop();
    wireSrt();
    allFrame.wireAll();
    wireWordSearch();
    $("vxWords").addEventListener("click", (e) => { const b = e.target.closest("button[data-i]"); if (b) openWordEdit(Number(b.dataset.i)); });
    for (const b of document.querySelectorAll("#vxWedit .vx-wseg button")) {
      b.addEventListener("click", () => { st.wMode = st.wMode === b.dataset.m ? null : b.dataset.m; renderWordMode(); });
    }
    window.addEventListener("resize", placeWordEdit);
    $("vxWsave").addEventListener("click", () => applyWordEdit("save"));
    $("vxWdel").addEventListener("click", () => applyWordEdit("del"));
    $("vxWreset").addEventListener("click", () => applyWordEdit("reset"));
    $("vxWinput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); applyWordEdit("save"); }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeWordEdit(); }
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
      stream: curSp(), server: st.plan && st.plan.layout.stream, cam: camOf(), view: st.view,
      look: st.opts && st.opts.frame === "stream" ? look() : null,
      sec: { open: !!st.sec, segs: st.opts ? secCurSegs().map((x) => [x.t0, x.t1, x.who]) : [], marks: st.opts ? st.opts.focus : [] },
      strip: { tiles: $("vxTiles").children.length, done: !!st.tilesKey && st.tilesDone === st.tilesKey, lane: [...$("vxLane").children].map((e) => e.textContent), laneHidden: $("vxLane").hidden } };
  }

  /** The preview's plan for a look (tests compare it with streamer.plan). */
  function twin(lk) { return st.stream ? streamPlan(camC(), faceC(), st.plan.src.w, st.plan.src.h, lookC(lk)) : null; }

  /** Another settings tab: the frame on the phone stays only on the text that tab is about. */
  function onTab(t) { if (st.tsel && TEXT_EL[st.tsel][3] !== t) selectText(null); }

  // parts of tabs exist only after attach(): reach them through wrappers
  /** A new text of the title on the video (the tab «Перевірка» stars it out); Ctrl+Z brings the old one back. */
  function setTitle(text) { if (st.opts) setOpt("hook_text", text); }

  return { setTitle, flush, paintRange: (...a) => paintRange(...a), normMarks: (...a) => normMarks(...a), secSegs: (...a) => secSegs(...a), attach, onClip, onShow, onHookPane: (...a) => onHookPane(...a), onTab, paintPick: () => { paintPick(); paintReady(); }, pickState: (s) => pickState(s), pickMenu: (e, c) => pickMenu(e, c), state, tabKeys: TAB_KEYS, plan: () => st.plan && st.plan.layout, twin, tplPrev: (...a) => tplPrev(...a) };
})();
