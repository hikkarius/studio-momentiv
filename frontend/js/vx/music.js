/* vx/music.js — «Музика»: a quiet track under the speech
 * Part of the «Вертикальні кліпи» screen: vertical.js builds it in attach() and passes the kit K
 * (shared state and helpers). It changes only what belongs to its tab. */
window.VxParts = window.VxParts || {};
VxParts.music = (K) => {
  const ctx = K.ctx;
  const { st, save, escapeText, $ } = K;
  // ─── «Музика»: a quiet track under the speech ───────────────────────────────
  const MZ_DEF = { on: false, track: null, vol: 25, speed: 100, start: 0, duck: true };
  const mzOf = (o) => ({ ...MZ_DEF, ...((o && o.music) || {}) });
  const mz = { lib: [], mine: [], loaded: false, audio: null, sample: null };
  /** Changes the clip's music through fn(m), then saves. */
  function setMusic(fn) {
    const m = mzOf(st.opts);
    fn(m);
    st.opts.music = m;
    renderMusic();
    save();
  }
  async function loadMusic() {
    try {
      const r = await Api.fetch("/api/music");
      const j = await r.json();
      mz.lib = j.library || [];
      mz.mine = j.mine || [];
      mz.loaded = true;
    } catch (e) { mz.loaded = false; Api.note("Music did not load", e); }
    renderMusic();
  }
  const mzName = (id) => ((mz.lib.concat(mz.mine)).find((t) => t.id === id) || {}).name || "";
  const mzTile = (t) => `<button type="button" class="mz-t" role="radio" data-id="${escapeText(t.id)}" aria-checked="false"><span class="mz-play" data-play="${escapeText(t.id)}" title="Послухати" aria-label="Послухати">▶</span><b>${escapeText(t.name)}</b><small>${escapeText(t.mood || (t.id.startsWith("up:") ? "мій трек" : ""))}${t.seconds ? ` · ${Math.floor(t.seconds / 60)}:${String(t.seconds % 60).padStart(2, "0")}` : ""}</small></button>`;
  const mzUrl = (id) => `/api/music/file?id=${encodeURIComponent(id)}`;
  function stopSample() {
    if (mz.sample) { mz.sample.pause(); mz.sample = null; }
    document.querySelectorAll(".mz-play").forEach((e) => { e.textContent = "▶"; });
  }
  function playSample(id) {
    const same = mz.sample && mz.sample.dataset.id === id;
    stopSample();
    if (same) return;
    ctx.video().pause();
    const a = new Audio(mzUrl(id));
    a.dataset.id = id;
    a.volume = Math.max(0.2, mzOf(st.opts).vol / 100);
    a.addEventListener("ended", stopSample);
    a.play().catch(() => ctx.toast("Не вдалося увімкнути трек.", true));
    mz.sample = a;
    const b = document.querySelector(`.mz-play[data-play="${CSS.escape(id)}"]`);
    if (b) b.textContent = "❚❚";
  }
  /** The track under the preview: follows the clip's video (the finished clip also ducks it under speech, here it does not). */
  function syncMusic(force = false) {
    const m = mzOf(st.opts), v = ctx.video();
    const on = m.on && m.track && !$("edVx").hidden;
    if (!on) { if (mz.audio) { mz.audio.pause(); } return; }
    if (!mz.audio || mz.audio.dataset.id !== m.track) {
      if (mz.audio) mz.audio.pause();
      mz.audio = new Audio(mzUrl(m.track));
      mz.audio.dataset.id = m.track;
      mz.audio.loop = true;
      force = true;
    }
    const a = mz.audio;
    a.volume = Math.max(0, Math.min(1, m.vol / 100));
    a.playbackRate = Math.max(0.5, Math.min(2, m.speed / 100));
    if (v.paused) { a.pause(); return; }
    const want = m.start + Math.max(0, v.currentTime - ctx.clip().start_sec) * (m.speed / 100);
    const dur = a.duration || 0;
    const target = dur ? want % dur : want;
    if (force || Math.abs(a.currentTime - target) > 0.6) { try { a.currentTime = target; } catch (_) { /* media not ready yet */ } }
    if (a.paused) a.play().catch(() => { /* stopped before it began */ });
  }
  function buildMusic() {
    const pane = document.querySelector('.vx-pane[data-t="music"]');
    $("mzOn").addEventListener("change", (e) => setMusic((m) => {
      m.on = e.target.checked;
      if (m.on && !m.track && mz.lib.length) m.track = mz.lib[0].id;
    }));
    $("mzTracks").addEventListener("click", (e) => {
      const play = e.target.closest(".mz-play");
      if (play) { e.stopPropagation(); playSample(play.dataset.play); return; }
      const t = e.target.closest(".mz-t");
      if (t) { stopSample(); setMusic((m) => { m.track = t.dataset.id; m.on = true; }); }
    });
    const sl = (id, key, conv = Number) => $(id).addEventListener("input", (e) => {
      $(id).nextElementSibling.textContent = mzLabel(key, Number(e.target.value));
      setMusic((m) => { m[key] = conv(e.target.value); });
    });
    sl("mzVol", "vol"); sl("mzSpeed", "speed"); sl("mzStart", "start");
    $("mzDuck").addEventListener("change", (e) => setMusic((m) => { m.duck = e.target.checked; }));
    $("mzPick").addEventListener("click", () => $("mzFile").click());
    $("mzFile").addEventListener("change", async (e) => {
      const f = e.target.files[0];
      e.target.value = "";
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      try {
        const r = await Api.fetch("/api/music/upload", { method: "POST", body: fd });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.detail || r.statusText);
        await loadMusic();
        setMusic((m) => { m.track = j.id; m.on = true; });
      } catch (err) { ctx.toast("Не вдалося додати трек: " + err.message, true); }
    });
    $("mzDel").addEventListener("click", async () => {
      const id = mzOf(st.opts).track;
      if (!id || !id.startsWith("up:")) return;
      if (!(await askConfirm(`Видалити твій трек «${mzName(id)}»? Кліпи, де він обраний, лишаться без музики.`, { ok: "Видалити", danger: true }))) return;
      try {
        const r = await Api.fetch("/api/music/" + encodeURIComponent(id), { method: "DELETE" });
        if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail) || r.statusText);
        await loadMusic();
        setMusic((m) => { m.track = null; m.on = false; });
      } catch (err) { ctx.toast("Не вдалося видалити: " + err.message, true); }
    });
    ["play", "pause", "seeked", "timeupdate"].forEach((ev) => ctx.video().addEventListener(ev, () => syncMusic(ev === "seeked")));
    loadMusic();
  }
  const mzLabel = (key, v) => (key === "vol" ? `${v}%` : key === "speed" ? `${(v / 100).toFixed(2).replace(".", ",")}×` : `${Math.floor(v / 60)}:${String(v % 60).padStart(2, "0")}`);
  function renderMusic() {
    if (!st.opts || !$("mzOn")) return;
    const m = mzOf(st.opts);
    $("mzOn").checked = !!(m.on && m.track);
    const all = mz.lib.concat(mz.mine);
    $("mzTracks").innerHTML = all.length ? all.map(mzTile).join("") : `<div class="mz-empty">${mz.loaded ? "Немає треків. Додай свій кнопкою нижче." : "Завантажую треки…"}</div>`;
    document.querySelectorAll(".mz-t").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.id === m.track)));
    $("mzTracks").classList.toggle("off", !m.on);
    $("mzSet").classList.toggle("off", !m.on);
    const set = (id, key) => { const r = $(id); if (document.activeElement !== r) r.value = m[key]; r.nextElementSibling.textContent = mzLabel(key, Number(m[key])); };
    set("mzVol", "vol"); set("mzSpeed", "speed"); set("mzStart", "start");
    $("mzDuck").checked = m.duck !== false;
    $("mzDel").hidden = !(m.track || "").startsWith("up:");
    const badge = $("vxMusicBadge");
    badge.hidden = !(m.on && m.track);
    badge.textContent = `♪ ${mzName(m.track) || "музика"} · ${m.vol}%`;
    syncMusic();
  }

  return { buildMusic, renderMusic };
};
