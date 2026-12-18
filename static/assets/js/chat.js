/* HomeSpace chat widget — talks to the API in assistant/api.py
 *
 *   POST {api}                  {message}  -> 202  new conversation
 *   POST {api}{id}/messages/    {message}  -> 202  next message
 *   GET  {api}{id}/                        -> {status: running|idle|failed, error, messages}
 *
 * Flow: POST the message, then GET every 1.5 s until status is not "running".
 * No libraries. Text from the server is only ever inserted as text nodes
 * (never innerHTML), so a property description cannot inject HTML or scripts.
 */
(() => {
  "use strict";

  const root = document.getElementById("hs-chat");
  if (!root) return;

  // ---------- settings ----------
  const API = root.dataset.api.endsWith("/") ? root.dataset.api : root.dataset.api + "/";
  const STORE_KEY = `hs-chat:${root.dataset.user}`; // one saved chat per user
  const POLL_MS = Number(root.dataset.pollMs) || 1500;
  const POLL_MAX_MS = Number(root.dataset.pollMaxMs) || 100000;
  const MAX_POLL_FAILS = 3; // network errors in a row before we give up

  // All visible texts here, so they are easy to translate.
  const T = {
    openLabel: "Open chat assistant",
    closeLabel: "Close chat assistant",
    you: "You: ",
    assistant: "Assistant: ",
    viewProperty: "View property",
    network: "No connection. Check your internet and try again.",
    generic: "Something went wrong. Please try again.",
    invalid: "Please check your message and try again.",
    session: "Your session ended. Please log in again.",
    busy: "The assistant is still answering. Please wait a moment.",
    slow: "The assistant is taking too long. Please try again.",
    throttled: "You are sending messages too fast. Please try again later.",
  };

  // ---------- elements ----------
  const $ = (selector) => root.querySelector(selector);
  const fab = $(".hs-chat__fab");
  const panel = $(".hs-chat__panel");
  const log = $(".hs-chat__log");
  const welcome = $(".hs-chat__welcome");
  const typing = $(".hs-typing");
  const form = $(".hs-chat__form");
  const input = $(".hs-chat__input");
  const sendBtn = $(".hs-chat__send");
  const counter = $(".hs-chat__count");
  const errorBox = $(".hs-chat__error");
  const errorText = $(".hs-chat__error-text");
  const retryBtn = $(".hs-chat__retry");

  const state = {
    open: false,
    busy: false,
    restored: false,
    conversationId: null,
    lastText: "",
    sig: null, // ids of the messages on screen, to skip useless re-renders
  };

  class ChatError extends Error {
    constructor(message, { retry = false } = {}) {
      super(message);
      this.retry = retry;
    }
  }

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // ---------- storage (can fail in private mode, so always guarded) ----------
  const stored = () => { try { return localStorage.getItem(STORE_KEY); } catch { return null; } };
  const remember = (id) => { try { localStorage.setItem(STORE_KEY, String(id)); } catch { /* ignore */ } };
  const forget = () => {
    state.conversationId = null;
    try { localStorage.removeItem(STORE_KEY); } catch { /* ignore */ }
  };

  // ---------- network ----------
  function csrfToken() {
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : root.dataset.csrf;
  }

  async function request(path, { method = "GET", body } = {}) {
    const headers = { Accept: "application/json" };
    if (method !== "GET") {
      headers["Content-Type"] = "application/json";
      headers["X-CSRFToken"] = csrfToken();
    }
    let res;
    try {
      res = await fetch(API + path, {
        method,
        headers,
        credentials: "same-origin",
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new ChatError(T.network);
    }
    const data = await res.json().catch(() => ({})); // a 500 page is HTML, not JSON
    return { ok: res.ok, status: res.status, data };
  }

  function messageFor({ status, data }) {
    if (status === 400) {
      const first = Array.isArray(data.message) ? data.message[0] : data.message;
      return typeof first === "string" ? first : T.invalid;
    }
    if (status === 401 || status === 403) return T.session;
    if (status === 409) return data.detail || T.busy;
    if (status === 429) {
      const seconds = /(\d+)\s*second/.exec(data.detail || "");
      if (!seconds) return T.throttled;
      const minutes = Math.max(1, Math.ceil(Number(seconds[1]) / 60));
      return `${T.throttled.replace(/\.$/, "")} (in about ${minutes} min).`;
    }
    return T.generic;
  }

  // ---------- safe rendering of the assistant's text ----------
  // Supports: **bold**, - / * / 1. lists, [text](link), and bare /property/<id>/ paths.
  const INLINE = /\[([^\]]+)\]\(([^)\s]+)\)|\*\*([^*]+)\*\*|(\/property\/[0-9a-f-]{36}\/?)/gi;

  function safeHref(value) {
    try {
      const url = new URL(value, location.origin);
      return url.origin === location.origin ? url.href : null; // same site only
    } catch {
      return null;
    }
  }

  function makeLink(label, href) {
    const a = el("a", "", label);
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener";
    return a;
  }

  function renderInline(parent, text) {
    let last = 0;
    let m;
    INLINE.lastIndex = 0;
    while ((m = INLINE.exec(text))) {
      if (m.index > last) parent.append(text.slice(last, m.index));
      if (m[1] !== undefined) {
        const href = safeHref(m[2]);
        parent.append(href ? makeLink(m[1], href) : m[1]);
      } else if (m[3] !== undefined) {
        parent.append(el("strong", "", m[3]));
      } else {
        parent.append(makeLink(T.viewProperty, safeHref(m[4])));
      }
      last = INLINE.lastIndex;
    }
    if (last < text.length) parent.append(text.slice(last));
  }

  function renderRich(container, text) {
    let list = null;
    let listType = null;
    for (const raw of text.split("\n")) {
      const line = raw.trimEnd();
      const bullet = /^\s*[-*•]\s+(.*)/.exec(line);
      const number = /^\s*\d+[.)]\s+(.*)/.exec(line);
      if (bullet || number) {
        const type = bullet ? "ul" : "ol";
        if (!list || listType !== type) {
          list = el(type);
          listType = type;
          container.append(list);
        }
        const li = el("li");
        li.dir = "auto";
        renderInline(li, (bullet || number)[1]);
        list.append(li);
        continue;
      }
      list = null;
      if (!line.trim()) continue;
      const p = el("p");
      p.dir = "auto";
      renderInline(p, line);
      container.append(p);
    }
  }

  function buildBubble(role, text) {
    const bubble = el("div", `hs-msg hs-msg--${role}`);
    bubble.append(el("span", "hs-sr", role === "user" ? T.you : T.assistant));
    const body = el("div", "hs-msg__body");
    body.dir = "auto"; // Arabic text flows right-to-left on its own
    if (role === "assistant") renderRich(body, text);
    else body.textContent = text;
    bubble.append(body);
    return bubble;
  }

  // ---------- screen ----------
  const bubbles = () => log.querySelectorAll(":scope > .hs-msg:not(.hs-typing)");
  const toBottom = () => { log.scrollTop = log.scrollHeight; };
  const syncWelcome = () => { welcome.hidden = bubbles().length > 0; };

  function render(messages) {
    const sig = messages.map((m) => m.id).join(",");
    if (sig === state.sig) return;
    state.sig = sig;
    bubbles().forEach((node) => node.remove());
    messages.forEach((m) => log.insertBefore(buildBubble(m.role, m.text), typing));
    syncWelcome();
    toBottom();
  }

  function addPending(text) {
    const bubble = buildBubble("user", text);
    bubble.classList.add("hs-msg--pending");
    log.insertBefore(bubble, typing);
    state.sig = null; // force the next render() to replace it with the saved message
    syncWelcome();
    toBottom();
    return bubble;
  }

  function setBusy(busy) {
    state.busy = busy;
    typing.hidden = !busy;
    root.classList.toggle("is-busy", busy);
    updateSend();
    if (busy) toBottom();
  }

  function updateSend() {
    sendBtn.disabled = state.busy || !input.value.trim();
  }

  function autosize() {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
  }

  function updateCount() {
    const length = input.value.length;
    counter.textContent = length >= 850 ? `${length}/${input.maxLength}` : "";
  }

  function showError(err) {
    errorText.textContent = err instanceof ChatError ? err.message : T.generic;
    retryBtn.hidden = !(err instanceof ChatError && err.retry);
    errorBox.hidden = false;
  }

  function hideError() {
    errorBox.hidden = true;
    retryBtn.hidden = true;
  }

  // ---------- talking to the server ----------
  const postMessage = (text) =>
    state.conversationId
      ? request(`${state.conversationId}/messages/`, { method: "POST", body: { message: text } })
      : request("", { method: "POST", body: { message: text } });

  async function waitForAnswer() {
    const started = Date.now();
    let fails = 0;
    while (Date.now() - started < POLL_MAX_MS) {
      await sleep(POLL_MS);
      let res;
      try {
        res = await request(`${state.conversationId}/`);
      } catch (err) {
        if (++fails >= MAX_POLL_FAILS) throw new ChatError(err.message, { retry: true });
        continue; // a short network drop is fine, try again
      }
      if (!res.ok) throw new ChatError(messageFor(res), { retry: true });
      fails = 0;
      render(res.data.messages);
      if (res.data.status === "idle") return;
      if (res.data.status === "failed") {
        throw new ChatError(res.data.error || T.generic, { retry: true });
      }
    }
    throw new ChatError(T.slow, { retry: true });
  }

  async function send(raw) {
    const text = raw.trim();
    if (!text || state.busy) return;

    setBusy(true);
    hideError();
    state.lastText = text;
    let accepted = false;
    const pending = addPending(text);
    input.value = "";
    autosize();
    updateCount();

    try {
      let res = await postMessage(text);
      if (res.status === 404 && state.conversationId) {
        forget(); // the saved chat is gone (old, or another account): start a new one
        res = await postMessage(text);
      }
      if (!res.ok) throw new ChatError(messageFor(res));
      accepted = true;
      state.conversationId = res.data.id;
      remember(res.data.id);
      render(res.data.messages);
      await waitForAnswer();
    } catch (err) {
      if (!accepted) {
        // Nothing was saved on the server: give the text back so the user can resend.
        pending.remove();
        input.value = text;
        autosize();
        updateCount();
        syncWelcome();
      }
      showError(err);
    } finally {
      setBusy(false);
    }
  }

  // Page was reloaded: bring the saved chat back (and wait if it is still answering).
  async function restore() {
    if (state.restored) return;
    state.restored = true;
    const id = stored();
    if (!id) return;
    state.conversationId = id;
    try {
      const res = await request(`${id}/`);
      if (res.status === 404) return forget();
      if (!res.ok) return;
      render(res.data.messages);
      if (res.data.status === "running") {
        setBusy(true);
        try { await waitForAnswer(); } finally { setBusy(false); }
      }
    } catch (err) {
      if (err instanceof ChatError && err.retry) showError(err);
      else state.restored = false; // offline: try again the next time the window opens
    }
  }

  function newChat() {
    if (state.busy) return;
    forget();
    state.sig = null;
    bubbles().forEach((node) => node.remove());
    syncWelcome();
    hideError();
    input.focus();
  }

  // ---------- open / close ----------
  function open() {
    state.open = true;
    root.classList.add("is-open");
    panel.hidden = false;
    fab.setAttribute("aria-expanded", "true");
    fab.setAttribute("aria-label", T.closeLabel);
    restore();
    input.focus();
    toBottom();
  }

  function close() {
    state.open = false;
    root.classList.remove("is-open");
    panel.hidden = true;
    fab.setAttribute("aria-expanded", "false");
    fab.setAttribute("aria-label", T.openLabel);
    fab.focus();
  }

  // ---------- events ----------
  fab.addEventListener("click", () => (state.open ? close() : open()));
  $(".hs-chat__close").addEventListener("click", close);
  $(".hs-chat__new").addEventListener("click", newChat);
  retryBtn.addEventListener("click", () => send(state.lastText));

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    send(input.value);
  });

  input.addEventListener("input", () => {
    autosize();
    updateCount();
    updateSend();
  });

  input.addEventListener("keydown", (event) => {
    // Enter sends, Shift+Enter makes a new line. isComposing: do not send
    // while the user is still choosing a word with an IME keyboard.
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      send(input.value);
    }
  });

  root.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && state.open) close();
  });

  root.querySelectorAll(".hs-chat__chip").forEach((chip) =>
    chip.addEventListener("click", () => send(chip.dataset.prompt))
  );

  // Optional: let other buttons on the site talk to the assistant, e.g.
  //   <button onclick="HomeSpaceChat.ask('Tell me about this property')">Ask AI</button>
  window.HomeSpaceChat = {
    open,
    close,
    ask(text) {
      if (!state.open) open();
      return send(String(text));
    },
  };
})();