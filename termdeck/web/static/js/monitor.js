// Tiến trình: programs grouped by name, CPU/RAM, end process (with admin prompt when needed).
import { state, rpc, on, h, icon, menu, clear, toast, fail, confirmBox, fmtSize, cfg } from "./core.js";

let root, listEl, cardsEl, countEl;
let groups = [];
let sortBy = "mem";
let filter = "";
let onlyMine = false;
const open = new Set();
let visible = false;
let hold = 0;              // don't re-render under the user's pointer while a menu is open

export function initMonitor(el) {
  root = el;
  cardsEl = h("div", { class: "cards" });
  const search = h("input", { class: "input", type: "search", placeholder: "Lọc theo tên, PID, dòng lệnh…", "aria-label": "Lọc tiến trình",
    oninput: () => { filter = search.value.trim().toLowerCase(); render(); } });
  const mine = h("label", { class: "row muted", style: "font-size:12px;white-space:nowrap" },
    h("input", { type: "checkbox", onchange: (e) => { onlyMine = e.target.checked; render(); } }), "Chỉ của tôi");
  countEl = h("span", { class: "muted", style: "font-size:12px" });
  listEl = h("div", { class: "scroll", role: "tree", "aria-label": "Tiến trình" });
  root.append(cardsEl, h("div", { class: "toolbar" }, search, mine), head(), listEl, h("div", { class: "foot" }, countEl));
  on("mon.sample", (d) => { groups = d.groups; stats(d.stats); if (Date.now() > hold) render(); countEl.textContent = `${d.count} tiến trình · ${d.groups.length} chương trình`; });
}

export function setMonitorVisible(v) {
  if (v === visible) return;
  visible = v;
  rpc("mon.watch", { on: v }).catch(() => {});
  if (v && !groups.length) clear(listEl).append(h("div", { class: "note row" }, h("span", { class: "spinner" }), "Đang đọc danh sách tiến trình…"));
}

const COLS = "grid-template-columns:minmax(0,1fr) 64px 84px 30px";
function head() {
  const mk = (key, label) => h("div", { class: "num sort" + (sortBy === key ? " on" : ""), dataset: { sort: key },
    onclick: () => { sortBy = key; document.querySelectorAll("#p-monitor .sort").forEach((x) => x.classList.toggle("on", x.dataset.sort === key)); render(); } }, label);
  return h("div", { class: "thead", style: COLS }, h("div", {}, "Chương trình"), mk("cpu", "CPU"), mk("mem", "RAM"), h("div", {}));
}

function stats(s) {
  const memPct = s.mem_total ? s.mem_used / s.mem_total * 100 : 0;
  const diskPct = s.disk_total ? s.disk_used / s.disk_total * 100 : 0;
  const card = (k, v, pct) => h("div", { class: "card" }, h("div", { class: "k" }, k), h("div", { class: "v" }, v),
    h("div", { class: "bar" + (pct > 90 ? " bad" : pct > 75 ? " warn" : "") }, h("i", { style: `width:${Math.min(100, pct).toFixed(1)}%` })));
  clear(cardsEl).append(
    card(`CPU (${s.ncpu} nhân)`, `${s.cpu.toFixed(0)}%`, s.cpu),
    card("RAM", `${fmtSize(s.mem_used)} / ${fmtSize(s.mem_total)}`, memPct),
    card(`Ổ ${s.disk_path}`, `còn ${fmtSize(s.disk_total - s.disk_used)}`, diskPct));
}

function match(p, g) {
  if (onlyMine && !p.mine) return false;
  if (!filter) return true;
  return g.name.toLowerCase().includes(filter) || String(p.pid) === filter || p.cmd.toLowerCase().includes(filter);
}

function heat(cpu) { return cpu >= 80 ? " hotter" : cpu >= 30 ? " hot" : ""; }

