/* vx/tpl.js — «Шаблони»: named looks, offered per framing
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.tpl = (K) => {
  const ctx = K.ctx;
  const { streamVideos, st, TEMPLATE_FIELDS, escapeText, $, flush, kept, onClip, writeTemplate, styleOf, FONTS, STYLES, TILE, startLoop, paintPhoneLook, lookPos } = K;
  const fxOf = (...a) => K.fxOf(...a);
  // this tab's own state: templates, tmFocus, phHome, pv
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
    try { st.templates = (await ctx.api("/api/vertical-templates")).templates || []; } catch (e) { st.templates = []; ctx.toast("Шаблони не завантажились: " + e.message, true); }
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

  return { clipMode, tplMode, tplMatch, tplOptions, loadTemplates, renderTemplates, applyTemplate, saveTemplate, deleteTemplate, tplPrev, renderTplMine, saveFormOpen, openTplModal, closeTplModal, tplPreview, tplPreviewEnd };
};
