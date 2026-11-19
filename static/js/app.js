// Canto Reader: wires the composer, reading view, word panel, English panel
// and player together, and owns the keyboard shortcuts.

import { createEnglishPanel } from "./english.js";
import { createPassageView } from "./passage.js";
import { createPlayer } from "./player.js";
import { createVoicePicker } from "./voices.js";
import { createWordPanel } from "./word-panel.js";
import { getJSON, icon, isTyping, postJSON, store } from "./util.js";

const $ = (id) => document.getElementById(id);
const MAX_CHARS = Number(window.CANTO.maxInputChars || 12000);
const SIZES = { s: ["24px", "13px"], m: ["30px", "14px"], l: ["38px", "17px"] };

let passage = null;        // the analysed passage being read
let speechRequest = null;  // aborts a superseded speech request

const input = $("passage-input");
const readBtn = $("read-btn");

// -- notices -----------------------------------------------------------------

// kind: "error" for something that went wrong, "info" for a heads-up.
function notify(message, kind = "error") {
  if (!message) {
    $("notice").hidden = true;
    return;
  }
  $("notice").dataset.kind = kind;
  $("notice-text").textContent = message;
  $("notice").hidden = false;
}
$("notice-close").addEventListener("click", () => notify(""));

// -- views -------------------------------------------------------------------

const view = createPassageView({
  container: $("passage"),
  scroller: $("passage-scroll"),
  onWordClick: (index) => selectWord(index),
});

const wordPanel = createWordPanel({
  body: $("word-body"),
  wordAudio: $("word-audio"),
  getPassage: () => passage,
  getVoice: () => voices.current,
  onPlayFrom: (token) => { view.clearSelection(); player.playFromToken(token); },
  onPickRange: (start, end) => view.selectRange(start, end),
  onBeforeSpeak: () => player.pause(),
});

const english = createEnglishPanel({
  body: $("english-body"),
  button: $("translate-btn"),
  getPassage: () => passage,
  onSentenceClick: (index) => player.playSentence(index),
});

const player = createPlayer({
  audio: $("audio"),
  ui: {
    play: $("play-btn"), prev: $("prev-btn"), next: $("next-btn"), replay: $("replay-btn"),
    seek: $("seek"), timeNow: $("time-now"), timeTotal: $("time-total"),
    slower: $("slower-btn"), faster: $("faster-btn"), speedValue: $("speed-value"),
    download: $("download-btn"),
  },
  onPosition: (token, sentence) => {
    view.setSpeaking(token, sentence);
    english.setSpeaking(sentence);
  },
  onStateChange: (playing) => {
    $("play-icon").setAttribute("href", `${window.CANTO.sprite}#i-${playing ? "pause" : "play"}`);
    $("play-label").textContent = playing ? "Pause" : "Play";
    $("play-btn").title = playing ? "Pause (Space)" : "Play (Space)";
  },
});

const voices = createVoicePicker({
  button: $("voice-btn"),
  label: $("voice-label"),
  menu: $("voice-menu"),
  sampleAudio: $("word-audio"),
  onChange: () => { if (passage) loadSpeech({ resumeSentence: true }); },
  onError: notify,
});

// -- composing ---------------------------------------------------------------

function setState(state) {
  document.body.dataset.state = state;
  if (state === "composing") {
    $("cancel-edit-btn").hidden = !passage;
    input.focus();
  }
}

function updateCount() {
  const count = input.value.length;
  const counter = $("char-count");
  counter.textContent = `${count.toLocaleString()} / ${MAX_CHARS.toLocaleString()}`;
  counter.classList.toggle("over", count > MAX_CHARS);
  readBtn.disabled = !input.value.trim() || count > MAX_CHARS;
}

input.addEventListener("input", () => {
  updateCount();
  store.set("draft", input.value);
});
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    read();
  }
});

function setReading(busy) {
  readBtn.disabled = busy;
  readBtn.replaceChildren(icon(busy ? "loader-circle" : "book-open", busy ? "spin" : ""), busy ? "Reading…" : "Read");
}

async function read() {
  const text = input.value;
  if (!text.trim() || text.length > MAX_CHARS) return;
  if (passage && text === passage.text && document.body.dataset.state === "composing") {
    setState("reading");
    return;
  }
  notify("");
  setReading(true);
  try {
    passage = await postJSON("/api/passage", { text });
  } catch (err) {
    notify(err.message);
    setReading(false);
    return;
  }
  setReading(false);
  store.set("draft", text);
  view.render(passage);
  view.setJyutpingVisible(store.get("showJyutping", true));
  wordPanel.clear();
  english.reset();
  player.unload();
  setState("reading");
  if (passage.script === "simplified" || passage.script === "mixed") {
    notify("This passage uses simplified characters. Jyutping and the dictionary work from the traditional forms; the passage stays as you pasted it.", "info");
    setTimeout(() => notify(""), 6000);
  }
  loadSpeech({ autoplay: true });
}

