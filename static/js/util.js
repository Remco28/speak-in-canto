// Small shared helpers: storage that never throws, JSON requests with
// readable errors, icons, and element creation.

export const store = {
  get(key, fallback) {
    try {
      const raw = window.localStorage.getItem(`canto.${key}`);
      return raw === null ? fallback : JSON.parse(raw);
    } catch (_err) {
      return fallback;
    }
  },
  set(key, value) {
    try {
      window.localStorage.setItem(`canto.${key}`, JSON.stringify(value));
    } catch (_err) {
      // Storage can be unavailable; the app still works without it.
    }
  },
};

export class RequestError extends Error {}

export async function postJSON(url, body, { signal } = {}) {
  let response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (err) {
    if (err.name === "AbortError") throw err;
    throw new RequestError("Canto Reader's server isn't answering. Is it still running?");
  }
  let data = {};
  try {
    data = await response.json();
  } catch (_err) {
    // Fall through to the status check.
  }
  if (!response.ok) throw new RequestError(data.error || `The server returned an error (${response.status}).`);
  return data;
}

export async function getJSON(url) {
  const response = await fetch(url);
  if (!response.ok) throw new RequestError(`The server returned an error (${response.status}).`);
  return response.json();
}

export function icon(name, extraClass = "") {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", `icon ${extraClass}`.trim());
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", `${window.CANTO.sprite}#i-${name}`);
  svg.appendChild(use);
  return svg;
}

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
  }
  return node;
}

export function formatTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const whole = Math.floor(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

export function isTyping(event) {
  const target = event.target;
  return target instanceof HTMLElement && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));
}
