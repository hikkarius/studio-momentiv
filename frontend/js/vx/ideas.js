/* vx/ideas.js — «Заголовок»: three title ideas from the AI
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.ideas = (K) => {
  const ctx = K.ctx;
  const { st, $, escapeText, setOpt } = K;
  const html = (t) => (K.emojiHtml || escapeText)(t);
  // this tab's own state: ideasBusy, ideasAsked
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
        `<span class="vx-idea-t">${html(v.text)}${v.uk ? `<small class="vx-idea-u">${escapeText(v.uk)}</small>` : ""}</span><span class="vx-idea-k">${escapeText(v.kind)}</span></button>`;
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

  return { renderIdeas, fetchIdeas, rememberTitle, pickIdea, onHookPane, hookPaneOpen };
};
