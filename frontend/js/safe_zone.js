/**
 * safe_zone.js — «Безпечна зона»: a see-through copy of a social app's interface on the 9:16 preview
 * (top tabs, right column of like/comment/share, bottom author and caption), so subtitles and the title are not put under it.
 * The overlay is preview only. The choice is also saved with the clip (opts.safe, via the "vxsafe" event handled in
 * vertical.js): the renderer then keeps text that sits low in the frame narrower than the button column.
 * Zones are fractions of the 1080x1920 frame, measured on real iPhone screenshots (keep in sync with SAFE_ZONES in vertical_render.py).
 */
(function () {
  const KEY = "studio-vx-safe";
  const NETS = {
    tiktok: { top: 0.13, bottom: 0.12, left: 0.03, right: 0.163, col: 0.50 },
    reels: { top: 0.15, bottom: 0.15, left: 0.04, right: 0.13, col: 0.49 },
    shorts: { top: 0.15, bottom: 0.145, left: 0.045, right: 0.165, col: 0.47 },
    fb: { top: 0.15, bottom: 0.115, left: 0.03, right: 0.13, col: 0.54 },
  };
  const I = {
    heart: '<svg viewBox="0 0 24 24"><path d="M12 21s-7.5-4.6-9.5-9.2C1 8 3.4 4.5 7 4.5c2 0 3.5 1.1 5 3 1.5-1.9 3-3 5-3 3.6 0 6 3.5 4.5 7.3C19.5 16.4 12 21 12 21z"/></svg>',
    comment: '<svg viewBox="0 0 24 24"><path d="M4 4h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H9l-5 4V5a1 1 0 0 1 0-1z"/></svg>',
    mark: '<svg viewBox="0 0 24 24"><path d="M6 3h12v18l-6-4.5L6 21z"/></svg>',
    share: '<svg viewBox="0 0 24 24"><path d="M14 4l7 7-7 7v-4c-6 0-9 2-11 6 1-7 4-12 11-12z"/></svg>',
    send: '<svg viewBox="0 0 24 24" class="st"><path d="M21 3L3 10l7 3 3 7z"/></svg>',
    repost: '<svg viewBox="0 0 24 24" class="st"><path d="M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4"/></svg>',
    star: '<svg viewBox="0 0 24 24"><path d="M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z"/></svg>',
    like: '<svg viewBox="0 0 24 24"><path d="M2 10h4v11H2zM8 10l4-8c2 0 3 1.5 2.5 3.5L14 9h6a2 2 0 0 1 2 2.3l-1.4 8A2 2 0 0 1 18.6 21H8z"/></svg>',
    dots: '<svg viewBox="0 0 24 24"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg>',
    search: '<svg viewBox="0 0 24 24" class="st"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l5 5"/></svg>',
    menu: '<svg viewBox="0 0 24 24" class="st"><path d="M3 6h18M3 12h18M3 18h18"/></svg>',
    plus: '<svg viewBox="0 0 24 24" class="st"><path d="M12 4v16M4 12h16"/></svg>',
  };
  const it = (ic, n) => `<span class="it">${I[ic]}${n ? `<span>${n}</span>` : ""}</span>`;
  const av = '<span class="it"><span class="av"></span></span>';
  // what each app draws; the texts are only examples
  const UI = {
    tiktok: { top: `<span>LIVE</span><span class="dim">Підписки</span><span class="sel">Для тебе</span>${I.search}`,
      col: av + it("heart", "14,2 тис.") + it("comment", "89") + it("mark", "26") + it("share", "Поділитися"),
      who: '<b>Назва каналу</b>', cap: "Опис відео, який може бути довгим #хештег #ще… більше" },
    reels: { top: `${I.plus}<span class="sel">Reels</span><span class="dim">Друзі</span>`,
      col: it("heart", "53,6 тис.") + it("comment", "254") + it("repost", "2 283") + it("send", "7 965") + it("dots"),
      who: '<span class="av"></span><b>nazva_kanalu</b><span class="btn">Стежити</span>', cap: "Переглянути більше" },
    shorts: { top: `<span class="sp"></span>${I.search}${I.dots}`,
      col: it("heart", "14 тис.") + it("comment", "89") + it("share", "Поділитися") + it("star", "Запитати") + it("repost", "Ремікс"),
      who: '<span class="av"></span><b>@nazva_kanalu</b><span class="btn">Підписатися</span>', cap: "Опис відео, який може бути довгим…", chip: "▶ Назва музики або сюжету" },
    fb: { top: `${I.menu}<span class="sel" style="border:0;font-size:4.4cqw">Відео Reels</span><span class="sp"></span>`,
      col: it("like", "445 тис.") + it("comment", "1,2 тис.") + it("share", "6,1 тис.") + it("mark", "23,4 тис.") + it("dots"),
      who: '<span class="av"></span><b>Назва сторінки</b><span class="btn">Стежити</span>', cap: "Опис відео, який може бути довгим…" },
  };
  let net = "off", raf = 0;
  const $ = (id) => document.getElementById(id);
  const pct = (v) => `${(v * 100).toFixed(2)}%`;

  function build(n) {
    const z = NETS[n], u = UI[n];
    return `<i class="sz-top" style="height:${pct(z.top)}">${u.top}</i>`
      + `<i class="sz-col" style="top:${pct(z.col)};bottom:0;width:${pct(z.right)}">${u.col}</i>`
      + `<i class="sz-bot" style="height:${pct(z.bottom)};right:${pct(z.right)}"><span class="who">${u.who}</span>`
      + `<span class="cap">${u.cap}</span>${u.chip ? `<span class="cap chip">${u.chip}</span>` : ""}</i>`;
  }

  /** text lower than the start of the button column is kept between symmetric margins, as the renderer does it */
  function margin(z, topPct) {
    return topPct >= (z.col - 0.04) * 100 ? `${(Math.max(z.right, z.left) * 100 + 1.1).toFixed(2)}%` : "";
  }

  /** lights the zone a subtitle or the title steps into; never moves anything */
  function check() {
    raf = 0;
    const box = $("vxSafe"), ph = $("vxPhone");
    if (net === "off" || !box || !ph) return;
    const z = NETS[net], pr = ph.getBoundingClientRect();
    const capTop = parseFloat($("vxCap").style.top) || 80, hookTop = parseFloat($("vxHook").style.top) || 9.9;
    const cm = margin(z, capTop), hm = margin(z, hookTop);
    cm ? ph.style.setProperty("--vx-capm", cm) : ph.style.removeProperty("--vx-capm");
    hm ? ph.style.setProperty("--vx-hookm", hm) : ph.style.removeProperty("--vx-hookm");
    if (pr.width && !ph.hidden) {
      const lim = { top: pr.top + z.top * pr.height, bottom: pr.bottom - z.bottom * pr.height, right: pr.right - z.right * pr.width, col: pr.top + z.col * pr.height };
      const hit = { top: false, col: false, bot: false };
      for (const id of ["vxCap", "vxHook"]) {
        const el = $(id);
        if (!el || el.hidden || !el.textContent.trim()) continue;
        const kids = el.children.length ? [...el.children] : [el];
        for (const k of kids) {
          const r = k.getBoundingClientRect();
          if (!r.width) continue;
          if (r.top < lim.top) hit.top = true;
          if (r.bottom > lim.bottom) hit.bot = true;
          if (r.right > lim.right && r.bottom > lim.col) hit.col = true;
        }
      }
      for (const k of ["top", "col", "bot"]) box.classList.toggle("hit-" + k, hit[k]);
      $("vxSafeNote").hidden = !(hit.top || hit.col || hit.bot);
    }
    raf = requestAnimationFrame(check);
  }

  /** does a subtitle or the title on the phone right now lie under the buttons of `n`? null = there is no text to judge */
  function covered(n) {
    const z = NETS[n], pr = $("vxPhone").getBoundingClientRect();
    if (!z || !pr.width) return null;
    let seen = false, hit = false;
    for (const id of ["vxCap", "vxHook"]) {
      const el = $(id);
      if (!el || el.hidden || !el.textContent.trim()) continue;
      for (const k of el.children.length ? el.children : [el]) {
        const r = k.getBoundingClientRect();
        if (!r.width) continue;
        seen = true;
        if (r.top < pr.top + z.top * pr.height || r.bottom > pr.bottom - z.bottom * pr.height
          || (r.right > pr.right - z.right * pr.width && r.bottom > pr.top + z.col * pr.height)) hit = true;
      }
    }
    return seen ? hit : null;
  }

  function apply() {
    const box = $("vxSafe");
    if (!box) return;
    box.hidden = net === "off";
    box.innerHTML = net === "off" ? "" : build(net);
    document.querySelectorAll("#vxSafeBar button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.n === net)));
    if (net === "off") {
      $("vxSafeNote").hidden = true;
      box.className = "vx-safe";
      const ph = $("vxPhone");
      if (ph) { ph.style.removeProperty("--vx-capm"); ph.style.removeProperty("--vx-hookm"); }
    } else if (!raf) raf = requestAnimationFrame(check);
  }

  /** the choice made on this screen (remembered); `quiet` = from a clip that already carries it, no event back */
  function set(n, quiet) {
    net = n === "off" || NETS[n] ? n : "off";
    try { localStorage.setItem(KEY, net); } catch (_) { /* no storage */ }
    apply();
    if (!quiet) document.dispatchEvent(new CustomEvent("vxsafe", { detail: { net: net === "off" ? null : net } }));
  }

  function init() {
    const bar = $("vxSafeBar");
    if (!bar) return;
    try { const v = localStorage.getItem(KEY); if (v && NETS[v]) net = v; } catch (_) { /* no storage */ }
    bar.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (b) set(b.dataset.n === net ? "off" : b.dataset.n);
    });
    apply();
  }
  window.VxSafe = { of: (n) => NETS[n] || null, zone: () => (net === "off" ? null : NETS[net]), get: () => (net === "off" ? null : net), set, covered };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
