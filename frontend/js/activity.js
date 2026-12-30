/**
 * activity.js — the text «Легка копія 4K 83%» with a gold line under it at the top of the home page and of the editor: everything the studio does right now
 * (a video in the queue, a 9:16 render, the light copy of a 4K video, a backup, a cleanup). Hidden when it does nothing.
 * The data comes with the queue answer queue.js polls anyway (backend/activity.py); nothing is asked twice.
 */
const Activity = (() => {
  let running = [];

  const line = (i) => i.text + (i.percent != null ? ` ${i.percent}%` : "");

  /** «ШІ-пошук вірусних моментів (Google Gemini)...» → «ШІ-пошук вірусних моментів»: the line has its own percent. */
  const stage = (msg) => (msg || "").split(/\s*(?:\(|\.\.\.|…|\.\s|\d+(?:[.,]\d+)?\s*%)/)[0].trim();

  /** A video the queue is working on, as one more line. */
  const ofQueue = (i) => ({
    kind: "queue", text: `${stage(i.message) || "Обробляю"} · «${i.title || "відео"}»`,
    percent: i.progress > 0 ? Math.min(99, Math.round(i.progress * 100)) : null, hint: i.message || "",
  });

  /** queue.js: a fresh answer of GET /api/queue. */
  function update(queueItems, activity) {
    running = [...(activity || []), ...(queueItems || []).filter((i) => i.status === "downloading" || i.status === "analyzing").map(ofQueue)];
    document.querySelectorAll(".now-line").forEach((el) => {
      el.hidden = !running.length;
      const top = el.closest("header"), done = running[0]?.percent; // the gold line along the bottom of the header
      top.classList.toggle("now-busy", done != null);
      top.style.setProperty("--now", `${done ?? 0}%`);
      if (!running.length) return;
      const { kind, text, percent } = running[0];
      el.querySelector("span").textContent = ABOUT[kind]?.[0] || text; // the full text is in the tooltip
      el.querySelector("b").textContent = percent != null ? `${percent}%` : "";
      const more = el.querySelector("small");
      more.textContent = running.length > 1 ? `+${running.length - 1}` : "";
      el.title = running.map((i) => line(i) + (i.hint ? ` · ${i.hint}` : "")).join("\n");
    });
    if (pop && pop.matches(":popover-open")) fill();
    document.dispatchEvent(new Event("studio:activity"));
  }

  // ─── «Навіщо це»: a click on the line (or on the hint over the video) says what the work is for ───────────────
  /** kind → [name, why]. The same words stand in «Налаштування → Про студію». */
  const ABOUT = {
    queue: ["Обробка відео", "Завантажує відео, розпізнає мову й шукає моменти. Відео йдуть по черзі."],
    copy: ["Легка копія 4K", "Щоб важке 4K не гальмувало під час перегляду. Готові кліпи робляться з оригіналу, якість та сама."],
    faces: ["Пошук облич", "Щоб людина завжди була у вертикальному кадрі. Потім цей кліп відкривається одразу."],
    render: ["Збирання 9:16", "Складає готове вертикальне відео: кадр, субтитри, ефекти. Кліпи йдуть по одному."],
    ahead: ["Готую кліпи наперед", "Збирає 9:16 кліпів, для яких натиснуто «Підготувати», щоб потім вони скачалися одразу. Зупинити: ✕ біля «Вибрати кілька»."],
    chat: ["Чат стріму", "Читає повідомлення глядачів до твоїх кліпів. Якщо файл вирізаний зі стріму, знаходить його місце за звуком."],
    cut: ["Збирання 16:9", "Вирізає паузи й заглушені слова з чистого горизонтального відео."],
    backup: ["Резервна копія", "Раз на день зберігає кліпи, позначки й тексти, щоб їх можна було повернути."],
    cleanup: ["Очищення диска", "Прибирає файли, які студія за потреби зробить знову. Відео, позначки й тексти лишаються."],
  };
  const row = ([name, why], percent) => {
    const el = document.createElement("div"), b = document.createElement("b"), small = document.createElement("small");
    el.className = "now-row";
    b.textContent = name + (percent != null ? ` · ${percent}%` : "");
    small.textContent = why;
    el.append(b, small);
    return el;
  };

  let pop = null, asked = "", wasOpen = false;
  function fill() {
    const kinds = [...new Set([...(asked ? [asked] : []), ...running.map((i) => i.kind)])].filter((k) => ABOUT[k]);
    if (!kinds.length) { pop.hidePopover(); return; } // the work is over
    pop.querySelector(".now-rows").replaceChildren(...kinds.map((k) => row(ABOUT[k], running.find((i) => i.kind === k)?.percent)));
  }
  /** Opens the short explanation under `anchor`; `kind` is shown even while that work still waits for its turn. */
  function explain(anchor, kind = "") {
    if (!pop) {
      pop = document.createElement("div");
      pop.className = "now-pop";
      pop.popover = "auto"; // closes by itself on Esc and on a click outside
      pop.setAttribute("role", "dialog");
      pop.setAttribute("aria-label", "Що зараз робить студія");
      pop.innerHTML = `<div class="now-rows"></div><p>Можна працювати далі, лише не закривай студію.</p><button type="button">Що ще студія робить сама</button>`;
      pop.querySelector("button").addEventListener("click", () => { pop.hidePopover(); Settings.open("about"); });
    }
    (anchor.closest("#editor") || document.body).append(pop); // inside the open layer: what is under it is inert (Layers in app.js)
    asked = kind;
    pop.showPopover();
    fill();
    const a = anchor.getBoundingClientRect(), w = pop.offsetWidth;
    pop.style.top = `${a.bottom + 8}px`;
    pop.style.left = `${Math.max(8, Math.min(a.left, innerWidth - w - 8))}px`;
  }
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll(".now-line").forEach((el) => {
      // the press itself closes an open explanation: the click after it must not open it again
      el.addEventListener("pointerdown", () => { wasOpen = !!pop && pop.matches(":popover-open"); });
      el.addEventListener("click", () => { if (!wasOpen) explain(el); wasOpen = false; });
    });
    document.getElementById("aboutWork")?.append(...Object.values(ABOUT).map((a) => row(a)));
  });

  /** The running work of this kind for this video (and clip), or undefined. No video given = any video. */
  const find = (kind, projectId, clipIndex) => running.find((i) => i.kind === kind && (projectId === undefined || i.project_id === projectId)
    && (clipIndex === undefined || i.clip_index === clipIndex));

  /** Something long has just been started from the page: do not wait for the next slow poll. */
  const kick = () => setTimeout(() => { if (typeof Queue !== "undefined") Queue.refresh(); }, 300);

  return { update, find, kick, explain, busy: () => running.length > 0 };
})();
