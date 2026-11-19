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
let autoplayPending = false; // a Read is waiting for its audio to start playing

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
  onWordClick: (index, token) => selectWord(index, token),
  onEnglishClick: (index) => player.playSentence(index, { only: true }),
  onFollowChange: (show, direction) => {
    $("follow-btn").hidden = !show;
    if (direction) $("follow-btn").dataset.direction = direction;
  },
});
$("follow-btn").addEventListener("click", () => view.resumeFollow());

const wordPanel = createWordPanel({
  body: $("word-body"),
  wordAudio: $("word-audio"),
  getPassage: () => passage,
  getVoice: () => voices.current,
  getSync: () => player.sync,
  onPlayFrom: (token) => player.playFromToken(token, { sentenceOnly: player.sync !== "character" }),
  onPickRange: (start, end) => view.selectRange(start, end),
  onBeforeSpeak: () => player.pause(),
});

const english = createEnglishPanel({
  body: $("english-body"),
  button: $("translate-btn"),
  getPassage: () => passage,
  onSentenceClick: (index) => player.playSentence(index, { only: true }),
  onState: (state, detail) => {
    if (state === "loading") view.setEnglish([], { status: "Translating…" });
    else if (state === "error") view.setEnglish([], { status: detail });
    else if (state === "loaded") view.setEnglish(detail.sentences, { credit: `English by ${english.modelName}` });
  },
});

// -- English under each sentence -----------------------------------------------

function englishInline() {
  return document.body.dataset.english === "inline";
}

function setEnglishInline(on) {
  document.body.dataset.english = on ? "inline" : "side";
  const toggle = $("english-inline-toggle");
  toggle.setAttribute("aria-pressed", String(on));
  toggle.title = on ? "Show the English in the side panel (I)" : "Show the English under each sentence (I)";
  view.setInterlinear(on);
  store.set("englishInline", on);
  if (on && passage && !english.loaded) english.load();
}
$("english-inline-toggle").addEventListener("click", () => setEnglishInline(!englishInline()));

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
  onNavigate: () => view.resumeFollow(),
});

const voices = createVoicePicker({
  button: $("voice-btn"),
  label: $("voice-label"),
  menu: $("voice-menu"),
  sampleAudio: $("word-audio"),
  onBeforeSample: () => player.pause(),
  onChange: () => { if (passage) loadSpeech({ resumeSentence: true, autoplay: autoplayPending }); },
  onError: notify,
});

// -- composing ---------------------------------------------------------------

