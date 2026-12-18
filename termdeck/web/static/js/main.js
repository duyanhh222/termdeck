import { state, connect, rpc, on, h, icon, clear, fmtSize, cfg, setCfg, fail } from "./core.js";
import { initTerms, newTab, shellMenu, activeTab, onActiveChange, tabs } from "./terms.js";
import { initMonitor, setMonitorVisible } from "./monitor.js";
import { initDisk, showDisk } from "./disk.js";
import { initCleaner } from "./cleaner.js";
import { initHosts } from "./hosts.js";
import { initFiles, setFilesVisible, initAsks } from "./files.js";
import { applyTheme, openSettings } from "./settings.js";

let panel = localStorage.getItem("td.panel") || "monitor";
let panelOpen = localStorage.getItem("td.panelOpen") !== "0";

function showPanel(name) {
  panel = name;
  localStorage.setItem("td.panel", name);
  for (const b of document.querySelectorAll("#panel-nav button")) b.setAttribute("aria-selected", String(b.dataset.panel === name));
  for (const p of ["monitor", "disk", "cleaner", "files"]) document.getElementById("p-" + p).hidden = p !== name;
  setMonitorVisible(panelOpen && name === "monitor");
  setFilesVisible(panelOpen && name === "files");
  if (panelOpen && name === "disk") showDisk();
}
function setPanelOpen(v) {
  panelOpen = v;
  localStorage.setItem("td.panelOpen", v ? "1" : "0");
  document.getElementById("app").classList.toggle("no-panel", !v);
  showPanel(panel);
}

function initLayout() {
  document.getElementById("new-tab").append(icon("plus"));
  document.getElementById("new-tab-menu").append(icon("down"));
  document.getElementById("toggle-panel").append(icon("panel"));
  document.getElementById("host-add").append(icon("plus"));
  document.getElementById("open-settings").append(icon("gear"), "Cài đặt");
  document.getElementById("new-tab").onclick = () => newTab();
  document.getElementById("empty-new").onclick = () => newTab();
  document.getElementById("new-tab-menu").onclick = (e) => shellMenu(e.currentTarget);
  document.getElementById("open-settings").onclick = openSettings;
  document.getElementById("toggle-panel").onclick = () => setPanelOpen(!panelOpen);
  for (const b of document.querySelectorAll("#panel-nav button")) b.onclick = () => showPanel(b.dataset.panel);

  const gutter = document.getElementById("gutter");
  const saved = parseInt(localStorage.getItem("td.panelW") || "", 10);
  if (saved) document.documentElement.style.setProperty("--panel-w", saved + "px");
  gutter.addEventListener("mousedown", (e) => {
    e.preventDefault();
    gutter.classList.add("drag");
    const move = (ev) => {
      const w = Math.max(300, Math.min(innerWidth - 520, innerWidth - ev.clientX));
      document.documentElement.style.setProperty("--panel-w", w + "px");
      localStorage.setItem("td.panelW", String(w));
    };
    const up = () => { gutter.classList.remove("drag"); removeEventListener("mousemove", move); removeEventListener("mouseup", up); };
    addEventListener("mousemove", move);
    addEventListener("mouseup", up);
  });

  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "t" && !e.target.closest(".xterm")) { e.preventDefault(); newTab(); }
    if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "b" && !e.target.closest(".xterm")) { e.preventDefault(); setPanelOpen(!panelOpen); }
    if (e.ctrlKey && e.key === "," ) { e.preventDefault(); openSettings(); }
  });
}

function initStatus() {
  const el = document.getElementById("status");
  const cpu = h("span"), mem = h("span"), disk = h("span"), xfer = h("span", { id: "st-xfer", class: "lnk", onclick: () => { setPanelOpen(true); showPanel("files"); } });
  el.append(cpu, mem, disk, h("span", { class: "sp" }), xfer, h("span", {}, `TermDeck ${state.info.version}`));
  on("stats", (s) => {
    clear(cpu).append("CPU ", h("b", {}, `${s.cpu.toFixed(0)}%`));
    clear(mem).append("RAM ", h("b", {}, `${fmtSize(s.mem_used)} / ${fmtSize(s.mem_total)}`));
    clear(disk).append(`Ổ ${s.disk_path} còn `, h("b", {}, fmtSize(s.disk_total - s.disk_used)));
  });
}

async function main() {
  try { await connect(); } catch (e) { document.body.textContent = e.message; return; }
  state.info = await rpc("app.info");
  state.config = state.info.config;
  document.documentElement.dataset.platform = state.info.platform;
  applyTheme();
  on("config", (c) => { state.config = c; applyTheme(); });
  on("disconnected", () => {
    const back = h("div", { class: "backdrop" }, h("div", { class: "modal" }, h("h2", {}, "TermDeck đã dừng"),
      h("div", { class: "body" }, h("p", {}, "Mất kết nối tới phần nền của TermDeck. Hãy mở lại ứng dụng."))));
    back.style.position = "fixed"; back.style.inset = "0"; back.style.zIndex = "99";
    document.getElementById("modal-root").append(back);
  });
  initLayout();
  initStatus();
  initAsks();
  initMonitor(document.getElementById("p-monitor"));
  initDisk(document.getElementById("p-disk"));
  initCleaner(document.getElementById("p-cleaner"));
  initFiles(document.getElementById("p-files"));
  await initHosts();
  let lastTargetKey = null;
  onActiveChange((t) => {
    const key = t && t.target ? t.target.key : null;
    if (key && key !== lastTargetKey && cfg("ssh", "auto_open_files")) { setPanelOpen(true); showPanel("files"); }
    lastTargetKey = key;
  });
  setPanelOpen(panelOpen);
  await initTerms();
  window.termdeck = { tabs, activeTab, rpc, state };       // for tests and debugging
  document.documentElement.dataset.ready = "1";
}
main().catch((e) => { console.error(e); fail(e); });
