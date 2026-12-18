// Ổ đĩa: partitions, folder tree by size, largest files, file types, move to recycle bin.
import { state, rpc, on, h, icon, iconBtn, menu, clear, toast, fail, confirmBox, fmtSize, Selection, pickLocal } from "./core.js";
import { newTab } from "./terms.js";

let partsEl, pathInput, bodyEl, footEl, statusEl, trashBtn, scanBtn;
let scan = null;                 // last scan payload
let view = "tree";
let scanning = false;
const expanded = new Map();      // path -> children (loaded)
let sel;
const COLS = "grid-template-columns:minmax(0,1fr) 120px";

export function initDisk(el) {
  partsEl = h("div", { class: "cards" });
  pathInput = h("input", { class: "input mono", spellcheck: false, "aria-label": "Thư mục cần quét", value: state.info.home,
    onkeydown: (e) => { if (e.key === "Enter") start(pathInput.value); } });
  scanBtn = h("button", { class: "btn primary", onclick: () => (scanning ? rpc("disk.cancel") : start(pathInput.value)) }, "Quét");
  const seg = h("div", { class: "seg", role: "tablist" });
  for (const [id, label] of [["tree", "Thư mục"], ["largest", "File lớn nhất"], ["types", "Loại file"]]) {
    seg.append(h("button", { class: id === view ? "on" : "", role: "tab", onclick: (e) => {
      view = id; seg.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b === e.target)); sel.set([]); render(); } }, label));
  }
  bodyEl = h("div", { class: "scroll", role: "listbox", "aria-multiselectable": "true", "aria-label": "Kết quả quét" });
  sel = new Selection(bodyEl, updateActions);
  bodyEl.addEventListener("contextmenu", (e) => { e.preventDefault(); if (sel.keys.size) ctxMenu(e); });
  bodyEl.addEventListener("keydown", (e) => { if (e.key === "Delete" && sel.keys.size) trash(); });
  statusEl = h("span", { class: "muted grow ellipsis", style: "font-size:12px" });
  trashBtn = h("button", { class: "btn small", disabled: true, onclick: () => trash() }, icon("trash"), "Thùng rác");
  footEl = h("div", { class: "foot" }, statusEl, trashBtn);
  el.append(partsEl,
    h("div", { class: "toolbar" }, pathInput,
      iconBtn("folder", "Chọn thư mục…", async () => { const p = await pickLocal({ title: "Chọn thư mục để quét", mode: "dir", start: pathInput.value, ok: "Quét thư mục này" }); if (p) start(p); }),
      iconBtn("home", "Thư mục Home", () => start(state.info.home)), scanBtn),
    h("div", { class: "toolbar", style: "padding-top:0" }, seg), bodyEl, footEl);
  on("disk.progress", (d) => { scan = d; scanning = true; expanded.clear(); render(); });
  on("disk.done", (d) => { scan = d; scanning = false; expanded.clear(); render(); });
  loadParts();
  render();
}

export function showDisk() { loadParts(); }

async function loadParts() {
  let parts = [];
  try { parts = await rpc("disk.partitions"); } catch (e) { return; }
  clear(partsEl);
  for (const p of parts) {
    partsEl.append(h("div", { class: "card click", title: `Quét ${p.mount}`, tabIndex: 0, role: "button",
      onclick: () => start(p.mount), onkeydown: (e) => { if (e.key === "Enter") start(p.mount); } },
      h("div", { class: "k ellipsis" }, `${p.mount}  ·  ${p.fstype}`),
      h("div", { class: "v" }, `còn ${fmtSize(p.total - p.used)}`),
      h("div", { class: "bar" + (p.percent > 90 ? " bad" : p.percent > 75 ? " warn" : "") }, h("i", { style: `width:${p.percent.toFixed(1)}%` })),
      h("div", { class: "k", style: "margin-top:4px" }, `${fmtSize(p.used)} / ${fmtSize(p.total)}`)));
  }
}

