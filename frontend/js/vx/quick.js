/* vx/quick.js — «Швидко»: ready looks beside the phone, one click sets the subtitles and the title
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). Each framing (Авто / Весь кадр / Стрім) has its own four looks and a click never
 * changes the framing. Right click on a look: keep what is on the screen in its place, or bring the ready one back.
 * The ready looks touch only the keys in PLAIN; the user's own ones also bring the effects they were saved with.
 * The title text, word edits, music and the framing by hand always stay as they are. */
window.VxParts = window.VxParts || {};
VxParts.quick = (K) => {
  const { ctx, $, TILE, st, setOpt, flush, escapeText, styleOf } = K;
  // the plain look: a font or colours left from another style would break a ready one
  const PLAIN = { pos: null, size: 1, color: null, text: null, round: false, stroke: null, font: null, caps: null, ital: false, under: false, light: false,
    preset: null, plate_bg: null, hook: true, hook_style: "white", hook_size: 1, hook_round: true, hook_stroke: null, hook_pos: null, hook_font: null,
    hook_caps: null, hook_ital: false, hook_under: false, hook_light: false, hook_preset: null, hook_lh: null, hook_color: null, hook_fg: null, hook_plate: null };
  const DUO = { style: "one", size: 0.75, hook_style: "duo", hook_font: "oswald", hook_size: 1.65, hook_color: "FF9F1C" };
  const YELLOW_TITLE = { hook_style: "outline", hook_preset: "oy", hook_font: "fira", hook_size: 1.5, hook_ital: true };
  const TALK = { style: "hl", hook_preset: "wbk" }, STANDUP = { style: "yellow", hook_preset: "yel" }, CLEAN = { style: "min", hook: false };
  // «Весь кадр»: the title stands over the picture and the subtitles under it, on the blurred bands
  const BANDS = { pos: 78, hook_pos: 13 };
  const LOOKS = {
    auto: [
      { id: "talk", name: "Інтерв’ю", set: TALK, tip: "Субтитри «Хайлайт», заголовок на білій плашці" },
      { id: "standup", name: "Стендап", set: STANDUP, tip: "Субтитри «Жовте слово», заголовок на жовтій плашці" },
      { id: "low", name: "Знизу", set: { style: "ylow", size: 0.75, pos: 82, ...YELLOW_TITLE, hook_pos: 46 }, tip: "Жовтий заголовок під обличчям, субтитри внизу" },
      { id: "clean", name: "Чисто", set: CLEAN, tip: "Спокійні субтитри, без заголовка" },
    ],
    blur: [
      { id: "talk", name: "Інтерв’ю", set: { ...TALK, size: 0.75, hook_size: 1.2, ...BANDS }, tip: "Заголовок на білій плашці над кадром, «Хайлайт» під кадром" },
      { id: "classic", name: "Класика", set: { style: "classic", size: 0.75, ...YELLOW_TITLE, ...BANDS }, tip: "Жовтий заголовок над кадром, класичні субтитри під кадром" },
      { id: "duo", name: "Двоколір", set: { ...DUO, ...BANDS }, tip: "Двоколірний заголовок над кадром, по одному слову під кадром" },
      { id: "clean", name: "Чисто", set: { ...CLEAN, pos: 78 }, tip: "Спокійні субтитри під кадром, без заголовка" },
    ],
    stream: [
      { id: "stream", name: "Стрім", set: { style: "kar", hook_preset: "pur" }, tip: "Субтитри «Караоке», заголовок на фіолетовій плашці" },
      { id: "duo", name: "Двоколір", set: DUO, under: true, tip: "Двоколірний заголовок під вебкою, по одному слову внизу" },
      { id: "standup", name: "Жовтий", set: { ...STANDUP, size: 0.75, hook_size: 1.3 }, under: true, tip: "Заголовок на жовтій плашці під вебкою, «Жовте слово» внизу" },
      { id: "clean", name: "Чисто", set: CLEAN, tip: "Спокійні субтитри, без заголовка" },
    ],
  };
  const MODE_NAME = { auto: "Авто", blur: "Весь кадр", stream: "Стрім" };
  const family = (frame) => (["blur", "center"].includes(frame) ? "blur" : frame === "stream" ? "stream" : "auto");
  const mode = () => family(st.opts && st.opts.frame);
  const DEFAULTS = { size: 1, hook_size: 1, hook_style: "white" };

  let own = {};  // the user's looks: {"blur:talk": {opts}}, from the server
  const ownOf = (id, m = mode()) => own[`${m}:${id}`] || null;
  const lookOf = (id) => LOOKS[mode()].find((q) => q.id === id);
  /** What a look puts on the clip (without the effects). */
  function wantOf(q) {
    const mine = ownOf(q.id);
    if (mine) { const { fx: _fx, ...rest } = mine; return { ...PLAIN, hook_sec: null, hook_full: false, ...rest }; }
    const want = { ...PLAIN, ...q.set };
    const sp = q.under && K.curSp && K.curSp();
    const cam = sp && sp.layout === "top" && sp.parts.find((p) => p.role === "cam");
    // webcam on top: the title goes right under it, wherever its edge is; other layouts place both by themselves
    if (cam) Object.assign(want, { hook_pos: Math.round((100 * (cam.dst[1] + cam.dst[3])) / K.OH) + 3, pos: 84 });
    return want;
  }
  const fxKey = (fx) => JSON.stringify({ ...K.fxOf({ fx }), plate: null });
  /** Lit while the clip looks like it. The heights do not count: a text moved a little is still the same look. */
  function isOn(q, o) {
    const want = wantOf(q), mine = ownOf(q.id);
    if (mine && mine.fx && fxKey(mine.fx) !== fxKey(o.fx)) return false;
    return Object.keys(want).every((k) => {
      if (k === "pos" || k === "hook_pos") return true;
      if (!want.hook && k.startsWith("hook_")) return true;  // no title: its look does not matter
      return (o[k] || DEFAULTS[k] || null) === (want[k] || DEFAULTS[k] || null);  // an absent key, null and false all mean «not set»
    });
  }

  /** The small picture: the framing, where the title stands and its colours, the subtitles in their style. */
  function pic(q, m) {
    const w = ownOf(q.id) || { ...PLAIN, ...q.set };
    const sid = styleOf(w.style).id === w.style ? w.style : w.style === "none" ? "none" : "hl";
    const [bg, fg] = w.hook_style === "duo" ? ["", w.hook_color || "FF9F1C"] : K.hookColors(w);
    const at = w.hook_pos ?? (m === "stream" && q.under ? 40 : 8);
    const title = w.hook === false ? "" : `<em class="${bg ? "" : "bare"}" style="top:${Math.min(56, Math.max(6, at))}%;color:#${fg};${bg ? `background:#${bg}` : ""}">Заголовок</em>`;
    return `<i class="vx-qpic m-${m}" aria-hidden="true">${title}<span class="vx-tile vx-t-${sid}">${TILE[sid]}</span></i>`;
  }

  let drawn = "";
  function renderQuick() {
    if (!st.opts) return;
    const m = mode(), key = m + JSON.stringify(own);
    if (key !== drawn) {
      drawn = key;
      closeMenu();
      $("vxQuick").innerHTML = "<span>Швидко</span>" + LOOKS[m].map((q) => {
        const mine = ownOf(q.id);
        return `<button type="button" data-q="${q.id}" data-v="${q.id}" aria-haspopup="menu" aria-pressed="false" title="${mine ? "Твій вигляд" : q.tip}. Права клавіша: налаштувати під себе">` +
          `${pic(q, m)}<b>${escapeText(q.name)}${mine ? '<span class="vx-qown" title="Змінено тобою"></span>' : ""}</b></button>`;
      }).join("");
    }
    $("vxQuick").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(isOn(lookOf(b.dataset.q), st.opts))));
  }
  function apply(id) {
    const q = lookOf(id);
    if (!q || !st.opts) return;
    const want = wantOf(q), mine = ownOf(id);
    Object.assign(st.opts, want);
    if (mine && mine.fx) st.opts.fx = { ...K.fxOf(mine), plate: (st.opts.fx || {}).plate || null };  // the plate belongs to the clip
    setOpt("style", want.style);
  }

  // ─── The user's own looks ──────────────────────────────────────────────────
  async function send(method, m, id, opts) {
    const r = await ctx.api(`/api/quick-looks/${m}/${id}`, method === "DELETE" ? { method }
      : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ opts }) });
    own = r.looks || {};
    renderQuick();
  }
  async function change(id, opts, done) {
    const m = mode(), before = ownOf(id, m);
    try {
      await flush();
      await send(opts ? "PUT" : "DELETE", m, id, opts);
      ctx.toastUndo(done, () => send(before ? "PUT" : "DELETE", m, id, before).catch((e) => ctx.toast(e.message, true)));
    } catch (e) { ctx.toast(e.message, true); }
  }
  const keepLook = (id) => change(id, st.opts, `«${lookOf(id).name}» для «${MODE_NAME[mode()]}» тепер виглядає так, як цей кліп`);
  const dropLook = (id) => change(id, null, `«${lookOf(id).name}» знову початковий`);

  function closeMenu(back = false) {
    const m = $("vxQuickMenu");
    if (m.hidden) return;
    const id = m.dataset.q;
    m.hidden = true;
    if (back) $("vxQuick").querySelector(`[data-q="${id}"]`)?.focus({ preventScroll: true });
  }
  function openMenu(b, e) {
    const m = $("vxQuickMenu"), id = b.dataset.q;
    m.dataset.q = id;
    m.innerHTML = `<button type="button" role="menuitem" data-a="keep"><span><b>Зберегти сюди вигляд із телефона</b><small>субтитри, заголовок і ефекти, як зараз на екрані</small></span></button>` +
      (ownOf(id) ? `<button type="button" role="menuitem" data-a="drop"><span><b>Повернути початковий</b><small>«${escapeText(lookOf(id).name)}» від студії</small></span></button>` : "");
    m.hidden = false;
    const r = b.getBoundingClientRect(), byKey = !e.clientX && !e.clientY;  // the Menu key gives no pointer
    const x = byKey ? r.left : e.clientX, y = byKey ? r.bottom : e.clientY;
    m.style.left = `${Math.max(8, Math.min(x, window.innerWidth - m.offsetWidth - 8))}px`;
    m.style.top = `${Math.max(8, Math.min(y, window.innerHeight - m.offsetHeight - 8))}px`;
    m.querySelector("button").focus({ preventScroll: true });
  }

  function wireQuick() {
    const menu = $("vxQuickMenu");
    $("vxQuick").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) apply(b.dataset.q); });
    $("vxQuick").addEventListener("contextmenu", (e) => {
      const b = e.target.closest("button");
      if (!b || !st.opts) return;
      document.body.click();  // any other open menu closes
      e.preventDefault();
      openMenu(b, e);
    });
    menu.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      const id = menu.dataset.q;
      closeMenu(true);
      if (b.dataset.a === "keep") keepLook(id); else dropLook(id);
    });
    menu.addEventListener("keydown", (e) => {
      const items = [...menu.querySelectorAll("button")], i = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.stopPropagation(); closeMenu(true); }
      else if (e.key === "Tab") closeMenu(true);
      else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); e.stopPropagation(); items[(i + 1) % items.length].focus(); }
    });
    document.addEventListener("click", (e) => { if (!e.target.closest("#vxQuickMenu")) closeMenu(); });
    document.addEventListener("contextmenu", (e) => { if (!e.target.closest("#vxQuick")) closeMenu(); });
    ctx.api("/api/quick-looks").then((r) => { own = r.looks || {}; renderQuick(); }).catch((e) => Api.note("Own quick looks were not loaded", e));
  }
  return { renderQuick, wireQuick };
};