function setState(state) {
  document.body.dataset.state = state;
  player.setSuspended(state === "composing");
  if (state === "composing") {
    $("cancel-edit-btn").hidden = !passage;
    const editing = Boolean(passage && input.value);
    $("composer-title").textContent = editing ? "Edit the passage" : "Paste a passage";
    $("composer-hint").textContent = editing
      ? "Change anything, then Read again. Sentences you didn't change won't be made again."
      : "A chat message, a news story, a recipe or a label. Traditional or simplified.";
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
    if (!player.loaded) loadSpeech();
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
  const simplified = passage.script === "simplified" || passage.script === "mixed";
  $("script-tag").hidden = !simplified;
  // Simplified text is drawn with the simplified-Chinese font, so shared
  // characters look as they do on the label.
  $("passage").setAttribute("lang", passage.script === "simplified" ? "zh-CN" : "zh-HK");
  $("passage-scroll").focus({ preventScroll: true });
  loadSpeech({ autoplay: true });
  if (englishInline()) english.load();
}

async function loadSpeech({ autoplay = false, resumeSentence = false } = {}) {
  const voice = voices.current;
  if (!passage || !voice) return;
  const resumeAt = resumeSentence && player.loaded ? player.currentSentence() : null;
  const wasPlaying = player.playing;
  speechRequest?.abort();
  speechRequest = new AbortController();
  const forPassage = passage.id;
  player.unload();
  player.setRetry(null);
  player.setPreparing(true);
  autoplayPending = autoplay;
  try {
    const speech = await requestSpeech(player.speed, speechRequest.signal);
    if (passage?.id !== forPassage) return;
    autoplayPending = false;
    player.setPreparing(false);
    if ($("notice").dataset.kind === "error" && /Press play to try again/.test($("notice-text").textContent)) notify("");
    player.load(speech, passage);
    $("passage").dataset.sync = speech.sync;
    wordPanel.refreshPlayLabel();
    if (resumeAt !== null) player.playSentence(resumeAt, { andPlay: wasPlaying });
    else if (autoplay || wasPlaying) player.toggle();
  } catch (err) {
    if (err.name === "AbortError") return;
    autoplayPending = false;
    player.setPreparing(false);
    player.setRetry(() => loadSpeech({ autoplay: true }));
    notify(`${err.message} Press play to try again.`);
  }
}

function requestSpeech(speed, signal) {
  return postJSON("/api/speech", { text: passage.text, voice: voices.current.id, speed }, { signal });
}

// The download is made at the speed being heard, not the speed the audio was
// first made at.
$("download-btn").addEventListener("click", async (event) => {
  if (!passage || Math.abs(player.speed - player.synthesizedSpeed) < 0.01) return;
  event.preventDefault();
  const link = $("download-btn");
  link.setAttribute("aria-disabled", "true");
  link.setAttribute("aria-busy", "true");
  link.querySelector("use").setAttribute("href", `${window.CANTO.sprite}#i-loader-circle`);
  link.querySelector("svg").classList.add("spin");
  try {
    const speech = await requestSpeech(player.speed);
    const save = document.createElement("a");
    save.href = speech.audio_url;
    save.download = speech.download_name || "canto-reader.mp3";
    document.body.appendChild(save);
    save.click();
    save.remove();
  } catch (err) {
    notify(err.message);
  } finally {
    if (document.body.dataset.state === "reading") link.removeAttribute("aria-disabled");
    link.removeAttribute("aria-busy");
    link.querySelector("use").setAttribute("href", `${window.CANTO.sprite}#i-download`);
    link.querySelector("svg").classList.remove("spin");
  }
});

// -- words -------------------------------------------------------------------

function selectWord(index, token = null) {
  const word = passage?.words[index];
  if (!word || !word.lookup) return;
  view.select(index);
  english.setSelected(view.sentenceOfToken(word.start));
  wordPanel.show(word.start, word.end, { anchor: token ?? word.start });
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
    english.setSelected(null);
    wordPanel.clear();
    return;
  }
  if (isTyping(event) || event.ctrlKey || event.metaKey || event.altKey) return;
  if (voices.isOpen) return;
  if (document.body.dataset.state !== "reading") return;
  const target = event.target;
  const onButton = target instanceof HTMLButtonElement || target instanceof HTMLAnchorElement || target?.tagName === "SUMMARY";
  const actions = {
    " ": () => { view.resumeFollow(); player.toggle(); },
    ArrowLeft: () => player.jumpSentence(-1),
    ArrowRight: () => player.jumpSentence(1),
    r: () => player.replaySentence(),
    "[": () => player.slower(),
    "]": () => player.faster(),
    j: () => $("jyutping-toggle").click(),
    t: () => (englishInline() ? $("passage").classList.toggle("hide-english") : english.toggle()),
    i: () => $("english-inline-toggle").click(),
    w: () => wordPanel.speakCurrent(),
    p: () => { const c = wordPanel.current; if (c) player.playFromToken(c.start, { sentenceOnly: player.sync !== "character" }); },
    e: () => $("edit-btn").click(),
    n: () => $("new-btn").click(),
  };
  const action = actions[event.key.length === 1 ? event.key.toLowerCase() : event.key];
  if (!action || (event.key === " " && onButton)) return;
  event.preventDefault();
  action();
});

// -- start -------------------------------------------------------------------

(async function start() {
  setSize(store.get("size", "m"));
  input.value = store.get("draft", "");
  updateCount();
  setJyutping(store.get("showJyutping", true));
  setEnglishInline(store.get("englishInline", false));
  await voices.load();
  try {
    const status = await getJSON("/api/status");
    const problems = [];
    let kind = "info";
    if (!status.dictionary.available) { problems.push(`Word lookup is off: ${status.dictionary.message}`); kind = "error"; }
    else if (!status.dictionary.complete) problems.push(`Word lookup is limited: ${status.dictionary.message}`);
    if (!status.speech.configured) { problems.push("Reading aloud is off: the Google Text-to-Speech credentials are missing from .env."); kind = "error"; }
    if (!status.english.configured) problems.push("The English is off: ANTHROPIC_API_KEY is missing from .env.");
    if (problems.length) notify(problems.join(" "), kind);
  } catch (_err) {
    // The app works without the status check.
  }
  setState("composing");
})();
