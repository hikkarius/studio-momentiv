/* vx/dl.js — «Скачати … ▾» on step 2.
 * The menu only chooses what to download (remembered); the big button starts it. Every download, one file or an archive,
 * keeps its own state (working with a percent, saved, failed), shown on its line in the menu and on the big button.
 * «Скасувати» beside it stops what the big button is making; pressed by accident, it costs nothing. */
window.VxParts = window.VxParts || {};
VxParts.dl = (K) => {
  const { ctx, $, st, save, flush, kept, zipDoneToast, saveUntouched } = K;
  const DL = {
    subs: { item: "vxDlFull", name: "Скачати 9:16 із субтитрами", tall: true, run: (j) => render(j, "subs=true") },
    title: { item: "vxDlTitle", name: "Скачати 9:16 із заголовком", tall: true, run: (j) => render(j, "subs=false&title=true") },
    clean: { item: "vxDlClean", name: "Скачати чисте 9:16", tall: true, run: (j) => render(j, "subs=false") },
    mp4: { item: "vxMp4", name: "Скачати чисте 16:9", run: (j) => ctx.downloadParts("download", j.clip, j.job) },
    srt: { item: "vxSrt", name: "Скачати субтитри SRT", quick: true, run: (j) => ctx.downloadParts("export-srt", j.clip) },
    zip: { item: "vxZip", name: "Скачати ZIP · 9:16", all: true, looks: true, run: (j) => zip(j, "export-vertical-zip", { subs: true }) },
    zipclean: { item: "vxZipClean", name: "Скачати ZIP · 16:9", all: true, run: (j) => zip(j, "export-zip", {}) },
  };
  const DL_KEY = "studio-vx-dl", SAID_MS = 5000; // how long the big button says «Скачано»
  let dl = "subs";
  try { dl = localStorage.getItem(DL_KEY) in DL ? localStorage.getItem(DL_KEY) : "subs"; } catch (_) { /* no storage */ }

  const jobs = new Map(); // key → { state: "run" | "done" | "err", percent, text, sig, clip, pid, at, job, zip, stopped }
  const keyOf = (kind) => [ctx.pid(), DL[kind].all ? "all" : (ctx.clip() || {}).clip_index, kind].join("|");
  /** What the file is made of: once it changes, «скачано» no longer speaks about the clip on the screen. */
  const sigOf = (kind) => JSON.stringify((DL[kind].all ? kept() : [ctx.clip()]).filter(Boolean).map((c) =>
    [c.clip_index, c.start_sec, c.end_sec, c.title, c.cuts, c.cuts_off, c.removed, c.mutes, c.mutes_off, c.story_view, c.split_sec, c.vertical_opts]));
  function jobOf(kind) {
    const j = jobs.get(keyOf(kind));
    return j && (j.state === "run" || j.sig === sigOf(kind)) ? j : null;
  }

  /** «Без субтитрів» is chosen: what the clip has instead, as _text_kind in backend/server.py. "" while subtitles are on. */
  function noSubs() {
    const o = st.opts;
    if (!o || o.style !== "none") return "";
    return o.hook || (o.fx && o.fx.plate && o.fx.plate.on) ? "title" : "clean";
  }
  /** The big button says what the file will really have. */
  const nameOf = (kind) => DL[(kind === "subs" && noSubs()) || kind].name;

  function paintDl() {
    if (!ctx.clip()) return;
    const without = noSubs(), n = kept().length;
    $("vxDlFullInfo").textContent = !without ? "готове для TikTok, Reels і Shorts"
      : without === "title" ? "субтитри вимкнені, буде із заголовком" : "субтитри вимкнені, буде без написів";
    $("vxDlFull").title = without ? "MP4 1080×1920, як на телефоні" : "MP4 1080×1920 із субтитрами";
    $("vxZipCount").textContent = n;
    for (const [kind, d] of Object.entries(DL)) {
      const el = $(d.item), j = jobOf(kind), mark = el.querySelector(".vx-mi-st");
      if (d.all) el.disabled = !n;
      el.setAttribute("aria-checked", String(kind === dl));
      el.dataset.state = j ? j.state : "";
      el.style.setProperty("--p", `${j && j.state === "run" ? j.percent || 0 : 0}%`);
      mark.textContent = !j ? "" : j.state === "done" ? "✓ скачано" : j.state === "err" ? "не вдалося" : j.percent != null ? `${j.percent}%` : "готую…";
    }
    if (K.paintReady) K.paintReady();
    const btn = $("vxDlSubs"), j = jobOf(dl), run = !!j && j.state === "run";
    const said = !!j && j.state === "done" && Date.now() - j.at < SAID_MS;
    const stopBtn = $("vxDlStop"), had = document.activeElement === stopBtn;
    stopBtn.hidden = !run || !!DL[dl].quick;
    btn.disabled = $(DL[dl].item).disabled && !run;
    if (had && stopBtn.hidden) btn.focus({ preventScroll: true }); // the keyboard does not drop to <body>
    btn.classList.toggle("busy", run);
    btn.classList.toggle("wait", run && j.percent == null);
    btn.style.setProperty("--p", `${run ? j.percent || 0 : 0}%`);
    btn.querySelector("svg").style.display = said ? "none" : "";
    btn.title = run ? "Можна працювати далі, студія скаже, коли файл буде готовий" : $(DL[dl].item).title;
    $("vxDlName").textContent = run ? `${j.text}${j.percent != null ? ` · ${j.percent}%` : "…"}`
      : said ? "✓ Скачано" : nameOf(dl) + (DL[dl].all ? ` · ${n} ${K.undoneWord(n)}` : K.isReady && K.isReady(ctx.clip(), dl) ? " · готове" : "");
  }

  function pickDl(kind) {
    dl = kind;
    try { localStorage.setItem(DL_KEY, kind); } catch (_) { /* no storage */ }
    paintDl();
  }

  async function start(kind) {
    const key = keyOf(kind);
    if ((jobs.get(key) || {}).state === "run") return;
    const j = { state: "run", percent: null, text: "Готую", clip: ctx.clip(), pid: ctx.pid(), part: "", job: Downloads.newJob() };
    jobs.set(key, j);
    paintDl();
    let ok = false;
    try {
      // a clip nobody touched yet: render what the phone shows
      if (DL[kind].tall && !Object.keys(j.clip.vertical_opts || {}).length) save();
      await flush();
      if (DL[kind].looks) await saveUntouched(); // before the signature: it gives settings to the clips nobody opened
      if (j.stopped) return;
      j.sig = sigOf(kind);
      Activity.kick();
      const tick = setInterval(() => { if (!DL[kind].all) { follow(j); paintDl(); } }, 500);
      try { ok = await DL[kind].run(j); } finally { clearInterval(tick); }
    } catch (e) {
      if (!j.stopped) ctx.toast("Не вдалося скачати: " + e.message, true);
    }
    if (j.stopped) return; // the button is free since «Скасувати»
    j.state = ok ? "done" : "err";
    j.at = Date.now();
    paintDl();
    if (ok) setTimeout(paintDl, SAID_MS + 50);
  }

  /** «Скасувати»: the button is free at once and may start again; the server stops ffmpeg and removes the half-made file. */
  function stop() {
    const key = keyOf(dl), j = jobs.get(key);
    if (!j || j.state !== "run") return;
    j.stopped = true;
    jobs.delete(key);
    if (DL[dl].all) stopZip(j);
    else Downloads.stop(j.job);
    paintDl();
    ctx.toast("Збірку скасовано");
    Activity.kick();
  }
  const stopZip = (j) => j.zip && ctx.api(`/api/vertical-jobs/${j.zip}/cancel`, { method: "POST" }).catch((e) => Api.note("Archive not cancelled", e));

  /** One clip: what the studio does for it right now, from the same data as the line «Зараз: …»
   *  (ctx.pid() is encoded for links, the server names the plain id). */
  function follow(j) {
    const find = (kind) => Activity.find(kind, decodeURIComponent(j.pid), j.clip.clip_index);
    const work = find("render") || find("ahead") || find("cut");
    if (work) { j.text = `${j.part}Збираю відео`; j.percent = work.percent; return; }
    j.percent = null;
    j.text = j.part + (find("faces") ? "Шукаю обличчя" : Activity.find("render") ? "Чекаю черги" : "Готую");
  }

  async function render(j, q) {
    const url = `/api/projects/${j.pid}/clips/${j.clip.clip_index}/vertical?${q}&job=${j.job}`;
    // a long story in «2 частини» gives two files
    const parts = j.clip.kind === "story" && j.clip.story_view === "parts" ? [1, 2] : [0];
    for (const p of parts) {
      const one = p ? `${url}&part=${p}` : url;
      if (p) j.part = `Частина ${p} з 2: `;
      await ctx.api(one, { method: "POST" });
      if (j.stopped) return false;
      if (!await ctx.download(one)) return false;
    }
    return true;
  }

  async function zip(j, path, body) {
    let job = await ctx.api(`/api/projects/${j.pid}/${path}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    j.zip = job.id;
    if (j.stopped) stopZip(j); // «Скасувати» was pressed before the archive had an id
    while (job.status === "running" && !j.stopped) {
      j.percent = Math.max(j.percent || 0, job.percent);
      j.text = `ZIP: кліп ${Math.min(job.done + 1, job.total)} з ${job.total}`;
      paintDl();
      await new Promise((res) => setTimeout(res, 1000));
      job = await ctx.api(`/api/vertical-jobs/${job.id}`);
    }
    if (j.stopped) return false;
    if (job.status !== "completed") throw new Error(job.error || "архів не зібрався");
    j.percent = 100;
    j.text = "Зберігаю архів";
    paintDl();
    if (!await ctx.download(`/api/vertical-jobs/${job.id}/file`)) return false;
    if ((job.failed || []).length) zipDoneToast(job);
    return true;
  }

  function wireDl() {
    $("vxDlSubs").addEventListener("click", () => start(dl));
    $("vxDlStop").addEventListener("click", stop);
    Object.keys(DL).forEach((k) => $(DL[k].item).addEventListener("click", () => pickDl(k)));
    $("vxMoreBtn").addEventListener("click", () => {
      paintDl(); // the number of clips «В роботі» may have changed
      // a low window: the menu scrolls instead of hiding its first lines above the panel
      const room = $("vxMoreBtn").getBoundingClientRect().top - $("edVx").getBoundingClientRect().top - 16;
      $("vxMorePop").style.maxHeight = `${Math.max(200, room / ($("vxMoreBtn").getBoundingClientRect().height / $("vxMoreBtn").offsetHeight || 1))}px`;
    });
  }
  return { paintDl, wireDl, dlKind: () => dl };
};
