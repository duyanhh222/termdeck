// File SSH: browse the machine the active tab is connected to, upload and download.
import { state, rpc, on, h, icon, iconBtn, menu, clear, toast, fail, confirmBox, promptBox, modal, fmtSize, fmtTime, Selection, pickLocal, cfg } from "./core.js";
import { activeTab, onActiveChange } from "./terms.js";

let root, headEl, crumbsEl, listEl, actionsEl, jobsEl, dlBtn, delBtn;
let sel;
let visible = false;
let target = null;                      // target of the active tab
const conns = new Map();                // key -> {cwd, home, entries, state: idle|loading|ready|error, error}
let jobs = [];
const COLS = "grid-template-columns:minmax(0,1fr) 76px 112px";

export function initFiles(el) {
  root = el;
  headEl = h("div", { class: "toolbar" });
  crumbsEl = h("div", { class: "crumbs" });
  listEl = h("div", { class: "scroll", role: "listbox", "aria-multiselectable": "true", "aria-label": "File trên máy chủ" });
  sel = new Selection(listEl, updateActions);
  listEl.addEventListener("contextmenu", (e) => { e.preventDefault(); ctxMenu(e); });
  listEl.addEventListener("keydown", (e) => {
    if (e.key === "Delete" && sel.keys.size) removeSel();
    if (e.key === "F5") { e.preventDefault(); refresh(); }
    if (e.key === "F2" && sel.keys.size === 1) rename([...sel.keys][0]);
    if (e.key === "Enter" && sel.keys.size === 1) openEntry(entry([...sel.keys][0]));
  });
  for (const ev of ["dragenter", "dragover"]) listEl.addEventListener(ev, (e) => { if (conn() && conn().state === "ready") { e.preventDefault(); listEl.classList.add("drop-on"); } });
  listEl.addEventListener("dragleave", () => listEl.classList.remove("drop-on"));
  listEl.addEventListener("drop", (e) => { e.preventDefault(); listEl.classList.remove("drop-on"); dropFiles(e.dataTransfer.files); });
  dlBtn = h("button", { class: "btn small", onclick: () => download() }, icon("download"), "Tải về");
  delBtn = iconBtn("trash", "Xoá trên máy chủ", () => removeSel());
  actionsEl = h("div", { class: "foot" },
    h("button", { class: "btn small primary", onclick: upload }, icon("upload"), "Tải lên"), dlBtn,
    h("span", { class: "grow" }), iconBtn("newfolder", "Thư mục mới", mkdir), delBtn);
  jobsEl = h("div", { class: "jobs" });
  root.append(headEl, h("div", { class: "thead", style: COLS }, h("div", {}, "Tên"), h("div", { class: "num" }, "Kích thước"), h("div", { class: "num" }, "Sửa lần cuối")), listEl, actionsEl, jobsEl);
  onActiveChange(() => follow());
  on("files.job", (j) => {
    const i = jobs.findIndex((x) => x.id === j.id);
    const before = i >= 0 ? jobs[i].state : null;
    if (i >= 0) jobs[i] = j; else jobs.push(j);
    renderJobs();
    if (j.state === "done" && before !== "done") {
      if (j.direction === "up") { const c = conn(); if (c && c.state === "ready") refresh(true); }
      else toast(`Đã tải về ${j.name}`, { action: { label: "Mở thư mục", run: () => rpc("disk.reveal", { path: j.local }).catch(fail) } });
    }
    if (j.state === "error" && before !== "error") toast(`${j.name}: ${j.error}`, { error: true });
  });
  on("files.jobs", (list) => { jobs = list; renderJobs(); });
  rpc("files.jobs").then((list) => { jobs = list; renderJobs(); }).catch(() => {});
  follow();
}

export function setFilesVisible(v) { visible = v; if (v) follow(); }
export function hasTarget() { return !!target; }

function conn() { return target ? conns.get(target.key) : null; }
function entry(path) { const c = conn(); return c ? c.entries.find((e) => e.path === path) : null; }

function follow() {
  const t = activeTab();
  const next = t && t.target ? t.target : null;
  const changed = (next && next.key) !== (target && target.key);
  target = next;
  if (changed && sel) sel.set([]);
  if (!visible) return;
  if (target && !conns.has(target.key)) open(target);
  else render();
}

async function open(tg) {
  const c = { cwd: "", home: "", entries: [], state: "loading", error: "" };
  conns.set(tg.key, c);
  render();
  try {
    const r = await rpc("files.connect", { key: tg.key });
    c.home = r.home;
    await list(tg.key, r.cwd);
  } catch (e) { c.state = "error"; c.error = e.message; render(); }
}

