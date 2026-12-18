// Dọn dẹp: scan fixed, known-safe locations, let the user tick what to remove.
import { rpc, on, h, icon, clear, toast, fail, confirmBox, fmtSize } from "./core.js";

let bodyEl, runBtn, totalEl, scanBtn, progEl;
let groups = null;
const open = new Set();
const checked = new Set();
let busy = false;

export function initCleaner(el) {
  scanBtn = h("button", { class: "btn primary", onclick: scanNow }, "Quét rác");
  progEl = h("span", { class: "muted grow ellipsis", style: "font-size:12px" });
  bodyEl = h("div", { class: "scroll" });
  totalEl = h("span", { class: "grow" });
  runBtn = h("button", { class: "btn danger", disabled: true, onclick: runClean }, "Dọn");
  el.append(h("div", { class: "toolbar" }, scanBtn, progEl), bodyEl, h("div", { class: "foot" }, totalEl, runBtn));
  on("clean.progress", (d) => { if (busy) progEl.textContent = d.total ? `Đang kiểm tra ${d.name} (${d.index + 1}/${d.total})` : `Đang dọn ${d.name}`; });
  render();
}

async function scanNow() {
  if (busy) return;
  busy = true; scanBtn.disabled = true;
  clear(bodyEl).append(h("div", { class: "note row" }, h("span", { class: "spinner" }), "Đang quét các vị trí chứa file tạm, cache…"));
  try {
    groups = await rpc("clean.scan");
    checked.clear();
    for (const g of groups) for (const it of g.items) if (it.checked) checked.add(it.id);
    progEl.textContent = "";
  } catch (e) { fail(e); }
  busy = false; scanBtn.disabled = false;
  render();
}

function items() { return groups ? groups.flatMap((g) => g.items) : []; }

function render() {
  const top = bodyEl.scrollTop;
  clear(bodyEl);
  if (!groups) {
    bodyEl.append(h("div", { class: "empty", style: "position:static;height:100%" },
      h("div", { class: "empty-title" }, "Tìm dữ liệu rác có thể xoá an toàn"),
      h("div", { class: "empty-text" }, "TermDeck chỉ quét các vị trí cố định (file tạm, cache, thùng rác). Không có gì bị xoá cho tới khi bạn bấm Dọn.")));
  } else if (!groups.length) {
    bodyEl.append(h("div", { class: "empty", style: "position:static;height:100%" }, h("div", { class: "empty-title" }, "Máy đang sạch"), h("div", { class: "empty-text" }, "Không tìm thấy gì đáng dọn.")));
  } else {
    let level = null;
    for (const g of groups) {
      if (g.level !== level) {
        level = g.level;
        bodyEl.append(h("div", { class: "level-title" }, g.level_label), h("div", { class: "level-hint" }, g.hint));
      }
      const usable = g.items.filter((i) => !i.disabled);
      const on_ = usable.filter((i) => checked.has(i.id)).length;
      const box = h("input", { type: "checkbox", checked: on_ > 0 && on_ === usable.length, disabled: !usable.length, "aria-label": `Chọn ${g.name}`,
        onchange: (e) => { for (const i of usable) e.target.checked ? checked.add(i.id) : checked.delete(i.id); render(); } });
      box.indeterminate = on_ > 0 && on_ < usable.length;
      const isOpen = open.has(g.id);
      const head = h("div", { class: "clean-head" }, box,
        h("span", { class: "tw" + (isOpen ? " open" : ""), onclick: () => { isOpen ? open.delete(g.id) : open.add(g.id); render(); } }, icon("right")),
        h("div", { class: "grow", onclick: () => { isOpen ? open.delete(g.id) : open.add(g.id); render(); } },
          h("div", { class: "row" }, h("b", { class: "ellipsis" }, g.name), h("span", { class: "chip " + g.level }, g.method)),
          h("div", { class: "muted", style: "font-size:12px" }, g.description)),
        h("div", { class: "num" }, fmtSize(g.size)));
      const wrap = h("div", { class: "clean-group" }, head);
      if (isOpen) {
        const list = h("div", { class: "clean-items" });
        for (const it of g.items) {
          list.append(h("div", { class: "trow", title: it.path || it.label },
            h("input", { type: "checkbox", checked: checked.has(it.id), disabled: !!it.disabled, "aria-label": it.label,
              onchange: (e) => { e.target.checked ? checked.add(it.id) : checked.delete(it.id); render(); } }),
            h("div", { class: "ellipsis" }, h("div", { class: "ellipsis" }, it.label),
              it.disabled || it.detail ? h("div", { class: "sub ellipsis" }, it.disabled || it.detail) : null),
            h("div", { class: "num" }, fmtSize(it.size))));
        }
        wrap.append(list);
      }
      bodyEl.append(wrap);
    }
  }
  bodyEl.scrollTop = top;
  const picked = items().filter((i) => checked.has(i.id));
  const size = picked.reduce((a, i) => a + i.size, 0);
  totalEl.textContent = groups && groups.length ? (picked.length ? `Đã chọn ${picked.length} mục · ${fmtSize(size)}` : "Chưa chọn mục nào") : "";
  runBtn.disabled = !picked.length || busy;
  runBtn.textContent = picked.length ? `Dọn ${fmtSize(size)}` : "Dọn";
}

async function runClean() {
  const picked = items().filter((i) => checked.has(i.id));
  if (!picked.length || busy) return;
  const size = picked.reduce((a, i) => a + i.size, 0);
  const names = [...new Set(groups.filter((g) => g.items.some((i) => checked.has(i.id))).map((g) => `• ${g.name} (${g.method.toLowerCase()})`))];
  const ok = await confirmBox(`Dọn ${fmtSize(size)}?`, `${names.join("\n")}\n\nMục "xoá hẳn" không khôi phục được.`, "Dọn", true);
  if (!ok) return;
  busy = true; runBtn.disabled = true; scanBtn.disabled = true;
  try {
    const res = await rpc("clean.run", { ids: picked.map((i) => i.id) });
    const freed = res.reduce((a, r) => a + r.freed, 0);
    const errors = res.flatMap((r) => r.errors);
    const skipped = res.reduce((a, r) => a + r.skipped, 0);
    toast(`Đã giải phóng ${fmtSize(freed)}.` + (skipped ? ` Bỏ qua ${skipped} file đang được dùng.` : ""));
    if (errors.length) toast(`${errors.length} mục không xoá được: ${errors[0]}`, { error: true });
  } catch (e) { fail(e); }
  busy = false; scanBtn.disabled = false; progEl.textContent = "";
  await scanNow();
}
