// The English panel: one English sentence per Chinese sentence, the spoken
// one highlighted, and a click plays that sentence.

import { el, icon, postJSON } from "./util.js";

export function createEnglishPanel({ body, button, getPassage, onSentenceClick }) {
  let items = [];
  let speaking = null;
  let loadedFor = null;
  let controller = null;

  function reset() {
    controller?.abort();
    items = [];
    speaking = null;
    loadedFor = null;
    button.disabled = false;
    button.hidden = false;
    body.replaceChildren(el("p", { class: "empty-hint", text: "The English appears here, sentence by sentence." }));
  }

  async function load() {
    const passage = getPassage();
    if (!passage || loadedFor === passage.id) return;
    controller?.abort();
    controller = new AbortController();
    button.disabled = true;
    body.replaceChildren(el("p", { class: "status-line" }, icon("loader-circle", "spin"), "Translating…"));
    try {
      const data = await postJSON("/api/english", { text: passage.text }, { signal: controller.signal });
      if (getPassage()?.id !== passage.id) return;
      loadedFor = passage.id;
      render(data);
      button.hidden = true;
    } catch (err) {
      if (err.name === "AbortError") return;
      body.replaceChildren(el("p", { class: "error-line", text: err.message }));
      button.disabled = false;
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

  button.addEventListener("click", load);

  return { reset, load, setSpeaking, get loaded() { return loadedFor !== null; } };
}
