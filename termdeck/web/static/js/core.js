// Shared plumbing: RPC over WebSocket, DOM helpers, menus, dialogs, toasts, list selection.
// Every piece of data shown on screen goes through textContent, never innerHTML:
// process names, file names and terminal output are not trusted.

export const state = { info: null, config: null };

// ------------------------------------------------------------------ rpc ----
let ws = null;
let nextId = 1;
const pending = new Map();
const listeners = new Map();

export function connect() {
  return new Promise((resolve, reject) => {
    ws = new WebSocket(`ws://${location.host}/ws`);
    ws.onopen = () => resolve();
    ws.onerror = () => reject(new Error("Không kết nối được tới TermDeck."));
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.event) {
        for (const fn of listeners.get(msg.event) || []) {
          try { fn(msg.data); } catch (e) { console.error(e); }
        }
        return;
      }
      const p = pending.get(msg.id);
      if (!p) return;
      pending.delete(msg.id);
      if ("error" in msg) p.reject(new Error(msg.error)); else p.resolve(msg.result);
    };
    ws.onclose = () => {
      for (const p of pending.values()) p.reject(new Error("Mất kết nối."));
      pending.clear();
      for (const fn of listeners.get("disconnected") || []) fn();
    };
  });
}

export function rpc(method, params = {}) {
  return new Promise((resolve, reject) => {
    if (!ws || ws.readyState !== WebSocket.OPEN) return reject(new Error("Mất kết nối."));
    const id = nextId++;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

export function on(event, fn) {
  if (!listeners.has(event)) listeners.set(event, []);
  listeners.get(event).push(fn);
}

export function cfg(section, key) { return state.config[section][key]; }
export async function setCfg(section, key, value) {
  state.config = await rpc("config.set", { section, key, value });
}

// ------------------------------------------------------------------ dom ----
export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k in el && k !== "list") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c.nodeType ? c : document.createTextNode(String(c)));
  }
  return el;
}

const ICONS = {       // static, trusted markup
  plus: "M8 3v10M3 8h10", x: "M4 4l8 8M12 4l-8 8", down: "M4 6l4 4 4-4", right: "M6 4l4 4-4 4",
  gear: "M8 5.5a2.5 2.5 0 100 5 2.5 2.5 0 000-5zM8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4",
  panel: "M2 3h12v10H2zM10 3v10", refresh: "M13 8a5 5 0 11-1.5-3.5M13 3v3h-3", up: "M8 13V3M4 7l4-4 4 4",
  home: "M2.5 8L8 3l5.5 5M4 7v6h8V7", folder: "M2 4.5h4l1.5 1.5H14v6.5H2z", file: "M4 2h5l3 3v9H4zM9 2v3h3",
  trash: "M3 4.5h10M6 4.5V3h4v1.5M4.5 4.5l.5 8.5h6l.5-8.5", upload: "M8 11V3M4.5 6.5L8 3l3.5 3.5M3 13h10",
  download: "M8 3v8M4.5 7.5L8 11l3.5-3.5M3 13h10", newfolder: "M2 4.5h4l1.5 1.5H14v6.5H2zM8 8v3M6.5 9.5h3",
  stop: "M4 4h8v8H4z", search: "M7 12A5 5 0 107 2a5 5 0 000 10zM11 11l3 3", edit: "M3 13l1-3 7-7 2 2-7 7zM10 4l2 2",
};
export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("class", "ic");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICONS[name] || "");
  svg.append(path);
  return svg;
}
export function iconBtn(name, title, onclick, extra = {}) {
  return h("button", { class: "icon-btn", title, "aria-label": title, onclick, ...extra }, icon(name));
}