async function start(path) {
  path = (path || "").trim() || state.info.home;
  try {
    const r = await rpc("disk.scan", { path });
    pathInput.value = r.path;
    scan = null; scanning = true; expanded.clear(); sel.set([]);
    render();
  } catch (e) { fail(e); }
}

function row(n, depth, total) {
  const pct = total ? n.size / total * 100 : 0;
  const isOpen = expanded.has(n.path);
  const tw = n.expandable ? h("span", { class: "tw" + (isOpen ? " open" : ""), onclick: (e) => { e.stopPropagation(); toggle(n); } }, icon("right")) : h("span", { class: "tw" });
  return h("div", { class: "trow", style: COLS, role: "option", dataset: n.other ? {} : { key: n.path }, title: n.other ? "" : n.path,
    ondblclick: () => { if (n.expandable) toggle(n); } },
    h("div", { class: "name", style: `padding-left:${depth * 16}px` }, tw, n.other ? null : icon(n.dir ? "folder" : "file"),
      h("span", { class: "ellipsis" + (n.other ? " muted" : "") }, n.name), n.unreadable ? h("span", { class: "chip" }, "không đọc được") : null),
    h("div", { class: "sizebar" }, h("i", { style: `width:${Math.min(100, pct).toFixed(1)}%` }), h("span", {}, fmtSize(n.size))));
}

async function toggle(n) {
  if (expanded.has(n.path)) expanded.delete(n.path);
  else {
    try { expanded.set(n.path, await rpc("disk.children", { path: n.path })); } catch (e) { fail(e); return; }
  }
  render();
}

function addTree(frag, nodes, depth, total) {
  for (const n of nodes) {
    frag.append(row(n, depth, total));
    const kids = expanded.get(n.path);
    if (kids) addTree(frag, kids, depth + 1, n.size);
  }
}

function render() {
  scanBtn.textContent = scanning ? "Dừng" : "Quét";
  scanBtn.classList.toggle("primary", !scanning);
  const top = bodyEl.scrollTop;
  const frag = document.createDocumentFragment();
  if (!scan) {
    frag.append(h("div", { class: "empty", style: "position:static;height:100%" },
      scanning ? h("div", { class: "row" }, h("span", { class: "spinner" }), "Đang quét…")
        : h("div", {}, h("div", { class: "empty-title" }, "Xem thư mục nào đang chiếm chỗ"), h("div", { class: "empty-text" }, "Bấm vào một ổ đĩa ở trên, hoặc nhập thư mục rồi bấm Quét."))));
    statusEl.textContent = "";
  } else {
    if (view === "tree") addTree(frag, scan.children, 0, scan.root.size);
    else if (view === "largest") {
      const max = scan.largest.length ? scan.largest[0].size : 0;
      for (const f of scan.largest) {
        const name = f.path.split(state.info.sep).pop();
        frag.append(h("div", { class: "trow", style: COLS, role: "option", dataset: { key: f.path }, title: f.path },
          h("div", { class: "name" }, icon("file"), h("div", { class: "ellipsis" }, h("span", {}, name), h("span", { class: "sub" }, "  " + f.path.slice(0, f.path.length - name.length)))),
          h("div", { class: "sizebar" }, h("i", { style: `width:${max ? (f.size / max * 100).toFixed(1) : 0}%` }), h("span", {}, fmtSize(f.size)))));
      }
    } else {
      const max = scan.types.length ? scan.types[0][1] : 0;
      for (const [type, bytes, count] of scan.types) {
        frag.append(h("div", { class: "trow", style: COLS },
          h("div", { class: "name" }, h("span", {}, type), h("span", { class: "sub" }, `  ${count.toLocaleString("vi")} file`)),
          h("div", { class: "sizebar" }, h("i", { style: `width:${max ? (bytes / max * 100).toFixed(1) : 0}%` }), h("span", {}, fmtSize(bytes)))));
      }
    }
    const bits = [`${fmtSize(scan.root.size)} trong ${scan.root.path}`, `${scan.entries.toLocaleString("vi")} mục`];
    if (scanning) bits.unshift("Đang quét…");
    else if (scan.cancelled) bits.unshift("Đã dừng, kết quả chưa đủ");
    if (scan.unreadable) bits.push(`${scan.unreadable} thư mục không đọc được`);
    statusEl.textContent = bits.join(" · ");
    statusEl.title = statusEl.textContent;
  }
  clear(bodyEl).append(frag);
  bodyEl.scrollTop = top;
  sel.retain();
  updateActions();
}

