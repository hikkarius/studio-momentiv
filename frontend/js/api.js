/**
 * api.js — every request of the interface to the studio's server goes through here.
 *
 * Api.fetch(url, opts)          same as fetch(), but a server that does not answer shows one calm bar
 *                               («Студія не відповідає» + «Спробувати ще раз») instead of ten error toasts;
 * Api.json(url, opts)           the same, returns the JSON body or throws an Error with the server's own text;
 * Api.errorText(res)            the server's text of a failed answer (FastAPI «detail»);
 * Api.isOffline()               true while the bar is up: the toasts keep quiet about the same thing;
 * Api.note(what, err)           a failure the person can live without: one line in the studio's log.
 *
 * Api.expectSilence()           the studio is being updated: no bar from now on.
 *
 * Errors nobody caught (window.onerror, unhandledrejection) go to the log too, so «Зібрати звіт про проблему» has them.
 * There is no timeout on purpose: a 9:16 render or a face search may honestly take minutes.
 */
const Api = (() => {
  const OFFLINE = "Студія не відповідає.";
  const MAX_NOTES = 30; // per page: a broken loop must not fill the log
  let bar = null, notes = 0, lastNote = "";
  let leaving = false;  // the page is being closed or reloaded: its requests are cut off, that is no failure
  let expected = false; // the studio is being updated: it is supposed to be silent
  window.addEventListener("pagehide", () => { leaving = true; });

  const isOffline = () => !!bar && !bar.hidden;

  async function send(url, opts) {
    try {
      const res = await fetch(url, opts);
      hideBar();
      return res;
    } catch (err) {
      if (leaving || (err && err.name === "AbortError")) throw err;
      // one request can fail by itself (a file changed while it was being sent): is the studio really gone?
      if (await alive()) throw new Error("Запит не пройшов. Спробуй ще раз.");
      if (!expected) showBar();
      throw new Error(OFFLINE);
    }
  }
  const alive = () => fetch("/api/ping", { cache: "no-store" }).then((r) => r.ok, () => false);

  async function errorText(res) {
    const t = await res.text().catch(() => "");
    try {
      const d = JSON.parse(t).detail;
      if (typeof d === "string") return d;
      if (Array.isArray(d) && d[0] && d[0].msg) return d[0].msg;
    } catch (_) { /* not JSON: the plain text below */ }
    return t && t.length < 300 && !t.trim().startsWith("<") ? t : `Помилка ${res.status}`;
  }

  async function json(url, opts) {
    const res = await send(url, opts);
    if (!res.ok) throw new Error(await errorText(res));
    return res.json();
  }

  // ── «Студія не відповідає» ────────────────────────────────────────────────
  function showBar() {
    if (!bar) {
      bar = document.createElement("div");
      bar.className = "offline-bar";
      bar.setAttribute("role", "alert");
      bar.hidden = true;
      bar.innerHTML = "<span><b>Студія не відповідає.</b> Перевір, чи вона ще запущена. Останні зміни могли не зберегтися.</span>" +
        '<button type="button">Спробувати ще раз</button>';
      bar.querySelector("button").addEventListener("click", retry);
      document.body.appendChild(bar);
    }
    bar.hidden = false;
  }
  function hideBar() { if (bar) bar.hidden = true; }

  async function retry() {
    const b = bar.querySelector("button");
    b.disabled = true;
    b.textContent = "Перевіряю…";
    if (await alive()) { location.reload(); return; } // what failed to load meanwhile is loaded again
    b.disabled = false;
    b.textContent = "Спробувати ще раз";
  }

  // ── the log ───────────────────────────────────────────────────────────────
  function note(what, err) {
    if (isOffline() || (err && err.message === OFFLINE)) return; // the bar already says it, and nobody would hear
    const text = `${what}: ${(err && (err.stack || err.message)) || err || ""}`.slice(0, 1500);
    if (text === lastNote || notes >= MAX_NOTES) return;
    lastNote = text;
    notes += 1;
    fetch("/api/client-error", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) })
      .catch(() => { /* the log is a bonus */ });
  }
  window.addEventListener("error", (e) => {
    if (e.message) note(`${e.message} (${String(e.filename || "").split("/").pop()}:${e.lineno})`, e.error);
  });
  window.addEventListener("unhandledrejection", (e) => note("Unhandled rejection", e.reason));

  return { fetch: send, json, errorText, isOffline, note, expectSilence: () => { expected = true; hideBar(); } };
})();
