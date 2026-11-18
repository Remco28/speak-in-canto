// The reading view: draws the analysed passage, and shows which character and
// sentence are being spoken and which word is selected.

import { el } from "./util.js";

const FOLLOW_PAUSE_MS = 4000;

export function createPassageView({ container, scroller, onWordClick }) {
  let analysis = null;
  let cells = [];        // token index -> {ch, syl} elements
  let words = [];        // word index -> word element
  let sentences = [];    // sentence index -> array of sentence elements (one per paragraph piece)
  let speakingToken = null;
  let speakingSentence = null;
  let selectedWord = null;
  let lastManualScroll = 0;
  let programmaticScroll = false;

  scroller.addEventListener("scroll", () => {
    if (programmaticScroll) {
      programmaticScroll = false;
      return;
    }
    lastManualScroll = performance.now();
  }, { passive: true });

  function render(data) {
    analysis = data;
    container.replaceChildren();
    cells = new Array(data.tokens.length);
    words = new Array(data.words.length);
    sentences = data.sentences.map(() => []);
    speakingToken = null;
    speakingSentence = null;
    selectedWord = null;

    let para = el("p", { class: "para" });
    let sentenceEl = null;
    let sentenceIndex = -1;
    let wordEl = null;
    let wordIndex = -1;

    const closeWord = () => { wordEl = null; wordIndex = -1; chunk = null; };
    const openSentence = (index) => {
      sentenceEl = el("span", { class: "sentence", "data-s": index });
      sentences[index].push(sentenceEl);
      sentenceIndex = index;
      para.appendChild(sentenceEl);
      closeWord();
    };

    // Each word is two rows: its Jyutping syllables, then its characters.
    // Punctuation joins the word before it, so it never starts a line.
    let jpRow = null;
    let hzRow = null;
    let chunk = null;   // a word plus the punctuation after it; never broken across lines
    const newWord = (index, lookup) => {
      chunk = el("span", { class: "chunk" });
      wordEl = el("span", { class: lookup ? "word" : "word plain", "data-w": index ?? "" });
      jpRow = el("span", { class: "jp-row" });
      hzRow = el("span", { class: "hz-row" });
      wordEl.append(jpRow, hzRow);
      chunk.appendChild(wordEl);
      if (index !== null && index !== undefined) {
        words[index] = wordEl;
        if (lookup) wordEl.addEventListener("click", () => onWordClick(index));
      }
      sentenceEl.appendChild(chunk);
      wordIndex = index;
    };

    data.tokens.forEach((token, i) => {
      if (token.k === "newline") {
        if (para.childNodes.length) container.appendChild(para);
        para = el("p", { class: "para" });
        sentenceEl = null;
        sentenceIndex = -1;
        closeWord();
        return;
      }
      if (token.s !== sentenceIndex || !sentenceEl) openSentence(token.s);
      if (token.k === "space") {
        closeWord();
        return;
      }
      const ch = el("span", { class: `ch ${cellClass(token.k)}`.trim(), "data-t": i, text: token.t });
      cells[i] = { ch, syl: null };
      if (token.k === "punct") {
        if (!chunk) newWord(null, false);
        chunk.appendChild(el("span", { class: "punct-col" }, el("span", { class: "jp-row" }), el("span", { class: "hz-row" }, ch)));
        return;
      }
      if (token.w !== wordIndex || !wordEl) newWord(token.w, Boolean(data.words[token.w]?.lookup));
      if (token.jp) {
        const syl = el("span", { class: "syl", text: token.jp });
        jpRow.appendChild(syl);
        cells[i].syl = syl;
      }
      hzRow.appendChild(ch);
    });
    if (para.childNodes.length) container.appendChild(para);
    scroller.scrollTop = 0;
  }

  function cellClass(kind) {
    if (kind === "latin" || kind === "num") return "latin";
    if (kind === "punct") return "punct";
    if (kind === "other") return "symbol";
    return "";
  }

  function mark(index, on) {
    const cell = index !== null ? cells[index] : null;
    if (!cell) return;
    cell.ch.classList.toggle("speaking", on);
    cell.syl?.classList.toggle("speaking", on);
  }

  function setSpeaking(tokenIndex, sentenceIndex) {
    if (tokenIndex !== speakingToken) {
      mark(speakingToken, false);
      speakingToken = tokenIndex;
      mark(tokenIndex, true);
    }
    if (sentenceIndex !== speakingSentence) {
      if (speakingSentence !== null) sentences[speakingSentence]?.forEach((s) => s.classList.remove("speaking"));
      speakingSentence = sentenceIndex;
      if (sentenceIndex !== null) {
        sentences[sentenceIndex]?.forEach((s) => s.classList.add("speaking"));
      }
    }
    const target = tokenIndex !== null ? cells[tokenIndex]?.ch : sentenceIndex !== null ? sentences[sentenceIndex]?.[0] : null;
    if (target) follow(target);
  }

  // Keep the spoken line in view, unless the reader scrolled away recently.
  function follow(target) {
    if (performance.now() - lastManualScroll < FOLLOW_PAUSE_MS) return;
    const box = target.getBoundingClientRect();
    const view = scroller.getBoundingClientRect();
    const margin = 80;
    if (box.top < view.top + margin || box.bottom > view.bottom - margin) {
      programmaticScroll = true;
      scroller.scrollTop += box.top - view.top - view.height * 0.3;
    }
  }

  function select(wordIndex) {
    container.querySelectorAll(".picked").forEach((c) => c.classList.remove("picked"));
    if (selectedWord !== null) words[selectedWord]?.classList.remove("selected");
    selectedWord = wordIndex;
    if (wordIndex !== null) {
      const node = words[wordIndex];
      if (node) {
        node.classList.add("selected");
        const box = node.getBoundingClientRect();
        const view = scroller.getBoundingClientRect();
        if (box.top < view.top || box.bottom > view.bottom) {
          programmaticScroll = true;
          scroller.scrollTop += box.top - view.top - view.height * 0.3;
        }
      }
    }
  }

  // Words for a token range may differ from the segmenter's (another span
  // chosen in the word panel). Mark the covering word elements.
  function selectRange(startToken, endToken) {
    if (selectedWord !== null) words[selectedWord]?.classList.remove("selected");
    container.querySelectorAll(".picked").forEach((c) => c.classList.remove("picked"));
    selectedWord = null;
    for (let i = startToken; i < endToken; i += 1) {
      cells[i]?.ch.classList.add("picked");
      cells[i]?.syl?.classList.add("picked");
    }
  }

  function clearSelection() {
    select(null);
    container.querySelectorAll(".picked").forEach((c) => c.classList.remove("picked"));
  }

  function setJyutpingVisible(visible) {
    container.classList.toggle("hide-jyutping", !visible);
  }

  return {
    render,
    setSpeaking,
    select,
    selectRange,
    clearSelection,
    setJyutpingVisible,
    get analysis() { return analysis; },
    get selectedWord() { return selectedWord; },
  };
}
