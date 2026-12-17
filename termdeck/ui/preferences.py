"""Cửa sổ Cài đặt (PLAN 12). Every change is saved to config.toml immediately."""

from __future__ import annotations

from gi.repository import Adw, Gtk

from termdeck.terminal.tab import PALETTES


class Preferences(Adw.PreferencesDialog):
    def __init__(self, window):
        super().__init__(title="Cài đặt")
        self.window = window
        self.cfg = window.app.config

        p = self._page("Giao diện", "preferences-desktop-appearance-symbolic")
        g = self._group(p)
        from termdeck.ui.themes import ACCENTS, THEMES
        g.set_title("Theme")
        theme_row = self._combo(g, "Theme", "appearance", "theme", [(k, t.name) for k, t in THEMES.items()])
        theme_row.set_subtitle("Màu của cả app và terminal")
        scheme = self._combo(g, "Chế độ sáng/tối", "appearance", "color_scheme",
                             [("system", "Theo hệ thống"), ("light", "Sáng"), ("dark", "Tối")])
        scheme.set_subtitle("Chỉ dùng với theme Mặc định")
        self._combo(g, "Màu nhấn", "appearance", "accent", ACCENTS)
        self._combo(g, "Bảng màu terminal", "appearance", "palette",
                    [(k, "Theo theme" if k == "auto" else k.replace("-", " ").title()) for k in PALETTES])
        g = self._group(p)
        g.set_title("Bố cục")
        self._combo(g, "Kiểu tab", "appearance", "tab_layout",
                    [("vertical", "Danh sách dọc bên trái"), ("horizontal", "Thanh tab ngang")])
        self._entry(g, "Font terminal (trống = font monospace của hệ thống)", "appearance", "font")
        self._spin(g, "Cỡ chữ", "appearance", "font_size", 6, 40)
        self._combo(g, "Vị trí panel", "appearance", "panel_position", [("right", "Bên phải"), ("bottom", "Bên dưới")])
        self._switch(g, "Hiện thanh trạng thái", "appearance", "show_statusbar")

        p = self._page("Terminal", "utilities-terminal-symbolic")
        g = self._group(p)
        self._entry(g, "Shell (trống = $SHELL)", "terminal", "shell")
        self._spin(g, "Số dòng cuộn ngược", "terminal", "scrollback", 100, 1000000, 1000)
        self._switch(g, "Bôi đen tự sao chép", "terminal", "copy_on_select")
        self._switch(g, "Gõ tiếng Việt trực tiếp", "terminal", "inline_ime",
                     "Chữ đang gõ được gửi ngay vào terminal, không còn gạch chân chờ hết từ. "
                     "Tắt nếu dùng bộ gõ tiếng Trung, Nhật, Hàn.")
        self._switch(g, "Hỏi trước khi dán nhiều dòng", "terminal", "confirm_multiline_paste")
        self._switch(g, "Thông báo khi lệnh dài kết thúc", "terminal", "notify_long_commands")
        self._spin(g, "Ngưỡng lệnh dài (giây)", "terminal", "long_command_seconds", 5, 3600)
        self._switch(g, "Shell hook (theo dõi thư mục và SSH)", "terminal", "shell_hook",
                     "Tắt thì panel Files không tự nhận phiên SSH. Áp dụng cho tab mở sau.")

        p = self._page("Monitor", "utilities-system-monitor-symbolic")
        g = self._group(p)
        self._combo(g, "Chu kỳ cập nhật", "monitor", "interval", [(1, "1 giây"), (2, "2 giây"), (5, "5 giây")])
        self._combo(g, "CPU % tính trên", "monitor", "cpu_per_core",
                    [(True, "Một nhân (như top)"), (False, "Tổng số nhân")])
        self._spin(g, "Cảnh báo RAM một tiến trình (GB)", "monitor", "alert_ram_gb", 0.5, 256, 0.5, digits=1)
        self._spin(g, "Cảnh báo CPU (%)", "monitor", "alert_cpu_percent", 10, 1000, 10)
        self._spin(g, "… liên tục trong (giây)", "monitor", "alert_cpu_seconds", 5, 600, 5)
        self._spin(g, "Cảnh báo ổ đĩa còn trống dưới (%)", "monitor", "alert_disk_free_percent", 1, 50)

        p = self._page("Dọn dẹp", "user-trash-symbolic")
        g = self._group(p)
        self._spin(g, "Journal: giữ lại (ngày)", "cleaner", "journal_days", 1, 365)
        self._spin(g, "~/.cache: coi là cũ sau (ngày)", "cleaner", "cache_old_days", 1, 365)
        self._spin(g, "Ngủ lâu: số giờ", "cleaner", "idle_hours", 1, 240)
        self._spin(g, "Ngủ lâu: ngưỡng RAM (MB)", "cleaner", "idle_ram_mb", 10, 100000, 10)
        self._entry(g, "Thư mục tìm project (trống = thư mục home)", "cleaner", "project_root")
        ign = Adw.ActionRow(title="Danh sách bỏ qua",
                            subtitle=f"{len(self.cfg.get('cleaner', 'ignore'))} mục")
        clear = Gtk.Button(label="Xoá danh sách", valign=Gtk.Align.CENTER)
        clear.connect("clicked", lambda *_: (self.cfg.set("cleaner", "ignore", []), ign.set_subtitle("0 mục")))
        ign.add_suffix(clear)
        g.add(ign)

        p = self._page("SSH", "network-server-symbolic")
        g = self._group(p, "Chuyển file")
        self._switch(g, "Tự mở panel Files khi SSH", "ssh", "auto_open_files")
        self._switch(g, "Theo thư mục của terminal", "ssh", "follow_terminal")
        self._entry(g, "Thư mục tải về (trống = ~/Downloads)", "ssh", "download_dir")
        self._spin(g, "Số file truyền song song mỗi host", "ssh", "parallel", 1, 4)
        self._spin(g, "Giữ kết nối sau khi đóng tab (phút)", "ssh", "persist_minutes", 0, 240)
        self._combo(g, "Bấm đôi file", "ssh", "double_click", [("download", "Tải về"), ("edit", "Mở để sửa")])
        g = self._group(p, "Hosts")
        self._switch(g, "Tự ghi nhận host gõ tay vào mục Chưa lưu", "ssh", "capture_typed_hosts")
        self._switch(g, "Hỏi lưu host sau lần đăng nhập đầu", "ssh", "ask_save_host")
        self._combo(g, "Bấm vào host đang kết nối", "ssh", "click_connected",
                    [("switch", "Chuyển tới tab đó"), ("new", "Mở tab mới")])
        self._switch(g, "Cho phép lưu mật khẩu vào Keyring", "ssh", "allow_keyring")
        rec = Adw.ActionRow(title="Lịch sử Gần đây")
        b = Gtk.Button(label="Xoá", valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: (window.app.hosts.clear_recent(), window.toast("Đã xoá lịch sử Gần đây")))
        rec.add_suffix(b)
        g.add(rec)

    # ------------------------------------------------------------ helpers
    def _page(self, title, icon):
        p = Adw.PreferencesPage(title=title, icon_name=icon)
        self.add(p)
        return p

    def _group(self, page, title=None):
        g = Adw.PreferencesGroup(title=title or "")
        page.add(g)
        return g

    def _switch(self, g, title, sec, key, subtitle=None):
        r = Adw.SwitchRow(title=title, active=bool(self.cfg.get(sec, key)))
        if subtitle:
            r.set_subtitle(subtitle)
        r.connect("notify::active", lambda row, _p: self.cfg.set(sec, key, row.get_active()))
        g.add(r)

    def _spin(self, g, title, sec, key, lo, hi, step=1, digits=0):
        r = Adw.SpinRow.new_with_range(lo, hi, step)
        r.set_title(title)
        r.set_digits(digits)
        r.set_value(float(self.cfg.get(sec, key)))
        r.connect("notify::value", lambda row, _p: self.cfg.set(
            sec, key, round(row.get_value(), digits) if digits else int(row.get_value())))
        g.add(r)

    def _entry(self, g, title, sec, key):
        r = Adw.EntryRow(title=title, text=str(self.cfg.get(sec, key)))
        r.set_show_apply_button(True)
        r.connect("apply", lambda row: self.cfg.set(sec, key, row.get_text().strip()))
        g.add(r)

    def _combo(self, g, title, sec, key, options):
        r = Adw.ComboRow(title=title, model=Gtk.StringList.new([o[1] for o in options]))
        cur = self.cfg.get(sec, key)
        values = [o[0] for o in options]
        if cur in values:
            r.set_selected(values.index(cur))
        r.connect("notify::selected", lambda row, _p: self.cfg.set(sec, key, values[row.get_selected()]))
        g.add(r)
        return r
