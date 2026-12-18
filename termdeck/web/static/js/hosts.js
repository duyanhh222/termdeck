// Máy chủ SSH: saved hosts, click to connect, editor, import from ~/.ssh/config.
import { state, rpc, on, h, iconBtn, menu, clear, toast, fail, confirmBox, modal, cfg, pickLocal } from "./core.js";
import { tabs, newTab, activate, renderTabs } from "./terms.js";

let listEl, searchEl;
let data = { groups: [], unsaved: [], candidates: [], keyring: false, names: [] };

export async function initHosts() {
  listEl = document.getElementById("host-list");
  searchEl = document.getElementById("host-search");
  searchEl.addEventListener("input", render);
  document.getElementById("host-add").addEventListener("click", () => edit(null));
  on("hosts.changed", load);
  await load();
}

async function load() {
  try { data = await rpc("hosts.list"); } catch (e) { fail(e); return; }
  state.hostsById = {};
  for (const g of data.groups) for (const x of g.hosts) state.hostsById[x.id] = x;
  render();
  renderTabs();
}

function connect(host, forceNew = false) {
  const openTab = tabs.find((t) => t.host_id === host.id && t.alive);
  if (openTab && !forceNew && cfg("ssh", "click_connected") === "switch") return activate(openTab);
  newTab({ host_id: host.id });
}

function render() {
  const q = searchEl.value.trim().toLowerCase();
  clear(listEl);
  let count = 0;
  for (const g of data.groups) {
    const hosts = g.hosts.filter((x) => !q || [x.label, x.address, x.user, x.group].join(" ").toLowerCase().includes(q));
    if (!hosts.length) continue;
    if (g.name) listEl.append(h("div", { class: "group-title" }, g.name));
    for (const x of hosts) {
      count++;
      const connected = tabs.some((t) => t.host_id === x.id && t.alive);
      listEl.append(h("div", { class: "side-item", title: `ssh ${x.target}`, tabIndex: 0, role: "button",
        onclick: () => connect(x), onkeydown: (e) => { if (e.key === "Enter") connect(x); },
        oncontextmenu: (e) => { e.preventDefault(); menu(e.clientX, e.clientY, [
          { label: "Kết nối", run: () => connect(x) },
          { label: "Kết nối trong tab mới", run: () => connect(x, true) },
          { label: "Sao chép lệnh ssh", run: () => navigator.clipboard.writeText(`ssh ${x.port !== 22 ? `-p ${x.port} ` : ""}${x.user ? x.user + "@" : ""}${x.address}`) },
          "-",
          { label: "Sửa…", run: () => edit(x) },
          { label: "Xoá", danger: true, run: () => remove(x) },
        ]); } },
        h("div", { class: "avatar", style: `background:${x.color || "var(--dim)"}` }, x.initials),
        h("div", { class: "txt" }, h("div", { class: "t1" }, x.label), h("div", { class: "t2" }, x.target)),
        connected ? h("span", { class: "dot", title: "Đang kết nối" }) : null));
    }
  }
  if (data.unsaved.length && !q) {
    listEl.append(h("div", { class: "group-title" }, "Vừa kết nối, chưa lưu"));
    for (const u of data.unsaved) {
      listEl.append(h("div", { class: "side-item", title: u.key },
        h("div", { class: "avatar" }, "?"),
        h("div", { class: "txt" }, h("div", { class: "t1" }, u.alias || u.hostname), h("div", { class: "t2" }, `${u.user}@${u.hostname}${u.port !== 22 ? ":" + u.port : ""}`)),
        iconBtn("plus", "Lưu máy chủ này", () => rpc("hosts.unsaved", { key: u.key, action: "save" }).catch(fail)),
        iconBtn("x", "Bỏ qua", () => rpc("hosts.unsaved", { key: u.key, action: "dismiss" }).catch(fail))));
    }
  }
  if (!count && !data.unsaved.length) {
    listEl.append(h("div", { class: "note" }, q ? "Không có máy chủ nào khớp." : "Chưa lưu máy chủ nào. Bấm + để thêm, sau đó chỉ cần bấm để kết nối."));
  }
  if (data.candidates.length && !q) {
    listEl.append(h("button", { class: "btn flat small", style: "margin:6px 2px;width:calc(100% - 4px)", onclick: importConfig },
      `Nhập ${data.candidates.length} máy từ ~/.ssh/config`));
  }
}

async function importConfig() {
  const boxes = data.candidates.map((c) => ({ c, box: h("input", { type: "checkbox", checked: true }) }));
  const body = h("div", {}, h("p", {}, "Các máy này vẫn dùng mọi thiết lập trong ~/.ssh/config."),
    boxes.map(({ c, box }) => h("label", { class: "row", style: "padding:3px 0" }, box, h("b", {}, c.alias), h("span", { class: "muted" }, c.hostname ? `  ${c.user ? c.user + "@" : ""}${c.hostname}` : ""))));
  const ok = await modal({ title: "Nhập từ ~/.ssh/config", body, actions: [{ label: "Huỷ", value: false }, { label: "Nhập", kind: "primary", value: true }] });
  if (!ok) return;
  const aliases = boxes.filter((b) => b.box.checked).map((b) => b.c.alias);
  try { const n = await rpc("hosts.import", { aliases }); toast(`Đã nhập ${n} máy chủ.`); } catch (e) { fail(e); }
}

