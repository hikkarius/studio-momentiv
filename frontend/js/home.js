/**
 * home.js — the home page: the «Додай відео» block, the search line («Шукаю: …»), the video cards with
 * their state badge and «⋯» menu, search and sort, the first-run look (no videos yet) and drag-and-drop
 * of files anywhere in the window. Queue cards are drawn by queue.js into the same grid.
 * Depends on app.js globals: escapeHtml, showToast, openProject, deleteProject, currentProject.
 */
const Home = (() => {
  const $ = (id) => document.getElementById(id);
  let projects = [];
  let loaded = false;
  let sort = "new";
  try { sort = localStorage.getItem("studio-home-sort") === "old" ? "old" : "new"; } catch (_) { /* no storage */ }
  const find = (id) => projects.find((p) => p.id === id) || null;
  const defaults = { lang: "автоматично", min: 15, max: 60 };

  // ── state of a video ────────────────────────────────────────────────────────
  const BUSY = ["analyzing", "transcribing", "downloading"];

  function stateOf(p) {
    const total = p.clips_count || 0;
    const reviewed = p.reviewed_count || 0;
    if (BUSY.includes(p.status) && !total) return "busy";
    if (!total) return p.status === "failed" ? "failed" : "empty";
    if (!reviewed) return "new";
    // «Запас» is optional extras: a video is sorted once «Вірусні» are gone (the same rule as «✓ закінчено» in settings)
    return (p.new_count != null ? p.new_count === 0 : reviewed >= total) ? "done" : "work";
  }

  const BADGE = {
    busy: ["Обробляється", "info"],
    failed: ["Не вдалося", "bad"],
    empty: ["Без кліпів", ""],
    new: ["Нове відео", "new"],
    work: ["Розбираю", "work"],
    done: ["Розібрано", "done"],
  };

  function metaOf(p, st) {
    return metaBase(p, st);
  }

  function metaBase(p, st) {
    const total = p.clips_count || 0;
    const reviewed = p.reviewed_count || 0;
    const kept = p.kept_count || 0;
    switch (st) {
      case "busy": return "Обробляється…";
      case "failed": return errorSummaryHtml(p.last_error);
      case "empty": return "Клік, щоб знайти кліпи";
      case "done": return `<b>${kept} в роботі</b> з ${total} · усі розібрано`;
      default: {
        // «Вірусні» first; weaker clips wait in «Запас» (older projects without the counts fall back to the total)
        if (p.new_count == null) return `<b>${total} кліпів</b>${kept ? ` · ${kept} в роботі` : ""}`;
        const parts = [`<b>${p.new_count} ${p.new_count === 1 ? "вірусний" : "вірусних"}</b>`];
        if (kept) parts.push(`${kept} в роботі`);
        if (p.reserve_count) parts.push(`${p.reserve_count} у запасі`);
        return parts.join(" · ");
      }
    }
  }

  // ── loading & drawing ───────────────────────────────────────────────────────
  async function load() {
    try {
      const res = await Api.fetch("/api/projects");
      if (!res.ok) throw new Error(await Api.errorText(res));
      projects = (await res.json()).projects || [];
      loaded = true;
      render();
    } catch (err) {
      showToast("Список відео не завантажився: " + err.message, "error");
      Api.note("Videos did not load", err);
    }
  }

  /** Videos the queue is working on are shown by queue.js, so their project card stays hidden. */
  function queuedIds() {
    return typeof Queue !== "undefined" && Queue.activeProjectIds ? Queue.activeProjectIds() : new Set();
  }

  function render() {
    const list = $("historyList");
    if (!list) return;
    const q = ($("homeSearch")?.value || "").trim().toLowerCase();
    const hide = queuedIds();
    let shown = projects.filter((p) => !hide.has(p.id) && Folders.matches(p));
    if (q) shown = shown.filter((p) => (p.title || "").toLowerCase().includes(q));
    shown.sort((a, b) => {
      const d = String(b.created_at || "").localeCompare(String(a.created_at || ""));
      return sort === "old" ? -d : d;
    });
    list.innerHTML = "";
    shown.forEach((p) => list.appendChild(card(p)));
    $("homeNothing").hidden = !(q && !shown.length);
    Folders.renderNav();
    document.querySelectorAll("#homeSort button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.s === sort)));
    sync();
  }

  function card(p) {
    const st = stateOf(p);
    const total = p.clips_count || 0;
    const main = total - (p.reserve_count || 0); // the bar counts the clips on the main shelves, not «Запас»
    const pct = main > 0 ? Math.min(100, Math.round(((p.reviewed_count || 0) / main) * 100)) : (total ? 100 : 0);
    const [badge, badgeCls] = BADGE[st];
    const id = encodeURIComponent(p.id);
    const el = document.createElement("div");
    el.className = `history-item video-card st-${st}`;
    el.dataset.pid = p.id;
    if (typeof currentProject !== "undefined" && currentProject && currentProject.id === p.id) el.classList.add("active");
    el.innerHTML = `
      <div class="history-item-left"${st === "failed" ? "" : ` role="button" tabindex="0" title="Відкрити"`}>
        <div class="history-thumb-wrap">
          <img src="/api/projects/${id}/thumbnail" class="history-thumb-img" alt="" loading="lazy">
          <span class="history-fallback-icon" style="display:none">🎬</span>
          <span class="video-card-dur">${escapeHtml(p.duration_formatted || "00:00")}</span>
        </div>
        <div class="history-details">
          <span class="history-item-title" title="${escapeHtml(p.title)}">${escapeHtml(p.title)}</span>
          <span class="video-card-meta">${metaOf(p, st)}</span>
          ${total ? `<span class="video-card-prog"><i style="width:${pct}%"></i></span>` : ""}
        </div>
      </div>
      ${st === "failed" ? `<div class="q-actions vc-acts">
        <button type="button" class="btn btn-primary btn-sm" data-act="retry">${icon("refresh")}Ще раз</button>
        <button type="button" class="btn btn-secondary btn-sm" data-act="delete">Видалити</button>
      </div>` : ""}
      <span class="vc-badge ${badgeCls}">${badge}</span>
      <button type="button" class="vc-dots" aria-haspopup="true" aria-expanded="false" title="Дії з відео" aria-label="Дії з відео">⋯</button>
      <div class="vc-menu" role="menu" hidden>
        ${total ? `<button type="button" role="menuitem" data-act="open">${icon("eye")}Відкрити</button>` : ""}
        <button type="button" role="menuitem" data-act="move">${icon("folder")}Перемістити в папку<span class="vc-more">${icon("chevr")}</span></button>
        <button type="button" role="menuitem" data-act="again">${icon("refresh")}${total ? "Шукати кліпи заново" : "Знайти кліпи"}</button>
        <button type="button" role="menuitem" data-act="delete" class="danger">${icon("trash")}Видалити</button>
      </div>`;
    const img = el.querySelector(".history-thumb-img");
    img.addEventListener("error", () => { img.style.display = "none"; img.nextElementSibling.style.display = "flex"; });
    const left = el.querySelector(".history-item-left");
    const go = () => openCard(p, st);
    left.addEventListener("click", go);
    // a failed card has its own «Ще раз / Видалити» buttons, so it is not a button itself (no nested controls)
    if (st !== "failed") left.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
    el.querySelector(".vc-dots").addEventListener("click", (e) => { e.stopPropagation(); toggleMenu(el); });
    // right click = the same menu as «⋯», opened at the cursor
    el.addEventListener("contextmenu", (e) => {
      if (e.target.closest("input, textarea, .vc-menu")) return;
      e.preventDefault();
      toggleMenu(el, e);
    });
    el.querySelector(".err-more")?.addEventListener("click", (e) => e.stopPropagation()); // «Детальніше» only opens the text
    el.querySelector(".vc-acts")?.addEventListener("click", async (e) => {
      const b = e.target.closest("button[data-act]");
      if (!b) return;
      if (b.dataset.act === "delete") { deleteProject(p.id, e); return; }
      b.disabled = true;
      try { await Queue.addProject(p.id); } catch (err) { showToast(err.message, "error"); b.disabled = false; }
    });
    const menuEl = el.querySelector(".vc-menu");
    const mainMenu = menuEl.innerHTML;
    menuEl.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-act]");
      if (!b) return;
      if (b.dataset.act === "move") { // the same menu turns into the list of folders (and back)
        e.stopPropagation();
        Folders.showMoveMenu(menuEl, p, () => { menuEl.onclick = null; menuEl.innerHTML = mainMenu; fitMenu(menuEl); menuEl.querySelector("button")?.focus(); });
        return;
      }
      closeMenus();
      if (b.dataset.act === "open") openCard(p, st);
      else if (b.dataset.act === "again") again(p);
      else if (b.dataset.act === "delete") deleteProject(p.id, e);
    });
    Folders.decorateCard(el, p);
    return el;
  }

  function openCard(p, st) {
    if (st === "busy") { showToast("Це відео ще обробляється.", "info"); return; }
    if (st === "failed" || st === "empty") { again(p); return; }
    openProject(p.id);
  }

  async function again(p) {
    if (p.clips_count) {
      if (!(await askSearchAgain(p, p.reviewed_count || 0))) return;
      try { await Queue.addProject(p.id, { stories: askSearchAgain.stories || "", language: askSearchAgain.language || "", filter_mode: askSearchAgain.filter || "Viral Hooks" }); } catch (err) { showToast(err.message, "error"); }
      return;
    }
    if (!(await askConfirm(`Поставити «${p.title}» в чергу на пошук моментів?`, { ok: "↻ Так, ще раз" }))) return;
    try { await Queue.addProject(p.id); } catch (err) { showToast(err.message, "error"); }
  }

  // ── «⋯» menus (video cards and queue cards share them) ──────────────────────
  function toggleMenu(cardEl, at) {
    const menu = cardEl.querySelector(".vc-menu");
    const on = at ? true : menu.hidden; // right click always (re)opens it at the cursor
    closeMenus();
    menu.hidden = !on;
    menu.style.left = menu.style.top = menu.style.right = "";
    if (on && at) { // place at the cursor, kept inside the card's reach and the window
      const r = cardEl.getBoundingClientRect();
      const w = menu.offsetWidth || 200, h = menu.offsetHeight || 150;
      const x = Math.min(at.clientX, window.innerWidth - w - 8), y = Math.min(at.clientY, window.innerHeight - h - 8);
      menu.style.right = "auto";
      menu.style.left = Math.max(0, x - r.left) + "px";
      menu.style.top = Math.max(0, y - r.top) + "px";
    }
    cardEl.querySelector(".vc-dots").setAttribute("aria-expanded", String(on));
    cardEl.classList.toggle("menu-open", on);
    if (on) fitMenu(menu);
    if (on) menu.querySelector("button")?.focus();
  }
  /** A menu that would end below the window moves up, but not under the page header. */
  function fitMenu(menu) {
    const r = menu.getBoundingClientRect();
    const top = document.querySelector(".app-header").getBoundingClientRect().bottom + 8;
    const up = Math.min(r.bottom - (window.innerHeight - 8), r.top - top);
    if (up > 0) menu.style.top = `${menu.offsetTop - up}px`;
  }
  function closeMenus() {
    // the keyboard was inside a menu (Esc or a pick): it goes back to that card's «⋯»
    const inside = document.activeElement?.closest?.(".vc-menu");
    const dots = inside?.parentElement.querySelector(".vc-dots");
    document.querySelectorAll(".vc-menu").forEach((m) => { m.hidden = true; });
    if (dots && dots.isConnected) dots.focus({ preventScroll: true });
    document.querySelectorAll(".vc-dots").forEach((b) => b.setAttribute("aria-expanded", "false"));
    document.querySelectorAll(".menu-open").forEach((c) => c.classList.remove("menu-open"));
  }

  /** An open folder shows only its own videos, also while the queue works on them; elsewhere the whole queue is seen.
   * Returns how many queue cards are left on the page. */
  function filterQueue() {
    const v = Folders.currentView();
    const cards = [...$("queueList").children];
    const seen = cards.filter((li) => {
      const p = li.dataset.pid ? find(li.dataset.pid) : null;
      const on = v === "ALL" || v === "NONE" || !!(p && Folders.matches(p));
      li.style.display = on ? "" : "none";
      return on;
    });
    return seen.length;
  }

  /** First run (no videos, empty queue): the big hero with three steps. Otherwise the compact block. */
  function sync() {
    const any = projects.length + $("queueList").children.length > 0;
    const queueCount = filterQueue();
    // «Твої відео 3 · у черзі 2»: every card in the grid is counted once
    const hide = queuedIds();
    const own = projects.filter((p) => !hide.has(p.id) && Folders.matches(p)).length;
    const h2 = document.querySelector("#historyCard .videos-head h2");
    if (h2 && h2.firstChild && h2.firstChild.nodeType === 3) h2.firstChild.textContent = `${Folders.viewTitle()} `;
    $("historyCount").textContent = `${own} відео`;
    $("historyQueue").textContent = `${queueCount} у черзі`;
    $("historyQueue").hidden = !queueCount;
    const v = Folders.currentView();
    $("folderEmpty").hidden = v === "ALL" || v === "NONE" || own + queueCount > 0;
    if (!$("folderEmpty").hidden) $("homeNothing").hidden = true; // an empty folder is empty whatever is typed in the search
    document.body.classList.toggle("home-empty", loaded && !any);
    fitDropHint();
    $("historyCard").hidden = !any;
    const tools = projects.length > 6;
    document.querySelector(".home-search").hidden = !tools;
    $("homeSort").hidden = !tools;
  }

  // ── «Шукаю: …» line ────────────────────────────────────────────────────────
  function setDefaults(d) {
    Object.assign(defaults, d);
    renderOpts();
  }

  function renderOpts() {
    const f = $("heroFilter"), c = $("heroClips");
    const filter = f.options[f.selectedIndex]?.text.toLowerCase() || "";
    const count = c.value === "0" ? "кількість: авто" : `кліпів: ${c.value}`;
    const l = $("heroLang");
    const lang = (l && l.options[l.selectedIndex]?.text.toLowerCase()) || defaults.lang;
    const chips = [filter, `кліпи ${defaults.min}–${defaults.max} с`, count, `мова: ${lang}`];
    if ($("heroStories") && $("heroStories").value === "on") chips.push("+ історії до 3 хв");
    const q = $("heroQuality");
    if (q && q.value !== "1080") chips.push(`якість: ${q.options[q.selectedIndex].text}`);
    $("heroHint").innerHTML = chips.map((t) => `<span class="home-chip">${escapeHtml(t)}</span>`).join("");
    fitDropHint();
  }

  /** «або просто перетягни відео у вікно» is only a hint: when the chips leave no room on their line, hide it
   * instead of letting it drop to a line of its own. */
  function fitDropHint() {
    const hint = document.querySelector(".home-drop-hint");
    const edit = $("homeOptsEdit");
    if (!hint || !edit) return;
    hint.classList.remove("no-room");
    if (!hint.offsetParent) return; // hidden anyway (first run, phone width)
    if (hint.offsetTop > edit.offsetTop + edit.offsetHeight / 2) hint.classList.add("no-room");
  }

  // ── drag files anywhere ─────────────────────────────────────────────────────
  function initDrop() {
    const ov = $("dropOverlay");
    let depth = 0;
    const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
    const editorOpen = () => { const ed = $("editor"); return ed && !ed.hidden; };
    window.addEventListener("dragenter", (e) => {
      if (!hasFiles(e) || editorOpen()) return;
      e.preventDefault();
      depth++;
      ov.hidden = false;
    });
    window.addEventListener("dragover", (e) => { if (hasFiles(e) && !editorOpen()) e.preventDefault(); });
    window.addEventListener("dragleave", () => { depth = Math.max(0, depth - 1); if (!depth) ov.hidden = true; });
    window.addEventListener("drop", (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth = 0;
      ov.hidden = true;
      if (!editorOpen() && e.dataTransfer.files.length) Queue.addFiles(e.dataTransfer.files);
    });
    $("fileInput").addEventListener("change", (e) => {
      if (e.target.files && e.target.files.length) Queue.addFiles(e.target.files);
    });
  }

  /** «Меню» in the header. A pick closes it (the theme does not: the result is seen at once and can be changed again). */
  function initHeaderMenu() {
    const btn = $("homeMenuBtn"), pop = $("homeMenuPop");
    const set = (on, refocus) => {
      if (pop.hidden === !on) return;
      pop.hidden = !on;
      btn.setAttribute("aria-expanded", String(on));
      if (on) pop.querySelector("button").focus({ preventScroll: true });
      else if (refocus) btn.focus({ preventScroll: true });
    };
    btn.addEventListener("click", () => set(pop.hidden));
    // capture: closed before the item opens its window, so that window gives the focus back to «Меню»
    pop.addEventListener("click", (e) => { if (e.target.closest(".home-menu-it")) set(false, true); }, true);
    $("homeMenu").addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !pop.hidden) { e.stopPropagation(); set(false, true); return; }
      const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
      if (!step || pop.hidden) return;
      e.preventDefault();
      const items = [...pop.querySelectorAll("button")];
      items[(items.indexOf(document.activeElement) + step + items.length) % items.length].focus();
    });
    document.addEventListener("pointerdown", (e) => { if (!e.target.closest("#homeMenu")) set(false); });
    $("homeMenu").addEventListener("focusout", (e) => { if (e.relatedTarget && !$("homeMenu").contains(e.relatedTarget)) set(false); });
  }

  function init() {
    initHeaderMenu();
    Folders.init({ projects: () => projects, onChange: render });
    initDrop();
    renderOpts();
    window.addEventListener("resize", fitDropHint);
    ["heroFilter", "heroClips", "heroLang", "heroSearch", "heroStories", "heroQuality"].forEach((id) => $(id)?.addEventListener("change", renderOpts));
    const setOpts = (open, refocus) => {
      $("homeOptsPanel").hidden = !open;
      $("homeOptsEdit").setAttribute("aria-expanded", String(open));
      if (!open && refocus) $("homeOptsEdit").focus();
    };
    $("homeOptsEdit").addEventListener("click", () => setOpts($("homeOptsPanel").hidden));
    $("homeOptsDone").addEventListener("click", () => setOpts(false, true));
    $("homeOptsPanel").addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); setOpts(false, true); } });
    $("homeSearch").addEventListener("input", render);
    document.querySelectorAll("#homeSort button").forEach((b) => b.addEventListener("click", () => {
      sort = b.dataset.s;
      try { localStorage.setItem("studio-home-sort", sort); } catch (_) { /* no storage */ }
      render();
    }));
    document.addEventListener("click", (e) => { if (!e.target.closest(".vc-menu, .vc-dots")) closeMenus(); });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { closeMenus(); return; }
      const m = e.target.closest?.(".vc-menu");
      if (!m || !["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
      e.preventDefault();
      const items = [...m.querySelectorAll("button:not(:disabled)")];
      const i = items.indexOf(e.target);
      const n = e.key === "Home" ? 0 : e.key === "End" ? items.length - 1 : (i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
      items[n]?.focus();
    });
    // Tab out of an open menu closes it (it is not left hanging over the next card)
    document.addEventListener("focusout", (e) => {
      const m = e.target.closest?.(".vc-menu");
      if (!m) return;
      setTimeout(() => { // the new focus is known only after this event (none when Tab leaves the page)
        const card = m.parentElement;
        const a = document.activeElement;
        if (m.hidden || m.contains(a) || a === card.querySelector(".vc-dots") || m.matches(":hover")) return; // a mouse click inside it
        m.hidden = true;
        card.classList.remove("menu-open");
        card.querySelector(".vc-dots")?.setAttribute("aria-expanded", "false");
      });
    });
    load();
  }

  document.addEventListener("DOMContentLoaded", init);
  return { load, render, sync, setDefaults, renderOpts, toggleMenu, fitMenu, closeMenus, find };
})();
