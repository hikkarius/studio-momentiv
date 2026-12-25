/* vx/fonts.js — Font picker (Субтитри and Заголовок)
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.fonts = (K) => {
  const ctx = K.ctx;
  const { $, FONTS, st, FONT_SCRIPTS, setOpt } = K;
  // this tab's own state: fontOpen, fontScript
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
    const had = box.contains(document.activeElement) ? document.activeElement.dataset.s || "sel" : "";
    box.innerHTML = `<button type="button" class="vx-fsel" aria-haspopup="listbox" aria-expanded="${open}" style="${own}"><span>${cur ? cur[1] : "Як у стилі"}</span><i aria-hidden="true">▾</i></button>` +
      `<div class="vx-fpop" ${open ? "" : "hidden"}><div class="vx-seg" role="group" aria-label="Мова шрифту">` +
      FONT_SCRIPTS.map(([s, n]) => `<button type="button" data-s="${s}" aria-pressed="${s === script}">${n}</button>`).join("") +
      `</div><div class="vx-flist" role="listbox">` +
      `<button type="button" class="plain" role="option" data-v="" aria-pressed="${!cur}">Як у стилі</button>` +
      FONTS.filter((f) => f[2] === script).map((f) => `<button type="button" role="option" data-v="${f[0]}" aria-pressed="${f[0] === st.opts[key]}" style="font-family:'VXF ${f[0]}',sans-serif">${f[1]}</button>`).join("") +
      `</div>` + (script === "lat" ? `<p class="vx-fnote">Тільки для латинського тексту: українських літер тут немає.</p>` : "") + `</div>`;
    // the rebuilt list keeps the focus, otherwise Esc right after a click would not reach it
    if (had) (box.querySelector(open ? `[data-s="${had}"]` : ".vx-fsel") || box.querySelector(".vx-fsel")).focus({ preventScroll: true });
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

  return { renderFont, wireFont };
};
