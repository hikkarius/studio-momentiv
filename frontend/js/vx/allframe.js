/* vx/allframe.js — «Весь кадр»: one look (source crop, picture zoom/position, background) for many clips
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It writes only keys of the «Кадр» tab (LOOK_KEYS) and only into clips that are in «Весь кадр».
 * Two things: the button «Так само на всіх» (every clip «В роботі» of this video), and the remembered default
 * that new clips get when they are in «Весь кадр». To add «Авто» or «Стрім» later, give each mode its own key list. */
window.VxParts = window.VxParts || {};
VxParts.allframe = (K) => {
  const ctx = K.ctx;
  const { st, $, kept, optsFor, save, flush } = K;
  const LOOK_KEYS = ["crop", "fit", "bg"];
  const DEFAULT_KEY = "studio-vx-allframe-look";
  let pendingImage = false;  // the remembered background picture belongs to another video: copy it once the clip is open

  const pick = (o) => { const l = {}; LOOK_KEYS.forEach((k) => { if (o[k] !== undefined && o[k] !== null) l[k] = JSON.parse(JSON.stringify(o[k])); }); return l; };
  function readDefault() {
    try { const d = JSON.parse(localStorage.getItem(DEFAULT_KEY) || "null"); return d && typeof d.look === "object" ? d : null; } catch (_) { return null; }
  }
  function writeDefault(look) {
    try { localStorage.setItem(DEFAULT_KEY, JSON.stringify({ look, pid: ctx.pid() })); } catch (_) { /* no storage */ }
  }
  const clearDefault = () => { try { localStorage.removeItem(DEFAULT_KEY); } catch (_) { /* no storage */ } };

  /** Puts the remembered look into the options of a clip that is in «Весь кадр» and has none of its own (new clips).
   *  The background is black unless the author picked another. */
  function fillDefault(o) {
    fillLook(o);
    if (o.frame === "blur" && !o.bg) o.bg = { mode: "none", dim: 0 };
  }
  function fillLook(o) {
    const d = readDefault();
    if (!d || o.frame !== "blur" || LOOK_KEYS.some((k) => o[k] !== undefined)) return;
    const look = JSON.parse(JSON.stringify(d.look));
    if (look.bg && look.bg.mode === "image" && d.pid !== ctx.pid()) { delete look.bg; pendingImage = true; }  // the picture lives in the video's folder
    if (look.bg && look.bg.mode === "color" && look.bg.c1 === "000000") look.bg = { mode: "none", dim: 0 };  // black picked by hand before the switch «Фон»
    Object.assign(o, look);
  }
  /** Copies the remembered background picture into this video (the same upload the «Своя картинка» button does). */
  async function adoptImage() {
    if (!pendingImage) return;
    pendingImage = false;
    const d = readDefault(), o = st.opts;
    if (!d || !d.look.bg || !o) return;
    try {
      const blob = await (await Api.fetch(`/api/projects/${d.pid}/vertical-bg/${d.look.bg.image}`)).blob();
      const fd = new FormData();
      fd.append("file", blob, d.look.bg.image);
      const r = await Api.fetch(`/api/projects/${ctx.pid()}/vertical-bg`, { method: "POST", body: fd });
      const j = await r.json();
      if (!r.ok || st.opts !== o) return;
      o.bg = { ...d.look.bg, image: j.name };
      K.renderBg();
      save();
    } catch (e) { Api.note("Background picture was not copied", e); } // the clip just keeps the black background
  }

  const others = () => { const me = ctx.clip(); return kept().filter((c) => !me || c.clip_index !== me.clip_index); };
  const inFrame = (c) => optsFor(c).frame === "blur";
  function render() {
    const d = readDefault();
    $("vxAllBtn").disabled = !st.opts || st.opts.frame !== "blur";
    $("vxAllForget").hidden = !d;
    $("vxAllSt").textContent = d
      ? "Нові кліпи одразу отримують збережений вигляд"
      : "Зміни лише в цьому кліпі";
  }

  async function applyAll() {
    if (!st.opts || st.opts.frame !== "blur") return;
    const rest = others(), todo = rest.filter(inFrame), skipped = rest.length - todo.length;
    const text = todo.length
      ? `Застосувати до ${todo.length} ${todo.length === 1 ? "кліпу" : "кліпів"}?` + (skipped ? ` Ще ${skipped} в «Авто» чи «Стрім»: їх не чіпаю.` : "") + " Нові кліпи теж матимуть цей вигляд."
      : "Інших кліпів «В роботі» у «Весь кадр» немає. Запам'ятати вигляд для нових кліпів?";
    if (!(await window.askConfirm(text, { ok: todo.length ? "Застосувати" : "Запам'ятати", title: "Вигляд «Весь кадр»" }))) return;
    await flush();
    const look = { bg: { mode: "blur", dim: 0 }, ...pick(st.opts) };
    writeDefault(look);
    for (const c of todo) {
      const next = JSON.parse(JSON.stringify(optsFor(c)));
      next.frame = "blur";
      LOOK_KEYS.forEach((k) => { if (look[k] !== undefined) next[k] = look[k]; else delete next[k]; });
      await ctx.patch({ vertical_opts: next }, true, c);
    }
    render();
    ctx.toast(todo.length ? `Готово: ${todo.length} ${todo.length === 1 ? "кліп" : "кліпів"}. Нові кліпи теж такі.` : "Запам'ятав для нових кліпів");
  }

  function wire() {
    $("vxAllBtn").addEventListener("click", applyAll);
    $("vxAllForget").addEventListener("click", () => { clearDefault(); render(); ctx.toast("Нові кліпи знову починають зі стандартного вигляду"); });
  }
  return { fillDefault, adoptImage, renderAll: render, wireAll: wire, allDefault: readDefault };
};
