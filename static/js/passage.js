// The reading view: draws the analysed passage, and shows which character and
// sentence are being spoken and which word is selected.

import { el } from "./util.js";

export function createPassageView({ container, scroller, onWordClick, onFollowChange = () => {}, onEnglishClick = () => {} }) {
  // onFollowChange(showButton, direction): whether to offer "Back to the
  // spoken line", and whether that line is "up" or "down" from the view.
  let analysis = null;
  let cells = [];        // token index -> {cell, ch, syl} elements
  let words = [];        // word index -> word element
  let sentences = [];    // sentence index -> array of sentence elements (one per paragraph piece)
  let speakingToken = null;
  let speakingSentence = null;
  let selectedWord = null;
  // Follow-along: the view keeps the spoken line in sight until the reader
  // scrolls away themselves; then it stays put and offers a way back.
  let following = true;
  let programmaticUntil = 0;
  let speakingTarget = null;

  function scrollBy(delta) {
    programmaticUntil = performance.now() + 250;
    scroller.scrollTop += delta;
  }

  function setFollowing(on) {
    following = on;
    updateFollowButton();
  }

  // The button shows only while not following and the spoken line is out of
  // sight, and points towards it.
  function updateFollowButton() {
    if (following || !speakingTarget) {
      onFollowChange(false, null);
      return;
    }
    const box = speakingTarget.getBoundingClientRect();
    const view = scroller.getBoundingClientRect();
    if (box.bottom < view.top) onFollowChange(true, "up");
    else if (box.top > view.bottom) onFollowChange(true, "down");
    else onFollowChange(false, null);
  }
  scroller.addEventListener("scroll", () => { if (!following) updateFollowButton(); }, { passive: true });

  const userScrolled = () => {
    if (performance.now() < programmaticUntil || speakingTarget === null) return;
    setFollowing(false);
  };
  scroller.addEventListener("wheel", userScrolled, { passive: true });
  scroller.addEventListener("touchmove", userScrolled, { passive: true });
  scroller.addEventListener("keydown", (event) => {
    if (["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown"].includes(event.key)) userScrolled();
  });
  scroller.addEventListener("mousedown", (event) => {
    // Dragging the scrollbar.
    if (event.offsetX > scroller.clientWidth) userScrolled();
  });

  const OPENERS = new Set([..."「『（(【《〈“‘［[{"]);

  function render(data) {
    analysis = data;
    container.replaceChildren();
    cells = new Array(data.tokens.length);
    words = new Array(data.words.length);
    sentences = data.sentences.map(() => []);
    speakingToken = null;
    speakingSentence = null;
    selectedWord = null;

    // Layout: paragraph > sentence > chunk > word > cell. A cell is one
    // syllable over one character, so each syllable sits over its own
    // character. A chunk keeps a word together with the punctuation around
    // it: closing marks join the word before, opening marks the word after,
    // so no line starts with 。 or ends with 「.
    let para = el("p", { class: "para" });
    let sentenceEl = null;
    let sentenceIndex = -1;
    let wordEl = null;
    let wordIndex = null;
    let chunk = null;
    let pendingOpeners = [];

    const closeWord = () => { wordEl = null; wordIndex = null; chunk = null; };
    const flushOpeners = (target) => {
      pendingOpeners.forEach((node) => target.appendChild(node));
      pendingOpeners = [];
    };
    const openSentence = (index) => {
      sentenceEl = el("span", { class: "sentence", "data-s": index });
      sentences[index].push(sentenceEl);
      sentenceIndex = index;
      para.appendChild(sentenceEl);
      closeWord();
    };
    const cellFor = (token, i, extraClass = "") => {
      // The tone digit is set smaller, so long syllables spread words less.
      const syl = el("span", { class: "syl", lang: "yue-Latn" });
      const m = /^(.*?)(\d)$/.exec(token.jp || "");
      if (m && !m[1].includes(" ")) syl.append(m[1], el("span", { class: "tone", text: m[2] }));
      else syl.textContent = token.jp || "";
      const ch = el("span", { class: "ch", text: token.t });
      const cell = el("span", { class: `cell ${cellClass(token.k)} ${extraClass}`.trim(), "data-t": i }, syl, ch);
      cells[i] = { cell, ch, syl: token.jp ? syl : null };
      return cell;
    };
    const newWord = (index, lookup) => {
      chunk = el("span", { class: "chunk" });
      flushOpeners(chunk);
      wordEl = el("span", { class: lookup ? "word" : "word plain" });
      chunk.appendChild(wordEl);
      if (index !== null && index !== undefined) {
        wordEl.dataset.w = String(index);
        words[index] = wordEl;
      }
      sentenceEl.appendChild(chunk);
      wordIndex = index;
    };

    data.tokens.forEach((token, i) => {
      if (token.k === "newline") {
        if (pendingOpeners.length && sentenceEl) { newWord(null, false); }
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
      if (token.k === "punct") {
        const cell = cellFor(token, i, "punct");
        if (OPENERS.has(token.t)) pendingOpeners.push(cell);
        else if (chunk) chunk.appendChild(cell);
        else {
          newWord(null, false);
          chunk.appendChild(cell);
        }
        return;
      }
      if (token.w !== wordIndex || !wordEl) newWord(token.w, Boolean(data.words[token.w]?.lookup));
      wordEl.appendChild(cellFor(token, i));
    });
    if (pendingOpeners.length && sentenceEl) newWord(null, false);
    if (para.childNodes.length) container.appendChild(para);
    scroller.scrollTop = 0;
    speakingTarget = null;
    setFollowing(true);
  }

  // One listener for the whole passage: which word, and which character in it.
  container.addEventListener("click", (event) => {
    const wordNode = event.target.closest(".word:not(.plain)");
    if (!wordNode || !container.contains(wordNode)) return;
    const cellNode = event.target.closest(".cell");
    const token = cellNode ? Number(cellNode.dataset.t) : null;
    onWordClick(Number(wordNode.dataset.w), token);
  });

  function cellClass(kind) {
    if (kind === "latin" || kind === "num") return "latin";
    if (kind === "other") return "symbol";
    return "";
  }

  function mark(index, on) {
    const entry = index !== null ? cells[index] : null;
    if (entry) entry.cell.classList.toggle("speaking", on);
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
    speakingTarget = tokenIndex !== null ? cells[tokenIndex]?.cell : sentenceIndex !== null ? sentences[sentenceIndex]?.[0] : null;
    if (speakingTarget && following) follow(speakingTarget);
    else updateFollowButton();
  }

  function follow(target, force = false) {
    const box = target.getBoundingClientRect();
    const view = scroller.getBoundingClientRect();
    const margin = 80;
    if (force || box.top < view.top + margin || box.bottom > view.bottom - margin) {
      scrollBy(box.top - view.top - view.height * 0.3);
    }
  }

  function resumeFollow() {
    setFollowing(true);
    if (speakingTarget) follow(speakingTarget, true);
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
        if (box.top < view.top || box.bottom > view.bottom) scrollBy(box.top - view.top - view.height * 0.3);
      }
    }
  }

  // Words for a token range may differ from the segmenter's (another span
  // chosen in the word panel). Mark the covering word elements.
  function selectRange(startToken, endToken) {
    if (selectedWord !== null) words[selectedWord]?.classList.remove("selected");
    container.querySelectorAll(".picked").forEach((c) => c.classList.remove("picked"));
    selectedWord = null;
    for (let i = startToken; i < endToken; i += 1) cells[i]?.cell.classList.add("picked");
  }

  function clearSelection() {
    select(null);
    container.querySelectorAll(".picked").forEach((c) => c.classList.remove("picked"));
  }

  // English under each sentence: one line after the sentence's last piece.
  let englishLines = [];
  function setEnglish(lines, { status = "", credit = "" } = {}) {
    container.querySelectorAll(".en-line, .en-status").forEach((n) => n.remove());
    englishLines = [];
    if (status) {
      container.prepend(el("p", { class: "en-status caption", text: status }));
      return;
    }
    (lines || []).forEach((english, index) => {
      const pieces = sentences[index];
      if (!english || !pieces?.length) return;
      const line = el("span", { class: "en-line", lang: "en", "data-s": index, title: "Play this sentence", text: english });
      line.addEventListener("click", () => onEnglishClick(index));
      pieces[pieces.length - 1].appendChild(line);
      englishLines[index] = line;
    });
    if (credit) container.appendChild(el("p", { class: "en-status caption", text: credit }));
  }

  function setInterlinear(on) {
    container.classList.toggle("interlinear", on);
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
    setEnglish,
    setInterlinear,
    resumeFollow,
    sentenceOfToken: (token) => analysis?.tokens[token]?.s ?? null,
    get analysis() { return analysis; },
    get selectedWord() { return selectedWord; },
  };
}
