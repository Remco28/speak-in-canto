// The word panel: the selected word, how it's said here, what it means in
// this sentence (with the dictionary sense that fits moved to the top),
// dictionary senses with examples, audio, and other words with the same
// character.

import { el, icon, postJSON } from "./util.js";

const SENSES_SHOWN = 5;

export function createWordPanel({ body, wordAudio, getPassage, getVoice, getSync, onPlayFrom, onPickRange, onBeforeSpeak }) {
  // Pasted characters are drawn in the passage's font (simplified or HK).
  const writtenLang = () => (getPassage()?.script === "simplified" ? "zh-CN" : "zh-HK");
  let current = null;       // {start, end, anchor}
  let lastData = null;
  let controller = null;    // aborts a lookup that has been superseded
  const meaningCache = new Map();

  function clear() {
    current = null;
    lastData = null;
    controller?.abort();
    body.replaceChildren(el("p", { class: "empty-hint", text: "Click any word in the passage to see what it means." }));
  }

  async function show(start, end, { speak = true, anchor = start } = {}) {
    const passage = getPassage();
    if (!passage) return;
    current = { start, end, anchor };
    controller?.abort();
    controller = new AbortController();
    const signal = controller.signal;
    // Keep the previous word visible, dimmed, until the new one arrives.
    if (lastData) body.classList.add("loading");
    else body.replaceChildren(el("p", { class: "status-line" }, icon("loader-circle", "spin"), "Looking up…"));

    let data;
    try {
      data = await postJSON("/api/word", { text: passage.text, start, end, anchor }, { signal });
    } catch (err) {
      if (err.name === "AbortError") return;
      body.classList.remove("loading");
      body.replaceChildren(el("p", { class: "error-line", text: err.message }));
      return;
    }
    body.classList.remove("loading");
    lastData = data;
    render(data);
    if (speak) speakWord(data);
    loadMeaning(data, signal);
  }

  // -- rendering -------------------------------------------------------------

  function playLabel() {
    return getSync() === "character" ? "Play from this word" : "Play this sentence";
  }

  function render(data) {
    const speakBtn = el("button", {
      type: "button", class: "btn ghost icon-only", id: "word-speak", title: "Say the word (W)",
      onclick: () => speakWord(data),
    }, icon("volume-2", "icon-lg"), el("span", { class: "visually-hidden", text: "Say the word" }));
    const playBtn = el("button", {
      type: "button", class: "btn small", id: "word-play", title: `${playLabel()} (P)`,
      onclick: () => onPlayFrom(data.start),
    }, icon("play"), el("span", { text: playLabel() }));

    const parts = [
      el("div", { class: "word-head" },
        el("span", { class: "word-hanzi", lang: writtenLang(), text: data.written }),
        speakBtn,
      ),
      el("div", { class: "word-subhead" },
        data.jyutping ? el("span", { class: "word-jyutping", lang: "yue-Latn", text: data.jyutping }) : el("span"),
        playBtn,
      ),
    ];
    if (data.traditional && data.traditional !== data.written) {
      parts.push(el("div", { class: "word-written" },
        el("span", { class: "caption", text: "Traditional form " }),
        el("span", { lang: "zh-HK", class: "word-written-form", text: data.traditional }),
      ));
    }
    parts.push(el("div", { class: "word-context", id: "word-meaning" },
      el("span", { class: "caption", text: "In this sentence" }),
      el("span", { class: "status-line" }, icon("loader-circle", "spin"), "Working it out…"),
    ));

    if (!data.readings.length && data.parts?.length) {
      parts.push(el("p", { class: "caption", text: "Not in the dictionary as one word. Its characters:" }));
      parts.push(el("ul", { class: "word-parts" }, data.parts.map((part) => el("li", {},
        el("span", { lang: writtenLang(), class: "part-hanzi", text: part.written }),
        el("span", { class: "part-jyutping", lang: "yue-Latn", text: part.jyutping }),
        el("span", { text: part.senses.length ? part.senses.join("; ") : "not in the dictionary" }),
      ))));
    } else if (!data.readings.length) {
      parts.push(el("p", { class: "empty-hint", text: "Not in the dictionary." }));
    }

    const several = data.readings.length > 1;
    data.readings.forEach((reading, index) => {
      if (index < 3) parts.push(readingBlock(reading, several, index === 0));
      else if (index === 3) {
        parts.push(el("details", { class: "reading more" },
          el("summary", { text: `${data.readings.length - 3} other readings` }),
          data.readings.slice(3).map((r) => readingBlock(r, true, false)),
        ));
      }
    });

    if (data.other_forms?.length) {
      parts.push(el("div", { class: "word-others", id: "other-forms" },
        el("span", { class: "caption", text: `The simplified ${data.written} can also stand for` }),
        el("ul", { class: "word-parts" }, data.other_forms.map((form) => el("li", { "data-form": form.form },
          el("span", { lang: "zh-HK", class: "part-hanzi", text: form.form }),
          el("span", { class: "part-jyutping", lang: "yue-Latn", text: form.jyutping }),
          el("span", { text: form.senses.join("; ") }),
        ))),
      ));
    }

    if (data.others.length) {
      parts.push(el("div", { class: "word-others" },
        el("span", { class: "caption", text: `Other words with ${data.anchor_char || "this character"}` }),
        el("div", { class: "chips" }, data.others.map((other) => el("button", {
          type: "button", class: "chip", "aria-pressed": other.start === data.start && other.end === data.end ? "true" : "false",
          onclick: () => { onPickRange(other.start, other.end); show(other.start, other.end, { anchor: data.anchor }); },
        }, el("span", { lang: writtenLang(), text: other.written }), other.jyutping ? el("span", { class: "chip-jp", text: other.jyutping }) : null))),
      ));
    }
    body.replaceChildren(...parts);
  }

  function readingBlock(reading, showHead, first) {
    const block = el("div", { class: "reading", "data-first": first ? "true" : null, "data-reading": reading.jyutping || "" });
    // A reading with no Jyutping always says so: the definition is attested,
    // the pronunciation above the passage is the analysis's, not the dictionary's.
    if (!reading.jyutping) showHead = true;
    if (showHead) {
      block.appendChild(el("div", { class: "reading-head" },
        el("span", { class: reading.jyutping ? "reading-jyutping" : "reading-jyutping caption", lang: "yue-Latn", text: reading.jyutping || "No Jyutping in the dictionary" }),
        reading.matches_context ? el("span", { class: "caption as-read", text: "as read here" }) : null,
      ));
    }
    block.appendChild(el("ol", { class: "senses" }, reading.senses.slice(0, SENSES_SHOWN).map(senseItem)));
    if (reading.senses.length > SENSES_SHOWN) {
      block.appendChild(el("details", { class: "reading more" },
        el("summary", { text: `${reading.senses.length - SENSES_SHOWN} more` }),
        el("ol", { class: "senses", start: SENSES_SHOWN + 1 }, reading.senses.slice(SENSES_SHOWN).map(senseItem)),
      ));
    }
    return block;
  }

  function senseItem(sense) {
    const item = el("li", { "data-sense": sense.text },
      el("span", { class: "sense-text", text: sense.text }),
      sense.pos ? el("span", { class: "caption pos", text: ` ${sense.pos}` }) : null);
    if (sense.example) {
      const ex = sense.example;
      item.appendChild(el("details", { class: "example" },
        el("summary", { text: "Example" }),
        el("div", { class: "example-line" },
          el("span", { class: "example-zh", lang: "zh-HK", text: ex.cantonese }),
          el("button", {
            type: "button", class: "btn ghost icon-only", title: "Say the example",
            onclick: (event) => sayText(ex.cantonese, event.currentTarget),
          }, icon("volume-2"), el("span", { class: "visually-hidden", text: "Say the example" })),
        ),
        el("div", { class: "example-jp", lang: "yue-Latn", text: ex.jyutping }),
        el("div", { class: "example-en", text: ex.english }),
      ));
    }
    return item;
  }

  // -- meaning in this sentence ------------------------------------------------

  async function loadMeaning(data, signal) {
    const passage = getPassage();
    const key = `${passage.id}:${data.start}:${data.end}`;
    let result = meaningCache.get(key);
    if (!result) {
      try {
        result = await postJSON("/api/word/meaning", { text: passage.text, start: data.start, end: data.end }, { signal });
        meaningCache.set(key, result);
      } catch (err) {
        if (err.name === "AbortError") return;
        fillMeaning(null, err.message);
        return;
      }
    }
    if (lastData !== data) return;
    fillMeaning(result);
    if (result.sense_text) promoteSense(result.sense_text, result.sense_reading);
    if (result.form) promoteForm(result.form);
  }

  // The meaning belongs to another traditional form (钟 here is 鐘 clock, not
  // 鍾 cup): say so, and move that form up under the meaning.
  function promoteForm(form) {
    const block = body.querySelector("#other-forms");
    const meaning = body.querySelector("#word-meaning");
    if (!block || !meaning) return;
    const item = block.querySelector(`li[data-form="${CSS.escape(form)}"]`);
    if (item) {
      item.classList.add("fits");
      item.lastElementChild?.after(el("span", { class: "fits-tag", text: "fits here" }));
      item.parentElement.prepend(item);
    }
    block.querySelector(".caption").textContent = `Here the simplified character stands for ${form}`;
    meaning.after(block);
    // The header and the dictionary readings below were for the other form.
    const header = body.querySelector(".word-written-form");
    if (header) {
      const was = header.textContent;
      header.textContent = form;
      header.after(el("span", { class: "caption", text: ` (not ${was})` }));
    }
    body.querySelectorAll(".as-read").forEach((tag) => tag.remove());
    const first = body.querySelector(".reading");
    if (first) first.before(el("p", { class: "caption", text: `Other meanings of the character as written:` }));
  }

  function fillMeaning(result, errorText = "") {
    const slot = body.querySelector("#word-meaning");
    if (!slot) return;
    if (!result) {
      slot.replaceChildren(el("span", { class: "caption", text: "In this sentence" }), el("span", { class: "caption", text: errorText }));
      return;
    }
    slot.classList.toggle("unsure", !result.sure);
    const parts = [
      el("span", { class: "caption", text: result.sure ? "In this sentence" : "Possibly, in this sentence" }),
      el("span", { text: result.meaning }),
    ];
    if (result.spoken) {
      parts.push(el("span", { class: "word-spoken" }, el("span", { class: "caption", text: "In everyday speech: " }), el("span", { lang: "zh-HK", text: result.spoken })));
    }
    slot.replaceChildren(...parts);
  }

  // Move the sense that fits this sentence to the top of its list, and its
  // reading to the top of the readings.
  function promoteSense(text, reading) {
    const items = [...body.querySelectorAll(".reading li")];
    const item = items.find((li) => li.dataset.sense === text && li.closest(".reading")?.dataset.reading === (reading || ""))
      || items.find((li) => li.dataset.sense === text);
    if (!item) return;
    item.classList.add("fits");
    item.querySelector(".sense-text")?.after(el("span", { class: "fits-tag", text: "fits here" }));
    const list = item.closest("ol.senses") || item.closest("ol");
    const block = item.closest(".reading:not(.more)");
    if (list && list.closest(".reading.more") && block) block.querySelector("ol.senses")?.prepend(item);
    else list?.prepend(item);
    const first = body.querySelector(".reading");
    if (block && first && block !== first) first.before(block);
  }

  // -- audio -------------------------------------------------------------------

  function setBusy(button, busy) {
    if (!button) return;
    const use = button.querySelector("svg use");
    if (use) use.setAttribute("href", `${window.CANTO.sprite}#i-${busy ? "loader-circle" : "volume-2"}`);
    button.querySelector("svg")?.classList.toggle("spin", busy);
  }

  async function playAudio(request, button) {
    onBeforeSpeak();
    setBusy(button, true);
    try {
      const result = await request();
      wordAudio.src = result.audio_url;
      await wordAudio.play();
    } catch (err) {
      if (err.name === "NotAllowedError" || err.name === "AbortError") return;
      const head = body.querySelector(".word-head");
      body.querySelector(".speak-error")?.remove();
      head?.after(el("p", { class: "error-line caption speak-error", text: err.message || "Couldn't play that." }));
    } finally {
      setBusy(button, false);
    }
  }

  function speakWord(data) {
    const voice = getVoice();
    if (!voice) return;
    playAudio(() => postJSON("/api/word/speak", {
      text: getPassage().text, start: data.start, end: data.end, voice: voice.id,
    }), body.querySelector("#word-speak"));
  }

  function sayText(text, button) {
    const voice = getVoice();
    if (!voice) return;
    playAudio(() => postJSON("/api/say", { text, voice: voice.id }), button);
  }

  function refreshPlayLabel() {
    const button = body.querySelector("#word-play");
    if (!button) return;
    button.querySelector("span").textContent = playLabel();
    button.title = `${playLabel()} (P)`;
  }

  return {
    show,
    clear,
    refreshPlayLabel,
    speakCurrent: () => { if (lastData) speakWord(lastData); },
    get current() { return current; },
  };
}
