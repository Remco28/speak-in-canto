// The voice menu: pinned voices first, then clear voices (they follow each
// character), then natural voices, each with a sample button. The choice is
// remembered between visits.

import { el, getJSON, icon, postJSON, store } from "./util.js";

export function createVoicePicker({ button, label, menu, sampleAudio, onChange, onError, onBeforeSample = () => {} }) {
  let groups = [];          // [{id, title, kind, note, voices: [...]}]
  let voices = new Map();   // id -> voice (with .kind)
  let selected = store.get("voice", null);
  let pins = new Set(store.get("voicePins", []));
  let sampleRequest = 0;

  async function load() {
    let data = { groups: [], default: null };
    try {
      data = await getJSON("/api/voices");
    } catch (_err) {
      // Handled below as "no voices".
    }
    groups = data.groups || [];
    voices = new Map();
    groups.forEach((g) => g.voices.forEach((v) => voices.set(v.id, v)));
    if (!voices.has(selected)) selected = data.default || groups[0]?.voices[0]?.id || null;
    updateLabel();
    if (!voices.size) onError("No voices are available. Check the Google Text-to-Speech credentials in .env.");
  }

  function describe(voice) {
    return voice ? `${voice.kind} · ${voice.name}` : "Voice";
  }

  function updateLabel() {
    const voice = voices.get(selected);
    label.textContent = describe(voice);
    button.title = voice
      ? `Voice: ${voice.kind === "Clear" ? "follows each character" : "highlights each sentence"}`
      : "Voice";
  }

  function render() {
    menu.replaceChildren();
    const pinned = [...pins].map((id) => voices.get(id)).filter(Boolean);
    const sections = [];
    if (pinned.length) sections.push({ title: "Pinned", note: "", voices: pinned });
    groups.forEach((g) => sections.push({ title: g.title, note: g.note, voices: g.voices.filter((v) => !pins.has(v.id)) }));
    sections.filter((sec) => sec.voices.length).forEach((section, index) => {
      if (index > 0) menu.appendChild(el("div", { class: "menu-divider", role: "separator" }));
      menu.appendChild(el("div", { class: "menu-group" }, section.title, section.note ? el("span", { class: "menu-group-note", text: section.note }) : null));
      section.voices.forEach((voice) => menu.appendChild(row(voice)));
    });
  }

  function row(voice) {
    const isCurrent = voice.id === selected;
    const choose = el("button", {
      type: "button", class: "menu-item", role: "option", "aria-selected": isCurrent ? "true" : "false",
      onclick: () => pick(voice.id),
    },
    el("span", { class: "menu-check" }, isCurrent ? icon("check") : null),
    el("span", { text: pins.has(voice.id) ? describe(voice) : voice.name }),
    el("span", { class: "caption", text: voice.detail || "" }));
    const sample = el("button", {
      type: "button", class: "btn ghost icon-only", title: `Hear ${voice.name}`,
      onclick: (e) => { e.stopPropagation(); playSample(voice, sample); },
    }, icon("play"), el("span", { class: "visually-hidden", text: `Hear ${voice.name}` }));
    const pin = el("button", {
      type: "button", class: "btn ghost icon-only pin", "aria-pressed": pins.has(voice.id) ? "true" : "false",
      title: pins.has(voice.id) ? "Unpin" : "Pin to the top",
      onclick: (e) => { e.stopPropagation(); togglePin(voice.id); },
    }, icon("star"), el("span", { class: "visually-hidden", text: pins.has(voice.id) ? "Unpin" : "Pin to the top" }));
    return el("div", { class: isCurrent ? "menu-row current" : "menu-row" }, choose, sample, pin);
  }

  function pick(id) {
    selected = id;
    store.set("voice", id);
    updateLabel();
    close();
    button.focus();
    onChange(voices.get(id));
  }

  function togglePin(id) {
    if (pins.has(id)) pins.delete(id);
    else pins.add(id);
    store.set("voicePins", [...pins]);
    render();
  }

  // The latest sample request wins; an earlier one that finishes later is dropped.
  async function playSample(voice, sampleButton) {
    const request = ++sampleRequest;
    sampleAudio.pause();
    onBeforeSample();
    sampleButton.replaceChildren(icon("loader-circle", "spin"));
    try {
      const data = await postJSON("/api/voices/sample", { voice: voice.id });
      if (request !== sampleRequest) return;
      sampleAudio.src = data.audio_url;
      await sampleAudio.play();
    } catch (err) {
      if (request === sampleRequest && err.name !== "AbortError") onError(err.message || "Couldn't play the sample.");
    } finally {
      sampleButton.replaceChildren(icon("play"), el("span", { class: "visually-hidden", text: `Hear ${voice.name}` }));
    }
  }

  function open() {
    render();
    menu.hidden = false;
    button.setAttribute("aria-expanded", "true");
    (menu.querySelector(".menu-row.current .menu-item") || menu.querySelector(".menu-item"))?.focus();
  }

  function close() {
    menu.hidden = true;
    button.setAttribute("aria-expanded", "false");
  }

  button.addEventListener("click", () => (menu.hidden ? open() : close()));
  document.addEventListener("click", (event) => {
    if (!menu.hidden && !menu.contains(event.target) && !button.contains(event.target)) close();
  });
  menu.addEventListener("keydown", (event) => {
    const items = [...menu.querySelectorAll(".menu-item")];
    const index = items.indexOf(document.activeElement);
    if (event.key === "ArrowDown") { items[Math.min(items.length - 1, index + 1)]?.focus(); event.preventDefault(); }
    if (event.key === "ArrowUp") { items[Math.max(0, index - 1)]?.focus(); event.preventDefault(); }
    if (event.key === "Escape") { close(); button.focus(); event.stopPropagation(); }
  });

  return {
    load,
    close,
    get isOpen() { return !menu.hidden; },
    get current() { return voices.get(selected) || null; },
  };
}
