// The word panel: what the selected word means, how it's said here, its
// meaning in this sentence, other words the character belongs to, and audio.

import { el, icon, postJSON } from "./util.js";

export function createWordPanel({ body, wordAudio, getPassage, getVoice, onPlayFrom, onPickRange, onBeforeSpeak }) {
  let current = null;       // {start, end} token range
  let lastData = null;
  let controller = null;    // aborts a lookup that's been superseded
  const meaningCache = new Map();

  function clear() {
    current = null;
    lastData = null;
    controller?.abort();
    body.replaceChildren(el("p", { class: "empty-hint", text: "Click any word in the passage to see what it means." }));
  }

  async function show(start, end, { speak = true } = {}) {
    const passage = getPassage();
    if (!passage) return;
    current = { start, end };
    controller?.abort();
    controller = new AbortController();
    const signal = controller.signal;
    body.replaceChildren(el("p", { class: "status-line" }, icon("loader-circle", "spin"), "Looking up…"));

    let data;
    try {
      data = await postJSON("/api/word", { text: passage.text, start, end }, { signal });
    } catch (err) {
      if (err.name === "AbortError") return;
      body.replaceChildren(el("p", { class: "error-line", text: err.message }));
      return;
    }
    lastData = data;
    render(data);
    if (speak) speakWord(data);
    loadMeaning(data, signal);
  }

  function render(data) {
    const head = el("div", { class: "word-head" },
      el("span", { class: "word-hanzi", lang: "zh-HK", text: data.written }),
      el("button", {
        type: "button", class: "btn ghost icon-only", title: "Say the word (W)",
        onclick: () => speakWord(data),
      }, icon("volume-2", "icon-lg"), el("span", { class: "visually-hidden", text: "Say the word" })),
    );
    const parts = [head];
    if (data.jyutping) parts.push(el("div", { class: "word-jyutping", text: data.jyutping }));
    if (data.traditional && data.traditional !== data.written) {
      parts.push(el("div", { class: "word-written caption" }, "Traditional form: ", el("span", { lang: "zh-HK", text: data.traditional })));
    }
    parts.push(el("div", { class: "word-context", id: "word-meaning" },
      el("span", { class: "caption", text: "In this sentence" }),
      el("span", { class: "status-line" }, icon("loader-circle", "spin"), "Working it out…"),
    ));

    if (!data.readings.length && data.parts?.length) {
      parts.push(el("p", { class: "caption", text: "Not in the dictionary as one word. Its characters:" }));
      parts.push(el("ul", { class: "word-parts" }, data.parts.map((part) => el("li", {},
        el("span", { lang: "zh-HK", class: "part-hanzi", text: part.written }),
        el("span", { class: "part-jyutping", text: part.jyutping }),
        el("span", { text: part.senses.length ? part.senses.join("; ") : "not in the dictionary" }),
      ))));
    } else if (!data.readings.length) {
      parts.push(el("p", { class: "empty-hint", text: "Not in the dictionary." }));
    }
    data.readings.forEach((reading, index) => {
      const shown = index < 3;
      const block = readingBlock(reading, shown ? 5 : 3);
      if (shown) parts.push(block);
      else if (index === 3) {
        parts.push(el("details", { class: "reading more" },
          el("summary", { text: `${data.readings.length - 3} other readings` }),
          data.readings.slice(3).map((r) => readingBlock(r, 3)),
        ));
      }
    });

    parts.push(el("div", { class: "word-actions" },
      el("button", {
        type: "button", class: "btn", title: "Play the passage from this word (P)",
        onclick: () => onPlayFrom(data.start),
      }, icon("play"), "Play from here"),
    ));

    if (data.others.length) {
      parts.push(el("div", { class: "word-others" },
        el("span", { class: "caption", text: "Other words here" }),
        el("div", { class: "chips" }, data.others.map((other) => el("button", {
          type: "button", class: "chip", "aria-pressed": other.start === data.start && other.end === data.end ? "true" : "false",
          title: other.jyutping || "",
          onclick: () => { onPickRange(other.start, other.end); show(other.start, other.end); },
        }, el("span", { lang: "zh-HK", text: other.written }), other.jyutping ? ` ${other.jyutping}` : ""))),
      ));
    }
    body.replaceChildren(...parts);
  }

  function senseItem(sense) {
    const item = el("li", {}, el("span", { text: sense.text }));
    if (sense.example) {
      item.appendChild(el("details", { class: "example" },
        el("summary", { text: "Example" }),
        el("div", { class: "example-zh", lang: "zh-HK", text: sense.example.cantonese }),
        el("div", { class: "example-jp caption", text: sense.example.jyutping }),
        el("div", { class: "example-en", text: sense.example.english }),
      ));
    }
    return item;
  }

  function readingBlock(reading, limit) {
    const pos = [...new Set(reading.senses.map((s) => s.pos).filter(Boolean))].join(", ");
    const block = el("div", { class: "reading" },
      el("div", { class: "reading-head" },
        el("span", { class: "reading-jyutping", text: reading.jyutping || "No Jyutping listed" }),
        reading.matches_context ? el("span", { class: "caption", text: "as read here" }) : null,
        pos ? el("span", { class: "caption pos", text: pos }) : null,
      ),
      el("ol", {}, reading.senses.slice(0, limit).map(senseItem)),
    );
    if (reading.senses.length > limit) {
      block.appendChild(el("details", { class: "reading more" },
        el("summary", { text: `${reading.senses.length - limit} more` }),
        el("ol", { start: limit + 1 }, reading.senses.slice(limit).map(senseItem)),
      ));
    }
    return block;
  }

  async function loadMeaning(data, signal) {
    const passage = getPassage();
    const key = `${passage.text.length}:${passage.id}:${data.start}:${data.end}`;
    const slot = () => body.querySelector("#word-meaning");
    const fill = (node) => slot()?.replaceChildren(el("span", { class: "caption", text: "In this sentence" }), node);
    if (meaningCache.has(key)) {
      fill(el("span", { text: meaningCache.get(key) }));
      return;
    }
    try {
      const result = await postJSON("/api/word/meaning", { text: passage.text, start: data.start, end: data.end }, { signal });
      meaningCache.set(key, result.meaning);
      fill(el("span", { text: result.meaning }));
    } catch (err) {
      if (err.name === "AbortError") return;
      fill(el("span", { class: "caption", text: err.message }));
    }
  }

  async function speakWord(data) {
    const voice = getVoice();
    if (!voice) return;
    onBeforeSpeak();
    try {
      const result = await postJSON("/api/word/speak", {
        text: getPassage().text, start: data.start, end: data.end, voice: voice.id,
      });
      wordAudio.src = result.audio_url;
      await wordAudio.play();
    } catch (err) {
      if (err.name === "NotAllowedError") return;
      const slot = body.querySelector(".word-head");
      if (slot && !body.querySelector(".speak-error")) {
        slot.after(el("p", { class: "error-line caption speak-error", text: err.message || "Couldn't play the word." }));
      }
    }
  }

  return {
    show,
    clear,
    speakCurrent: () => {
      if (lastData) speakWord(lastData);
    },
    get current() { return current; },
  };
}
