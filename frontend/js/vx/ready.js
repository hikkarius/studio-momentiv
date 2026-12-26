/* vx/ready.js — 9:16 made in advance (backend/prepare.py), only for the clips marked with «Підготувати» in «Вибрати кілька».
 * Here: the line of such clips beside «Вибрати кілька», the mark on their cards («у черзі», «збираю 40%», «⚡ готове») and on
 * the big button. The server is asked once when a video opens and then only while the marked clips are being made.
 * «готове» goes the moment the clip or its look changes. */
window.VxParts = window.VxParts || {};
VxParts.ready = (K) => {
  const { ctx, $, st, save, flush, saveUntouched, undoneWord, failedNote } = K;
  const EVERY_MS = 2000, NONE = { now: null, wait: [], total: 0, failed: [], percent: null };
  let made = new Map(), line = NONE, pid = "", timer = 0, asked = 0; // made: clip_index → what the clip was when its file was ready
  const look = (c) => JSON.stringify([c.start_sec, c.end_sec, c.title, c.cuts, c.cuts_off, c.removed, c.mutes, c.mutes_off, c.story_view, c.split_sec, c.vertical_opts]);
  const url = (p) => `/api/projects/${p}/prepare`;
  /** kind: what «Скачати» gives; only the file with subtitles is made in advance. */
  const isReady = (c, kind = "subs") => !!c && kind === "subs" && pid === ctx.pid() && made.get(c.clip_index) === look(c);

  function paintReady() {
    if (!ctx.clip()) return;
    if (pid !== ctx.pid()) { // another video
      pid = ctx.pid(); made = new Map(); line = NONE;
      ask();
    }
    const n = line.wait.length, clips = ctx.clips();
    $("vxPrep").hidden = !n;
    if (n) $("vxPrep").firstElementChild.textContent = `Готую ${line.total - n + 1} з ${line.total}${line.percent != null ? ` · ${line.percent}%` : ""}`;
    $("edList").querySelectorAll(".ed-row").forEach((li) => {
      const c = clips[Number(li.dataset.i)], row = li.querySelector(".ed-rm");
      let m = li.querySelector(".ed-rdy"), text = "";
      if (c && row && !$("edVx").hidden && c.review_status === "keep" && !li.dataset.piece) {
        if (line.now === c.clip_index) text = line.percent != null ? `збираю ${line.percent}%` : "збираю";
        else if (line.wait.includes(c.clip_index) && !isReady(c)) text = "у черзі";
        else if (isReady(c) && !ctx.savedAt(c)) text = "⚡ готове";
      }
      if (!text) { if (m) m.remove(); return; }
      if (!m) { m = document.createElement("span"); row.insertBefore(m, row.querySelector(".s")); }
      if (m.textContent === text) return;
      m.className = `ed-rdy${text === "у черзі" ? " wait" : ""}`;
      m.title = text === "⚡ готове" ? "9:16 із субтитрами вже зібране, скачається одразу" : "";
      m.textContent = text;
    });
  }

  /** no: the number of the question; an answer that a later question overtook is dropped. */
  function take(d, p, was, no) {
    if (p !== ctx.pid() || no !== asked) return;
    const worked = line.wait.length;
    pid = p; line = d;
    made = new Map(d.ready.map((i) => [i, was.get(i)]));
    K.paintDl(); // paints the cards too
    clearTimeout(timer);
    if (d.wait.length) timer = setTimeout(ask, EVERY_MS);
    else if (worked) {
      const n = d.total - d.failed.length;
      if (d.failed.length) ctx.toast(failedNote(d.failed.map((f) => ({ ...f, title: (ctx.clips().find((c) => c.clip_index === f.clip_index) || {}).title }))), true);
      else if (n) ctx.toast(`Підготовлено ${n} ${undoneWord(n)}, скачаються одразу`);
    }
  }
  const looks = () => new Map(ctx.clips().map((c) => [c.clip_index, look(c)]));

  async function ask() {
    const p = ctx.pid(), was = looks(), no = ++asked;
    try { take(await ctx.api(url(p)), p, was, no); } catch (e) {
      Api.note("Prepared clips not read", e); // only a convenience: «Скачати» works without it
      if (no === asked && line.wait.length) { clearTimeout(timer); timer = setTimeout(ask, EVERY_MS * 3); }
    }
  }

  /** Puts the clips in the line. True when they are taken. */
  async function prepare(clips) {
    try {
      const cur = ctx.clip(), p = ctx.pid(); // the open clip nobody touched yet: make what the phone shows
      if (st.opts && clips.includes(cur) && !Object.keys(cur.vertical_opts || {}).length) save();
      await flush();
      await saveUntouched(clips);
      const was = looks(), no = ++asked;
      const d = await ctx.api(url(p), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ clips: clips.map((c) => c.clip_index) }) });
      take(d, p, was, no);
      if (!d.wait.length) ctx.toast("Ці кліпи вже готові, скачаються одразу");
      Activity.kick();
      return true;
    } catch (e) { ctx.toast(`Не вдалося підготувати: ${e.message}`, true); return false; }
  }

  $("vxPrepStop").addEventListener("click", async () => {
    clearTimeout(timer);
    asked += 1;
    line = NONE;
    paintReady();
    try { await ctx.api(url(ctx.pid()), { method: "DELETE" }); ctx.toast("Підготовку зупинено"); } catch (e) { ctx.toast(e.message, true); }
    ask();
  });
  return { isReady, paintReady, prepare };
};
