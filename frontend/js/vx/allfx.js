/* vx/allfx.js — «Так само на всіх» on «Ефекти», «Плашка» and «Музика»
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). Each button copies one thing from this clip to the other clips «В роботі» of the video.
 * New clips get the effects anyway (the template in the browser); a plate and music belong to a video, so new clips have none. */
window.VxParts = window.VxParts || {};
VxParts.allfx = (K) => {
  const ctx = K.ctx;
  const { st, $, kept, optsFor, flush, fxOf } = K;
  const copy = (x) => JSON.parse(JSON.stringify(x));
  const JOBS = {
    // [window title, what is asked, what is written into the options of another clip]
    fxAll: ["Ефекти", () => "Плашка в кожного лишиться своя. Нові кліпи теж матимуть ці ефекти.",
      (o) => { o.fx = { ...copy(fxOf(st.opts)), plate: fxOf(o).plate }; }],
    fxPlateAll: ["Плашка", () => { const p = fxOf(st.opts).plate; return !p || !p.on ? "Плашку на них буде вимкнено." : p.text || p.img ? "" : "Текстом у кожного буде його заголовок."; },
      (o) => { const p = fxOf(st.opts).plate, f = fxOf(o); if (p) f.plate = copy(p); else if (f.plate) f.plate.on = false; o.fx = f; }],
    mzAll: ["Музика", () => { const m = st.opts.music; return m && m.on && m.track ? "" : "Музику на них буде вимкнено."; },
      (o) => { if (st.opts.music) o.music = copy(st.opts.music); else delete o.music; }],
  };
  async function applyAll(id) {
    if (!st.opts) return;
    const [title, note, put] = JOBS[id], me = ctx.clip().clip_index;
    const rest = kept().filter((c) => c.clip_index !== me), n = rest.length;
    if (!n) { ctx.toast("Інших кліпів «В роботі» у цьому відео немає"); return; }
    const text = `Зробити так само ще на ${n} ${n === 1 ? "кліпі" : "кліпах"} «В роботі»? ${note()}`.trim();
    if (!(await window.askConfirm(text, { ok: "Застосувати", title }))) return;
    await flush();
    for (const c of rest) {
      const next = copy(optsFor(c));
      put(next);
      await ctx.patch({ vertical_opts: next }, true, c);
    }
    ctx.toast(`${title}: так само ще на ${n} ${n === 1 ? "кліпі" : "кліпах"}`);
  }
  Object.keys(JOBS).forEach((id) => $(id).addEventListener("click", () => applyAll(id)));
};