function render() {
  if (!visible) return;
  const top = listEl.scrollTop;
  const frag = document.createDocumentFragment();
  const shown = [];
  for (const g of groups) {
    const procs = g.procs.filter((p) => match(p, g));
    if (!procs.length) continue;
    shown.push({ g, procs, cpu: procs.reduce((a, p) => a + p.cpu, 0), mem: procs.reduce((a, p) => a + p.mem, 0) });
  }
  shown.sort((a, b) => b[sortBy] - a[sortBy]);
  for (const { g, procs, cpu, mem } of shown) {
    const many = procs.length > 1;
    const isOpen = open.has(g.key);
    const killable = procs.filter((p) => !p.protected);
    const tw = many ? h("span", { class: "tw" + (isOpen ? " open" : ""), onclick: () => { isOpen ? open.delete(g.key) : open.add(g.key); render(); } }, icon("right")) : h("span", { class: "tw" });
    const row = h("div", { class: "trow", style: COLS, role: "treeitem", "aria-expanded": many ? String(isOpen) : null,
      ondblclick: () => { if (many) { isOpen ? open.delete(g.key) : open.add(g.key); render(); } },
      oncontextmenu: (e) => { e.preventDefault(); groupMenu(e, g, procs); } },
      h("div", { class: "name" }, tw, h("div", { class: "ellipsis" },
        h("span", {}, g.name), many ? h("span", { class: "sub" }, `  ×${procs.length}`) : h("span", { class: "sub" }, `  ${procs[0].pid}`),
        procs.every((p) => !p.mine) ? h("span", { class: "sub" }, `  ${procs[0].user || "hệ thống"}`) : null)),
      h("div", { class: "num" + heat(cpu) }, cpu >= 0.05 ? cpu.toFixed(1) + "%" : "–"),
      h("div", { class: "num" }, fmtSize(mem)),
      killable.length ? h("button", { class: "icon-btn", title: many ? `Kết thúc ${killable.length} tiến trình của ${g.name}` : `Kết thúc ${g.name}`,
        "aria-label": `Kết thúc ${g.name}`, onclick: () => end(killable, g.name) }, icon("x")) : h("div", {}));
    frag.append(row);
    if (many && isOpen) {
      for (const p of procs) {
        frag.append(h("div", { class: "trow child", style: COLS, title: p.cmd || p.exe, role: "treeitem",
          oncontextmenu: (e) => { e.preventDefault(); procMenu(e, p); } },
          h("div", { class: "name", style: "padding-left:22px" }, h("div", { class: "ellipsis" },
            h("span", { class: "mono" }, String(p.pid)), h("span", { class: "sub" }, "  " + (p.cmd || p.name)))),
          h("div", { class: "num" + heat(p.cpu) }, p.cpu >= 0.05 ? p.cpu.toFixed(1) + "%" : "–"),
          h("div", { class: "num" }, fmtSize(p.mem)),
          p.protected ? h("div", {}) : h("button", { class: "icon-btn", title: `Kết thúc PID ${p.pid}`, "aria-label": `Kết thúc PID ${p.pid}`, onclick: () => end([p], `${p.name} (${p.pid})`) }, icon("x"))));
      }
    }
  }
  clear(listEl).append(frag);
  if (!shown.length) listEl.append(h("div", { class: "note" }, "Không có tiến trình nào khớp."));
  listEl.scrollTop = top;
}

function holdRender() { hold = Date.now() + 4000; }

function procMenu(e, p) {
  holdRender();
  menu(e.clientX, e.clientY, [
    { hint: `${p.name} · PID ${p.pid} · ${p.user || "hệ thống"}` },
    p.protected ? { hint: "Tiến trình hệ thống, được bảo vệ." } : { label: p.mine ? "Kết thúc" : "Kết thúc (cần quyền admin)", danger: true, run: () => end([p], `${p.name} (${p.pid})`) },
    !p.protected && state.info.platform !== "windows" ? { label: "Buộc kết thúc (SIGKILL)", danger: true, run: () => end([p], `${p.name} (${p.pid})`, true) } : null,
    "-",
    { label: "Sao chép PID", run: () => navigator.clipboard.writeText(String(p.pid)) },
    { label: "Sao chép dòng lệnh", disabled: !p.cmd, run: () => navigator.clipboard.writeText(p.cmd) },
    { label: "Mở thư mục chứa chương trình", disabled: !p.exe, run: () => rpc("disk.reveal", { path: p.exe }).catch(fail) },
  ]);
}
function groupMenu(e, g, procs) {
  if (procs.length === 1) return procMenu(e, procs[0]);
  holdRender();
  const killable = procs.filter((p) => !p.protected);
  menu(e.clientX, e.clientY, [
    { hint: `${g.name} · ${procs.length} tiến trình` },
    killable.length ? { label: `Kết thúc cả ${killable.length} tiến trình`, danger: true, run: () => end(killable, g.name) } : { hint: "Chương trình hệ thống, được bảo vệ." },
    { label: open.has(g.key) ? "Thu gọn" : "Xem từng tiến trình", run: () => { open.has(g.key) ? open.delete(g.key) : open.add(g.key); hold = 0; render(); } },
  ]);
}

async function end(procs, label, force = false) {
  const others = procs.filter((p) => !p.mine);
  if (procs.length > 1 || others.length) {
    const who = others.length ? ` ${others.length === procs.length ? "Chúng" : "Một số"} thuộc tài khoản ${[...new Set(others.map((p) => p.user || "hệ thống"))].join(", ")}; sẽ cần quyền admin.` : "";
    const ok = await confirmBox(`Kết thúc ${label}?`, `${procs.length} tiến trình sẽ bị dừng ngay, dữ liệu chưa lưu trong đó sẽ mất.${who}`, "Kết thúc", true);
    if (!ok) return;
  }
  hold = 0;
  try {
    const r = await rpc("mon.end", { procs: procs.map((p) => ({ pid: p.pid, started: p.started })), force });
    let done = r.done.length;
    if (r.need_admin.length) {
      toast(state.info.platform === "windows" ? "Cần quyền admin: hãy bấm Yes ở hộp thoại Windows." : "Cần quyền admin: hãy nhập mật khẩu ở hộp thoại.");
      const a = await rpc("mon.end_admin", { pids: r.need_admin, force });
      if (a.ok) done += r.need_admin.length;
      else toast(a.message || "Không kết thúc được bằng quyền admin.", { error: !a.cancelled });
    }
    for (const [pid, why] of r.failed) toast(`PID ${pid}: ${why}`, { error: true });
    if (done) toast(done === 1 ? `Đã kết thúc ${label}.` : `Đã kết thúc ${done} tiến trình.`);
  } catch (e) { fail(e); }
}
