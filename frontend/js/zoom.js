/**
 * zoom.js — масштаб вікна студії як у браузері: Ctrl + «+» / Ctrl + «−» / Ctrl + 0 і Ctrl + колесо.
 * Працює у власному вікні студії (там масштаб ставить бекенд). У звичайному браузері нічого не перехоплюємо:
 * в нього свій масштаб. Значення зберігається в налаштуваннях (studio.ui_zoom) і діє після перезапуску.
 */
const Zoom = (() => {
  const STEPS = [50, 67, 75, 80, 90, 100, 110, 125, 150, 175, 200];
  let available = false;
  let percent = 100;
  let wheelAt = 0;

  const post = (url, body) => Api.fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

  function paint() {
    document.querySelectorAll(".zoom-val").forEach((el) => { el.textContent = `${percent}%`; });
    document.querySelectorAll(".zoom-ctl, .window-only").forEach((el) => { el.hidden = !available; });
    document.querySelectorAll(".zoom-browser-note").forEach((el) => { el.hidden = available; });
  }

  async function set(value) {
    if (!available) return;
    const res = await post("/api/ui-zoom", { percent: value });
    if (!res.ok) return;
    percent = (await res.json()).percent;
    paint();
    post("/api/settings", { studio: { ui_zoom: percent } }).catch((e) => Api.note("Zoom was not saved", e));
    const pills = document.querySelectorAll(".zoom-pill");
    pills.forEach((el) => el.classList.add("zoom-flash"));
    clearTimeout(set.t);
    set.t = setTimeout(() => pills.forEach((el) => el.classList.remove("zoom-flash")), 1500);
  }

  function step(dir) {
    const bigger = STEPS.find((x) => x > percent);
    const smaller = [...STEPS].reverse().find((x) => x < percent);
    const next = dir > 0 ? bigger : smaller;
    if (next) set(next);
  }

  async function init() {
    try {
      const res = await Api.fetch("/api/ui-zoom");
      if (res.ok) { const d = await res.json(); available = !!d.available; percent = d.percent || 100; }
    } catch (_) { /* no zoom control */ }
    paint();
    if (!available) return;
    document.addEventListener("keydown", (e) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      if (e.key === "=" || e.key === "+") { e.preventDefault(); step(1); }
      else if (e.key === "-" || e.key === "_") { e.preventDefault(); step(-1); }
      else if (e.key === "0") { e.preventDefault(); set(100); }
    }, true);
    document.addEventListener("wheel", (e) => {
      if (!e.ctrlKey) return;
      // over the editor track, its map and the phone preview Ctrl+wheel zooms that thing, not the whole app
      if (e.target.closest && e.target.closest("#edTrack, #edMap, #vxPhone")) return;
      e.preventDefault();
      const now = Date.now();
      if (now - wheelAt < 120) return;
      wheelAt = now;
      step(e.deltaY < 0 ? 1 : -1);
    }, { passive: false, capture: true });
  }

  document.addEventListener("DOMContentLoaded", init);
  return { set, step, reset: () => set(100), inWindow: () => available };
})();