async function loadSpeech({ autoplay = false, resumeSentence = false } = {}) {
  const voice = voices.current;
  if (!passage || !voice) return;
  const resumeAt = resumeSentence && player.loaded ? currentSentence() : null;
  const wasPlaying = player.playing;
  speechRequest?.abort();
  speechRequest = new AbortController();
  const forPassage = passage.id;
  player.unload();
  $("time-total").replaceChildren(icon("loader-circle", "spin"));
  $("time-total").title = "Preparing the audio…";
  try {
    const speech = await postJSON("/api/speech", { text: passage.text, voice: voice.id, speed: player.speed }, { signal: speechRequest.signal });
    if (passage?.id !== forPassage) return;
    player.load(speech, passage);
    $("passage").dataset.sync = speech.sync;
    $("time-total").title = speech.sync === "character" ? "Highlights each character" : "Highlights each sentence";
    if (resumeAt !== null) player.playSentence(resumeAt);
    else if (autoplay || wasPlaying) player.toggle();
  } catch (err) {
    if (err.name === "AbortError") return;
    $("time-total").textContent = "0:00";
    notify(err.message);
  }
}

let lastSentence = 0;
function currentSentence() { return lastSentence; }

// -- words -------------------------------------------------------------------

function selectWord(index) {
  const word = passage?.words[index];
  if (!word || !word.lookup) return;
  view.select(index);
  wordPanel.show(word.start, word.end);
}

// -- top bar -----------------------------------------------------------------

$("edit-btn").addEventListener("click", () => {
  input.value = passage ? passage.text : input.value;
  updateCount();
  player.pause();
  setState("composing");
});
$("new-btn").addEventListener("click", () => {
  input.value = "";
  updateCount();
  player.pause();
  setState("composing");
});
$("cancel-edit-btn").addEventListener("click", () => setState("reading"));
readBtn.addEventListener("click", read);

function setSize(size) {
  const [hanzi, jyutping] = SIZES[size] || SIZES.m;
  document.documentElement.style.setProperty("--hanzi-size", hanzi);
  document.documentElement.style.setProperty("--jyutping-size", jyutping);
  document.querySelectorAll(".seg[data-size]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.size === size)));
  store.set("size", size);
}
document.querySelectorAll(".seg[data-size]").forEach((b) => b.addEventListener("click", () => setSize(b.dataset.size)));

function setJyutping(visible) {
  const toggle = $("jyutping-toggle");
  toggle.setAttribute("aria-pressed", String(visible));
  toggle.title = visible ? "Hide Jyutping (J)" : "Show Jyutping (J)";
  toggle.querySelector("use").setAttribute("href", `${window.CANTO.sprite}#i-${visible ? "eye" : "eye-off"}`);
  view.setJyutpingVisible(visible);
  store.set("showJyutping", visible);
}
$("jyutping-toggle").addEventListener("click", () => setJyutping($("jyutping-toggle").getAttribute("aria-pressed") !== "true"));

// -- keyboard ----------------------------------------------------------------

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    if (voices.isOpen) { voices.close(); return; }
    if (document.body.dataset.state === "composing" && passage) { setState("reading"); return; }
    view.clearSelection();
    wordPanel.clear();
    return;
  }
  if (isTyping(event) || event.ctrlKey || event.metaKey || event.altKey) return;
  if (document.body.dataset.state !== "reading") return;
  const target = event.target;
  const onButton = target instanceof HTMLButtonElement || target instanceof HTMLAnchorElement;
  const actions = {
    " ": () => player.toggle(),
    ArrowLeft: () => player.jumpSentence(-1),
    ArrowRight: () => player.jumpSentence(1),
    r: () => player.replaySentence(),
    "[": () => player.slower(),
    "]": () => player.faster(),
    j: () => $("jyutping-toggle").click(),
    t: () => english.load(),
    w: () => wordPanel.speakCurrent(),
    p: () => { const c = wordPanel.current; if (c) player.playFromToken(c.start); },
    e: () => $("edit-btn").click(),
    n: () => $("new-btn").click(),
  };
  const action = actions[event.key.length === 1 ? event.key.toLowerCase() : event.key];
  if (!action || (event.key === " " && onButton)) return;
  event.preventDefault();
  action();
});

// Track the sentence being spoken so a voice change can resume there.
const audio = $("audio");
audio.addEventListener("timeupdate", () => {
  const time = audio.currentTime;
  document.querySelectorAll(".sentence.speaking").forEach((s) => { lastSentence = Number(s.dataset.s); });
  if (!document.querySelector(".sentence.speaking") && time === 0) lastSentence = 0;
});

// -- start -------------------------------------------------------------------

(async function start() {
  setSize(store.get("size", "m"));
  input.value = store.get("draft", "");
  updateCount();
  setJyutping(store.get("showJyutping", true));
  await voices.load();
  try {
    const status = await getJSON("/api/status");
    if (!status.dictionary.available) notify(`Word lookup is off: ${status.dictionary.message}`);
    else if (!status.speech.configured) notify("Reading aloud is off: Google Text-to-Speech credentials are missing from .env.");
  } catch (_err) {
    // The app works without the status check.
  }
  setState("composing");
})();
