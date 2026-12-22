/**
 * activity.js — the line «Зараз: …» at the top of the home page and of the editor: everything the studio does right now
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
      if (!running.length) return;
      el.querySelector("span").textContent = `Зараз: ${running[0].text}`;
      el.querySelector("b").textContent = running[0].percent != null ? ` ${running[0].percent}%` : "";
      const more = el.querySelector("small");
      more.textContent = running.length > 1 ? `ще ${running.length - 1}` : "";
      el.title = running.map((i) => line(i) + (i.hint ? ` · ${i.hint}` : "")).join("\n");
    });
    document.dispatchEvent(new Event("studio:activity"));
  }

  /** The running work of this kind for this video (and clip), or undefined. */
  const find = (kind, projectId, clipIndex) => running.find((i) => i.kind === kind && i.project_id === projectId
    && (clipIndex === undefined || i.clip_index === clipIndex));

  /** Something long has just been started from the page: do not wait for the next slow poll. */
  const kick = () => setTimeout(() => { if (typeof Queue !== "undefined") Queue.refresh(); }, 300);

  return { update, find, kick, busy: () => running.length > 0 };
})();
