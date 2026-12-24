/* vx/pick.js — «Вибрати кілька» on both steps, in every shelf: mark clips like messages in Telegram, then change their state,
 * cut their pauses, put a template on them (step 2) or download them, file after file or as one archive
 * (step 1: clean 16:9; step 2: 9:16 with subtitles; a clip not made yet is made first).
 * The same marks stand on the strip of clips and in the list «Усі разом». The states themselves: pickMany() in editor.js. */
window.VxParts = window.VxParts || {};
VxParts.pick = (K) => {
  const { ctx, $, st, save, flush, saveUntouched, undoneWord, failedNote, isList, refreshList, clipMode, tplMode, applyTemplate } = K;
  let on = false, pid = "", place = "", last = null, busy = ""; // last: the clip marked last, Shift goes on from it; busy: what is being done to the marked clips
  let run = null; // run: the download going on, it lives on when another video is opened
  const set = new Set(); // clip_index of the marked clips

  const filesOf = (c) => (c.kind === "story" && c.story_view === "parts" ? [1, 2] : [0]); // «2 частини» = two files
  const fileWord = (n) => (n % 10 === 1 && n % 100 !== 11 ? "файл"
    : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? "файли" : "файлів");
  /** The marked clips in the order of the cards on the strip, so the download goes left to right. */
  const chosen = () => {
    const at = [...$("edList").querySelectorAll(".ed-row")].map((li) => ctx.clips()[Number(li.dataset.i)]);
    return ctx.strip().filter((c) => set.has(c.clip_index)).sort((a, b) => at.indexOf(a) - at.indexOf(b));
  };
  const wide = () => $("edVx").hidden; // step 1: clean 16:9
  const runHere = () => !!run && run.pid === ctx.pid();
  const active = () => on && !$("editor").hidden;

  function paintPick() {
    if (!ctx.clip()) return;
    if (pid !== ctx.pid()) { // another video: its own marks
      pid = ctx.pid();
      set.clear();
      on = runHere();
      if (on) run.clips.forEach((c) => set.add(c.clip_index));
    }
    const all = ctx.strip(), ids = new Set(all.map((c) => c.clip_index)), now = `${wide()}|${ctx.shelf()}`;
    if (!runHere()) {
      if (place !== now) { on = false; set.clear(); } // another step or shelf: its own marks
      [...set].forEach((i) => { if (!ids.has(i)) set.delete(i); }); // left the shelf
      if (!all.length) on = false;
    }
    place = now;
    const show = active(), running = show && runHere();
    $("editor").classList.toggle("picking", show);
    $("vxPickBtn").hidden = all.length < 2;
    $("vxPickBar").hidden = !show;
    marks(show);
    if (!show) { closeMenu(); return; }
    $("vxPickBar").classList.toggle("run", running);
    ["vxPickX", "vxPickAll", "vxPickTo", "vxPickMore", "vxPickZip", "vxPickGo"].forEach((id) => { $(id).hidden = running; });
    ["vxPickProg", "vxPickStop"].forEach((id) => { $(id).hidden = !running; });
    if (running) { paintRun(); return; }
    const sel = chosen(), n = sel.length, files = sel.reduce((a, c) => a + filesOf(c).length, 0);
    $("vxPickN").textContent = n ? `Вибрано ${n}` : "Познач кліпи";
    $("vxPickAll").textContent = n === all.length ? "Зняти всі" : `Усі ${all.length}`;
    $("vxPickInfo").textContent = busy || (wide() ? "чисте 16:9" : "9:16 із субтитрами");
    $("vxPickBar").classList.toggle("busy", !!busy);
    const shelf = ctx.shelf();
    $("vxPickTo").querySelectorAll("button").forEach((b) => { b.hidden = (b.dataset.s || "new") === shelf; b.disabled = !n || !!busy; });
    ["vxPickMore", "vxPickZip", "vxPickGo"].forEach((id) => { $(id).disabled = !n || !!busy; });
    $("vxPickGo").querySelector("span").textContent = n ? `Скачати ${files} ${fileWord(files)}` : "Скачати";
  }

  /** The circles on the cards of the strip and on the rows of the list. */
  function marks(show) {
    const mark = (el, box, idx) => {
      const yes = show && set.has(idx), got = yes && runHere() && run.got.has(idx);
      let m = box.querySelector(".vx-pickc");
      el.classList.toggle("picked", yes);
      if (!show) { if (m) m.remove(); return; }
      if (!m) { m = document.createElement("i"); m.setAttribute("aria-hidden", "true"); box.append(m); }
      m.className = `vx-pickc${got ? " got" : yes ? " on" : ""}`;
      m.textContent = got ? "⬇" : yes ? "✓" : "";
    };
    const clips = ctx.clips();
    $("edList").querySelectorAll(".ed-row").forEach((li) => {
      const c = clips[Number(li.dataset.i)];
      if (!c) return;
      mark(li, li.querySelector(".ed-th"), c.clip_index);
      if (show) { li.setAttribute("role", "checkbox"); li.setAttribute("aria-checked", String(set.has(c.clip_index))); }
      else { li.removeAttribute("role"); li.removeAttribute("aria-checked"); }
    });
    $("vxLRows").querySelectorAll(".vx-lrow").forEach((r) => {
      const idx = Number(r.dataset.i), name = r.querySelector(".vx-lname");
      mark(r, r.firstElementChild, idx);
      if (show) { name.setAttribute("role", "checkbox"); name.setAttribute("aria-checked", String(set.has(idx))); }
      else { name.removeAttribute("role"); name.removeAttribute("aria-checked"); }
    });
  }

  function paintRun() {
    const n = run.clips.length, c = run.now;
    $("vxPickN").textContent = `${run.zip ? "Збираю ZIP:" : "Скачую"} ${Math.min(run.done + 1, n)} з ${n}`;
    $("vxPickProg").firstElementChild.style.width = `${run.percent}%`;
    $("vxPickInfo").textContent = c ? `№${c.num} · ${run.text}` : run.text;
    $("vxPickStop").disabled = run.stopped;
  }

  /** What the studio does for the clip right now, from the same data as the line «Зараз: …» (ctx.pid() is encoded for links). */
  function follow(r) {
    const find = (kind) => Activity.find(kind, decodeURIComponent(r.pid), r.now && r.now.clip_index);
    const work = r.now && (find("render") || find("cut")), part = work ? work.percent || 0 : 0;
    r.text = work ? `збираю відео${work.percent != null ? ` ${work.percent}%` : ""}` : r.now && find("faces") ? "шукаю обличчя"
      : Activity.find("render") ? "чекаю черги" : "готую";
    if (!r.zip) r.percent = Math.round((r.done * 100 + part) / r.clips.length);
  }

  function setOn(v) {
    on = v;
    last = null;
    DropReason.cancel();
    if (!v) set.clear();
    paintPick();
  }
  /** A press on a clip. Shift marks everything between this clip and the one marked last (at first: the open clip). */
  function press(idx, range, order) {
    if (runHere() || busy) return; // what is being worked on is not changed on the way
    if (!ctx.strip().some((c) => c.clip_index === idx)) return;
    DropReason.cancel(); // the question was about the clips marked before
    const from = order.indexOf(last ?? (ctx.clip() || {}).clip_index), to = order.indexOf(idx);
    if (range && from >= 0) order.slice(Math.min(from, to), Math.max(from, to) + 1).forEach((i) => set.add(i));
    else if (!set.delete(idx)) set.add(idx);
    last = idx;
    paintPick();
  }

  /** A state for the marked clips (a button, a menu line or a key). True when it was for them. */
  function pickState(status) {
    if (!active()) return false;
    closeMenu();
    if (!runHere() && !busy) ctx.pickMany(status, chosen());
    return true;
  }
  async function pauses() {
    const clips = chosen(), n = clips.length;
    busy = "Шукаю паузи";
    paintPick();
    try { await ctx.pausesMany(clips, (i) => { busy = `Шукаю паузи: ${i + 1} з ${n}`; paintPick(); }); } finally { busy = ""; paintPick(); }
  }
  async function template(name) {
    const clips = chosen(), n = clips.length;
    if (!(await window.askConfirm(`Застосувати шаблон «${name}» до вибраних кліпів (${n})?`, { ok: "Застосувати" }))) return;
    try {
      const done = await applyTemplate(name, clips.map((c) => c.clip_index));
      ctx.toast(`«${name}» на ${done} ${undoneWord(done) === "кліп" ? "кліпі" : "кліпах"}${done < n ? ". Решта в іншому режимі кадру" : ""}`);
      if (isList()) refreshList();
    } catch (e) { ctx.toast(e.message, true); }
  }

  // ─── The menu of the marked clips: «Ще ▾» shows its middle part, the right mouse button all of it ───
  const menu = $("vxPickMenu"), sub = $("vxPickTpl");
  let opener = null;
  function closeMenu() {
    if (menu.hidden) return;
    const back = opener && menu.contains(document.activeElement);
    menu.hidden = true;
    sub.classList.remove("open", "flip");
    $("vxPickMore").setAttribute("aria-expanded", "false");
    if (back) opener.focus({ preventScroll: true });
    opener = null;
  }
  function openMenu(at) {
    const clips = chosen(), n = clips.length, shelf = ctx.shelf();
    $("vxPickMenuN").textContent = `Вибрано ${n} ${undoneWord(n)}`;
    menu.querySelectorAll(".all").forEach((el) => { el.hidden = !at; });
    menu.querySelectorAll("[data-s]").forEach((b) => { if (b.tagName === "BUTTON" && at) b.hidden = (b.dataset.s || "new") === shelf; });
    const modes = new Set(clips.map(clipMode)), fit = wide() ? [] : (st.templates || []).filter((t) => modes.has(tplMode(t)));
    sub.hidden = !fit.length;
    sub.querySelector(".ed-submenu").replaceChildren(...fit.map((t) => {
      const b = document.createElement("button"), s = document.createElement("span"), w = document.createElement("b");
      b.type = "button"; b.dataset.tpl = t.name; b.setAttribute("role", "menuitem");
      w.textContent = t.name; s.append(w); b.append(s);
      return b;
    }));
    menu.hidden = false;
    const w = menu.offsetWidth, h = menu.offsetHeight, m = $("vxPickMore").getBoundingClientRect();
    const x = at ? at.x : m.left, y = at ? (at.y + h + 8 > window.innerHeight ? at.y - h : at.y) : m.top - h - 8;
    menu.style.left = `${Math.max(8, Math.min(x, window.innerWidth - w - 8))}px`;
    menu.style.top = `${Math.max(8, y)}px`;
    opener = at ? null : $("vxPickMore");
    $("vxPickMore").setAttribute("aria-expanded", String(!at));
    menu.querySelector("button:not([hidden])").focus({ preventScroll: true });
  }
  function openSub(focus) {
    const box = sub.querySelector(".ed-submenu");
    sub.classList.add("open");
    sub.classList.toggle("flip", menu.getBoundingClientRect().right + box.offsetWidth + 8 > window.innerWidth);
    box.style.top = "";
    const over = box.getBoundingClientRect().bottom + 8 - window.innerHeight;
    if (over > 0) box.style.top = `${box.offsetTop - over}px`;
    if (focus) box.querySelector("button")?.focus({ preventScroll: true });
  }
  /** The right mouse button on a marked clip. False: the clip is not marked, its own menu opens. */
  function pickMenu(e, c) {
    if (!active() || !set.has(c.clip_index) || runHere() || busy) return false;
    e.preventDefault();
    e.stopPropagation();
    closeMenu();
    openMenu({ x: e.clientX, y: e.clientY });
    return true;
  }

  async function start(zip) {
    const clips = chosen();
    if (!clips.length) return;
    if (run) { ctx.toast("Спершу докачаються кліпи з іншого відео", true); return; }
    const r = run = { pid: ctx.pid(), clips, zip, wide: wide(), place, done: 0, percent: 0, text: "готую", now: null, got: new Set(), failed: [], files: 0, path: "", stopped: false, saving: false };
    paintPick();
    const tick = setInterval(() => { follow(r); if (run === r) paintPick(); }, 500);
    let error = "";
    try {
      // the open clip nobody touched yet: make what the phone shows
      const cur = ctx.clip();
      if (!r.wide && st.opts && clips.includes(cur) && !Object.keys(cur.vertical_opts || {}).length) save();
      await flush();
      if (!r.wide) await saveUntouched(clips); // the others too
      Activity.kick();
      await (zip ? archive(r) : files(r));
    } catch (e) { error = e.message; }
    clearInterval(tick);
    finish(r, error);
  }

  async function files(r) {
    for (const c of r.clips) {
      if (r.stopped) return;
      r.now = c;
      try {
        for (const p of filesOf(c)) {
          const url = `/api/projects/${r.pid}/clips/${c.clip_index}/${r.wide ? "download" : "vertical?subs=true"}${p ? `${r.wide ? "?" : "&"}part=${p}` : ""}`;
          if (!r.wide) await ctx.api(url, { method: "POST" }); // 16:9 is cut while it is saved
          if (r.stopped) return;
          r.saving = true;
          const saved = await Downloads.save(url, { quiet: true }); // the bar shows the progress, one message at the end
          r.saving = false;
          if (!saved) throw new Error("файл не зберігся");
          r.files += 1;
          r.path = saved.path;
        }
        r.got.add(c.clip_index);
      } catch (e) { r.failed.push({ clip_index: c.clip_index, title: c.title, error: e.message }); } // the others still go
      r.done += 1;
    }
  }

  async function archive(r) {
    let job = await ctx.api(`/api/projects/${r.pid}/${r.wide ? "export-zip" : "export-vertical-zip"}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...(r.wide ? {} : { subs: true }), clips: r.clips.map((c) => c.clip_index) }),
    });
    r.job = job.id;
    if (r.stopped) await cancelJob(r); // «Зупинити» was pressed before the job had an id
    while (job.status === "running") {
      r.done = job.done;
      r.percent = Math.max(r.percent, job.percent);
      r.now = r.clips.find((c) => c.clip_index === job.current_index) || r.now;
      await new Promise((res) => setTimeout(res, 700));
      if (r.stopped) return;
      job = await ctx.api(`/api/vertical-jobs/${job.id}`);
    }
    if (r.stopped) return;
    if (job.status !== "completed") throw new Error(job.error || "архів не зібрався");
    r.failed = job.failed || [];
    r.percent = 100;
    r.saving = true;
    const saved = await ctx.download(`/api/vertical-jobs/${job.id}/file`);
    r.saving = false;
    if (!saved) throw new Error("файл не зберігся");
    r.files = 1;
    r.path = saved.path;
  }
  const cancelJob = (r) => ctx.api(`/api/vertical-jobs/${r.job}/cancel`, { method: "POST" }).catch((e) => Api.note("Archive not cancelled", e));

  /** «Зупинити»: the page is free at once; the clip in work is finished in the background and stays ready. */
  function stop() {
    const r = run;
    if (!r || r.stopped) return;
    r.stopped = true;
    if (r.job) cancelJob(r);
    if (r.saving) paintPick(); // the file is being copied: a moment more
    else finish(r, "");
  }

  function finish(r, error) {
    if (run !== r) return; // stopped before
    run = null;
    const here = pid === r.pid, n = r.got.size;
    if (here && place !== r.place) { on = false; set.clear(); } // finished while another step was open
    else if (here) {
      if (r.stopped || error) r.got.forEach((i) => set.delete(i)); // the rest stays marked, to go on later
      else { on = false; set.clear(); }
      if (r.failed.length && !r.zip) { on = true; r.failed.forEach((f) => set.add(f.clip_index)); }
    }
    paintPick();
    if (error) ctx.toast(`Не вдалося скачати: ${error}`, true);
    else if (r.stopped) ctx.toast(r.zip ? "Зупинено, архів не збережено" : `Зупинено. Скачано ${n} з ${r.clips.length}`);
    else if (r.failed.length) ctx.toast(r.zip ? `Архів готовий, але без частини кліпів. ${failedNote(r.failed)}` : failedNote(r.failed), true);
    else if (!r.zip) Downloads.toast(`Скачано ${n} ${undoneWord(n)}`, "success", r.path);
    if (here && isList()) refreshList(); // new clips are «Готово» now
  }

  $("vxPickBtn").addEventListener("click", () => { setOn(true); $("vxPickX").focus({ preventScroll: true }); });
  $("vxPickX").addEventListener("click", () => { setOn(false); $("vxPickBtn").focus({ preventScroll: true }); });
  $("vxPickAll").addEventListener("click", () => {
    const all = ctx.strip();
    DropReason.cancel();
    if (chosen().length === all.length) set.clear(); else all.forEach((c) => set.add(c.clip_index));
    paintPick();
  });
  $("vxPickGo").addEventListener("click", () => start(false));
  $("vxPickZip").addEventListener("click", () => start(true));
  $("vxPickStop").addEventListener("click", stop);
  $("vxPickTo").addEventListener("click", (e) => { const b = e.target.closest("[data-s]"); if (b) pickState(b.dataset.s); });
  $("vxPickMore").addEventListener("click", () => { if (menu.hidden) openMenu(null); else closeMenu(); });
  menu.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.parentElement === sub) { openSub(true); return; }
    closeMenu();
    if ("s" in b.dataset) pickState(b.dataset.s);
    else if (b.dataset.tpl) template(b.dataset.tpl);
    else if (b.id === "vxPickPauses") pauses();
    else start(b.id === "vxPickMZip");
  });
  menu.addEventListener("mouseover", (e) => { if (e.target.closest("#vxPickTpl")) openSub(false); else sub.classList.remove("open"); });
  menu.addEventListener("keydown", (e) => {
    if (/^(Arrow|Enter$|Tab$| $)/.test(e.key)) e.stopPropagation(); // the menu's, not the player's; 0, Y, U, N go on to the states
    const inSub = e.target.closest(".ed-submenu"), box = inSub || menu;
    const items = [...box.querySelectorAll("button")].filter((b) => b.getClientRects().length && (inSub || !b.closest(".ed-submenu")));
    const i = items.indexOf(e.target);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); items[(i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus(); }
    else if (e.key === "ArrowRight" && e.target.parentElement === sub) { e.preventDefault(); openSub(true); }
    else if (e.key === "ArrowLeft" && inSub) { e.preventDefault(); sub.classList.remove("open"); sub.firstElementChild.focus(); }
    else if (e.key === "Escape" || e.key === "Tab") closeMenu();
  });
  document.addEventListener("pointerdown", (e) => { if (!e.target.closest("#vxPickMenu, #vxPickMore")) closeMenu(); });
  // while picking, a press on a card or a row marks it instead of opening the clip (caught before their own handlers);
  // Ctrl or Shift with a click starts picking without the button
  const begins = (e) => {
    if (active()) return true;
    if (e.type !== "click" || !(e.ctrlKey || e.metaKey || e.shiftKey) || ctx.strip().length < 2) return false;
    setOn(true);
    return true;
  };
  const onCard = (e) => {
    const li = e.target.closest(".ed-row");
    if (!li || (e.type === "keydown" && e.key !== "Enter" && e.key !== " ") || !begins(e)) return;
    e.preventDefault();
    e.stopPropagation();
    const idx = (el) => ctx.clips()[Number(el.dataset.i)].clip_index;
    press(idx(li), e.shiftKey, [...new Set([...$("edList").querySelectorAll(".ed-row")].map(idx))]);
  };
  $("edList").addEventListener("click", onCard, true);
  $("edList").addEventListener("keydown", onCard, true);
  $("vxLRows").addEventListener("click", (e) => {
    const r = e.target.closest(".vx-lrow");
    if (!r || e.target.closest("select, [data-dl], [data-hook]") || !begins(e)) return;
    e.stopPropagation();
    press(Number(r.dataset.i), e.shiftKey, [...$("vxLRows").querySelectorAll(".vx-lrow")].map((x) => Number(x.dataset.i)));
  }, true);
  document.addEventListener("keydown", (e) => {
    const all = (e.ctrlKey || e.metaKey) && e.code === "KeyA";
    if ((e.key !== "Escape" && !all) || e.defaultPrevented || !active() || runHere() || busy) return;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable || st.fs || DropReason.asking()) return;
    // an open window or menu takes this Esc for itself (looked at before it closes)
    if ([...document.querySelectorAll(".modal-backdrop, #edStatusMenu, #vxMorePop, #vxPickMenu, .ed-wpop")].some((el) => el.getClientRects().length)) return;
    if (all) { e.preventDefault(); ctx.strip().forEach((c) => set.add(c.clip_index)); paintPick(); return; }
    setOn(false);
  }, true);
  // the other step: the marks go, a running download stays on the bar
  new MutationObserver(paintPick).observe($("edVx"), { attributes: true, attributeFilter: ["hidden"] });
  return { paintPick, pickState, pickMenu };
};
