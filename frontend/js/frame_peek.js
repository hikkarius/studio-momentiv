/**
 * «Кадр під мишкою»: a big frame of the video over the track of step 1, right above the mouse. Off by default; the switch is
 * in «⋯» (`#edMenuPeek`). The frame comes from a second, silent player of the same file, created on the first hover and
 * released when the switch goes off, on step 2 and when the video is closed. The editor tells where the mouse is and when to hide.
 */
const FramePeek = (() => {
  const KEY = "studio-frame-peek";            // "1" / "0": the user's own choice; no key = never touched, only then it is offered
  const HINT = "studio-frame-peek-hint";      // { n, at }: how many times it was offered and when the last time
  const HINT_AFTER = 8, HINT_MAX = 3, HINT_GAP = 30 * 24 * 3600 * 1000, HINT_STAYS = 9000;
  const $ = (id) => document.getElementById(id);
  let K = null;                               // what the editor gives: src(), time(event), fmt(sec), toast, toastAct
  let box = null, vid = null, src = "";
  let last = null;                            // the last mouse event over the track; null = nothing to show
  let want = 0, seeking = false, scrubs = 0;

  const read = (k) => { try { return localStorage.getItem(k); } catch (_) { return null; } };
  const write = (k, v) => { try { localStorage.setItem(k, v); } catch (_) { /* no storage */ } };
  const on = () => read(KEY) === "1";

  function build() {
    box = document.createElement("div");
    box.className = "ed-peek";
    box.setAttribute("aria-hidden", "true");
    box.innerHTML = `<video muted playsinline preload="metadata" tabindex="-1"></video><b></b><i></i>`;
    vid = box.firstChild;
    vid.muted = true;
    vid.addEventListener("loadedmetadata", () => { seeking = false; seek(); });
    vid.addEventListener("seeked", () => {
      seeking = false;
      if (last) box.classList.add("on");
      place(); // the first frame gives the box its real width
      seek();
    });
    vid.addEventListener("error", () => { if (vid.getAttribute("src")) hide(); }); // the main player already says what is wrong
    $("editor").appendChild(box);
  }
  /** One seek at a time: while the player looks for a frame, only the newest place of the mouse is remembered. */
  function seek() {
    if (!last || seeking || vid.readyState < 1) return;
    if (Math.abs(vid.currentTime - want) < 0.02 && vid.readyState >= 2) { box.classList.add("on"); place(); return; }
    seeking = true;
    vid.currentTime = want;
  }
  function place() {
    if (!last) return;
    const T = $("edTrack").getBoundingClientRect(), w = box.offsetWidth;
    const left = Math.max(8, Math.min(window.innerWidth - w - 8, last.clientX - w / 2));
    box.style.left = `${left}px`;
    box.style.bottom = `${window.innerHeight - T.top - ruler() + 4}px`;
    box.style.setProperty("--px", `${last.clientX - left}px`);
  }
  /** Where the ruler begins, in px from the top of the track: the phrases above it have their own card. */
  const ruler = () => parseFloat(getComputedStyle($("edTrack")).getPropertyValue("--wt")) - 24;

  /** The mouse moved over the track; `busy` = something is being dragged or another hint is on. */
  function move(e, busy = false) {
    if (!on()) return;
    if (busy || e.pointerType !== "mouse" || e.buttons || e.clientY < $("edTrack").getBoundingClientRect().top + ruler()) { hide(); return; }
    if (!box) build();
    const now = K.src();
    if (!now) { hide(); return; }
    if (now !== src) { src = now; seeking = false; box.classList.remove("on"); vid.src = src; } // also when the light copy is ready
    last = { clientX: e.clientX };
    again();
  }
  /** The track moved under a still mouse (wheel, playback). */
  function again() {
    if (!last) return;
    want = K.time(last);
    box.querySelector("b").textContent = K.fmt(want);
    place();
    seek();
  }
  function hide() {
    if (!last) return;
    last = null;
    box.classList.remove("on");
  }
  /** Lets the second player go: nothing is read from the disk any more. */
  function stop() {
    hide();
    if (!box) return;
    src = "";
    vid.removeAttribute("src");
    vid.load();
    box.remove();
    box = vid = null;
    seeking = false;
  }

  function set(yes) {
    write(KEY, yes ? "1" : "0");
    if (!yes) stop();
    menu(!$("edMenuPeek").hidden);
  }
  /** The row in «⋯». */
  function menu(shown) {
    $("edMenuPeek").hidden = !shown;
    $("edMenuPeek").setAttribute("aria-checked", String(on()));
    $("edMenuPeek").querySelector(".edp-sw").classList.toggle("on", on());
  }

  /** Called after each rewind by dragging the track. Whoever looks for a place this way may like the frame: a quiet offer,
   *  not more than once a month, three times at all, and never after the switch was touched. */
  function scrubbed() {
    scrubs += 1;
    if (scrubs < HINT_AFTER || read(KEY) !== null || $("edToast").classList.contains("on")) return;
    let h = {};
    try { h = JSON.parse(read(HINT)) || {}; } catch (_) { /* broken value: as if never offered */ }
    const n = Number(h.n) || 0;
    if (n >= HINT_MAX || Date.now() - (Number(h.at) || 0) < HINT_GAP) return;
    write(HINT, JSON.stringify({ n: n + 1, at: Date.now() }));
    const t = K.toastAct("Показувати кадр під мишкою на доріжці?", "Увімкнути", () => { set(true); K.toast("Наведи мишку на хвилю. Вимкнути можна в «⋯»"); });
    t._h = setTimeout(() => t.classList.remove("on", "act"), HINT_STAYS);
  }

  function init(api) {
    K = api;
    $("edMenuPeek").addEventListener("click", () => set(!on()));
    $("edTrack").addEventListener("pointerleave", hide);
    $("edTrack").addEventListener("pointerdown", hide);
    window.addEventListener("resize", hide);
    window.addEventListener("blur", hide);
  }
  return { init, move, again, hide, stop, menu, scrubbed, on };
})();
