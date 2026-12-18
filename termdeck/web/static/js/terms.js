// Terminal tabs: one xterm.js per tab, wired to a pty on the server.
import { state, rpc, on, h, icon, iconBtn, menu, clear, toast, fail, confirmBox, cfg } from "./core.js";

export const tabs = [];
let active = null;
const hooks = { change: [] };
export function onActiveChange(fn) { hooks.change.push(fn); }
export function activeTab() { return active; }

const PATH_RE = /(?:[A-Za-z]:\\[^\s"'<>|:*?]+|(?:~|\.{1,2})?(?:\/[\w.@+%-]+)+\/?|[\w.@+-]+(?:\/[\w.@+-]+)+\/?|[\w@+-][\w.@+-]*\.[A-Za-z][A-Za-z0-9]{0,7})(?::\d+(?::\d+)?)?/g;

export function currentTheme() {
  const id = cfg("appearance", "theme");
  return state.info.themes.find((t) => t.id === id) || state.info.themes[0];
}
function xtermTheme() {
  const t = currentTheme();
  const names = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"];
  const out = { foreground: t.term_fg, background: t.term_bg, cursor: t.term_fg, cursorAccent: t.term_bg,
    selectionBackground: "rgba(120,160,220,.38)" };
  names.forEach((n, i) => {
    out[n] = t.palette[i];
    out["bright" + n[0].toUpperCase() + n.slice(1)] = t.palette[i + 8];
  });
  return out;
}
function fontFamily() {
  const f = cfg("appearance", "font");
  const base = '"Cascadia Mono", "Cascadia Code", Consolas, "DejaVu Sans Mono", "Liberation Mono", monospace';
  return f ? `"${f.replace(/"/g, "")}", ${base}` : base;
}

export function applyTermSettings() {
  for (const t of tabs) {
    t.term.options.theme = xtermTheme();
    t.term.options.fontFamily = fontFamily();
    t.term.options.fontSize = cfg("appearance", "font_size");
    t.term.options.scrollback = cfg("terminal", "scrollback");
    fit(t);
  }
}

function fit(t) {
  if (t !== active || !t.el.offsetWidth) return;
  try { t.fit.fit(); } catch (e) { /* not laid out yet */ }
}

export async function newTab(opts = {}) {
  let info;
  try {
    info = await rpc("term.create", { shell: opts.shell || "", host_id: opts.host_id || "", cwd: opts.cwd || "", cols: 100, rows: 30 });
  } catch (e) { fail(e); return null; }
  return attach(info, true);
}

function attach(info, focus) {
  const el = h("div", { class: "term-pane hidden" });
  document.getElementById("terms").append(el);
  const term = new Terminal({
    fontFamily: fontFamily(), fontSize: cfg("appearance", "font_size"), theme: xtermTheme(),
    scrollback: cfg("terminal", "scrollback"), cursorBlink: true, allowProposedApi: true,
    macOptionIsMeta: true, rightClickSelectsWord: false,
  });
  const fitAddon = new FitAddon.FitAddon();
  term.loadAddon(fitAddon);
  const t = { id: info.id, title: info.title, kind: info.kind, host_id: info.host_id, target: info.target,
    alive: info.alive, el, term, fit: fitAddon, sock: null, exitNote: false };
  term.loadAddon(new WebLinksAddon.WebLinksAddon((e, uri) => { if (e.ctrlKey || e.metaKey) openTarget(t, uri); }));
  term.registerLinkProvider({ provideLinks: (y, cb) => cb(pathLinks(t, y)) });
  term.open(el);
  term.attachCustomKeyEventHandler((e) => keyHandler(t, e));
  term.onData((d) => {
    if (!t.alive) {
      if (d === "\r") closeTab(t, true);
      else if ((d === "r" || d === "R") && t.kind === "ssh") reconnect(t);
      return;
    }
    if (t.sock && t.sock.readyState === WebSocket.OPEN) t.sock.send(d);
  });
  term.onResize(({ cols, rows }) => rpc("term.resize", { id: t.id, cols, rows }).catch(() => {}));
  term.onSelectionChange(() => {
    if (cfg("terminal", "copy_on_select") && term.hasSelection()) navigator.clipboard.writeText(term.getSelection()).catch(() => {});
  });
  term.onTitleChange((title) => { if (title && t.kind === "shell") { t.sub = title; renderTabs(); } });
  el.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    menu(e.clientX, e.clientY, [
      { label: "Sao chép", disabled: !term.hasSelection(), run: () => copySel(t) },
      { label: "Dán", run: () => paste(t) },
      { label: "Chọn tất cả", run: () => term.selectAll() },
      "-",
      { label: "Xoá màn hình", run: () => term.clear() },
    ]);
  });
  new ResizeObserver(() => fit(t)).observe(el);
  const sock = new WebSocket(`ws://${location.host}/pty/${t.id}`);
  sock.binaryType = "arraybuffer";
  sock.onmessage = (ev) => term.write(typeof ev.data === "string" ? ev.data : new Uint8Array(ev.data));
  t.sock = sock;
  tabs.push(t);
  if (focus || !active) activate(t); else renderTabs();
  if (!t.alive) noteExit(t, 0);
  return t;
}

