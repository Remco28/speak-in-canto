// The voice menu: voices grouped by kind, a sample button on each, pinned
// favourites first, and the choice remembered between visits.

import { el, getJSON, icon, postJSON, store } from "./util.js";

export function createVoicePicker({ button, label, menu, sampleAudio, onChange, onError }) {
  let groups = [];          // [{id, title, note, voices: [...]}]
  let voices = new Map();   // id -> voice
  let selected = store.get("voice", null);
  let pins = new Set(store.get("voicePins", []));
  let sampling = null;

  async function load() {
    try {
      const data = await getJSON("/api/voices");
      groups = data.groups || [];
    } catch (_err) {
      groups = [];
    }
    voices = new Map();
    groups.forEach((g) => g.voices.forEach((v) => voices.set(v.id, { ...v, group: g.id })));
    if (!voices.has(selected)) selected = groups[0]?.default || groups[0]?.voices[0]?.id || null;
    updateLabel();
    if (!voices.size) onError("No voices are available. Check the Google credentials in .env.");
  }

  function updateLabel() {
    const voice = voices.get(selected);
    label.textContent = voice ? voice.name : "Voice";
    button.title = voice ? `Voice: ${voice.name}, ${voice.group_title || ""}`.replace(/, $/, "") : "Voice";
  }

  function render() {
    menu.replaceChildren();
    groups.forEach((group, gi) => {
      if (gi > 0) menu.appendChild(el("div", { class: "menu-divider", role: "separator" }));
      menu.appendChild(el("div", { class: "menu-group" }, group.title, el("span", { class: "menu-group-note", text: group.note })));
      const ordered = [...group.voices].sort((a, b) => Number(pins.has(b.id)) - Number(pins.has(a.id)));
      ordered.forEach((voice) => menu.appendChild(row(voice)));
    });
  }

  function row(voice) {
    const isCurrent = voice.id === selected;
    const choose = el("button", {
      type: "button", class: "menu-item", role: "option", "aria-selected": isCurrent ? "true" : "false",
      onclick: () => choose_(voice.id),
    }, el("span", { text: voice.name }), el("span", { class: "caption", text: voice.detail || "" }));
    const sample = el("button", {
      type: "button", class: "btn ghost icon-only", title: `Hear ${voice.name}`,
      onclick: (e) => { e.stopPropagation(); playSample(voice, sample); },
    }, icon("play"), el("span", { class: "visually-hidden", text: `Hear ${voice.name}` }));
    const pin = el("button", {
      type: "button", class: "btn ghost icon-only pin", "aria-pressed": pins.has(voice.id) ? "true" : "false",
      title: pins.has(voice.id) ? "Unpin" : "Pin to top",
      onclick: (e) => { e.stopPropagation(); togglePin(voice.id); },
    }, icon("star"), el("span", { class: "visually-hidden", text: "Pin to top" }));
    return el("div", { class: isCurrent ? "menu-row current" : "menu-row" }, choose, sample, pin);
  }

  function choose_(id) {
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

  async function playSample(voice, sampleButton) {
    if (sampling) return;
    sampling = voice.id;
    sampleButton.replaceChildren(icon("loader-circle", "spin"));
    try {
      const data = await postJSON("/api/voices/sample", { voice: voice.id });
      sampleAudio.src = data.audio_url;
      await sampleAudio.play();
    } catch (err) {
      onError(err.message || "Couldn't play the sample.");
    } finally {
      sampling = null;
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
