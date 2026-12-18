// Cài đặt: theme, font, shell, monitor, SSH.
import { state, rpc, h, modal, fail, cfg, setCfg, pickLocal, iconBtn } from "./core.js";

function lum(hex) {
  const n = parseInt(hex.slice(1), 16);
  return (0.2126 * (n >> 16 & 255) + 0.7152 * (n >> 8 & 255) + 0.0722 * (n & 255)) / 255;
}

export function applyTheme() {
  const id = cfg("appearance", "theme");
  const t = state.info.themes.find((x) => x.id === id) || state.info.themes[0];
  const accent = cfg("appearance", "accent") || t.accent;
  const s = document.documentElement.style;
  for (const k of ["window", "sidebar", "view", "card", "fg", "dim"]) s.setProperty("--" + k, t[k]);
  s.setProperty("--accent", accent);
  s.setProperty("--accent-fg", lum(accent) > 0.6 ? "#000" : "#fff");
  s.setProperty("--term-bg", t.term_bg);
  document.documentElement.style.colorScheme = t.dark === false ? "light" : "dark";
}

export function openSettings() {
  const set = (section, key, value) => setCfg(section, key, value).catch(fail);
  const field = (label, control, hint) => h("div", { class: "field" }, h("label", {}, label), control, hint ? h("div", { class: "hint" }, hint) : null);
  const check = (section, key, label) => h("label", { class: "row" },
    h("input", { type: "checkbox", checked: !!cfg(section, key), onchange: (e) => set(section, key, e.target.checked) }), label);
  const num = (section, key, min, max, step = 1) => h("input", { class: "input", type: "number", min, max, step, value: cfg(section, key), style: "width:110px",
    onchange: (e) => { const v = Number(e.target.value); if (v >= min && v <= max) set(section, key, v); else e.target.value = cfg(section, key); } });
  const text = (section, key, placeholder) => h("input", { class: "input", value: cfg(section, key), placeholder, spellcheck: false,
    onchange: (e) => set(section, key, e.target.value.trim()) });

  const sw = h("div", { class: "swatches" });
  const paintThemes = () => {
    sw.replaceChildren(...state.info.themes.map((t) => h("button", { class: "swatch" + (t.id === cfg("appearance", "theme") ? " on" : ""), title: t.name, "aria-pressed": String(t.id === cfg("appearance", "theme")),
      onclick: async () => { await set("appearance", "theme", t.id); paintThemes(); } },
      h("div", { class: "pv", style: `background:${t.term_bg}` }, [1, 2, 3, 4, 5, 6].map((i) => h("i", { style: `background:${t.palette[i]}` }))),
      h("div", { class: "nm", style: `background:${t.sidebar};color:${t.fg}` }, t.name))));
  };
  paintThemes();
  const acc = h("div", { class: "row", style: "flex-wrap:wrap" });
  const paintAcc = () => {
    acc.replaceChildren(...state.info.accents.map(([color, name]) => h("button", { class: "color-dot" + (cfg("appearance", "accent") === color ? " on" : ""), title: name, "aria-label": name,
      style: `background:${color || "conic-gradient(#e62d42,#e5a50a,#3a944a,#3584e4,#9141ac,#e62d42)"}`,
      onclick: async () => { await set("appearance", "accent", color); paintAcc(); } })));
  };
  paintAcc();
  const shell = h("select", { class: "input", onchange: (e) => set("terminal", "shell", e.target.value) },
    h("option", { value: "" }, "Mặc định"), state.info.shells.map((s) => h("option", { value: s.id }, s.name)));
  shell.value = state.info.shells.some((s) => s.id === cfg("terminal", "shell")) ? cfg("terminal", "shell") : "";
  const dl = text("ssh", "download_dir", "(mặc định: thư mục Downloads)");
  const click = h("select", { class: "input", onchange: (e) => set("ssh", "click_connected", e.target.value) },
    h("option", { value: "switch" }, "Chuyển tới tab đang mở"), h("option", { value: "new" }, "Mở tab mới"));
  click.value = cfg("ssh", "click_connected");

  const body = h("div", {},
    h("div", { class: "field-title" }, "Giao diện"),
    field("Theme", sw), field("Màu nhấn", acc),
    field("Cỡ chữ terminal", num("appearance", "font_size", 7, 32), "Ctrl + / Ctrl − cũng đổi được."),
    field("Font terminal", text("appearance", "font", "(mặc định: Cascadia Mono / Consolas)")),
    h("div", { class: "field-title" }, "Terminal"),
    field("Shell mặc định", shell),
    field("Số dòng lưu lại", num("terminal", "scrollback", 500, 200000, 500)),
    field("", check("terminal", "copy_on_select", "Bôi đen là sao chép")),
    h("div", { class: "field-title" }, "Tiến trình"),
    field("Chu kỳ cập nhật (giây)", num("monitor", "interval", 1, 30)),
    field("", check("monitor", "cpu_per_core", "CPU tính theo một nhân (100% = một nhân)")),
    h("div", { class: "field-title" }, "SSH và file"),
    field("Thư mục tải về", h("div", { class: "row" }, dl, iconBtn("folder", "Chọn thư mục…", async () => {
      const p = await pickLocal({ title: "Thư mục tải về", mode: "dir", start: cfg("ssh", "download_dir") || "", ok: "Chọn thư mục này" });
      if (p) { dl.value = p; set("ssh", "download_dir", p); } }))),
    field("Số file truyền cùng lúc", num("ssh", "parallel", 1, 8)),
    field("Bấm máy đang kết nối", click),
    field("", check("ssh", "auto_open_files", "Tự mở bảng File khi tab vào phiên SSH")),
    field("", check("ssh", "capture_typed_hosts", "Ghi nhận máy chủ khi gõ lệnh ssh bằng tay")),
    h("p", { style: "margin-top:14px" }, `TermDeck ${state.info.version} · ${state.info.user}@${state.info.host}`));
  modal({ title: "Cài đặt", wide: true, body, actions: [{ label: "Xong", kind: "primary" }] });
}