function pathLinks(t, y) {
  const line = t.term.buffer.active.getLine(y - 1);
  if (!line) return [];
  const text = line.translateToString(true);
  const out = [];
  for (const m of text.matchAll(PATH_RE)) {
    if (/^https?:/i.test(m[0]) || m[0].length < 3) continue;
    const before = text[m.index - 1];
    if (before && /[\w/:.@~+-]/.test(before)) continue;
    out.push({ range: { start: { x: m.index + 1, y }, end: { x: m.index + m[0].length, y } }, text: m[0],
      activate: (e, txt) => { if (e.ctrlKey || e.metaKey) openTarget(t, txt); } });
  }
  return out;
}

async function openTarget(t, target) {
  try { await rpc("app.open", { target, term: t.id }); } catch (e) { toast(e.message); }
}

function copySel(t) {
  const s = t.term.getSelection();
  if (s) navigator.clipboard.writeText(s).catch(() => document.execCommand("copy"));
}
async function paste(t) {
  try { t.term.paste(await navigator.clipboard.readText()); }
  catch (e) { toast("Trình duyệt chặn đọc clipboard. Hãy dùng Ctrl+V."); }
  t.term.focus();
}

function keyHandler(t, e) {
  if (e.type !== "keydown") return true;
  const k = e.key.toLowerCase();
  if (e.ctrlKey && e.shiftKey) {
    if (k === "c") { copySel(t); e.preventDefault(); return false; }
    if (k === "v") return false;                         // the browser pastes into xterm
    if (k === "t") { newTab(); e.preventDefault(); return false; }
    if (k === "w") { closeTab(t); e.preventDefault(); return false; }
    if (k === "b") { document.getElementById("toggle-panel").click(); e.preventDefault(); return false; }
  }
  if (e.ctrlKey && !e.shiftKey && !e.altKey) {
    if (k === "c" && t.term.hasSelection()) { copySel(t); t.term.clearSelection(); e.preventDefault(); return false; }
    if (k === "v") return false;
    if (k === "tab") { cycle(1); e.preventDefault(); return false; }
    if (k === "=" || k === "+") { zoom(1); e.preventDefault(); return false; }
    if (k === "-") { zoom(-1); e.preventDefault(); return false; }
    if (k === "0") { zoom(0); e.preventDefault(); return false; }
  }
  if (e.ctrlKey && e.shiftKey && k === "tab") { cycle(-1); e.preventDefault(); return false; }
  return true;
}

async function zoom(d) {
  const { setCfg } = await import("./core.js");
  const cur = cfg("appearance", "font_size");
  await setCfg("appearance", "font_size", d === 0 ? 12 : Math.max(7, Math.min(32, cur + d)));
}
function cycle(d) {
  if (tabs.length < 2) return;
  const i = tabs.indexOf(active);
  activate(tabs[(i + d + tabs.length) % tabs.length]);
}

export function activate(t) {
  active = t;
  for (const x of tabs) x.el.classList.toggle("hidden", x !== t);
  document.getElementById("no-tabs").hidden = tabs.length > 0;
  renderTabs();
  if (t) { requestAnimationFrame(() => { fit(t); t.term.focus(); }); }
  for (const fn of hooks.change) fn(t);
}

