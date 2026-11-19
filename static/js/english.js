// The English panel: one English sentence per Chinese sentence, the spoken
// one highlighted, and a click plays that sentence.

import { el, icon, postJSON } from "./util.js";

// onState(state, data): "loading", "loaded" (with the data) or "error" (with
// the message), so the reading view can show the English under sentences.
export function createEnglishPanel({ body, button, getPassage, onSentenceClick, onState = () => {} }) {
  let lastData = null;
  let items = [];
  let speaking = null;
  let selected = null;
  let loadedFor = null;
  let controller = null;

  function reset() {
    controller?.abort();
    items = [];
    speaking = null;
    loadedFor = null;
    lastData = null;
    button.disabled = false;
    button.hidden = false;
    selected = null;
    shown = false;
    body.hidden = false;
    button.querySelector("span").textContent = "Show English";
    body.closest(".panel").classList.remove("loaded");
    body.replaceChildren(el("p", { class: "empty-hint", text: "The English appears here, sentence by sentence." }));
  }

  async function load() {
    const passage = getPassage();
    if (!passage || loadedFor === passage.id) return;
    controller?.abort();
    controller = new AbortController();
    button.disabled = true;
    body.replaceChildren(el("p", { class: "status-line" }, icon("loader-circle", "spin"), "Translating…"));
    onState("loading");
    try {
      const data = await postJSON("/api/english", { text: passage.text }, { signal: controller.signal });
      if (getPassage()?.id !== passage.id) return;
      loadedFor = passage.id;
      lastData = data;
      render(data);
      setShown(true);
      onState("loaded", data);
      if (document.activeElement === button || document.activeElement === document.body) items.find(Boolean)?.focus();
    } catch (err) {
      if (err.name === "AbortError") return;
      body.replaceChildren(el("p", { class: "error-line", text: err.message }));
      button.disabled = false;
      onState("error", err.message);
    }
  }

  function render(data) {
    const list = el("ol");
    items = data.sentences.map((english, index) => {
      if (!english) return null;
      const item = el("button", {
        type: "button", class: "en-sentence", title: "Play this sentence",
        onclick: () => onSentenceClick(index),
      }, english);
      list.appendChild(el("li", {}, item));
      return item;
    });
    body.replaceChildren(list, el("p", { class: "english-meta caption", text: `English by ${modelName(data.model)}` }));
    if (speaking !== null) setSpeaking(speaking);
    if (selected !== null) setSelected(selected);
  }

  // The sentence of the selected word, marked more quietly than the spoken one.
  function setSelected(index) {
    if (selected !== null) items[selected]?.classList.remove("selected");
    selected = index;
    const item = index !== null ? items[index] : null;
    if (item) {
      item.classList.add("selected");
      item.scrollIntoView({ block: "nearest" });
    }
  }

  function modelName(model) {
    const match = /claude-([a-z]+)-(\d+)(?:-(\d+))?/.exec(model || "");
    if (!match) return "Claude";
    const name = match[1][0].toUpperCase() + match[1].slice(1);
    return `Claude ${name} ${match[2]}${match[3] ? `.${match[3]}` : ""}`;
  }

  function setSpeaking(index) {
    if (speaking !== null) items[speaking]?.classList.remove("speaking");
    speaking = index;
    const item = index !== null ? items[index] : null;
    if (item) {
      item.classList.add("speaking");
      const box = item.getBoundingClientRect();
      const view = body.closest(".panel").getBoundingClientRect();
      if (box.top < view.top || box.bottom > view.bottom) item.scrollIntoView({ block: "nearest" });
    }
  }

  // Once loaded, the button hides and shows the English again.
  let shown = false;
  function setShown(on) {
    shown = on;
    const panel = body.closest(".panel");
    panel.classList.toggle("loaded", on);
    body.hidden = !on && loadedFor !== null;
    button.hidden = false;
    button.disabled = false;
    button.querySelector("span").textContent = on ? "Hide" : "Show English";
    button.title = on ? "Hide the English (T)" : "Show English (T)";
  }

  function toggle() {
    const passage = getPassage();
    if (!passage) return;
    if (loadedFor !== passage.id) load();
    else setShown(!shown);
  }

  button.addEventListener("click", toggle);

  return {
    reset, load, toggle, setSpeaking, setSelected,
    get loaded() { return loadedFor !== null; },
    get data() { return lastData; },
    get modelName() { return lastData ? modelName(lastData.model) : ""; },
  };
}