function updateActions() {
  const n = sel ? sel.keys.size : 0;
  trashBtn.disabled = n === 0 || scanning;
  trashBtn.lastChild.textContent = n > 1 ? `Thùng rác (${n})` : "Thùng rác";
  trashBtn.title = n ? `Chuyển ${n} mục vào thùng rác` : "Chọn mục cần xoá";
}

function ctxMenu(e) {
  const paths = [...sel.keys];
  const one = paths.length === 1 ? paths[0] : null;
  menu(e.clientX, e.clientY, [
    { label: "Mở vị trí trong trình quản lý file", disabled: !one, run: () => rpc("disk.reveal", { path: one }).catch(fail) },
    { label: "Mở terminal ở đây", disabled: !one, run: () => newTab({ cwd: dirOf(one) }) },
    { label: paths.length > 1 ? `Sao chép ${paths.length} đường dẫn` : "Sao chép đường dẫn", run: () => navigator.clipboard.writeText(paths.join("\n")) },
    "-",
    { label: paths.length > 1 ? `Chuyển ${paths.length} mục vào thùng rác` : "Chuyển vào thùng rác", danger: true, disabled: scanning, run: () => trash() },
  ]);
}
function dirOf(path) {
  const node = findNode(path);
  if (node && node.dir) return path;
  const sep = state.info.sep;
  return path.slice(0, path.lastIndexOf(sep)) || sep;
}
function findNode(path) {
  const pools = [scan ? scan.children : [], ...expanded.values()];
  for (const pool of pools) for (const n of pool) if (n.path === path) return n;
  return null;
}

async function trash() {
  const paths = [...sel.keys];
  if (!paths.length) return;
  const names = paths.slice(0, 8).map((p) => "• " + p.split(state.info.sep).pop());
  if (paths.length > 8) names.push(`… và ${paths.length - 8} mục khác`);
  let size = 0;
  for (const p of paths) { const n = findNode(p) || (scan.largest.find((f) => f.path === p)); if (n) size += n.size; }
  const ok = await confirmBox(paths.length > 1 ? `Chuyển ${paths.length} mục vào thùng rác?` : "Chuyển vào thùng rác?",
    `${names.join("\n")}\n\nTổng khoảng ${fmtSize(size)}. Có thể khôi phục từ thùng rác.`, "Chuyển vào thùng rác", true);
  if (!ok) return;
  try {
    const r = await rpc("disk.trash", { paths });
    if (r.scan) { scan = { ...r.scan, cancelled: scan.cancelled }; }
    for (const p of r.removed) for (const [k, kids] of expanded) expanded.set(k, kids.filter((n) => n.path !== p));
    // sizes of open ancestors changed: reload what is open
    for (const k of [...expanded.keys()]) { try { expanded.set(k, await rpc("disk.children", { path: k })); } catch (e) { expanded.delete(k); } }
    sel.set([]);
    render();
    loadParts();
    if (r.removed.length) toast(`Đã chuyển ${r.removed.length} mục vào thùng rác (${fmtSize(r.freed)}).`);
    for (const [p, why] of r.failed) toast(`${p}: ${why}`, { error: true });
  } catch (e) { fail(e); }
}