export function fmtSize(n) {
  n = Number(n) || 0;
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (Math.abs(n) >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return i === 0 ? `${Math.round(n)} B` : `${n.toFixed(1).replace(".", ",")} ${units[i]}`;
}
export function fmtTime(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  const p = (x) => String(x).padStart(2, "0");
  return `${p(d.getDate())}/${p(d.getMonth() + 1)}/${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
export function clear(el) { while (el.firstChild) el.firstChild.remove(); return el; }

// ---------------------------------------------------------------- toast ----
export function toast(text, opts = {}) {
  const el = h("div", { class: "toast" + (opts.error ? " err" : ""), role: opts.error ? "alert" : "status" }, h("span", {}, text));
  if (opts.action) el.append(h("button", { onclick: () => { el.remove(); opts.action.run(); } }, opts.action.label));
  document.getElementById("toasts").append(el);
  setTimeout(() => el.remove(), opts.ms || (opts.error ? 7000 : 3500));
}
export function fail(e) { toast(e && e.message ? e.message : String(e), { error: true }); }

// ----------------------------------------------------------------- menu ----
export function closeMenu() { clear(document.getElementById("menu-root")); }
export function menu(x, y, items) {
  closeMenu();
  const m = h("div", { class: "menu", role: "menu" });
  for (const it of items) {
    if (!it) continue;
    if (it === "-") { m.append(h("hr")); continue; }
    if (it.hint) { m.append(h("div", { class: "hint" }, it.hint)); continue; }
    m.append(h("button", { role: "menuitem", class: it.danger ? "danger" : "", disabled: !!it.disabled,
      onclick: () => { closeMenu(); it.run(); } }, it.label));
  }
  document.getElementById("menu-root").append(m);
  const r = m.getBoundingClientRect();
  m.style.left = Math.max(4, Math.min(x, innerWidth - r.width - 4)) + "px";
  m.style.top = Math.max(4, Math.min(y, innerHeight - r.height - 4)) + "px";
  const first = m.querySelector("button:not(:disabled)");
  if (first) first.focus();
  m.addEventListener("keydown", (e) => {
    const btns = [...m.querySelectorAll("button:not(:disabled)")];
    const i = btns.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { btns[(i + 1) % btns.length].focus(); e.preventDefault(); }
    if (e.key === "ArrowUp") { btns[(i - 1 + btns.length) % btns.length].focus(); e.preventDefault(); }
    if (e.key === "Escape") closeMenu();
  });
}
document.addEventListener("mousedown", (e) => { if (!e.target.closest(".menu")) closeMenu(); }, true);
window.addEventListener("blur", closeMenu);
document.addEventListener("contextmenu", (e) => {
  if (!e.target.closest("input, textarea, .xterm")) e.preventDefault();
});

// --------------------------------------------------------------- modals ----
// modal({title, body: Node|string, actions: [{label, kind, value, run}], wide}) -> Promise(value)
export function modal(opts) {
  return new Promise((resolve) => {
    const root = document.getElementById("modal-root");
    const prev = document.activeElement;
    const close = (value) => { back.remove(); if (prev && prev.focus) prev.focus(); resolve(value); };
    const body = h("div", { class: "body" }, typeof opts.body === "string" ? h("p", {}, opts.body) : opts.body);
    const actions = h("div", { class: "actions" });
    for (const a of opts.actions || [{ label: "Đóng" }]) {
      actions.append(h("button", { class: "btn " + (a.kind || "") + (a.left ? " left" : ""), onclick: async () => {
        if (a.run) {
          try { const v = await a.run(); if (v === false) return; close(v === undefined ? a.value : v); }
          catch (e) { fail(e); }
        } else close(a.value);
      } }, a.label));
    }
    const box = h("div", { class: "modal" + (opts.wide ? " wide" : ""), role: "dialog", "aria-modal": "true", "aria-label": opts.title },
      h("h2", {}, opts.title), body, actions);
    const back = h("div", { class: "backdrop" }, box);
    back.addEventListener("mousedown", (e) => { if (e.target === back && !opts.sticky) close(undefined); });
    back.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.stopPropagation(); close(undefined); }
      if (e.key === "Enter" && !e.target.matches("textarea, button, select")) {
        const main = actions.querySelector(".primary, .danger");
        if (main) { e.preventDefault(); main.click(); }
      }
      if (e.key === "Tab") {                       // keep focus inside the dialog
        const f = [...box.querySelectorAll("button, input, select, textarea")].filter((x) => !x.disabled);
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { last.focus(); e.preventDefault(); }
        else if (!e.shiftKey && document.activeElement === last) { first.focus(); e.preventDefault(); }
      }
    });
    root.append(back);
    const focus = box.querySelector("[autofocus]") || box.querySelector(".body input, .body select") || actions.querySelector(".primary") || actions.lastChild;
    if (focus) focus.focus();
  });
}
export function confirmBox(title, text, okLabel, danger = false) {
  return modal({ title, body: text, actions: [{ label: "Huỷ", value: false },
    { label: okLabel, kind: danger ? "danger" : "primary", value: true }] }).then((v) => v === true);
}
export function promptBox(title, label, value = "", opts = {}) {
  const input = h("input", { class: "input", value, type: opts.password ? "password" : "text", autofocus: true,
    autocomplete: "off", spellcheck: false, "aria-label": label });
  setTimeout(() => input.select(), 0);
  return modal({ title, sticky: opts.sticky, body: h("div", {}, h("p", {}, label), input),
    actions: [{ label: "Huỷ", value: null }, { label: opts.ok || "OK", kind: "primary", run: () => input.value }] })
    .then((v) => (v === undefined ? null : v));
}

// ------------------------------------------------------- list selection ----
// Click, Ctrl+click, Shift+click, drag across rows, Ctrl+A. Rows are the
// container's children matching `.trow[data-key]`.
export class Selection {
  constructor(container, onChange) {
    this.el = container;
    this.keys = new Set();
    this.anchor = null;
    this.onChange = onChange || (() => {});
    this.drag = null;
    container.tabIndex = 0;
    container.addEventListener("mousedown", (e) => this.down(e));
    container.addEventListener("mouseover", (e) => this.over(e));
    window.addEventListener("mouseup", () => { this.drag = null; });
    container.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") { e.preventDefault(); this.set(this.rows().map((r) => r.dataset.key)); }
      if (e.key === "Escape") this.set([]);
    });
  }
  rows() { return [...this.el.querySelectorAll(".trow[data-key]")]; }
  row(e) { const r = e.target.closest(".trow[data-key]"); return r && this.el.contains(r) ? r : null; }
  down(e) {
    if (e.button === 2) {                          // right click keeps a multi-selection
      const r = this.row(e);
      if (r && !this.keys.has(r.dataset.key)) { this.anchor = r.dataset.key; this.set([r.dataset.key]); }
      return;
    }
    if (e.button !== 0 || e.target.closest("button, input, .tw")) return;
    const r = this.row(e);
    if (!r) { if (!e.ctrlKey && !e.shiftKey) this.set([]); return; }
    const key = r.dataset.key;
    if (e.shiftKey && this.anchor !== null) this.set(this.range(this.anchor, key));
    else if (e.ctrlKey || e.metaKey) {
      const next = new Set(this.keys);
      next.has(key) ? next.delete(key) : next.add(key);
      this.anchor = key;
      this.set([...next]);
    } else { this.anchor = key; this.set([key]); }
    this.drag = { from: e.shiftKey ? this.anchor : key, base: e.ctrlKey ? new Set(this.keys) : null };
    this.el.focus({ preventScroll: true });
  }
  over(e) {
    if (!this.drag || !(e.buttons & 1)) return;
    const r = this.row(e);
    if (!r) return;
    const keys = this.range(this.drag.from, r.dataset.key);
    this.set(this.drag.base ? [...new Set([...this.drag.base, ...keys])] : keys);
  }
  range(a, b) {
    const keys = this.rows().map((r) => r.dataset.key);
    let i = keys.indexOf(a), j = keys.indexOf(b);
    if (i < 0) i = j;
    if (i > j) [i, j] = [j, i];
    return keys.slice(i, j + 1);
  }
  set(keys) {
    this.keys = new Set(keys);
    this.paint();
    this.onChange(this.keys);
  }
  paint() {
    for (const r of this.rows()) {
      const on = this.keys.has(r.dataset.key);
      r.classList.toggle("sel", on);
      r.setAttribute("aria-selected", on ? "true" : "false");
    }
  }
  // after a re-render: keep what still exists
  retain() {
    const have = new Set(this.rows().map((r) => r.dataset.key));
    const before = this.keys.size;
    this.keys = new Set([...this.keys].filter((k) => have.has(k)));
    this.paint();
    if (this.keys.size !== before) this.onChange(this.keys);
  }
}

// ------------------------------------------------------ local file picker ---
// Browses this computer's folders through the server (a web page cannot see
// real paths). mode: "files" (pick files and folders) | "dir" (pick a folder).
export async function pickLocal({ title, mode = "files", start = "", ok = "Chọn" }) {
  let data = null;
  const crumbs = h("div", { class: "crumbs" });
  const list = h("div", { class: "picker-list", role: "listbox", "aria-multiselectable": mode === "files" });
  const info = h("span", { class: "muted grow" });
  const sel = new Selection(list, (keys) => { info.textContent = keys.size ? `Đã chọn ${keys.size} mục` : ""; });
  const roots = h("div", { class: "row", style: "flex-wrap:wrap;margin:6px 0" });
  async function go(path) {
    try { data = await rpc("local.list", { path }); } catch (e) { fail(e); return; }
    clear(crumbs);
    const sep = state.info.sep;
    const parts = data.path.split(sep).filter((x) => x !== "");
    let acc = data.path.startsWith(sep) ? sep : "";
    if (acc) crumbs.append(h("button", { onclick: () => go(sep) }, sep));
    parts.forEach((part, i) => {
      acc += (i === 0 && !data.path.startsWith(sep) ? "" : (acc.endsWith(sep) ? "" : sep)) + part;
      const target = i === 0 && !data.path.startsWith(sep) ? part + sep : acc;
      if (i) crumbs.append(h("span", { class: "sep" }, "›"));
      crumbs.append(h("button", { onclick: () => go(target), title: target }, part));
    });
    clear(roots);
    const quick = [["Home", state.info.home], ["Tải về", data.downloads], ...data.roots.map((r) => [r, r])];
    for (const [label, p] of quick) roots.append(h("button", { class: "btn small flat", onclick: () => go(p) }, label));
    clear(list);
    if (data.parent) list.append(h("div", { class: "trow", ondblclick: () => go(data.parent) },
      h("div", { class: "name" }, icon("up"), h("span", {}, "..")), h("div", {})));
    for (const e of data.entries) {
      if (e.hidden) continue;
      if (mode === "dir" && !e.dir) continue;
      list.append(h("div", { class: "trow", role: "option", dataset: { key: e.path },
        ondblclick: () => { if (e.dir) go(e.path); } },
        h("div", { class: "name" }, icon(e.dir ? "folder" : "file"), h("span", { class: "ellipsis" }, e.name)),
        h("div", { class: "num muted" }, e.dir ? "" : fmtSize(e.size))));
    }
    sel.set([]);
  }
  const body = h("div", {}, crumbs, roots, list, h("div", { class: "row", style: "margin-top:6px" }, info));
  const p = modal({ title, wide: true, body, actions: [{ label: "Huỷ", value: null },
    { label: ok, kind: "primary", run: () => {
      if (mode === "dir") return sel.keys.size === 1 ? [...sel.keys][0] : data.path;
      if (!sel.keys.size) { toast("Chưa chọn mục nào."); return false; }
      return [...sel.keys];
    } }] });
  await go(start || state.info.home);
  return p.then((v) => (v === undefined ? null : v));
}