async function list(key, path, quiet = false) {
  const c = conns.get(key);
  if (!c) return;
  if (!quiet) { c.state = "loading"; if (target && target.key === key) render(); }
  try {
    const r = await rpc("files.list", { key, path });
    const same = c.cwd === r.path;
    c.cwd = r.path; c.entries = r.entries; c.state = "ready"; c.error = "";
    if (target && target.key === key) { if (!same) sel.set([]); render(); }
  } catch (e) {
    if (c.cwd && quiet) { fail(e); return; }
    if (c.cwd) { c.state = "ready"; fail(e); } else { c.state = "error"; c.error = e.message; }
    if (target && target.key === key) render();
  }
}
function go(path) { if (target) list(target.key, path); }
function refresh(quiet = false) { const c = conn(); if (c && target) list(target.key, c.cwd, quiet); }

function render() {
  if (!root) return;
  clear(headEl);
  const c = conn();
  const showList = !!(c && c.state !== "error" && (c.cwd || c.state === "ready"));
  root.querySelector(".thead").hidden = !showList;
  actionsEl.hidden = !showList;
  if (!target) {
    headEl.hidden = true;
    clear(listEl).append(h("div", { class: "empty", style: "position:static;height:100%" },
      h("div", { class: "empty-title" }, "Tab này chưa ở trong phiên SSH"),
      h("div", { class: "empty-text" }, "Bấm vào một máy chủ ở bên trái, hoặc gõ ssh user@host trong terminal. Bảng này sẽ tự hiện file của máy đó.")));
    return;
  }
  headEl.hidden = false;
  if (c && c.state === "error") {
    headEl.append(h("b", { class: "grow ellipsis" }, target.label));
    clear(listEl).append(h("div", { class: "empty", style: "position:static;height:100%" },
      h("div", { class: "empty-title" }, "Không mở được file của máy này"), h("div", { class: "empty-text" }, c.error),
      h("button", { class: "btn primary", onclick: () => open(target) }, "Thử lại")));
    return;
  }
  if (!c || !c.cwd) {
    headEl.append(h("b", { class: "grow ellipsis" }, target.label));
    clear(listEl).append(h("div", { class: "note row" }, h("span", { class: "spinner" }), `Đang kết nối tới ${target.label}…`));
    return;
  }
  clear(crumbsEl);
  crumbsEl.append(h("button", { onclick: () => go("/"), title: "/" }, "/"));
  let acc = "";
  for (const part of c.cwd.split("/").filter(Boolean)) {
    acc += "/" + part;
    const p = acc;
    crumbsEl.append(h("span", { class: "sep" }, "›"), h("button", { onclick: () => go(p), title: p }, part));
  }
  headEl.append(iconBtn("up", "Lên thư mục cha", () => go(c.cwd.replace(/\/[^/]*\/?$/, "") || "/"), { disabled: c.cwd === "/" }),
    iconBtn("home", "Thư mục home", () => go(c.home)), crumbsEl,
    c.state === "loading" ? h("span", { class: "spinner" }) : null,
    iconBtn("edit", "Nhập đường dẫn…", async () => { const p = await promptBox("Đi tới thư mục", `Đường dẫn trên ${target.label}`, c.cwd, { ok: "Đi" }); if (p) go(p); }),
    iconBtn("refresh", "Tải lại (F5)", () => refresh()));
  const top = listEl.scrollTop;
  const frag = document.createDocumentFragment();
  const hidden = c.entries.filter((e) => e.name.startsWith(".")).length;
  for (const e of c.entries) {
    if (e.name.startsWith(".") && !state.showHidden) continue;
    frag.append(h("div", { class: "trow", style: COLS, role: "option", dataset: { key: e.path }, title: `${e.path}\n${e.perms}`, ondblclick: () => openEntry(e) },
      h("div", { class: "name" }, icon(e.dir ? "folder" : "file"), h("span", { class: "ellipsis" }, e.name), e.link ? h("span", { class: "chip" }, "link") : null),
      h("div", { class: "num muted" }, e.dir ? "" : fmtSize(e.size)),
      h("div", { class: "num muted" }, fmtTime(e.mtime))));
  }
  clear(listEl).append(frag);
  if (!c.entries.length) listEl.append(h("div", { class: "note" }, "Thư mục trống. Kéo file vào đây hoặc bấm Tải lên."));
  else if (hidden && !state.showHidden) listEl.append(h("div", { class: "note" }, h("span", {}, `${hidden} mục ẩn. `), h("button", { class: "btn small flat", onclick: () => { state.showHidden = true; render(); } }, "Hiện")));
  listEl.scrollTop = top;
  sel.retain();
  updateActions();
}

