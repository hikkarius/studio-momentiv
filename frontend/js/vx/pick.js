/* vx/pick.js — «Вибрати кілька» on step 2: mark clips like messages in Telegram, then download them together,
 * file after file or as one archive (9:16 with subtitles; a clip not made yet is made first).
 * The same marks stand on the strip of clips and in the list «Усі разом». */
window.VxParts = window.VxParts || {};
VxParts.pick = (K) => {
  const { ctx, $, st, save, flush, kept, undoneWord, failedNote, isList, refreshList } = K;
  let on = false, pid = "", run = null; // run: the download going on, it lives on when another video is opened
  const set = new Set(); // clip_index of the marked clips

  const filesOf = (c) => (c.kind === "story" && c.story_view === "parts" ? [1, 2] : [0]); // «2 частини» = two files
  const fileWord = (n) => (n % 10 === 1 && n % 100 !== 11 ? "файл"
    : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? "файли" : "файлів");
  /** The marked clips in the order of the cards on the strip, so the download goes left to right. */
  const chosen = () => {
    const at = [...$("edList").querySelectorAll(".ed-row")].map((li) => ctx.clips()[Number(li.dataset.i)]);
    return kept().filter((c) => set.has(c.clip_index)).sort((a, b) => at.indexOf(a) - at.indexOf(b));
  };
  const runHere = () => !!run && run.pid === ctx.pid();
  const active = () => on && !$("edVx").hidden;

  function paintPick() {
    if (!ctx.clip()) return;
    if (pid !== ctx.pid()) { // another video: its own marks
      pid = ctx.pid();
      set.clear();
      on = runHere();
      if (on) run.clips.forEach((c) => set.add(c.clip_index));
    }
    const all = kept(), ids = new Set(all.map((c) => c.clip_index));
    [...set].forEach((i) => { if (!ids.has(i)) set.delete(i); }); // no longer «В роботі»
    if (on && !all.length && !runHere()) on = false;
    const show = active(), running = show && runHere();
    $("editor").classList.toggle("picking", show);
    const shelf = document.querySelector('#edShelves [data-f="keep"]').getAttribute("aria-pressed") === "true"; // the cards on the strip are «В роботі»
    $("vxPickBtn").hidden = $("edVx").hidden || !shelf || all.length < 2;
    $("vxPickBar").hidden = !show;
    marks(show);
    if (!show) return;
    $("vxPickBar").classList.toggle("run", running);
    ["vxPickX", "vxPickAll", "vxPickZip", "vxPickGo"].forEach((id) => { $(id).hidden = running; });
    ["vxPickProg", "vxPickStop"].forEach((id) => { $(id).hidden = !running; });
    if (running) { paintRun(); return; }
    const sel = chosen(), n = sel.length, files = sel.reduce((a, c) => a + filesOf(c).length, 0);
    $("vxPickN").textContent = n ? `Вибрано ${n}` : "Познач кліпи";
    $("vxPickAll").textContent = n === all.length ? "Зняти всі" : `Усі ${all.length}`;
    $("vxPickInfo").textContent = "9:16 із субтитрами";
    $("vxPickZip").disabled = $("vxPickGo").disabled = !n;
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
    const work = r.now && find("render"), part = work ? work.percent || 0 : 0;
    r.text = work ? `збираю відео${work.percent != null ? ` ${work.percent}%` : ""}` : r.now && find("faces") ? "шукаю обличчя"
      : Activity.find("render") ? "чекаю черги" : "готую";
    if (!r.zip) r.percent = Math.round((r.done * 100 + part) / r.clips.length);
  }

  function setOn(v) {
    on = v;
    if (!v) set.clear();
    paintPick();
  }
  function toggle(idx) {
    if (runHere()) return; // what is being downloaded is not changed on the way
    if (!set.delete(idx) && kept().some((c) => c.clip_index === idx)) set.add(idx);
    paintPick();
  }

  async function start(zip) {
    const clips = chosen();
    if (!clips.length) return;
    if (run) { ctx.toast("Спершу докачаються кліпи з іншого відео", true); return; }
    const r = run = { pid: ctx.pid(), clips, zip, done: 0, percent: 0, text: "готую", now: null, got: new Set(), failed: [], files: 0, path: "", stopped: false, saving: false };
    paintPick();
    const tick = setInterval(() => { follow(r); if (run === r) paintPick(); }, 500);
    let error = "";
    try {
      // the open clip nobody touched yet: make what the phone shows
      const cur = ctx.clip();
      if (st.opts && clips.includes(cur) && !Object.keys(cur.vertical_opts || {}).length) save();
      await flush();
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
          const url = `/api/projects/${r.pid}/clips/${c.clip_index}/vertical?subs=true${p ? `&part=${p}` : ""}`;
          await ctx.api(url, { method: "POST" });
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
    let job = await ctx.api(`/api/projects/${r.pid}/export-vertical-zip`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ subs: true, clips: r.clips.map((c) => c.clip_index) }),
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
    if (here) {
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
    const all = kept();
    if (chosen().length === all.length) set.clear(); else all.forEach((c) => set.add(c.clip_index));
    paintPick();
  });
  $("vxPickGo").addEventListener("click", () => start(false));
  $("vxPickZip").addEventListener("click", () => start(true));
  $("vxPickStop").addEventListener("click", stop);
  // while picking, a press on a card or a row marks it instead of opening the clip (caught before their own handlers)
  const onCard = (e) => {
    const li = active() && e.target.closest(".ed-row");
    if (!li || (e.type === "keydown" && e.key !== "Enter" && e.key !== " ")) return;
    e.preventDefault();
    e.stopPropagation();
    toggle(ctx.clips()[Number(li.dataset.i)].clip_index);
  };
  $("edList").addEventListener("click", onCard, true);
  $("edList").addEventListener("keydown", onCard, true);
  $("vxLRows").addEventListener("click", (e) => {
    const r = active() && e.target.closest(".vx-lrow");
    if (!r || e.target.closest("select, [data-dl], [data-hook]")) return;
    e.stopPropagation();
    toggle(Number(r.dataset.i));
  }, true);
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.defaultPrevented || !active() || runHere() || $("editor").hidden) return;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable || st.fs) return;
    // an open window or menu takes this Esc for itself (looked at before it closes)
    if ([...document.querySelectorAll(".modal-backdrop, #edStatusMenu, #vxMorePop")].some((el) => el.getClientRects().length)) return;
    setOn(false);
  }, true);
  // step 1 and back: the marks stay, the bar is only for step 2
  new MutationObserver(paintPick).observe($("edVx"), { attributes: true, attributeFilter: ["hidden"] });
  return { paintPick };
};
