/* vx/ideas.js — «Заголовок»: three title ideas from the AI and the author's wishes about them
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.ideas = (K) => {
  const ctx = K.ctx;
  const { st, $, escapeText, setOpt } = K;
  const html = (t) => (K.emojiHtml || escapeText)(t);
  // this tab's own state: ideasBusy, ideasAsked, wishDrafts (unsent text per clip), wishStep (which step of the conversation is shown)
  // ─── Title ideas: three hooks from the AI, the author's pick teaches it ──────
  const ideaKey = (c) => `${ctx.pid()}:${c.clip_index}`;
  /** The clip's conversation: the first titles, then one step per wish; the step on the screen is the last one unless picked. */
  const steps = (c) => (Array.isArray(c.title_chat) ? c.title_chat : []);
  const stepOf = (c) => Math.min(st.wishStep.get(ideaKey(c)) ?? Infinity, steps(c).length - 1);
  const shown = (c) => steps(c)[stepOf(c)]?.variants || (Array.isArray(c.title_variants) ? c.title_variants : []);
  function renderIdeas() {
    const c = ctx && ctx.clip();
    if (!c) return;
    const list = shown(c);
    const cur = (st.opts && st.opts.hook && (st.opts.hook_text || c.title)) || "";
    $("vxIdeaList").innerHTML = list.map((v, i) => {
      const on = cur.trim() === v.text.trim();
      return `<button type="button" role="radio" class="vx-idea" data-i="${i}" aria-checked="${on}">` +
        `<span class="vx-idea-t">${html(v.text)}${v.uk ? `<small class="vx-idea-u">${escapeText(v.uk)}</small>` : ""}</span>` +
        `${v.kind ? `<span class="vx-idea-k">${escapeText(v.kind)}</span>` : ""}</button>`;
    }).join("");
    const chat = steps(c), at = stepOf(c), busy = !!st.ideasBusy;
    $("vxWishSteps").hidden = chat.length < 2;
    $("vxWishSteps").innerHTML = chat.length < 2 ? "" : chat.map((s, i) =>
      `<button type="button" class="vx-wish-step" data-s="${i}" aria-pressed="${i === at}" title="${escapeText(s.wish || "Перші заголовки, без побажань")}">${escapeText(s.wish || "Перші")}</button>`).join("");
    $("vxIdeaMore").textContent = list.length ? "↻ Ще 3 варіанти" : "Запропонувати 3 заголовки";
    $("vxIdeaMore").disabled = busy;
    $("vxWishQuick").hidden = !list.length;
    $("vxWishQuick").querySelectorAll("button").forEach((b) => { b.disabled = busy; });
    const draft = st.wishDrafts.get(ideaKey(c)) || "";
    if ($("vxWishText").value !== draft) $("vxWishText").value = draft;
    $("vxWishGo").disabled = busy || !draft.trim();
  }
  /** Asks for three titles: with a wish, a new step of the conversation; without one, three others for the step on the screen. */
  async function fetchIdeas(wish = "") {
    const c = ctx.clip();
    if (!c || st.ideasBusy) return;
    const key = ideaKey(c);
    const note = (t) => { if (ctx.clip() && ideaKey(ctx.clip()) === key) $("vxIdeaNote").textContent = t; };
    st.ideasBusy = key;
    st.ideasAsked.add(key);
    note("ШІ придумує заголовки…");
    renderIdeas();
    try {
      const at = stepOf(c);
      const r = await ctx.api(`/api/projects/${ctx.pid()}/clips/${c.clip_index}/title-ideas`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ wish, step: at < 0 ? null : at }),
      });
      c.title_variants = r.variants;
      c.title_chat = r.chat;
      st.wishStep.set(key, r.step);
      if (wish && (st.wishDrafts.get(key) || "").trim() === wish) st.wishDrafts.delete(key); // a failed wish stays in the line
      note(r.taste ? `ШІ враховує твої вибори: ${r.taste}` : "");
    } catch (e) {
      note(e.message);
    } finally {
      st.ideasBusy = null;
      renderIdeas();
    }
  }
  function sendWish() {
    const wish = $("vxWishText").value.trim();
    if (wish) fetchIdeas(wish);
  }
  function wishTyped() {
    const c = ctx.clip();
    if (!c) return;
    st.wishDrafts.set(ideaKey(c), $("vxWishText").value);
    $("vxWishGo").disabled = !!st.ideasBusy || !$("vxWishText").value.trim();
  }
  /** Back to the titles of an earlier wish; the next wish goes on from there. */
  function showStep(i) {
    const c = ctx.clip();
    if (!c || st.ideasBusy || !steps(c)[i]) return;
    st.wishStep.set(ideaKey(c), i);
    renderIdeas();
  }
  function rememberTitle(kind, text) {
    const c = ctx.clip();
    if (!c || !text) return;
    ctx.api(`/api/projects/${ctx.pid()}/clips/${c.clip_index}/title-choice`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ kind, text }),
    }).catch(() => {}); // learning is a bonus: a failed save must not bother the author
  }
  function pickIdea(i) {
    const v = shown(ctx.clip())[i];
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

  return { renderIdeas, fetchIdeas, sendWish, wishTyped, showStep, rememberTitle, pickIdea, onHookPane, hookPaneOpen };
};
