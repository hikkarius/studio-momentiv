/**
 * safe_zone.js — «Безпечна зона»: a see-through overlay of a social app's interface on the 9:16 preview
 * (top tabs, right column of like/comment/share, bottom caption), so subtitles and the title are not put under it.
 * Preview only: nothing here reaches the render. Zones are fractions of the 1080x1920 frame and are
 * deliberately cautious (the apps do not publish exact organic-post values and change their UI).
 */
(function () {
  const KEY = "studio-vx-safe";
  // top / bottom / left / right margins as a share of the frame; col = where the right column starts (from the top)
  const NETS = {
    tiktok: { name: "TikTok", top: 130 / 1920, bottom: 480 / 1920, left: 60 / 1080, right: 140 / 1080, col: 0.5 },
    reels: { name: "Reels", top: 210 / 1920, bottom: 340 / 1920, left: 60 / 1080, right: 120 / 1080, col: 0.55 },
    shorts: { name: "Shorts", top: 140 / 1920, bottom: 360 / 1920, left: 40 / 1080, right: 120 / 1080, col: 0.52 },
  };
  let net = "off", raf = 0;
  const $ = (id) => document.getElementById(id);
  const pct = (v) => `${(v * 100).toFixed(2)}%`;

  function build(z) {
    const col = z.col;
    return `<i class="sz-top" style="height:${pct(z.top)}"><b></b><b></b><b></b></i>`
      + `<i class="sz-col" style="top:${pct(col)};bottom:${pct(z.bottom)};width:${pct(z.right)}"><b></b><b></b><b></b><b></b></i>`
      + `<i class="sz-bot" style="height:${pct(z.bottom)};right:${pct(z.right)}"><b></b><u></u><u></u></i>`;
  }

  function overlap(a, b) { return a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top; }

  /** lights the zone a subtitle or the title steps into; never moves anything */
  function check() {
    raf = 0;
    const box = $("vxSafe"), ph = $("vxPhone");
    if (net === "off" || !box || ph.hidden) return;
    const z = NETS[net], pr = ph.getBoundingClientRect();
    if (pr.width) {
      const r = { top: pr.top + z.top * pr.height, bottom: pr.bottom - z.bottom * pr.height, left: pr.left + z.left * pr.width, right: pr.right - z.right * pr.width };
      const hit = { top: false, col: false, bot: false };
      for (const id of ["vxCap", "vxHook"]) {
        const el = $(id);
        if (!el || el.hidden || !el.textContent.trim()) continue;
        const t = el.getBoundingClientRect();
        if (!t.width) continue;
        const kids = el.children.length ? [...el.children].map((k) => k.getBoundingClientRect()).filter((k) => k.width) : [t];
        for (const k of kids) {
          if (k.top < r.top) hit.top = true;
          if (k.bottom > r.bottom) hit.bot = true;
          if (k.right > r.right && k.bottom > pr.top + z.col * pr.height) hit.col = true;
          if (k.left < r.left) hit.top = hit.top || false;
        }
      }
      for (const k of ["top", "col", "bot"]) box.classList.toggle("hit-" + k, hit[k]);
      const any = hit.top || hit.col || hit.bot;
      box.classList.toggle("hit", any);
      $("vxSafeNote").hidden = !any;
    }
    raf = requestAnimationFrame(check);
  }

  function apply() {
    const box = $("vxSafe");
    if (!box) return;
    box.hidden = net === "off";
    box.innerHTML = net === "off" ? "" : build(NETS[net]);
    box.dataset.net = net;
    document.querySelectorAll("#vxSafeBar button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.n === net)));
    if (net === "off") { $("vxSafeNote").hidden = true; box.className = "vx-safe"; }
    if (net !== "off" && !raf) raf = requestAnimationFrame(check);
  }

  function init() {
    const bar = $("vxSafeBar");
    if (!bar) return;
    try { const v = localStorage.getItem(KEY); if (v && (v === "off" || NETS[v])) net = v; } catch (_) { /* no storage */ }
    bar.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      net = b.dataset.n === net ? "off" : b.dataset.n;
      try { localStorage.setItem(KEY, net); } catch (_) { /* no storage */ }
      apply();
    });
    apply();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