function updateActions() {
  if (!dlBtn) return;
  const n = sel.keys.size;
  dlBtn.disabled = n === 0;
  dlBtn.lastChild.textContent = n > 1 ? `Tải về (${n})` : "Tải về";
  delBtn.disabled = n === 0;
}

function openEntry(e) {
  if (!e) return;
  if (e.dir) go(e.path);
  else download([e]);
}

function ctxMenu(e) {
  const c = conn();
  if (!c || c.state !== "ready") return;
  const picked = [...sel.keys].map(entry).filter(Boolean);
  const one = picked.length === 1 ? picked[0] : null;
  menu(e.clientX, e.clientY, [
    picked.length ? { label: picked.length > 1 ? `Tải về ${picked.length} mục` : "Tải về", run: () => download() } : null,
    picked.length ? { label: "Tải về vào thư mục khác…", run: () => download(null, true) } : null,
    one && one.dir ? { label: "Mở", run: () => go(one.path) } : null,
    one ? { label: "Đổi tên… (F2)", run: () => rename(one.path) } : null,
    picked.length ? { label: picked.length > 1 ? `Sao chép ${picked.length} đường dẫn` : "Sao chép đường dẫn", run: () => navigator.clipboard.writeText(picked.map((x) => x.path).join("\n")) } : null,
    picked.length ? "-" : null,
    { label: "Tải lên đây…", run: upload },
    { label: "Thư mục mới…", run: mkdir },
    { label: state.showHidden ? "Ẩn file ẩn" : "Hiện file ẩn", run: () => { state.showHidden = !state.showHidden; render(); } },
    { label: "Tải lại", run: () => refresh() },
    picked.length ? "-" : null,
    picked.length ? { label: picked.length > 1 ? `Xoá ${picked.length} mục` : "Xoá", danger: true, run: removeSel } : null,
  ]);
}

async function upload() {
  const c = conn();
  if (!c || c.state !== "ready") return;
  const local = await pickLocal({ title: `Tải lên ${target.label}:${c.cwd}`, ok: "Tải lên" });
  if (!local) return;
  try { await rpc("files.upload", { key: target.key, local, remote_dir: c.cwd }); toast(`Đang tải lên ${local.length} mục…`); } catch (e) { fail(e); }
}

async function download(entries, askDir = false) {
  const picked = entries || [...sel.keys].map(entry).filter(Boolean);
  if (!picked.length || !target) return;
  let local_dir = "";
  if (askDir) {
    local_dir = await pickLocal({ title: "Lưu vào thư mục", mode: "dir", start: cfg("ssh", "download_dir") || "", ok: "Lưu vào đây" });
    if (!local_dir) return;
  }
  try {
    const r = await rpc("files.download", { key: target.key, local_dir, items: picked.map((e) => ({ path: e.path, dir: e.dir, size: e.size, mtime: e.mtime })) });
    toast(`Đang tải ${picked.length} mục về ${r.local_dir}`);
  } catch (e) { fail(e); }
}

async function dropFiles(fileList) {
  const c = conn();
  if (!c || c.state !== "ready" || !fileList.length) return;
  const key = target.key, dir = c.cwd;
  let sent = 0;
  for (const f of fileList) {
    if (!f.size && !f.type) { toast(`${f.name}: kéo thả chỉ nhận file. Với thư mục hãy dùng nút Tải lên.`); continue; }
    try {
      const q = new URLSearchParams({ key, dir, name: f.name });
      const resp = await fetch(`/upload?${q}`, { method: "POST", body: f });
      if (!resp.ok) throw new Error(await resp.text());
      sent++;
    } catch (e) { toast(`${f.name}: ${e.message}`, { error: true }); }
  }
  if (sent) toast(`Đang tải lên ${sent} file…`);
}

async function mkdir() {
  const c = conn();
  if (!c || c.state !== "ready") return;
  const name = await promptBox("Thư mục mới", `Tạo trong ${c.cwd}`, "", { ok: "Tạo" });
  if (!name) return;
  if (name.includes("/")) { toast("Tên không được chứa dấu /."); return; }
  try { await rpc("files.mkdir", { key: target.key, path: c.cwd.replace(/\/$/, "") + "/" + name }); refresh(true); } catch (e) { fail(e); }
}

