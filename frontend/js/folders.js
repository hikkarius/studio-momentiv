/**
 * folders.js — folders on the home page: the left panel («Усі відео / Без папки / твої папки»), moving a video into a
 * folder (drag a card onto the panel, or «⋯ → Перемістити в папку»), making a folder out of two videos (drag one card
 * onto another), rename / delete, and the little windows that ask before anything unclear happens.
 * One video lives in one folder at most. Deleting a folder never deletes videos.
 * Depends on app.js globals: escapeHtml, showToast, askConfirm, icon. home.js asks it which videos to show.
 */
const Folders = (() => {
  const $ = (id) => document.getElementById(id);
  const VIEW_KEY = "studio-home-view"; // 'ALL' | 'NONE' | a folder id
  const SUGGESTIONS = ["Стендап", "Подкасти", "Інтерв'ю", "Для Reels"];
  let list = [];        // [{id, name}]
  let loaded = false;   // the folder list came from the server (until then a saved view is kept as it is)
  let view = null;      // null until chosen: then 'NONE' when folders exist, else 'ALL'
  let dragging = null;  // the project being dragged
  let getProjects = () => [];
  let onChange = () => {};
  let toastTimer = null;

  try { view = localStorage.getItem(VIEW_KEY); } catch (_) { /* no storage */ }

  const byId = (id) => list.find((f) => f.id === id) || null;
  const nameOf = (id) => byId(id)?.name || "";
  /** The folder a video really lies in ('' = none; an id of a deleted folder counts as none). */
  const folderOf = (p) => (p.folder_id && byId(p.folder_id) ? p.folder_id : "");

  // ── which videos belong to the current view ────────────────────────────────
  function currentView() {
    if (!loaded) return view === "NONE" || view === "ALL" || !view ? view || "ALL" : "ALL";
    if (view && view !== "ALL" && view !== "NONE" && !byId(view)) view = null; // the folder is gone
    if (view === "NONE" && (!list.length || !hasUnfiled())) return "ALL"; // «Без папки» is hidden while empty
    return view || (list.length && hasUnfiled() ? "NONE" : "ALL");
  }
  function hasUnfiled() {
    return getProjects().some((p) => !folderOf(p));
  }
  function setView(v) {
    view = v;
    try { localStorage.setItem(VIEW_KEY, v); } catch (_) { /* no storage */ }
    onChange();
  }
  function matches(p) {
    const v = currentView();
    if (v === "ALL") return true;
    if (v === "NONE") return !folderOf(p);
    return p.folder_id === v;
  }
  function viewTitle() {
    const v = currentView();
    return v === "ALL" ? "Твої відео" : v === "NONE" ? "Без папки" : nameOf(v);
  }
  const countIn = (fid) => getProjects().filter((p) => p.folder_id === fid).length;

  // ── server ─────────────────────────────────────────────────────────────────
  const api = (method, url, body) => Api.json(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  async function load() {
    try { list = (await api("GET", "/api/folders")).folders || []; loaded = true; } catch (err) { Api.note("Folders did not load", err); }
  }
  async function refresh() {
    await load();
    if (typeof Home !== "undefined") await Home.load(); // reloads the videos and redraws everything
  }

  // ── the left panel ─────────────────────────────────────────────────────────
  function renderNav() {
    const nav = $("folderNav");
    if (!nav) return;
    const all = getProjects();
    const v = currentView();
    const unfiled = all.filter((p) => !folderOf(p)).length;
    const row = (key, label, count) =>
      `<button type="button" class="fn-item${v === key ? " on" : ""}" data-v="${escapeHtml(key)}" title="${escapeHtml(label)}">${key === "ALL" || key === "NONE" ? "" : icon("folder")}<span class="fn-name">${escapeHtml(label)}</span><em>${count}</em></button>`;
    let html = row("ALL", "Усі відео", all.length);
    if (list.length && unfiled) html += row("NONE", "Без папки", unfiled); // hidden while empty
    html += `<hr>`;
    if (!list.length) html += `<p class="fn-hint-empty">Папок ще немає. Перетягни відео сюди або натисни «+ Нова папка»</p><hr>`;
    html += list.map((f) => `<div class="fn-row" data-f="${escapeHtml(f.id)}">${row(f.id, f.name, countIn(f.id))}<button type="button" class="fn-dots" aria-haspopup="true" aria-label="Дії з папкою «${escapeHtml(f.name)}»" title="Дії з папкою">${icon("more")}</button></div>`).join("");
    if (list.length) html += `<hr>`;
    html += `<button type="button" class="fn-item fn-new" id="fnNew">${icon("plus")}<span class="fn-name">Нова папка</span></button>`;
    nav.innerHTML = html;
    nav.querySelectorAll(".fn-item[data-v]").forEach((b) => {
      b.addEventListener("click", () => setView(b.dataset.v));
      wireDrop(b);
    });
    nav.querySelectorAll(".fn-dots").forEach((b) => b.addEventListener("click", (e) => { e.stopPropagation(); openFolderMenu(b); }));
    const nw = $("fnNew");
    nw.addEventListener("click", () => createFolder([]));
    wireDrop(nw);
  }

  function closeFolderMenu() {
    document.querySelectorAll(".fn-menu").forEach((m) => m.remove());
  }
  function openFolderMenu(dotsBtn) {
    closeFolderMenu();
    const row = dotsBtn.closest(".fn-row");
    const f = byId(row.dataset.f);
    if (!f) return;
    const m = document.createElement("div");
    m.className = "fn-menu";
    m.setAttribute("role", "menu");
    m.innerHTML = `<button type="button" role="menuitem" data-a="rename">${icon("pen")}Перейменувати</button><button type="button" role="menuitem" data-a="delete" class="danger">${icon("trash")}Видалити папку</button>`;
    row.appendChild(m);
    m.querySelector("button").focus();
    m.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-a]");
      if (!b) return;
      closeFolderMenu();
      if (b.dataset.a === "rename") startRename(f.id);
      else deleteFolder(f.id);
    });
    m.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.stopPropagation(); closeFolderMenu(); dotsBtn.focus(); return; }
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      const items = [...m.querySelectorAll("button")]; // two items: both arrows go to the other one
      items[(items.indexOf(e.target) + 1) % items.length].focus();
    });
  }

  function startRename(id) {
    const f = byId(id);
    const item = document.querySelector(`.fn-row[data-f="${CSS.escape(id)}"] .fn-item`);
    if (!f || !item) return;
    const input = document.createElement("input");
    input.className = "fn-edit";
    input.value = f.name;
    input.maxLength = 60;
    input.setAttribute("aria-label", "Нова назва папки");
    const ico = document.createElement("span");
    ico.innerHTML = icon("folder");
    item.replaceChildren(ico, input);
    input.focus();
    input.select();
    let done = false;
    const finish = async (save) => {
      if (done) return;
      done = true;
      const name = input.value.trim();
      if (save && name && name !== f.name) {
        try { await api("PATCH", `/api/folders/${encodeURIComponent(id)}`, { name }); showToast("Папку перейменовано."); }
        catch (err) { showToast(err.message, "error"); }
      }
      await refresh();
    };
    input.addEventListener("click", (e) => e.stopPropagation());
    input.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Enter") { e.preventDefault(); finish(true); }
      else if (e.key === "Escape") { e.preventDefault(); finish(false); }
    });
    input.addEventListener("blur", () => finish(true));
  }

  async function deleteFolder(id) {
    const f = byId(id);
    if (!f) return;
    const n = countIn(id);
    const text = !n ? "Папка порожня, нічого не втратиться."
      : n === 1 ? "Саме відео не видалиться: воно повернеться в «Без папки»."
        : `Самі відео не видаляться: усі ${n} повернуться в «Без папки».`;
    if (!(await askConfirm(text, { title: `Видалити папку «${f.name}»?`, ok: "Видалити папку", danger: true }))) return;
    try {
      await api("DELETE", `/api/folders/${encodeURIComponent(id)}`);
      if (view === id) setView("NONE");
    } catch (err) { showToast(err.message, "error"); }
    await refresh();
  }

  // ── creating a folder (the «name» window) ──────────────────────────────────
  function askName({ title, intro = "", value = "", ok = "Створити", thumbs = [], note = "" }) {
    return new Promise((resolve) => {
      const back = document.createElement("div");
      back.className = "modal-backdrop ask-dialog";
      back.setAttribute("role", "dialog");
      back.setAttribute("aria-modal", "true");
      back.setAttribute("aria-labelledby", "fdTitle");
      const free = SUGGESTIONS.filter((s) => !list.some((f) => f.name.toLowerCase() === s.toLowerCase()));
      back.innerHTML = `
        <div class="modal-card">
          <div class="modal-body">
            <h3 class="modal-title" id="fdTitle">${escapeHtml(title)}</h3>
            ${intro ? `<p class="ask-text">${escapeHtml(intro)}</p>` : ""}
            ${thumbs.length ? `<div class="fd-two">${thumbs.map((t) => `<div><img src="${escapeHtml(t.src)}" alt=""><span>${escapeHtml(t.title)}</span></div>`).join("")}</div>` : ""}
            <input class="fd-input" type="text" maxlength="60" placeholder="Наприклад: Львів, Стендап, Для Reels" aria-label="Назва папки" value="${escapeHtml(value)}">
            <div class="fd-err" role="alert" hidden></div>
            ${free.length ? `<div class="fd-sug">${free.map((s) => `<button type="button" data-s="${escapeHtml(s)}">${escapeHtml(s)}</button>`).join("")}</div>` : ""}
            ${note ? `<p class="fd-note">${escapeHtml(note)}</p>` : ""}
          </div>
          <div class="modal-footer">
            <button type="button" class="btn btn-secondary" data-a="no">Скасувати</button>
            <button type="button" class="btn btn-primary" data-a="yes">${escapeHtml(ok)}</button>
          </div>
        </div>`;
      const input = back.querySelector(".fd-input");
      const err = back.querySelector(".fd-err");
      const yes = back.querySelector('[data-a="yes"]');
      const before = document.activeElement;
      const check = () => {
        const name = input.value.trim();
        const dup = !!name && list.some((f) => f.name.toLowerCase() === name.toLowerCase());
        err.hidden = !dup;
        err.textContent = dup ? `Папка «${name}» вже є. Обери іншу назву або відкрий цю.` : "";
        input.classList.toggle("err", dup);
        yes.disabled = !name || dup;
        return !yes.disabled;
      };
      const done = (v) => {
        document.removeEventListener("keydown", onKey, true);
        back.remove();
        if (before && before.focus) try { before.focus(); } catch (_) { /* the button is gone */ }
        resolve(v);
      };
      const onKey = (e) => {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(null); }
        else if (e.key === "Enter" && e.target === input) { e.preventDefault(); if (check()) done(input.value.trim()); }
        else if (e.key === "Tab") {
          const bs = [...back.querySelectorAll("input, button:not(:disabled)")];
          const i = bs.indexOf(document.activeElement);
          e.preventDefault();
          bs[(i + (e.shiftKey ? -1 : 1) + bs.length) % bs.length].focus();
        }
      };
      input.addEventListener("input", check);
      back.addEventListener("click", (e) => {
        const s = e.target.closest("button[data-s]");
        if (s) { input.value = s.dataset.s; check(); input.focus(); return; }
        const b = e.target.closest("button[data-a]");
        if (b) { if (b.dataset.a === "yes") { if (check()) done(input.value.trim()); } else done(null); }
        else if (e.target === back) done(null);
      });
      document.addEventListener("keydown", onKey, true);
      document.body.appendChild(back);
      check();
      input.focus();
      input.select();
    });
  }

  /** «+ Нова папка» (optionally with videos already inside): asks for a name, makes the folder, opens it. */
  async function createFolder(projectIds, opts = {}) {
    const name = await askName({ title: "Нова папка", intro: projectIds.length ? "" : "Як її назвати?", ...opts });
    if (!name) return null;
    try {
      const f = await api("POST", "/api/folders", { name, project_ids: projectIds });
      await load(); // the new folder must be known before it can be the open one
      setView(f.id);
      await refresh();
      if (projectIds.length) {
        toastUndo(`Папку «${f.name}» створено`, async () => {
          await api("DELETE", `/api/folders/${encodeURIComponent(f.id)}`);
          setView("NONE");
          await refresh();
        });
      }
      return f;
    } catch (err) {
      showToast(err.message, "error");
      return null;
    }
  }

  // ── moving ─────────────────────────────────────────────────────────────────
  function toastUndo(text, undo) {
    let el = $("fdToast");
    if (!el) {
      el = document.createElement("div");
      el.id = "fdToast";
      el.className = "toast dl-toast toast-success";
      el.setAttribute("role", "status");
      document.body.appendChild(el);
    }
    el.textContent = "";
    const span = document.createElement("span");
    span.textContent = text;
    el.appendChild(span);
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = "Скасувати";
    b.addEventListener("click", async () => {
      el.classList.remove("show");
      try { await undo(); } catch (err) { showToast(err.message, "error"); }
    });
    el.appendChild(b);
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 8000);
  }

  const putFolder = (pid, fid) => api("PUT", `/api/projects/${encodeURIComponent(pid)}/folder`, { folder_id: fid });

  /** Moves a video into a folder ('' = out of folders). Asks only when it already lies in another folder. */
  async function moveTo(p, fid) {
    const from = folderOf(p);
    if (from === fid) return;
    if (from && fid) {
      const ok = await askConfirm(`«${p.title}» зараз лежить у папці «${nameOf(from)}». Відео може бути лише в одній папці.`,
        { title: `Перемістити з «${nameOf(from)}» в «${nameOf(fid)}»?`, ok: "Перемістити" });
      if (!ok) return;
    }
    try {
      await putFolder(p.id, fid);
    } catch (err) {
      showToast(err.message, "error");
      return;
    }
    await refresh();
    toastUndo(fid ? `Переміщено в «${nameOf(fid)}»` : `Прибрано з папки «${nameOf(from)}»`,
      async () => { await putFolder(p.id, from); await refresh(); });
  }

  /** One card dropped on another: both go into a new folder (or the dragged one joins the target's folder). */
  async function dropOnVideo(a, b) {
    if (a.id === b.id) return;
    if (folderOf(b)) { await moveTo(a, folderOf(b)); return; }
    const af = folderOf(a);
    await createFolder([a.id, b.id], {
      title: "Нова папка з двох відео",
      intro: "",
      ok: "Створити папку",
      thumbs: [a, b].map((p) => ({ src: `/api/projects/${encodeURIComponent(p.id)}/thumbnail`, title: p.title })),
      note: af ? `«${a.title}» вийде з папки «${nameOf(af)}».` : "",
    });
  }

  // ── «⋯ → Перемістити в папку» inside a card's menu ─────────────────────────
  function showMoveMenu(menu, p, backToMain) {
    const cur = folderOf(p);
    const items = list.filter((f) => f.id !== cur).map((f) => `<button type="button" role="menuitem" data-m="${escapeHtml(f.id)}">${icon("folder")}${escapeHtml(f.name)}</button>`).join("");
    menu.innerHTML = `<button type="button" role="menuitem" data-m="__back">${icon("left")}Назад</button>${items}` +
      `<button type="button" role="menuitem" data-m="__new">${icon("plus")}Нова папка…</button>` +
      (cur ? `<button type="button" role="menuitem" data-m="__out">Прибрати з папки «${escapeHtml(nameOf(cur))}»</button>` : "");
    Home.fitMenu(menu); // the list of folders is longer than the menu it replaced
    menu.querySelectorAll("button")[1]?.focus();
    menu.onclick = (e) => {
      const b = e.target.closest("button[data-m]");
      if (!b) return;
      e.stopPropagation();
      const m = b.dataset.m;
      if (m === "__back") { backToMain(); return; }
      Home.closeMenus();
      if (m === "__new") createFolder([p.id]);
      else if (m === "__out") moveTo(p, "");
      else moveTo(p, m);
    };
  }

  // ── dragging cards ─────────────────────────────────────────────────────────
  function dragImage(p) {
    const el = document.createElement("div");
    el.className = "fd-pill";
    el.innerHTML = `<img src="/api/projects/${encodeURIComponent(p.id)}/thumbnail" alt=""><b>${escapeHtml(p.title)}</b>`;
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 0);
    return el;
  }

  /** Makes a video card draggable, and a drop target for other cards. */
  function decorateCard(el, p) {
    el.draggable = true;
    el.querySelectorAll("img").forEach((i) => { i.draggable = false; });
    el.addEventListener("dragstart", (e) => {
      dragging = p;
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", p.id);
      try { e.dataTransfer.setDragImage(dragImage(p), 24, 24); } catch (_) { /* the browser's own drag picture */ }
      document.body.classList.add("vid-dragging");
      Home.closeMenus();
      setTimeout(() => el.classList.add("dragging"), 0);
    });
    el.addEventListener("dragend", () => endDrag());
    el.addEventListener("dragover", (e) => {
      if (!dragging || dragging.id === p.id) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      if (!el.classList.contains("drop-target")) {
        el.classList.add("drop-target");
        const ov = document.createElement("div");
        ov.className = "vc-drop-ov";
        ov.innerHTML = `${icon("folder")}<b>${folderOf(p) ? `Перемістити в «${escapeHtml(nameOf(folderOf(p)))}»` : "Створити папку з цих двох відео"}</b><small>Відпусти, щоб продовжити</small>`;
        el.appendChild(ov);
      }
    });
    const leave = (e) => {
      if (e && e.relatedTarget && el.contains(e.relatedTarget)) return;
      el.classList.remove("drop-target");
      el.querySelector(".vc-drop-ov")?.remove();
    };
    el.addEventListener("dragleave", leave);
    el.addEventListener("drop", (e) => {
      if (!dragging || dragging.id === p.id) return;
      e.preventDefault();
      const a = dragging;
      leave();
      endDrag();
      dropOnVideo(a, p);
    });
  }

  function endDrag() {
    dragging = null;
    document.body.classList.remove("vid-dragging");
    document.querySelectorAll(".dragging, .drop-target").forEach((c) => c.classList.remove("dragging", "drop-target"));
    document.querySelectorAll(".vc-drop-ov, .fn-hint").forEach((c) => c.remove());
    document.querySelectorAll(".fn-item.drop").forEach((c) => c.classList.remove("drop"));
  }

  /** A panel item that accepts a dragged video. */
  function wireDrop(btn) {
    const key = btn.dataset.v || "__new";
    // a video can't be dropped where it already is, or on «Усі відео»
    const ok = () => {
      if (!dragging || key === "ALL") return false;
      const cur = folderOf(dragging);
      if (key === "NONE") return !!cur;
      if (key === "__new") return true;
      return key !== cur;
    };
    const hintText = () => (key === "NONE" ? "Прибрати з папки" : key === "__new" ? "Нова папка з цим відео" : `Перемістити в «${nameOf(key)}»`);
    btn.addEventListener("dragover", (e) => {
      if (!ok()) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      if (!btn.classList.contains("drop")) {
        btn.classList.add("drop");
        const r = btn.getBoundingClientRect();
        const h = document.createElement("div");
        h.className = "fn-hint";
        h.textContent = hintText();
        h.style.left = `${r.right + 10}px`;
        h.style.top = `${r.top + r.height / 2}px`;
        document.body.appendChild(h);
      }
    });
    const leave = () => { btn.classList.remove("drop"); document.querySelectorAll(".fn-hint").forEach((h) => h.remove()); };
    btn.addEventListener("dragleave", leave);
    btn.addEventListener("drop", (e) => {
      if (!ok()) return;
      e.preventDefault();
      const p = dragging;
      leave();
      endDrag();
      if (key === "__new") createFolder([p.id]);
      else moveTo(p, key === "NONE" ? "" : key);
    });
  }

  function init(opts) {
    getProjects = opts.projects;
    onChange = opts.onChange;
    document.addEventListener("click", (e) => { if (!e.target.closest(".fn-menu, .fn-dots")) closeFolderMenu(); });
    load().then(onChange);
  }

  return { init, load, matches, currentView, viewTitle, renderNav, decorateCard, showMoveMenu, hasFolders: () => list.length > 0, folderOf, nameOf };
})();
