/* vx/ready.js — 9:16 made in advance (backend/prepare.py). While the author works on, the studio renders the clips
 * «В роботі» whose settings have been left alone, so «Скачати» gives the file at once. Here: the question every few seconds,
 * the mark on the cards and on the big button. A mark goes the moment the clip or its look changes. */
window.VxParts = window.VxParts || {};
VxParts.ready = (K) => {
  const { ctx, $, st } = K;
  const EVERY_MS = 6000, KIND = { subs: "subs", zip: "subs", title: "title", clean: "clean" };
  let made = new Map(), pid = "", kind = "subs"; // made: clip_index → what the clip was when its file was ready
  const look = (c) => JSON.stringify([c.start_sec, c.end_sec, c.title, c.cuts, c.cuts_off, c.removed, c.mutes, c.mutes_off, c.story_view, c.split_sec, c.vertical_opts]);
  const isReady = (c, k = "subs") => !!c && pid === ctx.pid() && KIND[k] === kind && made.get(c.clip_index) === look(c);

  function paintReady() {
    const clips = ctx.clips();
    $("edList").querySelectorAll(".ed-row").forEach((li) => {
      const c = clips[Number(li.dataset.i)], row = li.querySelector(".ed-rm"), old = li.querySelector(".ed-rdy");
      const on = !!c && !$("edVx").hidden && c.review_status === "keep" && !ctx.savedAt(c) && !li.dataset.piece && isReady(c, K.dlKind());
      if (on === !!old || !row) return;
      if (old) { old.remove(); return; }
      const m = document.createElement("span");
      m.className = "ed-rdy";
      m.title = "9:16 уже зібране, скачається одразу";
      m.textContent = "⚡ готове";
      row.insertBefore(m, row.querySelector(".s"));
    });
  }

  async function tick() {
    const c = ctx.clip(), k = KIND[K.dlKind()];
    if (!c || !k || !ctx.clips().some((x) => x.review_status === "keep")) return;
    const p = ctx.pid(), was = new Map(ctx.clips().map((x) => [x.clip_index, look(x)]));
    let d;
    try {
      d = await ctx.api(`/api/projects/${p}/prepare`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: k, open: !$("edVx").hidden && !$("editor").hidden ? c.clip_index : null }) });
    } catch (_) { return; } // only a convenience: «Скачати» works without it
    if (p !== ctx.pid()) return;
    pid = p; kind = k;
    made = new Map(d.ready.map((i) => [i, was.get(i)]));
    paintReady();
    K.paintDl();
  }
  setInterval(tick, EVERY_MS);
  return { isReady, paintReady };
};