async function rename(path) {
  const e = entry(path);
  if (!e) return;
  const name = await promptBox("Đổi tên", e.path, e.name, { ok: "Đổi tên" });
  if (!name || name === e.name) return;
  if (name.includes("/")) { toast("Tên không được chứa dấu /."); return; }
  try { await rpc("files.rename", { key: target.key, src: e.path, dst: e.path.slice(0, e.path.length - e.name.length) + name }); refresh(true); } catch (err) { fail(err); }
}

async function removeSel() {
  const picked = [...sel.keys].map(entry).filter(Boolean);
  if (!picked.length) return;
  const names = picked.slice(0, 8).map((e) => "• " + e.name + (e.dir ? "/" : ""));
  if (picked.length > 8) names.push(`… và ${picked.length - 8} mục khác`);
  const ok = await confirmBox(picked.length > 1 ? `Xoá ${picked.length} mục trên ${target.label}?` : `Xoá trên ${target.label}?`,
    `${names.join("\n")}\n\nXoá trên máy chủ là xoá hẳn, không có thùng rác. Thư mục bị xoá cùng mọi thứ bên trong.`, "Xoá hẳn", true);
  if (!ok) return;
  try { await rpc("files.remove", { key: target.key, paths: picked.map((e) => e.path) }); toast(`Đã xoá ${picked.length} mục.`); }
  catch (e) { fail(e); }
  sel.set([]);
  refresh(true);
}

function renderJobs() {
  if (!jobsEl) return;
  clear(jobsEl);
  if (!jobs.length) return;
  const activeN = jobs.filter((j) => j.state === "queued" || j.state === "running").length;
  jobsEl.append(h("div", { class: "row", style: "padding:6px 10px 2px" },
    h("b", { class: "grow" }, activeN ? `Đang truyền ${activeN} mục` : "Truyền file"),
    h("button", { class: "btn small flat", disabled: activeN === jobs.length, onclick: async () => { jobs = await rpc("files.clear"); renderJobs(); } }, "Xoá danh sách")));
  const label = { queued: "Đang chờ", running: "", done: "Xong", error: "Lỗi", cancelled: "Đã huỷ", skipped: "Bỏ qua" };
  for (const j of [...jobs].reverse().slice(0, 50)) {
    const pct = Math.round((j.fraction || 0) * 100);
    const live = j.state === "queued" || j.state === "running";
    const right = j.state === "running" ? `${pct}% · ${fmtSize(j.speed)}/s` : label[j.state] || j.state;
    jobsEl.append(h("div", { class: "job", title: j.error || `${j.direction === "up" ? j.local + " → " + j.remote : j.remote + " → " + j.local}` },
      h("div", { class: "row" }, icon(j.direction === "up" ? "upload" : "download"),
        h("span", { class: "grow ellipsis" }, j.name + (j.is_dir ? ` (${j.files} file)` : "")),
        h("span", { class: "muted" + (j.state === "error" ? " note err" : ""), style: "font-size:12px;padding:0" }, right),
        live ? iconBtn("x", "Huỷ", () => rpc("files.cancel", { id: j.id }).catch(fail)) : null),
      live ? h("div", { class: "bar" }, h("i", { style: `width:${pct}%` })) : null,
      j.state === "error" ? h("div", { class: "sub note err", style: "padding:2px 0 0" }, j.error) : null));
  }
  const s = document.getElementById("st-xfer");
  if (s) s.textContent = activeN ? `⇅ ${activeN} đang truyền` : "";
}

// questions from the server while it works: password for a host, file conflicts
export function initAsks() {
  on("ask", async (q) => {
    let value = null;
    if (q.kind === "password") value = await promptBox("Cần mật khẩu", q.text, "", { password: true, ok: "Kết nối", sticky: true });
    else if (q.kind === "conflict") {
      const all = h("input", { type: "checkbox" });
      const d = await modal({ title: "File đã tồn tại", sticky: true,
        body: h("div", {}, h("p", {}, `${q.target}\n\nĐã có file tên ${q.name} ở nơi nhận.`), h("label", { class: "row" }, all, "Áp dụng cho các file còn lại")),
        actions: [{ label: "Huỷ tất cả", value: "cancel_all", left: true }, { label: "Bỏ qua", value: "skip" }, { label: "Giữ cả hai", value: "both" }, { label: "Ghi đè", kind: "danger", value: "overwrite" }] });
      value = { decision: d || "skip", apply_all: all.checked };
    }
    rpc("ask.reply", { id: q.id, value }).catch(() => {});
  });
}
