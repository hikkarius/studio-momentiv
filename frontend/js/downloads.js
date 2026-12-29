/**
 * downloads.js — every download goes into one permanent folder (Налаштування → Місце на диску).
 * Downloads.save("/api/...") asks the studio to put the file there, then shows «Відкрити папку».
 * On the first download of each day «Куди зберігати?» is asked once (can be turned off in settings).
 */
const Downloads = (() => {
  let toastTimer = null;
  let asking = null; // one question at a time, even when two files are downloaded together

  const today = () => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  };

  async function postJson(url, body) {
    return Api.fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  }

  async function info() {
    const res = await Api.fetch("/api/downloads/info");
    if (!res.ok) throw new Error(await Api.errorText(res));
    return res.json();
  }

  /** The native «choose a folder» window; saves the choice. Returns the new folder or null. */
  async function chooseFolder() {
    const res = await postJson("/api/downloads/pick-folder");
    if (!res.ok) throw new Error(await Api.errorText(res));
    const { folder } = await res.json();
    if (!folder) return null;
    const saved = await postJson("/api/settings", { studio: { download_dir: folder } });
    if (!saved.ok) throw new Error(await Api.errorText(saved));
    return folder;
  }

  function question(folder) {
    return new Promise((resolve) => {
      const back = document.createElement("div");
      back.className = "modal-backdrop ask-dialog";
      back.setAttribute("role", "alertdialog");
      back.setAttribute("aria-modal", "true");
      back.setAttribute("aria-labelledby", "dlAskTitle");
      back.innerHTML = `
        <div class="modal-card">
          <div class="modal-body">
            <h3 class="modal-title" id="dlAskTitle">Куди зберігати?</h3>
            <p class="ask-text"></p>
          </div>
          <div class="modal-footer">
            <button type="button" class="btn btn-secondary" data-a="change">Змінити папку…</button>
            <button type="button" class="btn btn-primary" data-a="keep">Зберегти сюди</button>
          </div>
        </div>`;
      back.querySelector(".ask-text").textContent = `Сьогодні файли будуть зберігатися в: ${folder}. Далі цього дня студія більше не питатиме.`;
      const before = document.activeElement;
      const done = (v) => {
        document.removeEventListener("keydown", onKey, true);
        back.remove();
        if (before && before.focus) try { before.focus(); } catch (_) { /* the button is gone */ }
        resolve(v);
      };
      const onKey = (e) => {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done("keep"); }
        else if (e.key === "Tab") {
          const bs = [...back.querySelectorAll("button")];
          const i = bs.indexOf(document.activeElement);
          e.preventDefault();
          bs[(i + (e.shiftKey ? -1 : 1) + bs.length) % bs.length].focus();
        } else if (!["Enter", " "].includes(e.key)) e.stopPropagation();
      };
      back.addEventListener("click", (e) => {
        const b = e.target.closest("button[data-a]");
        if (b) done(b.dataset.a);
      });
      document.addEventListener("keydown", onKey, true);
      document.body.appendChild(back);
      back.querySelector('[data-a="keep"]').focus();
    });
  }

  async function askOncePerDay() {
    const i = await info();
    if (!i.ask_daily || i.asked_on === today()) return;
    const answer = await question(i.folder);
    await postJson("/api/settings", { studio: { download_asked_on: today() } });
    if (answer === "change") {
      try { await chooseFolder(); } catch (err) { toast(err.message, "error"); }
    }
  }

  function toast(text, type = "success", folderPath = "") {
    if (type === "error" && Api.isOffline()) return; // the «Студія не відповідає» bar already says it
    let el = document.getElementById("dlToast");
    if (!el) {
      el = document.createElement("div");
      el.id = "dlToast";
      el.className = "toast dl-toast";
      el.setAttribute("role", "status");
      document.body.appendChild(el);
    }
    el.classList.remove("toast-success", "toast-error");
    el.classList.add(type === "error" ? "toast-error" : "toast-success");
    el.textContent = "";
    const span = document.createElement("span");
    span.textContent = text;
    el.appendChild(span);
    if (folderPath) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = "Відкрити папку";
      b.addEventListener("click", () => reveal(folderPath));
      el.appendChild(b);
    }
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), folderPath ? 8000 : 4500);
  }

  // ─── the green number on «Папка завантажень»: files saved since the folder was last opened (remembered) ───
  const NEW_KEY = "studio-dl-new";
  let fresh = 0;
  try { fresh = Number(localStorage.getItem(NEW_KEY)) || 0; } catch (_) { /* no storage */ }
  function setFresh(n) {
    fresh = n;
    try { localStorage.setItem(NEW_KEY, String(n)); } catch (_) { /* no storage */ }
    paintFresh();
  }
  function paintFresh() {
    document.querySelectorAll(".dl-new").forEach((el) => {
      const btn = el.parentElement;
      if (!btn.dataset.title) btn.dataset.title = btn.title;
      el.hidden = !fresh;
      el.textContent = fresh > 99 ? "99+" : fresh;
      el.setAttribute("aria-label", `нових файлів: ${fresh}`);
      btn.title = fresh ? `Нових файлів: ${fresh}. Натисни, щоб подивитися` : btn.dataset.title;
    });
  }
  document.addEventListener("DOMContentLoaded", paintFresh);

  async function reveal(path) {
    const res = await postJson("/api/downloads/reveal", { path });
    if (!res.ok) { toast(await Api.errorText(res), "error"); return; }
    setFresh(0); // the person has seen them
  }

  /** Saves a studio file (a link starting with /api/) into the download folder. Returns the saved file or null.
   *  quiet: no message for this file (the page shows the progress of many files itself); a failure is always said. */
  async function save(url, { quiet = false } = {}) {
    try {
      if (!asking) asking = askOncePerDay().finally(() => { asking = null; });
      await asking;
    } catch (err) {
      console.warn("download question", err);
    }
    try {
      const res = await postJson("/api/downloads/save", { url });
      if (typeof Activity !== "undefined") Activity.kick(); // the line at the top would say «Збирання 83%» until its next poll
      if (res.status === 409) return null; // stopped with «Скасувати»: who stopped it has said so
      if (!res.ok) throw new Error(await Api.errorText(res));
      const saved = await res.json();
      setFresh(fresh + 1);
      document.dispatchEvent(new CustomEvent("studio:downloaded", { detail: url })); // «скачано» on the clips
      if (!quiet) toast(`Збережено: ${saved.name}`, "success", saved.path);
      return saved;
    } catch (err) {
      toast(`Не вдалося зберегти: ${err.message}`, "error");
      return null;
    }
  }

  async function openFolder() {
    try {
      const i = await info();
      await reveal(i.folder);
    } catch (err) { toast(err.message, "error"); }
  }

  async function changeFolder() {
    try {
      const folder = await chooseFolder();
      if (folder) { paintSettings(); toast(`Папка для завантажень: ${folder}`); }
    } catch (err) { toast(err.message, "error"); }
  }

  async function paintSettings() {
    const el = document.getElementById("dlFolder");
    if (!el) return;
    try { el.textContent = (await info()).folder; } catch (e) { el.textContent = "не вдалося дізнатися"; Api.note("Download folder unknown", e); }
  }

  /** The name of one download («&job=…» in its links): stop(name) ends the making of the file at once. */
  const newJob = () => `d${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
  const stop = (job) => Api.json(`/api/renders/${job}/cancel`, { method: "POST" }).catch((e) => Api.note("Render not cancelled", e));

  return { save, newJob, stop, toast, openFolder, changeFolder, paintSettings };
})();
