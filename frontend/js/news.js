/**
 * news.js — «Що нового»: the chip with the version beside the studio name, its window (versions on the left, what changed on the right) and the
 * one-time bar «Студія оновилась до …» on the home page. The texts are written by hand in frontend/news/news.json
 * (pictures beside it) and ship with the studio, so no internet is needed. The last version the person has seen is
 * kept in localStorage «studio-news-seen». Keyboard focus and arrows: app.js.
 */
const News = (() => {
  const SEEN = "studio-news-seen";
  const KINDS = { new: "Нове", better: "Краще", fixed: "Виправлено" };
  const $ = (id) => document.getElementById(id);
  let list = [], current = "";

  const num = (v) => String(v).split(".").map((n) => parseInt(n, 10) || 0);
  const newer = (a, b) => { const x = num(a), y = num(b); for (let i = 0; i < 3; i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0); return false; };
  function seen() { try { return localStorage.getItem(SEEN); } catch (_) { return null; } }
  function markSeen() {
    try { if (current) localStorage.setItem(SEEN, current); } catch (_) { /* private window: the bar comes back next time */ }
    $("newsBar").hidden = true;
    $("newsDot").hidden = true;
  }

  function details(it) {
    if (!it.steps && !it.note && !it.img && !it.guide) return "";
    return `<div class="news-more${it.img ? " pic" : ""}" hidden><div>` +
      (it.guide ? `<ol class="news-guide">${it.guide.map((g) => `<li><b>${escapeHtml(g.title)}</b><p>${escapeHtml(g.text)}</p>${g.img ? `<img src="/news/${encodeURIComponent(g.img)}" alt="" loading="lazy">` : ""}</li>`).join("")}</ol>` : "") +
      (it.steps ? `<h5>Як спробувати</h5><ol>${it.steps.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ol>` : "") +
      (it.note ? `<h5>Варто знати</h5><p>${escapeHtml(it.note)}</p>` : "") + "</div>" +
      (it.img ? `<img src="/news/${encodeURIComponent(it.img)}" alt="" loading="lazy">` : "") + "</div>";
  }

  function show(i) {
    const v = list[i];
    $("newsVersions").querySelectorAll("button").forEach((b, n) => b.setAttribute("aria-selected", String(n === i)));
    $("newsHead").textContent = v.title;
    $("newsItems").innerHTML = v.items.map((it) => {
      const more = details(it);
      return `<article class="news-it"><span class="news-tag ${KINDS[it.kind] ? it.kind : "new"}">${KINDS[it.kind] || KINDS.new}</span>` +
        `<div class="news-t"><h4>${escapeHtml(it.title)}</h4><p>${escapeHtml(it.text)}</p></div>` +
        (more ? `<button type="button" class="news-btn" aria-expanded="false">Детальніше</button>${more}` : "") + "</article>";
    }).join("");
    $("newsItems").scrollTop = 0;
  }

  function toggle(btn) {
    const open = btn.getAttribute("aria-expanded") !== "true";
    btn.setAttribute("aria-expanded", String(open));
    btn.textContent = open ? "Згорнути" : "Детальніше";
    btn.nextElementSibling.hidden = !open;
    btn.parentElement.classList.toggle("open", open);
  }

  function open() {
    if (!list.length) return;
    $("newsScreen").hidden = false;
    document.body.style.overflow = "hidden";
    show(0);
    const first = $("newsItems").querySelector(".news-btn");
    if (first) toggle(first); // the main change of the version is open at once
    markSeen();
  }

  function close() {
    $("newsScreen").hidden = true;
    document.body.style.overflow = "";
  }

  /** The bar is for someone who has just updated. A fresh install (no videos yet) has nothing to compare with. */
  async function announce() {
    const last = seen();
    if (last && !newer(current, last)) return;
    if (!last) {
      const data = await Api.json("/api/projects");
      if (!(data.projects || []).length) { markSeen(); return; }
    }
    $("newsBarV").textContent = `Студія оновилась до ${current}`;
    $("newsBarT").textContent = list[0].title;
    $("newsBar").hidden = false;
    $("newsDot").hidden = false;
  }

  async function start() {
    $("btnNews").addEventListener("click", open);
    $("newsBarOpen").addEventListener("click", open);
    $("newsBarX").addEventListener("click", markSeen);
    $("newsClose").addEventListener("click", close);
    $("newsScreen").addEventListener("click", (e) => { if (e.target === $("newsScreen")) close(); });
    $("newsItems").addEventListener("click", (e) => { const b = e.target.closest(".news-btn"); if (b) toggle(b); });
    $("newsVersions").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) show(+b.dataset.i); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("newsScreen").hidden) close(); });
    try {
      const [all, info] = await Promise.all([Api.json("/news/news.json"), Api.json("/api/app-info")]);
      list = all.filter((v) => !newer(v.version, info.version)); // notes of a version still being made stay out of sight
      if (!list.length) return;
      current = list[0].version;
      $("newsVersions").innerHTML = list.map((v, i) =>
        `<button type="button" role="tab" data-i="${i}">${escapeHtml(v.version)}<small>${escapeHtml(v.date.replace(/ \d{4}$/, ""))}</small></button>`).join("");
      $("newsNote").textContent = info.update_available ? `Вийшла нова версія ${info.latest}` : `У тебе версія ${info.version}`;
      $("newsChip").textContent = `${info.version} · Що нового`;
      $("btnNews").hidden = false;
      await announce();
    } catch (err) { Api.note("news", err); }
  }

  document.addEventListener("DOMContentLoaded", start);
  return { open, close };
})();