export async function closeTab(t, force = false) {
  if (!force && t.alive) {
    let busy = [];
    try { busy = await rpc("term.busy", { id: t.id }); } catch (e) { /* closing anyway */ }
    if (busy.length) {
      const ok = await confirmBox("Đóng tab này?", `Đang chạy trong tab: ${[...new Set(busy)].slice(0, 6).join(", ")}. Đóng tab sẽ kết thúc các chương trình đó.`, "Đóng tab", true);
      if (!ok) { t.term.focus(); return; }
    }
  }
  rpc("term.close", { id: t.id }).catch(() => {});
  try { t.sock.close(); } catch (e) { /* already closed */ }
  t.term.dispose();
  t.el.remove();
  const i = tabs.indexOf(t);
  tabs.splice(i, 1);
  if (active === t) activate(tabs[Math.min(i, tabs.length - 1)] || null); else renderTabs();
}

async function reconnect(t) {
  const host_id = t.host_id;
  await closeTab(t, true);
  newTab({ host_id });
}

function noteExit(t, code) {
  if (t.exitNote) return;
  t.exitNote = true;
  t.alive = false;
  const extra = t.kind === "ssh" ? " Nhấn R để kết nối lại, Enter để đóng tab." : " Nhấn Enter để đóng tab.";
  t.term.write(`\r\n\x1b[2m[Phiên đã kết thúc${code ? ` (mã ${code})` : ""}.${extra}]\x1b[0m\r\n`);
  renderTabs();
}

export function renderTabs() {
  const ul = clear(document.getElementById("tab-list"));
  for (const t of tabs) {
    const sub = t.target ? t.target.label : (t.sub || "");
    const avatar = t.kind === "ssh" || t.target
      ? h("div", { class: "avatar", style: `background:${hostColor(t)}` }, "SSH")
      : h("div", { class: "avatar term" }, ">_");
    const li = h("li", { class: "side-item" + (t === active ? " active" : "") + (t.alive ? "" : " dead"), title: t.title,
      onclick: () => activate(t),
      onauxclick: (e) => { if (e.button === 1) closeTab(t); },
      oncontextmenu: (e) => { e.preventDefault(); menu(e.clientX, e.clientY, [
        { label: "Tab mới cùng loại", run: () => newTab(t.host_id ? { host_id: t.host_id } : {}) },
        { label: "Đóng tab", run: () => closeTab(t) },
        { label: "Đóng các tab khác", disabled: tabs.length < 2, run: async () => { for (const o of [...tabs]) if (o !== t) await closeTab(o); } },
      ]); } },
      avatar,
      h("div", { class: "txt" }, h("div", { class: "t1" }, t.title), sub ? h("div", { class: "t2" }, sub) : null),
      iconBtn("x", "Đóng tab", (e) => { e.stopPropagation(); closeTab(t); }, { class: "icon-btn x" }));
    ul.append(li);
  }
}
function hostColor(t) {
  const hosts = state.hostsById || {};
  const hst = hosts[t.host_id];
  return (hst && hst.color) || "var(--accent)";
}

export function shellMenu(anchor) {
  const r = anchor.getBoundingClientRect();
  menu(r.left, r.bottom + 2, state.info.shells.map((s) => ({ label: s.name, run: () => newTab({ shell: s.id }) })));
}

export async function initTerms() {
  on("term.exit", ({ id, code }) => { const t = tabs.find((x) => x.id === id); if (t) noteExit(t, code); });
  on("term.ssh", ({ id, target }) => {
    const t = tabs.find((x) => x.id === id);
    if (!t) return;
    t.target = target;
    renderTabs();
    if (t === active) for (const fn of hooks.change) fn(t);
  });
  on("config", () => applyTermSettings());
  window.addEventListener("resize", () => active && fit(active));
  document.fonts && document.fonts.ready.then(() => active && fit(active));
  const existing = await rpc("term.list");
  for (const info of existing) attach(info, false);
  if (!tabs.length) await newTab();
  else activate(tabs[0]);
}
