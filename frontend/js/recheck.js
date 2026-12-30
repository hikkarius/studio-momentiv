/**
 * recheck.js — step 3 «Доперевірка»: Gemini looks once more at the places of the talk without a clip (backend/recheck.py).
 * The strip at the top is the whole video: grey = there are clips already, gold with a number = a find, white frame = the open one.
 * Below: the finds (best first), the player with a small wave and gold brackets, and the text. A status («В роботі», «Виконано») or
 * «На монтажний стіл» makes an ordinary clip, «Не беру» hides the find for good, «Повернути» / Ctrl+Z takes the last answer back.
 * A foreign video has a Ukrainian hint, as on step 1: the titles come by themselves (one request), the text by a button.
 */
const Recheck = (() => {
  const $ = (id) => document.getElementById(id);
  const MIN_LEN = 3, MAX_LEN = 180, SNAP = 0.6;
  let E = null;               // what the editor lends: st, api, toast, toastUndo, esc, fmt, fmtS, clock, plural, reloadClips, openClip, backHere, menu, showPop, closePop, trBody, markRows
  let project = null, finds = [], cur = -1, job = null, shown = false;
  let words = [], levels = null, view = { lo: 0, hi: 1 }, drag = null, saving = Promise.resolve(), busy = false;
  let timer = 0, seq = 0;
  let trBusy = "", trNote = "";
  const trAsked = new Set();  // finds already asked about on this page: a limit is not hit again and again by itself
  const log = [];             // answers given here, for Ctrl+Z: [{ id, project }]

  const video = () => $("rcVideo");
  const find = () => finds[cur];
  const url = (tail = "") => `/api/projects/${encodeURIComponent(project.id)}/recheck${tail}`;
  const running = () => !!job && (job.status === "queued" || job.status === "running");
  const findsWord = (n) => `${n} ${E.plural(n, "знахідка", "знахідки", "знахідок")}`;
  const post = (tail) => E.api(url(tail), { method: "POST" });

  // ─── State from the server ─────────────────────────────────────────────────
  /** A video was opened (or read again after a glue): what was found before is on the rail at once. */
  function load(p) {
    const same = project && project.id === p.id;
    project = p;
    if (!same) { finds = []; cur = -1; job = null; log.length = 0; words = []; levels = null; trNote = ""; }
    badge();
    refresh();
  }

  async function refresh() {
    clearTimeout(timer);
    if (!project) return;
    const mine = ++seq, id = project.id, was = running();
    let d;
    try { d = await E.api(url()); } catch (err) {
      if (mine === seq && project && was) timer = setTimeout(refresh, 3000); // the studio may be busy: ask again
      return;
    }
    if (mine !== seq || !project || project.id !== id) return;
    if (drag) { timer = setTimeout(refresh, 500); return; } // not under the hand that is moving an edge
    const before = finds.length;
    job = d.job;
    setFinds(d.finds);
    if (running()) timer = setTimeout(refresh, 1000);
    else if (was) ended(finds.length - before);
    if (shown) render(); else badge();
  }

  /** New list from the server; the open find stays open. */
  function setFinds(list) {
    const open = find()?.id;
    finds = list;
    const i = finds.findIndex((f) => f.id === open);
    cur = i >= 0 ? i : finds.length ? 0 : -1;
  }

  function ended(added) {
    if (job.status === "failed" && (finds.length || !shown)) E.toast(job.error || "Пошук не вдався", true);
    else if (job.status === "completed" && !shown) E.toast(added > 0 ? `Доперевірка: ${findsWord(added)}` : "Доперевірка: нового не знайшлось");
    else if (job.status === "completed" && finds.length && added <= 0) E.toast("Нового не знайшлось");
  }

  async function start() {
    if (busy || running()) return;
    busy = true;
    try {
      await post("");
      job = { status: "queued", progress: 0, message: "" };
      render();
    } catch (err) { E.toast(err.message, true); }
    busy = false;
    refresh();
  }
  async function cancel() {
    try { await E.api(url(), { method: "DELETE" }); if (job) job.message = "Зупиняю…"; render(); } catch (err) { E.toast(err.message, true); }
  }

  // ─── Rendering ─────────────────────────────────────────────────────────────
  function badge() {
    const mini = $("editor").classList.contains("rail-mini"), n = finds.length;
    $("edStep3").textContent = running() ? (mini ? "…" : "шукаю…") : n ? (mini ? String(n) : findsWord(n)) : !job || job.status !== "completed" ? (mini ? "" : "ще не шукав") : mini ? "✓" : "перевірено";
  }

  function render() {
    badge();
    renderLine();
    const has = finds.length > 0;
    $("rcCols").hidden = !has;
    $("rcStart").hidden = has;
    $("rcMore").hidden = !has;
    if (!has) { video().pause(); renderStart(); return; }
    const again = $("rcAgain");
    again.querySelector("span").textContent = running() ? `Шукаю… ${Math.round((job.progress || 0) * 100)}% · Зупинити` : "Шукати ще";
    renderCards();
    openFind();
    autoTranslate();
  }

  function renderStart() {
    const [t, p, b] = running() ? ["Шукаю пропущене", job.message || "Починаю…", "Зупинити"]
      : job && job.status === "failed" ? ["Не вийшло перевірити", job.error || job.message, "Спробувати ще раз"]
      : job && job.status === "completed" ? (/не знайшлось/.test(job.message)
        ? ["Нічого не пропущено", "Gemini переглянув місця без кліпів і не знайшов там нічого вартого.", "Шукати ще"]
        : ["Усе розібрано", "Знахідок більше немає. Те, що ти взяв, чекає на кроках 1 і 2 серед «В роботі».", "Шукати ще"])
      : ["Перевірити, чи нічого не пропустив?", "Gemini ще раз перегляне лише ті місця розмови, з яких немає кліпів.", "Знайти пропущене"];
    $("rcStartT").textContent = t;
    $("rcStartP").textContent = p;
    $("rcGo").innerHTML = `${running() ? "" : icon("spark")}${b}`;
    $("rcGo").classList.toggle("stop", running());
    $("rcProg").hidden = !running();
    if (running()) $("rcProg").firstElementChild.style.width = `${Math.round((job.progress || 0) * 100)}%`;
  }

  /** The whole talk as one strip. */
  function renderLine() {
    if (!project) return;
    const D = project.duration || 1, pc = (t) => `${(t / D) * 100}%`;
    $("rcBar").innerHTML = E.st.clips.map((c) => `<i style="left:${pc(c.start_sec)};width:${pc(c.end_sec - c.start_sec)}"></i>`).join("") +
      finds.map((f, i) => `<b data-i="${i}" class="${i === cur ? "on" : ""}" style="left:${pc(f.start_sec)};width:${pc(f.end_sec - f.start_sec)}"></b>`).join("");
    const step = [60, 120, 300, 600, 1200, 1800, 3600].find((s) => D / s <= 9) || 7200;
    let ticks = "";
    for (let t = 0; t < D - step * 0.45; t += step) ticks += `<span style="left:${pc(t)}">${E.fmtS(t)}</span>`;
    $("rcTicks").innerHTML = `${ticks}<span class="end">${E.fmtS(D)}</span>`;
    // numbers over the finds: close ones move apart so that each can be read and clicked
    const W = $("rcBar").clientWidth, R = 26;
    document.querySelector("#edRc .rc-line").classList.toggle("has-pins", finds.length > 0);
    const at = finds.map((f, i) => ({ i, x: ((f.start_sec + f.end_sec) / 2 / D) * W })).sort((a, b) => a.x - b.x);
    at.forEach((p, k) => { p.x = Math.max(p.x, k ? at[k - 1].x + R : R / 2); });
    for (let k = at.length - 1; k >= 0; k--) at[k].x = Math.min(at[k].x, k < at.length - 1 ? at[k + 1].x - R : W - R / 2);
    $("rcPins").innerHTML = at.map(({ i, x }) => `<button type="button" data-i="${i}" style="left:${x}px" aria-pressed="${i === cur}" title="${E.esc(finds[i].title)}" aria-label="Знахідка ${i + 1}: ${E.esc(finds[i].title)}">${i + 1}</button>`).join("");
  }

  function renderCards() {
    const L = $("rcList"), focused = L.contains(document.activeElement);
    $("rcCount").textContent = finds.length;
    L.innerHTML = finds.map((f, i) => `<li><button type="button" class="rc-card" data-i="${i}" aria-current="${i === cur}" title="${E.esc([f.title, ukTitle(f)].filter(Boolean).join("\n"))}">
        <span class="rc-im"><img src="${url(`/${f.id}/thumbnail`)}?s=${Math.round(f.start_sec * 10)}" alt="" loading="lazy" draggable="false"><em>${i + 1}</em><small>${dur(f)}</small></span>
        <span class="rc-ct">${ukTitle(f) ? `<span class="tr"><u>${E.esc(f.title)}</u><i>${E.esc(ukTitle(f))}</i></span>` : `<span>${E.esc(f.title)}</span>`}<b>★ ${E.esc(f.score)}</b></span></button></li>`).join("");
    L.querySelectorAll("img").forEach((im) => im.addEventListener("error", () => { im.style.visibility = "hidden"; }, { once: true }));
    const on = L.querySelector('[aria-current="true"]');
    if (on) { if (focused) on.focus({ preventScroll: true }); reveal(on); }
  }
  const dur = (f) => { const s = Math.round(f.end_sec - f.start_sec); return s >= 60 ? E.fmtS(s) : `${s} с`; };
  function reveal(el) {
    const L = $("rcList"), a = L.getBoundingClientRect(), b = el.getBoundingClientRect();
    if (b.top < a.top) L.scrollTop += b.top - a.top - 4; else if (b.bottom > a.bottom) L.scrollTop += b.bottom - a.bottom + 4;
    if (b.left < a.left) L.scrollLeft += b.left - a.left - 4; else if (b.right > a.right) L.scrollLeft += b.right - a.right + 4;
  }

  // ─── Ukrainian hint (foreign videos only; the clip itself stays as is) ─────
  const foreign = () => !!E.st.tr?.foreign;
  const ukTitle = (f) => (foreign() && f.uk?.title) || "";
  function renderTr() {
    const f = find(), box = $("rcTr");
    box.hidden = !foreign() || !f;
    if (box.hidden) return;
    box.innerHTML = ukTitle(f) ? `<span class="ed-tr-l">🌐 Українською:</span> ${E.esc(ukTitle(f))}`
      : trBusy ? "🌐 Перекладаю…"
      : `<button type="button" class="ed-btn sm">🌐 Перекласти назви українською</button>${trNote ? ` <span class="ed-small">${E.esc(trNote)}</span>` : ""}`;
  }
  /** Titles without a hint are asked about by themselves, all together, once. */
  function autoTranslate() {
    if (!shown || !foreign() || trBusy || running()) return;
    if (finds.some((f) => !f.uk && !trAsked.has(f.id))) translate();
  }
  /** null = the titles of all finds, else the text of this find. */
  async function translate(findId = null) {
    if (trBusy) return;
    const id = project.id;
    if (findId == null) finds.forEach((f) => trAsked.add(f.id));
    trBusy = findId == null ? "titles" : "text"; trNote = "";
    renderTr(); renderTrText();
    try {
      await saving;
      const d = await E.api(url("/translate"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(findId == null ? {} : { find_id: findId }) });
      if (project && project.id === id) finds.forEach((f) => { // only the hint: an edge may be under the hand
        const n = d.finds.find((x) => x.id === f.id);
        if (n?.uk) f.uk = n.uk;
      });
    } catch (err) {
      if (project && project.id === id) { if (findId == null) trNote = err.message; else E.toast(err.message, true); }
    }
    trBusy = "";
    if (!project || !shown || !finds.length) return;
    renderCards(); renderTr(); renderTrText();
    autoTranslate(); // another video or new finds came while this one was on its way
  }
  /** The translated lines inside the edges and the button, drawn by the same code as on step 1. */
  const trLines = () => { const f = find(); return (foreign() && f?.uk?.lines || []).filter((l) => l.end > f.start_sec && l.start < f.end_sec); };
  function renderTrText() {
    const box = $("rcTrText"), lines = trLines();
    box.hidden = !foreign() || !find();
    box.innerHTML = box.hidden ? "" : E.trBody(lines.length ? lines : null, trBusy === "text", "rc");
    if (trBusy) box.querySelector("#rcTrLines")?.setAttribute("disabled", "");
    mark();
  }
  function mark() { if (shown && find()) E.markRows(trLines(), video().currentTime, "rc", video(), $("rcText")); }

  let openId = null;
  /** The middle and the right column for the open find. Called on every render, so it does the heavy part only for a new one. */
  function openFind() {
    const f = find();
    if (!f) return;
    $("rcNo").textContent = cur + 1;
    $("rcTitle").textContent = f.title;
    $("rcScore").textContent = `★ ${f.score}`;
    $("rcWhy").innerHTML = f.reason ? `<b>Чому:</b> ${E.esc(f.reason)}` : "";
    renderTr();
    ensureVideo();
    if (openId === f.id) { drawTrack(); return; }
    openId = f.id;
    video().pause();
    words = []; levels = null;
    frameView();
    seek(f.start_sec);
    drawTrack();
    renderWords();
    loadAround();
  }

  function frameView() {
    const f = find(), pad = Math.max(5, (f.end_sec - f.start_sec) * 0.18);
    view = { lo: Math.max(0, f.start_sec - pad), hi: Math.min(project.duration || Infinity, f.end_sec + pad) };
  }

  /** Words and loudness a little wider than the view, so that a dragged bracket has something to go over. */
  async function loadAround(scroll = true) {
    const f = find();
    if (!f) return;
    const q = `?lo=${Math.max(0, f.start_sec - 45).toFixed(2)}&hi=${(f.end_sec + 45).toFixed(2)}`;
    const mine = () => shown && find()?.id === f.id;
    E.api(url(`/${f.id}/words${q}`)).then((d) => { if (mine()) { words = d.words; renderWords(scroll); } }).catch((err) => Api.note("recheck words", err));
    E.api(url(`/${f.id}/levels${q}`)).then((d) => {
      if (!mine() || !d.db.length) return;
      const sorted = [...d.db].sort((a, b) => a - b), at = (p) => sorted[Math.floor((sorted.length - 1) * p)];
      levels = { ...d, floor: at(0.05), top: at(0.98) };
      drawWave();
    }).catch((err) => Api.note("recheck levels", err)); // the brackets work without the wave
  }

  function renderWords(scroll = false) {
    const f = find(), W = $("rcWords"), body = $("rcText");
    W.innerHTML = words.map((w, j) => {
      const out = w.start < f.start_sec - 0.05 || w.start >= f.end_sec;
      return `<span class="ed-w${out ? " out" : ""}" data-j="${j}">${E.esc(w.word)}</span>`;
    }).join(" ");
    renderTrText();
    const first = W.querySelector(".ed-w:not(.out)");
    if (scroll && first) body.scrollTop += first.getBoundingClientRect().top - body.getBoundingClientRect().top - 120;
  }

  /** The menu of a word, as on step 1. */
  function wordMenu(j, x, y) {
    E.closePop();
    const w = words[j], f = find(), inside = w.start >= f.start_sec - 0.05 && w.start < f.end_sec, pop = document.createElement("div");
    pop.className = "ed-wpop"; pop.id = "edPop"; pop.setAttribute("role", "menu");
    const item = (p, ic, t) => `<button class="ed-btn" type="button" role="menuitem" data-p="${p}">${icon(ic)}${t}</button>`;
    pop.innerHTML = `<div class="cap">«${E.esc(w.word)}» · ${E.fmt(w.start)}</div>${inside ? item("play", "play", "Слухати звідси") : ""}` +
      item("start", "right", "Почати з цього слова") + item("end", "left", "Закінчити цим словом") +
      (inside ? "" : '<div class="cap">Поза моментом. Щоб почути, спершу посунь дужку.</div>');
    pop.addEventListener("click", (ev) => {
      const a = ev.target.closest("[data-p]")?.dataset.p;
      if (!a) return;
      E.closePop();
      if (a === "play") { listen(j); return; }
      const t = wordEdge(a, j), g = find();
      if (a === "start" && t >= g.end_sec - MIN_LEN) { E.toast("Це слово після кінця моменту. Спершу посунь кінець.", true); return; }
      if (a === "end" && t <= g.start_sec + MIN_LEN) { E.toast("Це слово перед початком моменту. Спершу посунь початок.", true); return; }
      moveEdge(a, t, true);
      save(); frameView(); loadAround(false); drawTrack();
      seek(a === "start" ? g.start_sec : g.end_sec - 0.05);
    });
    E.showPop(pop, x, y);
  }
  function listen(j) {
    const w = words[j], f = find();
    E.closePop();
    if (!w || w.start < f.start_sec - 0.05 || w.start >= f.end_sec) return;
    seek(w.start - 0.05);
    if (video().paused) toggle();
  }

  // ─── Player ────────────────────────────────────────────────────────────────
  function ensureVideo() {
    const src = `/api/media?path=${encodeURIComponent(project.preview_path || project.source_path)}`, v = video();
    if (v.getAttribute("src") === src) return;
    v.src = src;
    v.load();
    openId = null;
  }
  function seek(t) {
    const f = find();
    if (!f) return;
    video().currentTime = Math.min(Math.max(t, f.start_sec), f.end_sec);
    onTime();
  }
  function toggle() {
    const v = video(), f = find();
    if (!f) return;
    if (!v.paused) { v.pause(); return; }
    if (v.currentTime >= f.end_sec - 0.1 || v.currentTime < f.start_sec - 0.05) seek(f.start_sec);
    v.play().catch(() => { /* stopped before it began */ });
  }
  function speed(r) {
    video().defaultPlaybackRate = video().playbackRate = r;
    $("rcSpeed").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.r) === r)));
  }
  function onTime() {
    const f = find(), v = video();
    if (!f) return;
    if (!v.paused && v.currentTime >= f.end_sec) { v.pause(); v.currentTime = f.start_sec; }
    const t = v.currentTime;
    $("rcTc").innerHTML = `<b>${E.fmt(Math.max(0, t - f.start_sec))}</b> / ${E.fmt(f.end_sec - f.start_sec)}`;
    const ph = $("rcTrack").querySelector(".rc-ph");
    ph.style.left = pos(Math.min(Math.max(t, f.start_sec), f.end_sec));
    const now = words.findIndex((w) => t >= w.start && t < w.end + 0.05), old = $("rcWords").querySelector(".now");
    if (old && old.dataset.j !== String(now)) old.classList.remove("now");
    if (now >= 0 && !v.paused) $("rcWords").querySelector(`[data-j="${now}"]`)?.classList.add("now");
    mark();
  }
  function onPlay() {
    const p = video().paused;
    $("rcScreen").classList.toggle("paused", p);
    $("rcPlay").textContent = p ? "▶" : "❚❚";
    $("rcPlay").setAttribute("aria-label", p ? "Грати" : "Пауза");
    if (!p) requestAnimationFrame(function tick() { if (!video().paused) { onTime(); requestAnimationFrame(tick); } });
  }

  // ─── The wave and its brackets ─────────────────────────────────────────────
  const pos = (t) => `${((t - view.lo) / (view.hi - view.lo)) * 100}%`;
  function drawTrack() {
    const f = find(), T = $("rcTrack");
    if (!f) return;
    const sel = T.querySelector(".rc-sel");
    sel.style.left = pos(f.start_sec);
    sel.style.right = `calc(100% - ${pos(f.end_sec)})`;
    [["start", f.start_sec, ".rc-t0"], ["end", f.end_sec, ".rc-t1"]].forEach(([h, t, lab]) => {
      const x = T.querySelector(lab), b = sel.querySelector(`[data-h="${h}"]`);
      x.textContent = E.fmtS(t); x.style.left = pos(t);
      b.setAttribute("aria-valuenow", t.toFixed(1)); b.setAttribute("aria-valuetext", E.fmt(t));
    });
    drawWave();
    onTime();
  }
  function drawWave() {
    const cv = $("rcTrack").querySelector("canvas"), f = find(), W = cv.clientWidth, H = cv.clientHeight;
    if (!f || !W || !H) return;
    const dpr = window.devicePixelRatio || 1, g = cv.getContext("2d");
    cv.width = W * dpr; cv.height = H * dpr;
    if (!levels) return;
    g.scale(dpr, dpr);
    const css = getComputedStyle($("editor")), gold = css.getPropertyValue("--ed-accent").trim(), grey = css.getPropertyValue("--ed-faint").trim();
    const step = 4;
    for (let x = 0; x < W; x += step) {
      const t0 = view.lo + (x / W) * (view.hi - view.lo), t1 = view.lo + ((x + step) / W) * (view.hi - view.lo);
      const i0 = Math.max(0, Math.floor((t0 - levels.start) * levels.rate)), i1 = Math.min(levels.db.length, Math.max(i0 + 1, Math.ceil((t1 - levels.start) * levels.rate)));
      let m = -120;
      for (let i = i0; i < i1; i++) if (levels.db[i] > m) m = levels.db[i];
      const a = Math.max(0, Math.min(1, (m - levels.floor) / (levels.top - levels.floor || 1))), h = Math.max(2, a * (H - 8));
      const inside = (t0 + t1) / 2 >= f.start_sec && (t0 + t1) / 2 <= f.end_sec;
      g.globalAlpha = inside ? 0.9 : 0.4;
      g.fillStyle = inside ? gold : grey;
      g.fillRect(x, (H - h) / 2, step - 1.5, h);
    }
  }

  const wordEdge = (h, j) => (h === "start" ? Math.max(words[j - 1]?.end ?? 0, words[j].start - 0.12) : Math.min(words[j + 1]?.start ?? Infinity, words[j].end + 0.3));
  /** A bracket near the edge of a word stops at the word (Alt = exactly here), as on step 1. */
  function snap(h, t, exact) {
    if (exact || !words.length) return t;
    let best = t, d = SNAP;
    words.forEach((w, j) => {
      const e = wordEdge(h, j);
      if (Math.abs(e - t) < d) { d = Math.abs(e - t); best = e; }
    });
    return best;
  }
  function moveEdge(h, t, exact) {
    const f = find(), end = project.duration || Infinity;
    t = snap(h, t, exact);
    if (h === "start") f.start_sec = Math.max(0, f.end_sec - MAX_LEN, Math.min(t, f.end_sec - MIN_LEN));
    else f.end_sec = Math.min(end, f.start_sec + MAX_LEN, Math.max(t, f.start_sec + MIN_LEN));
    f.start_sec = Math.round(f.start_sec * 100) / 100; f.end_sec = Math.round(f.end_sec * 100) / 100;
    drawTrack();
    renderWords();
  }
  function save() {
    const f = find(), body = JSON.stringify({ start: f.start_sec, end: f.end_sec });
    renderLine();
    const card = $("rcList").querySelector(`[data-i="${cur}"] small`);
    if (card) card.textContent = dur(f);
    saving = saving.then(() => E.api(url(`/${f.id}`), { method: "PUT", headers: { "Content-Type": "application/json" }, body }))
      .catch((err) => E.toast("Межі не збереглися: " + err.message, true));
  }
  const timeAt = (e) => { const r = $("rcTrack").querySelector("canvas").getBoundingClientRect(); return view.lo + ((e.clientX - r.left) / r.width) * (view.hi - view.lo); };
  function wireTrack() {
    const T = $("rcTrack");
    T.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || !find()) return;
      const h = e.target.dataset.h || null;
      e.preventDefault();
      T.setPointerCapture(e.pointerId);
      drag = { h, off: h ? timeAt(e) - find()[`${h}_sec`] : 0 };
      if (h) video().pause(); else seek(timeAt(e));
    });
    T.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const t = timeAt(e);
      if (!drag.h) { seek(t); return; }
      drag.moved = true;
      moveEdge(drag.h, Math.min(view.hi, Math.max(view.lo, t - drag.off)), e.altKey);
      video().currentTime = drag.h === "start" ? find().start_sec : Math.max(find().start_sec, find().end_sec - 0.05);
    });
    const up = () => {
      if (!drag) return;
      const d = drag;
      drag = null;
      if (!d.h || !d.moved) return;
      save();
      frameView(); // room around the new edges for the next pull
      loadAround(false);
      drawTrack();
    };
    T.addEventListener("pointerup", up);
    T.addEventListener("pointercancel", up);
    T.addEventListener("keydown", (e) => {
      const h = e.target.dataset?.h;
      if (!h || !/^Arrow(Left|Right)$/.test(e.key) || !find()) return;
      e.preventDefault(); e.stopPropagation();
      moveEdge(h, find()[`${h}_sec`] + (e.key === "ArrowLeft" ? -0.2 : 0.2), true);
      save();
    });
  }

  // ─── Answers ───────────────────────────────────────────────────────────────
  function pick(i) {
    if (i < 0 || i >= finds.length) return;
    cur = i;
    renderLine(); renderCards(); openFind();
  }

  const TAKEN = { "": "На монтажному столі", keep: "Взято: кліп чекає «В роботі»", done: "Кліп на полиці «Виконані»" };
  /** «Не беру» hides the find; a status makes it a clip. `go` = and open that clip on step 1. */
  async function answer(status, go = false) {
    const f = find(), taken = status !== "drop";
    if (!f || busy) return;
    busy = true;
    seq++; // a list asked for before this answer must not bring the find back
    video().pause();
    const id = project.id, i = cur;
    try {
      await saving; // the clip gets the edges on the screen
      const d = await E.api(url(`/${f.id}/${taken ? "take" : "drop"}`), taken ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status }) } : { method: "POST" });
      if (!project || project.id !== id) return;
      const entry = { id: f.id, project: id };
      log.push(entry);
      finds = finds.filter((x) => x.id !== f.id);
      cur = Math.min(i, finds.length - 1);
      if (taken) await E.reloadClips();
      render();
      const clip = d.find.clip_index;
      if (go) {
        E.openClip(clip);
        E.toastUndo(TAKEN[""], () => { E.backHere(); undo(entry); }, "↶ Назад у знахідки");
      } else E.toastUndo(taken ? TAKEN[status] : "Знахідку сховано", () => undo(entry), undefined, taken ? ["Відкрити", () => E.openClip(clip)] : null);
    } catch (err) { E.toast("Не вдалося: " + err.message, true); } finally { busy = false; if (running()) refresh(); }
  }

  async function undo(entry = log[log.length - 1]) {
    if (!entry || busy || !project || entry.project !== project.id) return;
    busy = true;
    seq++;
    try {
      const d = await post(`/${entry.id}/undo`);
      log.splice(log.indexOf(entry), 1);
      await E.reloadClips();
      finds = [...finds, d.find].sort((a, b) => b.score - a.score || a.start_sec - b.start_sec);
      cur = finds.findIndex((x) => x.id === entry.id);
      if (shown) render(); else badge();
      E.toast("Повернуто");
    } catch (err) {
      if (!Api.isOffline()) log.splice(log.indexOf(entry), 1); // a clip already worked on stays: Ctrl+Z goes on to the answer before it
      E.toast(err.message, true);
    } finally { busy = false; if (running()) refresh(); }
  }

  /** Keys while step 3 is open. */
  function key(e, ownsKey) {
    const t = e.target;
    if (e.key === "Escape") { E.menu(null); return; }
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.code === "KeyZ") { e.preventDefault(); undo(); return; }
    if (e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || (t.closest && t.closest(".theme-menu"))) return;
    if (!finds.length || ownsKey(t, e.key)) return;
    const k = e.key;
    if (k === " ") { e.preventDefault(); toggle(); }
    else if (k === "ArrowDown") { e.preventDefault(); pick(cur + 1); }
    else if (k === "ArrowUp") { e.preventDefault(); pick(cur - 1); }
    else if (k === "ArrowLeft") { e.preventDefault(); seek(video().currentTime - 2); }
    else if (k === "ArrowRight") { e.preventDefault(); seek(video().currentTime + 2); }
    else if (e.repeat) return; // a held key must not answer for the next finds too
    else if (/^[yYнН]$/.test(k)) answer("keep");
    else if (/^[uUгГ]$/.test(k)) answer("done");
    else if (/^[nNтТ]$/.test(k)) answer("drop");
  }

  // ─── Step on / off ─────────────────────────────────────────────────────────
  function show() {
    shown = true;
    $("editor").classList.add("is-rc");
    $("edRc").hidden = false;
    openId = null;
    render();
  }
  function hide() {
    if (!shown) return;
    shown = false;
    video().pause();
    $("editor").classList.remove("is-rc");
    $("edRc").hidden = true;
    $("rcMore").hidden = true;
  }
  function close() {
    hide();
    clearTimeout(timer);
    seq++;
    project = null; finds = []; cur = -1; job = null; openId = null; log.length = 0;
    const v = video();
    if (v.getAttribute("src")) { v.removeAttribute("src"); v.load(); }
  }

  function init(lent) {
    E = lent;
    const v = video();
    v.addEventListener("timeupdate", onTime);
    v.addEventListener("seeked", onTime);
    v.addEventListener("play", onPlay);
    v.addEventListener("pause", onPlay);
    $("rcScreen").addEventListener("click", toggle);
    $("rcPlay").addEventListener("click", toggle);
    $("rcSpeed").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) speed(Number(b.dataset.r)); });
    $("rcTake").addEventListener("click", () => answer("keep"));
    $("rcOpen").addEventListener("click", () => answer("", true));
    const menu = (btn, at) => E.menu((s) => { if (s) answer(s); }, btn, at);
    $("rcStatus").addEventListener("click", (e) => { e.stopPropagation(); if ($("rcStatus").getAttribute("aria-expanded") === "true") E.menu(null); else menu($("rcStatus")); });
    $("rcScreen").addEventListener("contextmenu", (e) => { e.preventDefault(); e.stopPropagation(); menu(null, { x: e.clientX, y: e.clientY }); });
    $("rcList").addEventListener("contextmenu", (e) => {
      const b = e.target.closest("[data-i]");
      if (!b) return;
      e.preventDefault(); e.stopPropagation();
      if (Number(b.dataset.i) !== cur) pick(Number(b.dataset.i)); // the menu is about the open find
      menu(null, { x: e.clientX, y: e.clientY });
    });
    $("rcTrText").addEventListener("click", (e) => {
      const at = e.target.closest(".ed-trt");
      if (at) seek(Number(at.dataset.t)); else if (e.target.closest("#rcTrLines")) translate(find().id);
    });
    $("rcTr").addEventListener("click", (e) => { if (e.target.closest("button")) translate(); });
    $("rcDrop").addEventListener("click", () => answer("drop"));
    $("rcGo").addEventListener("click", () => (running() ? cancel() : start()));
    $("rcAgain").addEventListener("click", () => (running() ? cancel() : start()));
    ["rcList", "rcPins", "rcBar"].forEach((id) => $(id).addEventListener("click", (e) => { const b = e.target.closest("[data-i]"); if (b) pick(Number(b.dataset.i)); }));
    $("rcWords").addEventListener("click", (e) => {
      const el = e.target.closest(".ed-w");
      if (el) wordMenu(Number(el.dataset.j), e.clientX, el.getBoundingClientRect().bottom - 12);
    });
    $("rcWords").addEventListener("dblclick", (e) => { const el = e.target.closest(".ed-w"); if (el) listen(Number(el.dataset.j)); });
    wireTrack();
    new ResizeObserver(() => { if (shown) { renderLine(); if (find()) drawWave(); } }).observe($("edRc"));
    new ResizeObserver(() => { if (shown && find()) drawWave(); }).observe($("rcTrack")); // the text panel was dragged
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if (shown && find()) drawWave(); }); // theme «авто»
    new MutationObserver(() => { if (shown && find()) drawWave(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }

  /** The editor has learned the language of the video. */
  function langKnown() { if (shown && finds.length) { renderCards(); renderTr(); renderWords(); autoTranslate(); } }

  return { init, load, show, hide, close, key, badge, langKnown, mark, state: () => ({ shown, n: finds.length, cur, job, find: find() }) };
})();