async function remove(x) {
  if (!(await confirmBox(`Xoá ${x.label}?`, "Máy chủ bị gỡ khỏi danh sách, mật khẩu đã lưu (nếu có) cũng bị xoá. Máy chủ thật không bị ảnh hưởng.", "Xoá", true))) return;
  try { await rpc("hosts.remove", { id: x.id }); } catch (e) { fail(e); }
}

function edit(host) {
  const x = host || { name: "", address: "", user: "", port: 22, auth: "default", identity: "", save_secret: false, group: "", start_dir: "", post_command: "", color: "" };
  const f = {};
  const input = (key, attrs = {}) => (f[key] = h("input", { class: "input", value: x[key] ?? "", spellcheck: false, autocomplete: "off", id: "hf-" + key, ...attrs }));
  const field = (label, control, hint) => h("div", { class: "field" }, h("label", { for: control.id || null }, label), control, hint ? h("div", { class: "hint" }, hint) : null);
  f.auth = h("select", { class: "input", id: "hf-auth" },
    h("option", { value: "default" }, "Mặc định (ssh agent, khoá trong ~/.ssh)"),
    h("option", { value: "key" }, "File khoá riêng"),
    h("option", { value: "password" }, "Mật khẩu"));
  f.auth.value = x.auth || "default";
  f.secret = h("input", { class: "input", type: "password", autocomplete: "new-password", id: "hf-secret", placeholder: host && host.save_secret ? "(đã lưu, để trống nếu không đổi)" : "" });
  f.save = h("input", { type: "checkbox", checked: !!x.save_secret, id: "hf-save" });
  const idRow = h("div", { class: "row" }, input("identity", { placeholder: state.info.platform === "windows" ? "C:\\Users\\…\\.ssh\\id_ed25519" : "~/.ssh/id_ed25519" }),
    iconBtn("folder", "Chọn file khoá…", async () => { const p = await pickLocal({ title: "Chọn file khoá riêng", start: state.info.home + state.info.sep + ".ssh", ok: "Chọn" }); if (p && p.length) f.identity.value = p[0]; }));
  const keyField = field("File khoá", idRow);
  const secretField = field("Mật khẩu", f.secret, data.keyring ? null : "Máy này không có kho mật khẩu hệ thống nên TermDeck không lưu mật khẩu.");
  const saveField = field("", h("label", { class: "row" }, f.save, "Lưu vào kho mật khẩu của hệ thống"), "TermDeck tự điền khi máy chủ hỏi mật khẩu. Không bao giờ ghi ra file.");
  const sync = () => {
    keyField.hidden = f.auth.value !== "key";
    secretField.hidden = f.auth.value === "default" || !data.keyring;
    saveField.hidden = f.auth.value === "default" || !data.keyring;
    secretField.firstChild.textContent = f.auth.value === "key" ? "Passphrase" : "Mật khẩu";
  };
  f.auth.addEventListener("change", sync);
  const body = h("div", {},
    field("Địa chỉ", input("address", { placeholder: "192.168.1.10 hoặc ten-mien.com", autofocus: true }), "Có thể dán cả user@host:port."),
    field("Tên hiển thị", input("name", { placeholder: "(tuỳ chọn)" })),
    field("Người dùng", input("user", { placeholder: "(mặc định: tên tài khoản máy này)" })),
    field("Cổng", input("port", { type: "number", min: 1, max: 65535 })),
    field("Xác thực", f.auth), keyField, secretField, saveField,
    field("Nhóm", input("group", { placeholder: "(tuỳ chọn)", list: "hf-groups" })),
    h("datalist", { id: "hf-groups" }, data.names.map((n) => h("option", { value: n }))),
    field("Thư mục khởi đầu", input("start_dir", { placeholder: "(tuỳ chọn) /var/www" })),
    field("Lệnh sau khi vào", input("post_command", { placeholder: "(tuỳ chọn) tmux attach" })));
  sync();
  f.address.addEventListener("change", () => {            // user@host:port pasted into the address
    const m = f.address.value.trim().match(/^(?:ssh\s+)?(?:([^@\s]+)@)?([^:\s]+)(?::(\d+))?$/);
    if (m && (m[1] || m[3])) { f.address.value = m[2]; if (m[1]) f.user.value = m[1]; if (m[3]) f.port.value = m[3]; }
  });
  modal({ title: host ? `Sửa ${host.label}` : "Thêm máy chủ", body, sticky: true, actions: [
    { label: "Huỷ", value: null },
    { label: host ? "Lưu" : "Lưu và kết nối", kind: "primary", run: async () => {
      f.address.dispatchEvent(new Event("change"));
      const out = { ...x, name: f.name.value.trim(), address: f.address.value.trim(), user: f.user.value.trim(), port: parseInt(f.port.value, 10) || 22,
        auth: f.auth.value, identity: f.identity.value.trim(), group: f.group.value.trim(), start_dir: f.start_dir.value.trim(), post_command: f.post_command.value.trim(),
        save_secret: f.auth.value !== "default" && f.save.checked && data.keyring };
      delete out.label; delete out.initials; delete out.target;
      if (!out.address) { toast("Cần nhập địa chỉ máy chủ."); f.address.focus(); return false; }
      const secret = f.secret.value ? f.secret.value : (out.save_secret ? null : "");
      const saved = await rpc("hosts.save", { host: out, secret });
      if (!host) newTab({ host_id: saved.id });
      return true;
    } }] });
}
