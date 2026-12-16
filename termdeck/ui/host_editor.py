"""Hộp thoại Sửa host (PLAN 10.7 A) and the "save this host?" prompt (10.7 C)."""

from __future__ import annotations

import os
import subprocess
import threading

from gi.repository import Adw, GLib, Gtk

from termdeck.ssh import keyring
from termdeck.ssh.hosts import COLORS, Host, parse_target
from termdeck.ui import dialogs
from termdeck.ui.widgets import color_index, label

AUTH = [("default", "SSH agent / mặc định"), ("key", "Khoá SSH"), ("password", "Mật khẩu")]


class HostEditor(Adw.Dialog):
    def __init__(self, window, host: Host | None):
        super().__init__(content_width=520, content_height=720,
                         title="Sửa host" if host else "Thêm host")
        self.window = window
        self.store = window.app.hosts
        self.host = host or Host()
        self.is_new = host is None
        self.keyring_ok = keyring.available() and window.app.config.get("ssh", "allow_keyring")
        h = self.host

        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        cancel = Gtk.Button(label="Huỷ")
        cancel.connect("clicked", lambda *_: self.close())
        header.pack_start(cancel)
        save_connect = Gtk.Button(label="Lưu và kết nối")
        save_connect.add_css_class("suggested-action")
        save_connect.connect("clicked", lambda *_: self.save(connect=True))
        header.pack_end(save_connect)
        save = Gtk.Button(label="Lưu")
        save.connect("clicked", lambda *_: self.save())
        header.pack_end(save)
        view.add_top_bar(header)
        page = Adw.PreferencesPage()
        view.set_content(page)
        self.set_child(view)

        g1 = Adw.PreferencesGroup()
        page.add(g1)
        self.name = Adw.EntryRow(title="Tên hiển thị", text=h.name)
        self.address = Adw.EntryRow(title="Địa chỉ (IP, tên miền hoặc alias trong ~/.ssh/config)", text=h.address)
        self.address.connect("changed", self._split_target)
        self.user = Adw.EntryRow(title="Người dùng", text=h.user)
        self.port = Adw.SpinRow.new_with_range(1, 65535, 1)
        self.port.set_title("Cổng")
        self.port.set_value(h.port or 22)
        for r in (self.name, self.address, self.user, self.port):
            g1.add(r)

        g2 = Adw.PreferencesGroup(title="Xác thực")
        page.add(g2)
        self.auth = Adw.ComboRow(title="Cách đăng nhập", model=Gtk.StringList.new([a[1] for a in AUTH]))
        self.auth.set_selected([a[0] for a in AUTH].index(h.auth) if h.auth in [a[0] for a in AUTH] else 0)
        self.auth.connect("notify::selected", lambda *_: self._auth_changed())
        g2.add(self.auth)
        self.key_row = Adw.ActionRow(title="File khoá riêng", subtitle=h.identity or "chưa chọn")
        pick = Gtk.Button(label="Chọn…", valign=Gtk.Align.CENTER)
        pick.connect("clicked", lambda *_: self._pick_key())
        self.key_row.add_suffix(pick)
        self.identity = h.identity
        g2.add(self.key_row)
        self.secret = Adw.PasswordEntryRow(title="Mật khẩu")
        g2.add(self.secret)
        self.save_secret = Adw.SwitchRow(title="Lưu trong GNOME Keyring",
                                         subtitle="Mật khẩu chỉ cất trong Keyring của hệ thống, không ghi ra file."
                                         if self.keyring_ok else
                                         "Không có dịch vụ Keyring (hoặc đã tắt trong Cài đặt): app sẽ hỏi mỗi lần kết nối.")
        self.save_secret.set_active(h.save_secret and self.keyring_ok)
        self.save_secret.set_sensitive(self.keyring_ok)
        g2.add(self.save_secret)
        if h.save_secret and self.store.has_secret(h):
            self.secret.set_title("Mật khẩu (đã lưu; để trống để giữ nguyên)")

        g3 = Adw.PreferencesGroup(title="Nhóm và màu")
        page.add(g3)
        self.group = Adw.EntryRow(title="Nhóm (chọn hoặc gõ tên nhóm mới)", text=h.group)
        if self.store.groups:
            gm = Gtk.MenuButton(icon_name="pan-down-symbolic", valign=Gtk.Align.CENTER)
            gm.add_css_class("flat")
            gbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            for gname in self.store.groups:
                b = Gtk.Button(label=gname)
                b.add_css_class("flat")
                b.connect("clicked", lambda *_a, n=gname: (self.group.set_text(n), gm.get_popover().popdown()))
                gbox.append(b)
            gm.set_popover(Gtk.Popover(child=gbox))
            self.group.add_suffix(gm)
        g3.add(self.group)
        crow = Adw.ActionRow(title="Màu")
        crow.set_title_lines(1)
        cbox = Gtk.Box(spacing=2, valign=Gtk.Align.CENTER)
        self.color = h.color or COLORS[len(self.store.hosts) % len(COLORS)]
        first = None
        for c in COLORS:
            b = Gtk.ToggleButton()
            b.set_child(Gtk.Label(label=" "))
            b.get_child().add_css_class("host-avatar")
            b.get_child().add_css_class(f"c{color_index(c)}")
            b.add_css_class("flat")
            if first:
                b.set_group(first)
            else:
                first = b
            b.set_active(c == self.color)
            b.connect("toggled", lambda btn, c=c: btn.get_active() and setattr(self, "color", c))
            cbox.append(b)
        crow.add_suffix(cbox)
        g3.add(crow)

        g4 = Adw.PreferencesGroup(title="Nâng cao")
        page.add(g4)
        others = [x for x in self.store.hosts if x.id != h.id]
        self.jump_ids = [""] + [x.id for x in others]
        self.jump = Adw.ComboRow(title="Jump host (ProxyJump)",
                                 model=Gtk.StringList.new(["Không"] + [x.label for x in others]))
        if h.jump in self.jump_ids:
            self.jump.set_selected(self.jump_ids.index(h.jump))
        g4.add(self.jump)
        self.start_dir = Adw.EntryRow(title="Thư mục mở sẵn", text=h.start_dir)
        self.post_cmd = Adw.EntryRow(title="Lệnh chạy sau khi kết nối", text=h.post_command)
        g4.add(self.start_dir)
        g4.add(self.post_cmd)
        test_row = Adw.ActionRow(title="Kiểm tra kết nối", subtitle="Thử đăng nhập rồi thoát ngay")
        self.test_btn = Gtk.Button(label="Kiểm tra", valign=Gtk.Align.CENTER)
        self.test_btn.connect("clicked", lambda *_: self._test())
        test_row.add_suffix(self.test_btn)
        self.test_row = test_row
        g4.add(test_row)

        if not self.is_new:
            g5 = Adw.PreferencesGroup()
            page.add(g5)
            delete = Gtk.Button(label="Xoá host", halign=Gtk.Align.START)
            delete.add_css_class("destructive-action")
            delete.connect("clicked", lambda *_: dialogs.confirm(
                self.window, f"Xoá host \"{h.label}\"?", "Mật khẩu đã lưu cũng bị xoá khỏi Keyring.",
                "Xoá", self._delete))
            g5.add(delete)
        self._auth_changed()

    def _split_target(self, row):
        text = row.get_text()
        if "@" in text or (text.count(":") == 1 and text.rsplit(":", 1)[1].isdigit()) or text.startswith("ssh "):
            user, host, port = parse_target(text)
            if host and host != text:
                row.set_text(host)
                if user:
                    self.user.set_text(user)
                if port:
                    self.port.set_value(port)

    def _auth_mode(self) -> str:
        return AUTH[self.auth.get_selected()][0]

    def _auth_changed(self):
        mode = self._auth_mode()
        self.key_row.set_visible(mode == "key")
        self.secret.set_visible(mode in ("key", "password"))
        self.save_secret.set_visible(mode in ("key", "password"))
        self.secret.set_title("Passphrase của khoá" if mode == "key" else "Mật khẩu")

    def _pick_key(self):
        dlg = Gtk.FileDialog(title="Chọn file khoá riêng")
        from gi.repository import Gio
        ssh_dir = os.path.expanduser("~/.ssh")
        if os.path.isdir(ssh_dir):
            dlg.set_initial_folder(Gio.File.new_for_path(ssh_dir))

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            p = f.get_path()
            home = os.path.expanduser("~")
            self.identity = "~" + p[len(home):] if p.startswith(home + "/") else p
            self.key_row.set_subtitle(self.identity)
        dlg.open(self.window, None, done)

    def _collect(self) -> Host | None:
        address = self.address.get_text().strip()
        if not address:
            self.address.add_css_class("error")
            return None
        h = Host(id=self.host.id, name=self.name.get_text().strip(), address=address,
                 user=self.user.get_text().strip(), port=int(self.port.get_value()),
                 auth=self._auth_mode(), identity=self.identity if self._auth_mode() == "key" else "",
                 save_secret=self.save_secret.get_active() and self._auth_mode() != "default" and self.keyring_ok,
                 group=self.group.get_text().strip(), color=self.color,
                 jump=self.jump_ids[self.jump.get_selected()] if self.jump.get_selected() < len(self.jump_ids) else "",
                 start_dir=self.start_dir.get_text().strip(), post_command=self.post_cmd.get_text().strip())
        return h

    def save(self, connect=False):
        h = self._collect()
        if h is None:
            return
        typed = self.secret.get_text()
        if h.save_secret:
            secret = typed if typed else (None if self.store.has_secret(self.host) else "")
        else:
            secret = ""
        self.store.upsert(h, secret)
        self.close()
        self.window.toast(f"Đã lưu {h.label}")
        if connect:
            self.window.connect_host(h)
        elif not h.save_secret and typed:
            # not saving: still use what was typed for the next connection only
            pass

    def _delete(self):
        self.store.remove(self.host.id)
        self.close()

    def _test(self):
        h = self._collect()
        if h is None:
            return
        self.test_btn.set_sensitive(False)
        self.test_row.set_subtitle("Đang thử…")
        argv = self.store.ssh_argv(h)
        typed = self.secret.get_text()
        env = dict(os.environ)
        from termdeck import paths
        from termdeck.ssh import askpass
        tmp_id = None
        if typed and h.auth != "default" and self.keyring_ok:
            tmp_id = f"test-{h.id}"
            keyring.store(tmp_id, "TermDeck test", typed)
        elif self.store.has_secret(self.host):
            tmp_id = self.host.id
        if tmp_id:
            env["TERMDECK_ASKPASS_TICKET"] = askpass.create_ticket(tmp_id)
        env["SSH_ASKPASS"] = str(paths.data_file("termdeck-askpass"))
        env["SSH_ASKPASS_REQUIRE"] = "force"
        env["TERMDECK_ASKPASS_GUI"] = "1"

        def work():
            try:
                r = subprocess.run(["ssh", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=10",
                                    *argv, "true"], capture_output=True, text=True, timeout=40, env=env,
                                   stdin=subprocess.DEVNULL, start_new_session=True)
                ok, msg = r.returncode == 0, (r.stderr.strip().splitlines() or [""])[-1]
            except subprocess.TimeoutExpired:
                ok, msg = False, "Hết thời gian chờ."
            if tmp_id and tmp_id.startswith("test-"):
                keyring.clear(tmp_id)
            GLib.idle_add(self._tested, ok, msg)
        threading.Thread(target=work, daemon=True).start()

    def _tested(self, ok, msg):
        self.test_btn.set_sensitive(True)
        if ok:
            self.test_row.set_subtitle("✔ Đăng nhập được")
        elif "Host key verification failed" in msg:
            self.test_row.set_subtitle("Chưa xác nhận fingerprint của host: hãy kết nối một lần trong terminal.")
        else:
            self.test_row.set_subtitle(f"✘ {msg or 'Không đăng nhập được'}")
        return False


def ask_save_host(window, entry: dict) -> None:
    """Dialog C: shown once after a successful typed ssh to an unknown host."""
    name = entry.get("alias") or entry["hostname"]
    toast = Adw.Toast(timeout=15)
    box = Gtk.Box(spacing=8)
    box.append(Gtk.Label(label=f"Lưu host {entry['user']}@{name}?"))
    never = Gtk.Button(label="Không hỏi lại host này")
    never.add_css_class("flat")
    box.append(never)
    toast.set_custom_title(box)
    toast.set_button_label("Lưu")
    store = window.app.hosts

    def save(*_):
        h = store.save_unsaved(entry["key"])
        if h:
            window.edit_host(h)

    def ignore(*_):
        store.ignore(entry["key"])
        toast.dismiss()
    toast.connect("button-clicked", save)
    never.connect("clicked", ignore)
    window.toast_overlay.add_toast(toast)
