/**
 * «Чому не береш №N?»: tiles over the video of step 1, right after «Не беру» and before the next clip opens.
 * One key (1–5) or click answers, N gives no reason, Esc keeps the clip. The reason goes to the clip (`drop_reason`) and from there
 * into the statistics (backend/choice_archive.py). Who asks and what happens next: pick() in editor.js.
 */
const DropReason = (() => {
  /** Twin of db.DROP_REASONS. */
  const REASONS = [
    { id: "boring", label: "Нудно", icon: '<circle cx="12" cy="12" r="9"/><path d="M8 15.5h8M8 10h2M14 10h2"/>' },
    { id: "unclear", label: "Незрозуміло", icon: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.4 2.3c-.6.3-.9.8-.9 1.7M12 17h.01"/>' },
    { id: "start", label: "Поганий початок", icon: '<path d="M5 5v14M19 6l-9 6 9 6z"/>' },
    { id: "cutoff", label: "Обірвано", icon: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4 8.1 15.9M14.5 14.5 20 20M8.1 8.1 12 12"/>' },
    { id: "repeat", label: "Повтор", icon: '<path d="m17 2 4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4M21 13v2a3 3 0 0 1-3 3H3"/>' },
  ];
  const $ = (id) => document.getElementById(id);
  let done = null; // (reason, leaving) of the open question

  const label = (id) => (REASONS.find((r) => r.id === id)?.label || "").toLowerCase();
  const asking = () => !!done;

  function close() {
    const box = $("edWhyNot"), cb = done;
    done = null;
    if (box.contains(document.activeElement)) document.activeElement.blur();
    box.hidden = true;
    return cb;
  }
  /** Opens the tiles; `cb(reason, leaving)` gets "" for no reason and is not called when the clip stays.
   *  many = «3 кліпи»: one question for all the marked clips. */
  function ask(num, cb, many = "") {
    const box = $("edWhyNot");
    box.innerHTML = `<h3 id="edWhyNotT">Чому не береш ${many || `№${Number(num)}`}?</h3><div class="wn-tiles">`
      + REASONS.map((r, i) => `<button type="button" data-why="${r.id}"><svg viewBox="0 0 24 24" aria-hidden="true">${r.icon}</svg><span>${r.label}</span><kbd>${i + 1}</kbd></button>`).join("")
      + '</div><div class="wn-foot"><button type="button" data-why=""><kbd>N</kbd> без причини</button><button type="button" data-stay><kbd>Esc</kbd> залишити ' + (many ? "кліпи" : "кліп") + '</button></div>';
    done = cb;
    box.hidden = false;
    box.focus({ preventScroll: true });
  }
  const answer = (reason) => close()?.(reason, false);
  /** The author went on to another clip or screen: rejected, no reason. */
  const leave = () => { if (done) close()("", true); };
  const cancel = () => { if (done) close(); };
  /** 1–5. True when the key was an answer. */
  function key(k) {
    const r = /^[1-9]$/.test(k) && REASONS[Number(k) - 1];
    if (r) answer(r.id);
    return !!r;
  }
  /** The same reasons in the state menu, under «Не беру»; `reason` = null hides them (the clip is not rejected). */
  function chips(box, reason) {
    box.hidden = reason === null;
    box.innerHTML = REASONS.map((r) => `<button type="button" role="menuitemradio" data-why="${r.id}" aria-checked="${r.id === reason}">${r.label}</button>`).join("");
  }

  document.addEventListener("DOMContentLoaded", () => {
    $("edWhyNot").addEventListener("click", (e) => {
      e.stopPropagation(); // the video under it plays on a click
      const b = e.target.closest("button");
      if (b && "why" in b.dataset) answer(b.dataset.why);
      else cancel(); // «залишити кліп» or the dark part around the tiles
    });
  });

  return { ask, answer, leave, cancel, asking, key, chips, label };
})();
