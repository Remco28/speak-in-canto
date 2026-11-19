// The player bar: one audio element for the passage, the timing index that
// maps audio time to characters and sentences, and the transport controls.

import { formatTime, store } from "./util.js";

const SPEED_MIN = 0.5;
const SPEED_MAX = 2.0;
const SPEED_STEP = 0.1;

export function createPlayer({ audio, ui, onPosition, onStateChange, onNavigate = () => {} }) {
  let tokenTimes = [];      // [{token, t}] sorted by t
  let sentenceTimes = [];   // [{start, end}] per sentence index
  let tokenSentence = [];   // token index -> sentence index
  let sync = "none";
  let synthesizedRate = 1.0;
  let speed = clampSpeed(Number(store.get("speed", 1.0)));
  let frame = null;
  let stopAt = null;        // seconds; pause there (sentence replay)
  let seeking = false;
  let preparing = false;

  audio.preservesPitch = true;

  function clampSpeed(value) {
    if (!Number.isFinite(value)) return 1.0;
    const clamped = Math.min(SPEED_MAX, Math.max(SPEED_MIN, value));
    return Math.round(clamped / SPEED_STEP) * SPEED_STEP;
  }

  function setSpeed(value) {
    speed = Number(clampSpeed(value).toFixed(1));
    ui.speedValue.textContent = `${speed.toFixed(1)}×`;
    ui.slower.disabled = speed <= SPEED_MIN;
    ui.faster.disabled = speed >= SPEED_MAX;
    audio.playbackRate = speed / synthesizedRate;
    store.set("speed", speed);
    if (ui.download.getAttribute("href")) ui.download.title = `Download MP3 (${speed.toFixed(1)}× speed)`;
  }

  function load(speech, analysis) {
    stop();
    tokenTimes = (speech.token_times || []).map(([token, t]) => ({ token, t })).sort((a, b) => a.t - b.t);
    sentenceTimes = (speech.sentence_times || []).map(([start, end]) => ({ start, end }));
    tokenSentence = analysis.tokens.map((tok) => tok.s);
    sync = speech.sync || "none";
    synthesizedRate = Number(speech.speed) > 0 ? Number(speech.speed) : 1.0;
    audio.src = speech.audio_url;
    audio.playbackRate = speed / synthesizedRate;
    ui.download.href = speech.audio_url;
    ui.download.setAttribute("download", speech.download_name || "canto-reader.mp3");
    ui.download.title = `Download MP3 (${speed.toFixed(1)}× speed)`;
    ui.download.removeAttribute("aria-disabled");
    ui.download.tabIndex = 0;
    setControlsEnabled(true);
    ui.timeTotal.textContent = formatTime(speech.duration);
    ui.timeNow.textContent = "0:00";
    ui.seek.value = "0";
  }

  function unload() {
    stop();
    audio.removeAttribute("src");
    audio.load();
    tokenTimes = [];
    sentenceTimes = [];
    sync = "none";
    ui.download.removeAttribute("href");
    ui.download.setAttribute("aria-disabled", "true");
    ui.download.tabIndex = -1;
    setControlsEnabled(false);
    ui.timeNow.textContent = "0:00";
    ui.timeTotal.textContent = "0:00";
    ui.seek.value = "0";
  }

  let enabled = false;
  let suspended = false;   // while the passage is being edited

  function setControlsEnabled(on) {
    enabled = on;
    applyEnabled();
  }

  function applyEnabled() {
    const on = enabled && !suspended && !preparing;
    for (const control of [ui.prev, ui.next, ui.replay, ui.seek]) control.disabled = !on;
    ui.play.disabled = suspended || preparing || (!enabled && !retry);
    const downloadable = on && Boolean(ui.download.getAttribute("href"));
    if (downloadable) ui.download.removeAttribute("aria-disabled");
    else ui.download.setAttribute("aria-disabled", "true");
    ui.download.tabIndex = downloadable ? 0 : -1;
  }

  // While audio is being made the play button shows a spinner; if making it
  // failed, the play button tries again.
  let retry = null;
  function setPreparing(on) {
    preparing = on;
    ui.play.classList.toggle("preparing", on);
    ui.play.querySelector("use").setAttribute("href", `${window.CANTO.sprite}#i-${on ? "loader-circle" : audio.paused ? "play" : "pause"}`);
    ui.play.querySelector("svg").classList.toggle("spin", on);
    ui.play.title = on ? "Preparing the audio…" : retry ? "Try again" : "Play (Space)";
    applyEnabled();
  }
  function setRetry(fn) {
    retry = fn;
    ui.play.title = fn ? "Couldn't make the audio. Click to try again." : "Play (Space)";
    applyEnabled();
  }
  function setSuspended(on) {
    suspended = on;
    if (on) audio.pause();
    applyEnabled();
  }

  function sentenceAt(time) {
    for (let i = 0; i < sentenceTimes.length; i += 1) {
      const s = sentenceTimes[i];
      if (time >= s.start && time < s.end) return i;
    }
    return null;
  }

  function tokenAt(time) {
    if (sync !== "character" || !tokenTimes.length) return null;
    let low = 0;
    let high = tokenTimes.length - 1;
    let found = -1;
    while (low <= high) {
      const mid = (low + high) >> 1;
      if (tokenTimes[mid].t <= time) {
        found = mid;
        low = mid + 1;
      } else {
        high = mid - 1;
      }
    }
    return found < 0 ? null : tokenTimes[found].token;
  }

  function position() {
    const time = audio.currentTime + 0.03;
    let sentence = sentenceAt(time);
    let token = tokenAt(time);
    if (token !== null && sentence === null) sentence = tokenSentence[token] ?? null;
    // Never show a character from another sentence than the one being spoken.
    if (token !== null && sentence !== null && tokenSentence[token] !== sentence) token = null;
    return { token, sentence };
  }

  function tick() {
    if (stopAt !== null && audio.currentTime >= stopAt) {
      audio.pause();
      stopAt = null;
    }
    const { token, sentence } = position();
    onPosition(token, sentence);
    if (!seeking && audio.duration) {
      ui.seek.value = String(Math.round((audio.currentTime / audio.duration) * 1000));
    }
    ui.timeNow.textContent = formatTime(audio.currentTime);
    frame = audio.paused ? null : requestAnimationFrame(tick);
  }

  function startLoop() {
    if (frame === null) frame = requestAnimationFrame(tick);
  }

  function stop() {
    if (frame !== null) cancelAnimationFrame(frame);
    frame = null;
    stopAt = null;
    audio.pause();
  }

  function play() {
    const promise = audio.play();
    if (promise && promise.catch) promise.catch(() => {});
  }

  function toggle() {
    if (retry && !audio.getAttribute("src")) {
      const fn = retry;
      setRetry(null);
      fn();
      return;
    }
    if (!audio.getAttribute("src")) return;
    if (audio.paused) {
      stopAt = null;
      play();
    } else {
      audio.pause();
    }
  }

  function seekTo(time, { andPlay = true, until = null } = {}) {
    audio.currentTime = Math.max(0, time);
    stopAt = until;
    tick();
    if (andPlay) play();
  }

  function currentSentence() {
    const { sentence } = position();
    if (sentence !== null) return sentence;
    const time = audio.currentTime;
    let last = 0;
    sentenceTimes.forEach((s, i) => { if (s.start <= time) last = i; });
    return last;
  }

  const spoken = (i) => sentenceTimes[i] && sentenceTimes[i].end - sentenceTimes[i].start > 0.05;

  function jumpSentence(delta) {
    if (!sentenceTimes.length) return;
    onNavigate();
    let index = currentSentence();
    // "Previous" from the middle of a sentence restarts it, like a music player.
    if (delta < 0 && audio.currentTime - sentenceTimes[index].start > 1.0) delta = 0;
    // Skip sentences with nothing spoken (an emoji on its own line).
    let next = index + delta;
    while (delta !== 0 && next >= 0 && next < sentenceTimes.length && !spoken(next)) next += Math.sign(delta);
    index = Math.min(sentenceTimes.length - 1, Math.max(0, next));
    seekTo(sentenceTimes[index].start + 0.001, { andPlay: !audio.paused || delta === 0 });
  }

  function replaySentence() {
    if (!sentenceTimes.length) return;
    onNavigate();
    const index = currentSentence();
    const s = sentenceTimes[index];
    // Stop a hair before the boundary, so the highlight and the next R
    // still belong to this sentence.
    seekTo(s.start + 0.001, { until: Math.max(s.start, s.end - 0.06) });
  }

  // only: stop at the end of the sentence (a sentence-specific action).
  function playSentence(index, { andPlay = true, only = false } = {}) {
    const s = sentenceTimes[index];
    onNavigate();
    if (s) seekTo(s.start + 0.001, { andPlay, until: only ? Math.max(s.start, s.end - 0.06) : null });
  }

  // From this character to the end, using character times within its own
  // sentence only; with sentence timing (or none for this character), the
  // whole sentence. sentenceOnly stops at the sentence's end.
  function playFromToken(tokenIndex, { sentenceOnly = false } = {}) {
    onNavigate();
    const sentence = tokenSentence[tokenIndex] ?? 0;
    const bounds = sentenceTimes[sentence];
    if (sync === "character" && tokenTimes.length && !sentenceOnly) {
      let best = null;
      for (const entry of tokenTimes) {
        if (entry.token >= tokenIndex && tokenSentence[entry.token] === sentence && (best === null || entry.token < best.token)) best = entry;
      }
      if (best) {
        seekTo(best.t);
        return;
      }
    }
    if (bounds) seekTo(bounds.start + 0.001, { until: sentenceOnly ? bounds.end : null });
  }

  audio.addEventListener("play", () => { startLoop(); onStateChange(true); });
  audio.addEventListener("pause", () => { onStateChange(false); tick(); });
  audio.addEventListener("ended", () => { onStateChange(false); onPosition(null, null); });
  audio.addEventListener("seeked", () => tick());

  ui.play.addEventListener("click", () => { onNavigate(); toggle(); });
  ui.prev.addEventListener("click", () => jumpSentence(-1));
  ui.next.addEventListener("click", () => jumpSentence(1));
  ui.replay.addEventListener("click", replaySentence);
  ui.slower.addEventListener("click", () => setSpeed(speed - SPEED_STEP));
  ui.faster.addEventListener("click", () => setSpeed(speed + SPEED_STEP));
  ui.seek.addEventListener("input", () => {
    seeking = true;
    onNavigate();
    if (audio.duration) audio.currentTime = (Number(ui.seek.value) / 1000) * audio.duration;
  });
  ui.seek.addEventListener("change", () => { seeking = false; tick(); });

  setSpeed(speed);
  setControlsEnabled(false);

  return {
    load,
    unload,
    toggle,
    setPreparing,
    setRetry,
    setSuspended,
    currentSentence,
    pause: () => audio.pause(),
    jumpSentence,
    replaySentence,
    playSentence,
    playFromToken,
    slower: () => setSpeed(speed - SPEED_STEP),
    faster: () => setSpeed(speed + SPEED_STEP),
    get speed() { return speed; },
    get synthesizedSpeed() { return synthesizedRate; },
    get sync() { return sync; },
    get loaded() { return Boolean(audio.getAttribute("src")); },
    get playing() { return !audio.paused; },
  };
}
