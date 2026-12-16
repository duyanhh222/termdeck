#!/usr/bin/env python3
"""Sinh các hình mockup (SVG) cho docs/PLAN.md.

Chạy:  python3 docs/mockups/gen.py            -> ghi SVG vào docs/images/
       docs/mockups/render.sh                 -> đổi SVG sang PNG bằng Chrome headless
"""
import html
import pathlib

OUT = pathlib.Path(__file__).resolve().parent.parent / "images"

C = dict(
    page="#15151a", win="#242424", head="#303030", panel="#2a2a2a", card="#343434",
    card2="#444444", border="#4a4a4a", text="#f2f2f2", dim="#a0a0a0", accent="#3584e4",
    green="#57e389", yellow="#f8e45c", orange="#ffa348", red="#f66151", purple="#c061cb",
    term="#171421", sel="#1f3f66",
)
SANS = "Ubuntu, 'Ubuntu Sans', 'Noto Sans', 'DejaVu Sans', sans-serif"
MONO = "'Ubuntu Mono', 'Ubuntu Sans Mono', 'DejaVu Sans Mono', 'Noto Sans Mono', monospace"


def esc(t):
    return html.escape(str(t), quote=False)


class Svg:
    def __init__(self, w, h, bg=C["page"]):
        self.w, self.h = w, h
        self.e = [f'<rect width="{w}" height="{h}" fill="{bg}"/>']

    def rect(self, x, y, w, h, fill, rx=0, stroke=None, sw=1, op=None, dash=None):
        a = f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{fill}"'
        if rx:
            a += f' rx="{rx}"'
        if stroke:
            a += f' stroke="{stroke}" stroke-width="{sw}"'
        if dash:
            a += f' stroke-dasharray="{dash}"'
        if op is not None:
            a += f' opacity="{op}"'
        self.e.append(a + "/>")

    def text(self, x, y, t, size=13, fill=C["text"], weight=400, anchor="start", mono=False):
        self.e.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-family="{MONO if mono else SANS}" font-size="{size}" '
            f'fill="{fill}" font-weight="{weight}" text-anchor="{anchor}" xml:space="preserve">{esc(t)}</text>'
        )

    def tline(self, x, y, segs, size=13):
        spans = "".join(f'<tspan fill="{c}">{esc(t)}</tspan>' for t, c in segs)
        self.e.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-family="{MONO}" font-size="{size}" xml:space="preserve">{spans}</text>'
        )

    def line(self, x1, y1, x2, y2, stroke=C["border"], sw=1, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.e.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="{sw}"{d}/>'
        )

    def circle(self, x, y, r, fill, stroke=None, sw=1):
        st = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
        self.e.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{fill}"{st}/>')

    def poly(self, pts, stroke, fill="none", sw=1.5, op=None):
        p = " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)
        o = f' opacity="{op}"' if op is not None else ""
        self.e.append(
            f'<polyline points="{p}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"{o}/>'
        )

    # ---- widget ----
    def badge(self, x, y, n):
        self.circle(x, y, 11, C["orange"], "#15151a", 2)
        self.text(x, y + 4.5, n, 12, "#1a1a1a", 700, "middle")

    def button(self, x, y, w, h, label, kind="normal", size=12.5):
        fill = {"normal": C["card2"], "suggested": C["accent"], "destructive": "#c01c28", "flat": "none"}[kind]
        if fill != "none":
            self.rect(x, y, w, h, fill, 6)
        self.text(x + w / 2, y + h / 2 + size * 0.36, label, size, C["text"], 600 if kind != "flat" else 400, "middle")

    def check(self, x, y, on=True):
        if on:
            self.rect(x, y, 16, 16, C["accent"], 4)
            self.poly([(x + 3.5, y + 8.5), (x + 6.8, y + 11.5), (x + 12.5, y + 4.8)], "#fff", sw=2)
        else:
            self.rect(x, y, 16, 16, "none", 4, C["dim"], 1.5)

    def bar(self, x, y, w, h, frac, color, track=C["card2"]):
        self.rect(x, y, w, h, track, h / 2)
        if frac > 0:
            self.rect(x, y, max(h, w * frac), h, color, h / 2)

    def spark(self, x, y, w, h, vals, color):
        n = len(vals)
        pts = [(x + i * w / (n - 1), y + h - v * h) for i, v in enumerate(vals)]
        self.poly([(x, y + h)] + pts + [(x + w, y + h)], "none", color, 0, op=0.18)
        self.poly(pts, color, sw=1.8)
        self.line(x, y + h, x + w, y + h, C["border"])

    def pill(self, x, y, label, color, size=11):
        w = len(label) * size * 0.58 + 14
        self.rect(x, y, w, 18, color, 9, op=0.22)
        self.text(x + w / 2, y + 13, label, size, color, 600, "middle")
        return w

    def arrow(self, x1, y1, x2, y2, color=C["dim"], sw=1.8, dash=None):
        import math
        self.line(x1, y1, x2, y2, color, sw, dash)
        a = math.atan2(y2 - y1, x2 - x1)
        p = [(x2 - 9 * math.cos(a - 0.45), y2 - 9 * math.sin(a - 0.45)), (x2, y2),
             (x2 - 9 * math.cos(a + 0.45), y2 - 9 * math.sin(a + 0.45))]
        self.poly(p, color, sw=sw)

    def save(self, name):
        OUT.mkdir(parents=True, exist_ok=True)
        body = "\n".join(self.e)
        (OUT / name).write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
            f'viewBox="0 0 {self.w} {self.h}">\n{body}\n</svg>\n', encoding="utf-8")
        print("wrote", name, f"{self.w}x{self.h}")


CPU = [.2, .25, .22, .3, .42, .38, .3, .28, .5, .62, .4, .33, .3, .27, .35, .31, .24, .2, .26, .23]
RAM = [.52, .52, .53, .53, .54, .55, .55, .56, .56, .57, .57, .58, .58, .58, .59, .59, .59, .59, .59, .59]


# ---------------------------------------------------------------- khung cửa sổ
def window(s, x, y, w, h, tabs, active, hosts_open=False):
    s.rect(x, y, w, h, C["win"], 12, C["border"])
    s.rect(x, y, w, 46, C["head"], 12)
    s.rect(x, y + 20, w, 26, C["head"])
    s.line(x, y + 46, x + w, y + 46, "#1a1a1a")
    # nút bật/tắt thanh Hosts (bên trái)
    if hosts_open:
        s.rect(x + 10, y + 9, 34, 28, C["card2"], 6)
    s.rect(x + 18, y + 15, 18, 15, "none", 2, C["text"], 1.5)
    s.rect(x + 18, y + 15, 7, 15, C["text"], 1)
    tx = x + 54
    for i, t in enumerate(tabs):
        tw = 178
        if i == active:
            s.rect(tx, y + 7, tw, 32, C["card2"], 7)
        if t.startswith("ssh"):
            s.circle(tx + 14, y + 23, 4, C["green"])
            s.text(tx + 25, y + 28, t, 13, C["text"] if i == active else C["dim"])
        else:
            s.text(tx + 12, y + 28, t, 13, C["text"] if i == active else C["dim"])
        s.text(tx + tw - 18, y + 28, "×", 14, C["dim"])
        tx += tw + 4
    s.text(tx + 12, y + 29, "+", 18, C["dim"])
    # nút bên phải: tìm kiếm, bật/tắt panel, menu, điều khiển cửa sổ
    bx = x + w - 196
    s.circle(bx + 9, y + 21, 6, "none", C["text"], 1.6)
    s.line(bx + 13.5, y + 25.5, bx + 18, y + 30, C["text"], 1.8)
    bx += 40
    s.rect(bx - 7, y + 9, 32, 28, C["card2"], 6)
    s.rect(bx, y + 15, 18, 15, "none", 2, C["text"], 1.5)
    s.rect(bx + 11, y + 15, 7, 15, C["text"], 1)
    bx += 42
    for k in range(3):
        s.line(bx, y + 17 + k * 6, bx + 16, y + 17 + k * 6, C["text"], 1.8)
    for k, g in enumerate(["–", "□", "×"]):
        s.circle(x + w - 78 + k * 28, y + 23, 10, C["card2"])
        s.text(x + w - 78 + k * 28, y + 27.5, g, 12, C["text"], 400, "middle")
    return x, y + 47, w, h - 47 - 30


def statusbar(s, x, y, w, transfer=None, warn="Unity dùng 2,4 GB RAM"):
    s.rect(x, y, w, 30, C["head"])
    s.rect(x, y + 10, w, 20, C["head"], 12)
    s.rect(x, y, w, 12, C["head"])
    s.line(x, y, x + w, y, "#1a1a1a")
    cx = x + 16
    s.text(cx, y + 20, "CPU", 12, C["dim"]); s.text(cx + 30, y + 20, "23%", 12, weight=600)
    s.spark(cx + 62, y + 8, 60, 14, CPU, C["accent"])
    cx += 146
    s.text(cx, y + 20, "RAM", 12, C["dim"]); s.text(cx + 32, y + 20, "9,1 / 15,5 GB", 12, weight=600)
    s.bar(cx + 122, y + 12, 60, 6, .59, C["purple"])
    cx += 206
    s.text(cx, y + 20, "Ổ đĩa /", 12, C["dim"]); s.text(cx + 50, y + 20, "81%", 12, C["orange"], 600)
    s.bar(cx + 82, y + 12, 60, 6, .81, C["orange"])
    cx += 166
    if transfer:
        s.text(cx, y + 20, transfer, 12, C["green"], 600)
    if warn:
        s.rect(x + w - 232, y + 5, 220, 20, C["orange"], 10, op=0.2)
        s.text(x + w - 122, y + 19.5, "▲ " + warn, 11.5, C["orange"], 600, "middle")


def terminal(s, x, y, w, h, lines):
    s.rect(x, y, w, h, C["term"])
    for i, segs in enumerate(lines):
        s.tline(x + 12, y + 22 + i * 19, segs, 13.5)


def panel(s, x, y, w, h, active):
    s.rect(x, y, w, h, C["panel"])
    s.line(x, y, x, y + h, "#1a1a1a")
    labels = ["Monitor", "Ổ đĩa", "Dọn dẹp", "Files"]
    sw_ = w - 24
    s.rect(x + 12, y + 10, sw_, 30, C["card"], 8)
    seg = sw_ / 4
    for i, l in enumerate(labels):
        if i == active:
            s.rect(x + 12 + i * seg + 2, y + 12, seg - 4, 26, C["card2"], 6)
        s.text(x + 12 + i * seg + seg / 2, y + 30, l, 12.5, C["text"] if i == active else C["dim"],
               600 if i == active else 400, "middle")
    return y + 52


def subswitch(s, x, y, w, labels, active):
    cx = x + 12
    for i, l in enumerate(labels):
        tw = len(l) * 7.2 + 24
        if i == active:
            s.rect(cx, y, tw, 26, C["accent"], 13, op=0.25)
        s.text(cx + tw / 2, y + 17.5, l, 12.5, C["text"] if i == active else C["dim"], 600 if i == active else 400,
               "middle")
        cx += tw + 6
    return y + 36


# ---------------------------------------------------------------- panel Monitor
def monitor_panel(s, x, y, w, h, co=None):
    co = co or (lambda n, yy: None)
    yy = panel(s, x, y, w, h, 0)
    gw = (w - 36) / 2
    cards = [("CPU · 8 nhân", "23%", "Load 1,82 · 1,40 · 1,15", C["accent"], CPU),
             ("RAM", "9,1 / 15,5 GB", "Swap 0,4 / 2,0 GB", C["purple"], RAM)]
    for i, (t, v, sub, col, vals) in enumerate(cards):
        gx = x + 12 + i * (gw + 12)
        s.rect(gx, yy, gw, 94, C["card"], 8)
        s.text(gx + 10, yy + 20, t, 12, C["dim"])
        s.text(gx + gw - 10, yy + 20, v, 13, weight=700, anchor="end")
        s.spark(gx + 10, yy + 30, gw - 20, 38, vals, col)
        s.text(gx + 10, yy + 85, sub, 11, C["dim"])
    co(1, yy + 47)
    yy += 106
    ew = w - 24 - 146
    s.rect(x + 12, yy, ew, 28, C["card"], 6)
    s.text(x + 22, yy + 18.5, "Lọc theo tên, PID, cổng…", 12.5, C["dim"])
    s.rect(x + 12 + ew + 8, yy, 138, 28, C["accent"], 6, op=0.3)
    s.text(x + 12 + ew + 8 + 69, yy + 18.5, "✓ Gộp theo ứng dụng", 12, C["text"], 600, "middle")
    co(2, yy + 14)
    yy += 40
    c_cpu, c_ram, c_pid = x + w - 176, x + w - 76, x + w - 14
    s.text(x + 14, yy + 14, "Tên", 11.5, C["dim"], 600)
    s.text(c_cpu, yy + 14, "CPU %", 11.5, C["dim"], 600, "end")
    s.text(c_ram, yy + 14, "RAM ▾", 11.5, C["text"], 700, "end")
    s.text(c_pid, yy + 14, "PID", 11.5, C["dim"], 600, "end")
    s.line(x + 12, yy + 22, x + w - 12, yy + 22)
    co(3, yy + 10)
    yy += 26
    rows = [
        (0, "▸", "Google Chrome (38)", "12,4", "3,2 GB", "", .9, C["red"], False),
        (0, "▾", "Unity Editor (3)", "41,0", "2,8 GB", "", .8, C["orange"], False),
        (1, "", "Unity", "38,2", "2,4 GB", "21840", .68, C["orange"], True),
        (1, "", "UnityShaderCompiler", "2,6", "310 MB", "21977", .09, None, False),
        (1, "", "UnityPackageManager", "0,2", "96 MB", "21902", .03, None, False),
        (0, "▸", "Visual Studio Code (14)", "3,1", "1,6 GB", "", .45, C["yellow"], False),
        (0, "▸", "node (4)", "0,3", "820 MB", "", .23, None, False),
        (0, "", "gnome-shell", "2,2", "410 MB", "2931", .12, None, False),
        (0, "▸", "docker (6)", "0,8", "380 MB", "", .11, None, False),
        (0, "", "python3 manage.py runserver", "0,0", "190 MB", "40112", .05, None, False),
        (0, "", "termdeck", "0,6", "84 MB", "60233", .02, None, False),
    ]
    sel_y = None
    for ind, car, name, cpu, ram, pid, frac, col, sel in rows:
        if sel:
            s.rect(x + 6, yy, w - 12, 28, C["sel"], 6)
            sel_y = yy
        nx = x + 14 + ind * 20
        if car:
            s.text(nx, yy + 18.5, car, 11, C["dim"])
        s.text(nx + 16, yy + 18.5, name, 12.5, C["text"], 600 if (car and not ind) else 400)
        s.text(c_cpu, yy + 18.5, cpu, 12.5, C["orange"] if float(cpu.replace(",", ".")) > 30 else C["text"],
               anchor="end", mono=True)
        s.bar(c_ram - 82, yy + 22, 82, 3, frac, col or C["dim"], C["panel"] if not sel else C["sel"])
        s.text(c_ram, yy + 18.5, ram, 12.5, col or C["text"], anchor="end", mono=True)
        s.text(c_pid, yy + 18.5, pid, 11.5, C["dim"], anchor="end", mono=True)
        if name.startswith("Unity Editor"):
            co(4, yy + 14)
        yy += 28
    # menu chuột phải
    mx, my = x + w - 286, sel_y + 22
    items = ["Kết thúc (SIGTERM)", "Buộc dừng (SIGKILL)", "Tạm dừng / Tiếp tục", None,
             "Mở terminal tại thư mục làm việc", "Sao chép dòng lệnh", "Chi tiết…"]
    mh = sum(26 if i else 9 for i in items) + 12
    s.rect(mx + 3, my + 4, 250, mh, "#000", 9, op=0.35)
    s.rect(mx, my, 250, mh, "#3a3a3a", 9, C["border"])
    iy = my + 6
    for i, it in enumerate(items):
        if it is None:
            s.line(mx + 8, iy + 4.5, mx + 242, iy + 4.5)
            iy += 9
            continue
        s.text(mx + 14, iy + 17.5, it, 12.5, C["red"] if i == 1 else C["text"])
        iy += 26
    co(5, my + 16)
    fy = y + h - 44
    s.line(x, fy, x + w, fy, "#1a1a1a")
    s.text(x + 14, fy + 27, "312 tiến trình · cập nhật mỗi 2 giây", 11.5, C["dim"])
    s.button(x + w - 152, fy + 8, 140, 28, "Kết thúc tiến trình", "destructive")
    co(6, fy + 22)


# ---------------------------------------------------------------- panel Ổ đĩa
def disk_panel(s, x, y, w, h, co=None):
    co = co or (lambda n, yy: None)
    yy = panel(s, x, y, w, h, 1)
    mounts = [("/", "nvme0n1p2 · ext4", "186 / 229 GB", .81, C["orange"], "81%"),
              ("/media/data", "sda1 · ext4", "390 / 916 GB", .43, C["accent"], "43%")]
    for name, dev, used, frac, col, pct in mounts:
        s.rect(x + 12, yy, w - 24, 56, C["card"], 8)
        s.text(x + 24, yy + 21, name, 13, weight=700)
        s.text(x + 24 + len(name) * 8.2 + 10, yy + 21, dev, 11.5, C["dim"])
        s.text(x + w - 24, yy + 21, f"{used} · {pct}", 12, col, 600, "end")
        s.bar(x + 24, yy + 34, w - 48, 8, frac, col)
        yy += 64
    co(1, yy - 96)
    yy = subswitch(s, x, yy + 2, w, ["Thư mục", "File lớn nhất", "Theo loại"], 0)
    co(2, yy - 23)
    s.rect(x + 12, yy, w - 24 - 96, 28, C["card"], 6)
    s.text(x + 22, yy + 18.5, "~  ›  Documents  ›  unity", 12.5)
    s.button(x + w - 12 - 88, yy, 88, 28, "⟳ Quét lại")
    co(3, yy + 14)
    yy += 36
    s.text(x + 14, yy + 12, "Đã quét 182.340 mục · tổng 31,6 GB · 4,2 giây", 11.5, C["dim"])
    yy += 24
    rows = [("▸", "Library", "18,4 GB", .58, C["red"], False),
            ("▾", "Assets", "6,1 GB", .19, C["orange"], False),
            ("  ▸", "_Game", "4,7 GB", .15, C["orange"], True),
            ("  ▸", "Plugins", "1,1 GB", .035, C["accent"], False),
            ("   ", "Settings", "0,3 GB", .01, C["accent"], False),
            ("▸", "Temp", "2,3 GB", .07, C["yellow"], False),
            ("▸", ".git", "1,9 GB", .06, C["accent"], False),
            ("▸", "Packages", "1,6 GB", .05, C["accent"], False),
            ("▸", "Logs", "0,9 GB", .03, C["accent"], False),
            (" ", "kiemhiep-build.zip", "0,4 GB", .013, C["accent"], False)]
    for car, name, size, frac, col, sel in rows:
        if sel:
            s.rect(x + 6, yy, w - 12, 30, C["sel"], 6)
        ind = (len(car) - len(car.lstrip())) * 9
        s.text(x + 14 + ind, yy + 19.5, car.strip(), 11, C["dim"])
        s.text(x + 30 + ind, yy + 19.5, name, 12.5)
        bw = w * 0.30
        bx = x + w - 150 - bw
        s.bar(bx, yy + 11, bw, 8, frac, col)
        s.text(x + w - 78, yy + 19.5, size, 12.5, anchor="end", mono=True)
        s.text(x + w - 14, yy + 19.5, f"{frac * 100:.0f}%" if frac >= .01 else "<1%", 11.5, C["dim"], anchor="end",
               mono=True)
        if sel:
            co(4, yy + 15)
        yy += 30
    fy = y + h - 44
    s.line(x, fy, x + w, fy, "#1a1a1a")
    bw = (w - 24 - 16) / 3
    s.button(x + 12, fy + 8, bw, 28, "Mở terminal tại đây")
    s.button(x + 12 + bw + 8, fy + 8, bw, 28, "Mở trong Files")
    s.button(x + 12 + 2 * (bw + 8), fy + 8, bw, 28, "Vào thùng rác", "destructive")
    co(5, fy + 22)


# ---------------------------------------------------------------- panel Dọn dẹp
def cleaner_panel(s, x, y, w, h, co=None):
    co = co or (lambda n, yy: None)
    yy = panel(s, x, y, w, h, 2)
    yy = subswitch(s, x, yy, w, ["Dữ liệu rác", "Tiến trình thừa (5)"], 0)
    co(1, yy - 23)
    s.rect(x + 12, yy, w - 24, 74, C["card"], 8)
    s.text(x + 24, yy + 28, "Tìm thấy 14,8 GB có thể dọn", 16, weight=700)
    s.text(x + 24, yy + 50, "Đang chọn 9,6 GB · quét lúc 14:02 · 6,8 giây", 11.5, C["dim"])
    s.button(x + w - 24 - 84, yy + 22, 84, 30, "⟳ Quét", "suggested")
    co(2, yy + 37)
    yy += 86
    A, B, M = ("An toàn", C["green"]), ("Cân nhắc", C["yellow"]), ("Chọn tay", C["orange"])
    rows = [(True, "▸", "Thùng rác", "", "1,2 GB", A, 0),
            (True, "▸", "Thumbnail cache", "", "340 MB", A, 0),
            (True, "▸", "APT cache và gói thừa", "admin", "2,1 GB", A, 0),
            (True, "▸", "Journal log cũ hơn 7 ngày", "admin", "1,8 GB", A, 0),
            (True, "▸", "Bản snap cũ (disabled)", "admin", "2,9 GB", A, 0),
            (True, "▾", "Cache pip / npm / yarn", "", "1,26 GB", A, 0),
            (True, "", "npm   ~/.npm/_cacache", "", "720 MB", None, 1),
            (True, "", "pip   ~/.cache/pip", "", "310 MB", None, 1),
            (True, "", "yarn  ~/.cache/yarn", "", "230 MB", None, 1),
            (False, "▸", "Cache trình duyệt", "", "1,9 GB", B, 0),
            (False, "▸", "~/.cache không dùng > 30 ngày", "", "2,2 GB", B, 0),
            (False, "▸", "Docker image / volume treo", "", "1,1 GB", M, 0)]
    for on, car, name, tag, size, safety, ind in rows:
        cx = x + 14 + ind * 26
        s.check(cx, yy + 7, on)
        if car:
            s.text(cx + 24, yy + 19.5, car, 11, C["dim"])
        s.text(cx + (40 if not ind else 26), yy + 19.5, name, 12.5 if not ind else 12, C["text"] if not ind else C["dim"],
               600 if not ind else 400, mono=bool(ind))
        if tag:
            s.pill(cx + 40 + len(name) * 7.0 + 8, yy + 6, "admin", C["accent"])
        s.text(x + w - 96, yy + 19.5, size, 12.5, anchor="end", mono=True)
        if safety:
            pw = len(safety[0]) * 6.4 + 14
            s.rect(x + w - 14 - pw, yy + 6, pw, 18, safety[1], 9, op=0.22)
            s.text(x + w - 14 - pw / 2, yy + 19, safety[0], 11, safety[1], 600, "middle")
        if name.startswith("APT"):
            co(3, yy + 15)
        if name.startswith("Cache pip"):
            co(4, yy + 15)
        if name.startswith("Cache trình"):
            co(5, yy + 15)
        yy += 30
    fy = y + h - 44
    s.line(x, fy, x + w, fy, "#1a1a1a")
    s.text(x + 14, fy + 27, "Đã chọn 6 nhóm · 9,6 GB", 11.5, C["dim"])
    s.button(x + w - 12 - 110, fy + 8, 110, 28, "Dọn 9,6 GB", "destructive")
    s.button(x + w - 12 - 110 - 92, fy + 8, 84, 28, "Xem trước")
    co(6, fy + 22)


# ---------------------------------------------------------------- panel Tiến trình thừa
def idle_panel(s, x, y, w, h, co=None):
    co = co or (lambda n, yy: None)
    yy = panel(s, x, y, w, h, 2)
    yy = subswitch(s, x, yy, w, ["Dữ liệu rác", "Tiến trình thừa (5)"], 1)
    s.rect(x + 12, yy, w - 24, 62, C["card"], 8)
    s.text(x + 24, yy + 26, "5 tiến trình có vẻ không còn dùng", 15, weight=700)
    s.text(x + 24, yy + 46, "Giữ 1,62 GB RAM · đang chọn 4 tiến trình (1,0 GB)", 11.5, C["dim"])
    co(1, yy + 31)
    yy += 74
    rows = [(True, "node  vite --port 5173", "PID 48213 · ~/work/shop-fe · cổng :5173", "Mồ côi", C["orange"],
             "Terminal mẹ đã đóng 3 ngày trước", "412 MB"),
            (True, "node  vite --port 5174", "PID 51877 · ~/work/shop-fe · cổng :5174", "Trùng", C["yellow"],
             "Instance thứ 2 của cùng project", "398 MB"),
            (True, "python3  manage.py runserver", "PID 40112 · ~/work/api · cổng :8000", "Ngủ lâu", C["accent"],
             "CPU 0% suốt 26 giờ, không có kết nối", "190 MB"),
            (False, "Unity Hub", "PID 9120 · không có cửa sổ nào", "Ngủ lâu", C["accent"],
             "CPU 0% suốt 9 giờ", "620 MB"),
            (True, "sh  <defunct>", "PID 33901 · cha: make (PID 33880)", "Zombie", C["red"],
             "Đã thoát nhưng tiến trình cha chưa thu dọn", "0 MB")]
    for i, (on, name, meta, tag, col, why, ram) in enumerate(rows):
        s.rect(x + 12, yy, w - 24, 78, C["card"], 8)
        s.check(x + 24, yy + 13, on)
        s.text(x + 50, yy + 26, name, 13, weight=600, mono=True)
        s.text(x + w - 24, yy + 26, ram, 13, weight=700, anchor="end", mono=True)
        s.text(x + 50, yy + 45, meta, 11.5, C["dim"])
        pw = s.pill(x + 50, yy + 53, tag, col)
        s.text(x + 50 + pw + 8, yy + 66.5, why, 11.5, C["text"])
        if i == 0:
            co(2, yy + 20)
            co(3, yy + 62)
        if i == 3:
            co(4, yy + 20)
        yy += 86
    s.text(x + 14, yy + 14, "Gửi SIGTERM trước; sau 5 giây chưa thoát mới hỏi buộc dừng.", 11.5, C["dim"])
    fy = y + h - 44
    s.line(x, fy, x + w, fy, "#1a1a1a")
    s.button(x + 12, fy + 8, 150, 28, "Không gợi ý mục này nữa")
    s.button(x + w - 12 - 170, fy + 8, 170, 28, "Kết thúc 4 tiến trình", "destructive")
    co(5, fy + 22)


# ---------------------------------------------------------------- panel Files (SSH)
def files_panel(s, x, y, w, h, co=None, drop=False):
    co = co or (lambda n, yy: None)
    yy = panel(s, x, y, w, h, 3)
    s.rect(x + 12, yy, w - 24, 44, C["card"], 8)
    s.circle(x + 28, yy + 22, 5, C["green"])
    s.text(x + 42, yy + 19, "deploy@prod-api", 13, weight=700)
    s.text(x + 42, yy + 35, "10.0.3.21 · dùng chung kết nối của tab 2", 11, C["dim"])
    s.button(x + w - 24 - 76, yy + 8, 76, 28, "Ngắt", "normal")
    co(1, yy + 22)
    yy += 54
    for i, g in enumerate(["↑", "⟳", "⌂"]):
        s.rect(x + 12 + i * 34, yy, 28, 28, C["card"], 6)
        s.text(x + 26 + i * 34, yy + 19, g, 13, C["text"], 400, "middle")
    pw = w - 24 - 102 - 122
    s.rect(x + 12 + 102, yy, pw, 28, C["card"], 6)
    s.text(x + 12 + 112, yy + 18.5, "/var/www/app", 12.5, mono=True)
    s.rect(x + w - 12 - 114, yy, 114, 28, C["accent"], 6, op=0.3)
    s.text(x + w - 12 - 57, yy + 18.5, "⇄ Theo terminal", 12, C["text"], 600, "middle")
    co(2, yy + 14)
    yy += 36
    bw = (w - 24 - 24) / 4
    for i, (l, k) in enumerate([("↑ Tải lên", "suggested"), ("↓ Tải về", "normal"), ("Thư mục mới", "normal"),
                                ("Hiện file ẩn", "normal")]):
        s.button(x + 12 + i * (bw + 8), yy, bw, 28, l, k, 12)
    co(3, yy + 14)
    yy += 38
    c_size, c_time = x + w - 108, x + w - 14
    s.text(x + 14, yy + 14, "Tên ▴", 11.5, C["text"], 700)
    s.text(c_size, yy + 14, "Kích thước", 11.5, C["dim"], 600, "end")
    s.text(c_time, yy + 14, "Sửa lúc", 11.5, C["dim"], 600, "end")
    s.line(x + 12, yy + 22, x + w - 12, yy + 22)
    yy += 26
    list_top = yy
    rows = [("d", "config", "—", "02/12 09:14", False), ("d", "logs", "—", "16/12 13:58", False),
            ("d", "node_modules", "—", "11/12 17:02", False), ("d", "src", "—", "15/12 22:40", False),
            ("f", ".env", "1,2 KB", "02/12 09:10", False), ("f", "app.log", "48 MB", "16/12 14:01", False),
            ("f", "backup-2026-12-15.sql.gz", "1,3 GB", "15/12 03:00", True),
            ("f", "docker-compose.yml", "2,4 KB", "28/11 10:22", False),
            ("f", "package.json", "1,9 KB", "11/12 17:01", False)]
    for kind, name, size, tm, sel in rows:
        if sel:
            s.rect(x + 6, yy, w - 12, 27, C["sel"], 6)
            co(4, yy + 13)
        if kind == "d":
            s.rect(x + 16, yy + 8, 15, 11, C["accent"], 2)
            s.rect(x + 16, yy + 6, 7, 4, C["accent"], 1)
        else:
            s.rect(x + 18, yy + 6, 11, 14, "none", 1.5, C["dim"], 1.3)
        s.text(x + 40, yy + 18, name, 12.5, weight=600 if kind == "d" else 400)
        s.text(c_size, yy + 18, size, 12, C["dim"] if size == "—" else C["text"], anchor="end", mono=True)
        s.text(c_time, yy + 18, tm, 11.5, C["dim"], anchor="end", mono=True)
        yy += 27
    if drop:
        s.rect(x + 12, list_top + 2, w - 24, yy - list_top - 6, C["accent"], 10, op=0.16)
        s.rect(x + 12, list_top + 2, w - 24, yy - list_top - 6, "none", 10, C["accent"], 2, dash="7 5")
        s.rect(x + 60, (list_top + yy) / 2 - 20, 280, 38, "#16304f", 19, C["accent"])
        s.text(x + 200, (list_top + yy) / 2 + 4, "Thả để tải lên /var/www/app", 13, C["text"], 700, "middle")
    # hàng đợi truyền file
    qy = y + h - 190
    s.line(x, qy, x + w, qy, "#1a1a1a")
    s.text(x + 14, qy + 22, "Truyền file", 12.5, weight=700)
    s.text(x + 92, qy + 22, "1 đang chạy · 1 xong · 1 lỗi", 11.5, C["dim"])
    s.text(x + w - 14, qy + 22, "Xoá mục đã xong", 11.5, C["accent"], anchor="end")
    co(5, qy + 18)
    ty = qy + 34
    s.rect(x + 12, ty, w - 24, 48, C["card"], 8)
    s.text(x + 24, ty + 19, "↓", 14, C["accent"], 700)
    s.text(x + 42, ty + 19, "backup-2026-12-15.sql.gz", 12.5)
    s.text(x + w - 46, ty + 19, "62% · 11,2 MB/s · còn 0:45", 11.5, C["dim"], anchor="end")
    s.text(x + w - 28, ty + 20, "×", 15, C["dim"], anchor="middle")
    s.bar(x + 24, ty + 31, w - 48, 6, .62, C["accent"])
    ty += 54
    s.rect(x + 12, ty, w - 24, 34, C["card"], 8)
    s.text(x + 24, ty + 22, "↑", 14, C["green"], 700)
    s.text(x + 42, ty + 22, "dist.tar.gz", 12.5)
    s.text(x + w - 24, ty + 22, "✓ 84 MB · 6 giây", 11.5, C["green"], anchor="end")
    ty += 40
    s.rect(x + 12, ty, w - 24, 34, C["card"], 8)
    s.text(x + 24, ty + 22, "↑", 14, C["red"], 700)
    s.text(x + 42, ty + 22, "nginx.conf", 12.5)
    s.text(x + 122, ty + 22, "Permission denied", 11.5, C["red"])
    s.button(x + w - 24 - 70, ty + 5, 70, 24, "Thử lại", "normal", 11.5)
    co(6, ty + 17)


# ================================================================ các hình
P = C["purple"]; G = C["green"]; D = C["dim"]; T = C["text"]; A = C["accent"]; Y = C["yellow"]


def fig_main():
    s = Svg(1320, 800)
    x, y, w, h = 40, 24, 1240, 752
    cx, cy, cw, ch = window(s, x, y, w, h, ["~/Documents/unity", "ssh prod-api", "htop"], 0)
    pw = 470
    lines = [
        [("anhhoang@dev", G), (":", T), ("~/Documents/unity", A), ("$ ", T), ("git status -sb", T)],
        [("## main...origin/main", T)],
        [(" M ", C["red"]), ("Assets/_Game/Scripts/Enemy/EnemyAI.cs", T)],
        [(" M ", C["red"]), ("Assets/_Game/Scripts/Player/MeleeAttack.cs", T)],
        [("?? ", C["red"]), ("Assets/_Game/Scenes/BaiTap.unity", T)],
        [("anhhoang@dev", G), (":", T), ("~/Documents/unity", A), ("$ ", T), ("du -sh Library Temp", T)],
        [("18G     Library", T)],
        [("2.3G    Temp", T)],
        [("anhhoang@dev", G), (":", T), ("~/Documents/unity", A), ("$ ", T), ("free -h", T)],
        [("               total        used        free      shared", T)],
        [("Mem:            15Gi       9.1Gi       1.2Gi       612Mi", T)],
        [("Swap:          2.0Gi       410Mi       1.6Gi", T)],
        [("anhhoang@dev", G), (":", T), ("~/Documents/unity", A), ("$ ", T), ("█", T)],
    ]
    terminal(s, cx + 1, cy, cw - pw - 1, ch, lines)
    monitor_panel(s, cx + cw - pw, cy, pw - 1, ch)
    statusbar(s, x + 1, y + h - 30, w - 2)
    s.badge(x + 142, y + 46, 1)       # tab
    s.badge(x + 620, y + 46, 2)       # nút +
    s.badge(x + w - 150, y + 46, 3)   # nút bật panel
    s.badge(x + 380, y + 330, 4)      # vùng terminal
    s.badge(cx + cw - pw, cy + 26, 5)  # bộ chuyển panel
    s.badge(x + 310, y + h - 30, 6)   # thanh trạng thái
    s.badge(x + w - 240, y + h - 30, 7)  # cảnh báo
    s.badge(x + 27, y + 46, 8)        # nút Hosts
    s.save("01-main-window.svg")


def fig_panel(fn, name, h=780, **kw):
    s = Svg(640, h + 40)
    x, y, w = 70, 20, 520
    s.rect(x - 1, y - 1, w + 2, h + 2, C["panel"], 0, C["border"])
    fn(s, x, y, w, h, co=lambda n, yy: s.badge(x - 26, yy, n), **kw)
    s.save(name)


def fig_ssh():
    s = Svg(1320, 800)
    x, y, w, h = 40, 24, 1240, 752
    cx, cy, cw, ch = window(s, x, y, w, h, ["~/Documents/unity", "ssh prod-api", "htop"], 1)
    pw = 500
    R = C["yellow"]
    lines = [
        [("anhhoang@dev", G), (":", T), ("~", A), ("$ ", T), ("ssh prod-api", T)],
        [("Welcome to Ubuntu 24.04.1 LTS (GNU/Linux 6.8.0-49-generic x86_64)", T)],
        [("Last login: Wed Dec 16 13:41:07 2026 from 113.190.22.8", D)],
        [("deploy@prod-api", R), (":", T), ("~", A), ("$ ", T), ("cd /var/www/app", T)],
        [("deploy@prod-api", R), (":", T), ("/var/www/app", A), ("$ ", T), ("ls", T)],
        [("config", A), ("  ", T), ("logs", A), ("  ", T), ("node_modules", A), ("  ", T), ("src", A),
         ("  app.log  backup-2026-12-15.sql.gz", T)],
        [("docker-compose.yml  package.json", T)],
        [("deploy@prod-api", R), (":", T), ("/var/www/app", A), ("$ ", T), ("tail -2 app.log", T)],
        [("[14:01:22] GET /api/health 200 3ms", T)],
        [("[14:01:25] POST /api/orders 201 48ms", T)],
        [("deploy@prod-api", R), (":", T), ("/var/www/app", A), ("$ ", T), ("█", T)],
    ]
    terminal(s, cx + 1, cy, cw - pw - 1, ch, lines)
    # gợi ý kéo thả vào terminal
    tw = cw - pw - 1
    s.rect(cx + 60, cy + ch - 150, tw - 120, 92, "#16304f", 12, C["accent"], 1.5, dash="7 5")
    s.text(cx + 1 + tw / 2, cy + ch - 112, "Kéo file từ máy bạn thả vào terminal hoặc panel Files", 13.5, T, 700,
           "middle")
    s.text(cx + 1 + tw / 2, cy + ch - 88, "→ tải lên thư mục remote đang mở, không cần gõ scp", 12.5, D, 400, "middle")
    files_panel(s, cx + cw - pw, cy, pw - 1, ch, drop=False)
    statusbar(s, x + 1, y + h - 30, w - 2, transfer="↓ 1 file · 62%", warn=None)
    s.badge(x + 332, y + 46, 1)
    s.badge(cx + 60, cy + ch - 150, 2)
    s.badge(cx + cw - pw, cy + 76, 3)
    s.badge(cx + cw - pw, cy + 300, 4)
    s.badge(cx + cw - pw, cy + ch - 150, 5)
    s.badge(x + 600, y + h - 30, 6)
    s.save("07-ssh-files.svg")


def dialog(s, x, y, w, h, title):
    s.rect(x + 4, y + 6, w, h, "#000", 14, op=0.4)
    s.rect(x, y, w, h, "#383838", 14, C["border"])
    s.text(x + w / 2, y + 36, title, 16, weight=700, anchor="middle")


def fig_dialogs():
    s = Svg(1320, 470)
    # A. xác nhận dọn rác
    x, y, w, h = 30, 40, 410, 390
    dialog(s, x, y, w, h, "Dọn 9,6 GB?")
    s.badge(x, y, "A")
    s.text(x + w / 2, y + 60, "6 nhóm · 48.212 file và thư mục", 12.5, D, anchor="middle")
    rows = [("Thùng rác", "1,2 GB", "xoá hẳn"), ("Thumbnail cache", "340 MB", "xoá hẳn"),
            ("APT cache và gói thừa", "2,1 GB", "cần mật khẩu"), ("Journal log cũ", "1,8 GB", "cần mật khẩu"),
            ("Bản snap cũ", "2,9 GB", "cần mật khẩu"), ("Cache pip / npm / yarn", "1,26 GB", "xoá hẳn")]
    yy = y + 78
    s.rect(x + 20, yy, w - 40, len(rows) * 28 + 8, C["card"], 8)
    for n, sz, how in rows:
        s.text(x + 34, yy + 23, n, 12.5)
        s.text(x + w - 130, yy + 23, sz, 12.5, anchor="end", mono=True)
        s.text(x + w - 34, yy + 23, how, 11.5, A if "mật" in how else D, anchor="end")
        yy += 28
    yy += 20
    s.text(x + 24, yy + 10, "Bạn sẽ được hỏi mật khẩu một lần cho 3 nhóm cần quyền admin.", 11.5, D)
    s.text(x + 24, yy + 28, "Các mục này không khôi phục được sau khi dọn.", 11.5, C["orange"])
    s.button(x + 20, y + h - 56, (w - 52) / 2, 36, "Huỷ")
    s.button(x + 32 + (w - 52) / 2, y + h - 56, (w - 52) / 2, 36, "Dọn 9,6 GB", "destructive")
    # B. trùng tên file
    x, y, w, h = 470, 40, 410, 390
    dialog(s, x, y, w, h, "File đã tồn tại")
    s.badge(x, y, "B")
    s.text(x + w / 2, y + 60, "/var/www/app/nginx.conf", 12.5, D, anchor="middle", mono=True)
    for i, (t, sz, tm, col) in enumerate([("Trên server", "2,1 KB", "sửa 28/11 10:22", C["card"]),
                                           ("File bạn tải lên", "2,4 KB", "sửa 16/12 13:50 · mới hơn", C["sel"])]):
        cy = y + 80 + i * 66
        s.rect(x + 20, cy, w - 40, 58, col, 8)
        s.text(x + 34, cy + 24, t, 12.5, weight=700)
        s.text(x + 34, cy + 44, f"{sz} · {tm}", 11.5, D)
    s.check(x + 24, y + 226, False)
    s.text(x + 48, y + 239, "Áp dụng cho 3 file trùng tên còn lại", 12.5)
    bw = (w - 40 - 16) / 3
    s.button(x + 20, y + h - 104, w - 40, 36, "Ghi đè", "suggested")
    s.button(x + 20, y + h - 56, bw, 36, "Bỏ qua")
    s.button(x + 28 + bw, y + h - 56, bw, 36, "Giữ cả hai")
    s.button(x + 36 + 2 * bw, y + h - 56, bw, 36, "Huỷ tất cả")
    # C. tiến trình không chịu thoát
    x, y, w, h = 910, 40, 380, 390
    dialog(s, x, y, w, h, "Tiến trình chưa thoát")
    s.badge(x, y, "C")
    s.rect(x + 20, y + 58, w - 40, 76, C["card"], 8)
    s.text(x + 34, y + 84, "node  vite --port 5173", 13, weight=600, mono=True)
    s.text(x + 34, y + 104, "PID 48213 · 412 MB RAM", 11.5, D)
    s.text(x + 34, y + 122, "Đã gửi SIGTERM 5 giây trước", 11.5, C["orange"])
    for i, t in enumerate(["Buộc dừng sẽ không cho tiến trình kịp lưu", "dữ liệu hay dọn file tạm. Chỉ nên dùng khi",
                           "bạn chắc là nó đã treo."]):
        s.text(x + 24, y + 164 + i * 19, t, 12.5, T)
    s.button(x + 20, y + h - 104, w - 40, 36, "Chờ thêm 10 giây")
    s.button(x + 20, y + h - 56, (w - 52) / 2, 36, "Để yên")
    s.button(x + 32 + (w - 52) / 2, y + h - 56, (w - 52) / 2, 36, "Buộc dừng", "destructive")
    s.save("08-dialogs.svg")


def box(s, x, y, w, h, title, lines=(), col=C["card"], stroke=C["border"], tcol=T):
    s.rect(x, y, w, h, col, 10, stroke, 1.5)
    s.text(x + w / 2, y + 24, title, 13.5, tcol, 700, "middle")
    for i, l in enumerate(lines):
        s.text(x + w / 2, y + 45 + i * 17, l, 11.5, D, 400, "middle", mono=l.startswith("$") or l.startswith("ssh "))


def fig_ssh_flow():
    s = Svg(1320, 560)
    s.text(40, 40, "Máy của bạn (TermDeck)", 15, T, 700)
    s.rect(30, 54, 800, 476, "none", 14, C["border"], 1.5, dash="6 5")
    s.text(900, 40, "Server", 15, T, 700)
    s.rect(890, 54, 400, 476, "none", 14, C["border"], 1.5, dash="6 5")
    box(s, 60, 84, 330, 92, "Tab terminal (VTE)", ["bash + shell hook của TermDeck", "bạn gõ:  ssh prod-api"])
    box(s, 470, 84, 330, 92, "Hàm bọc ssh()", ["thêm ControlMaster=auto, ControlPersist=10m",
                                               "ControlPath=$XDG_RUNTIME_DIR/termdeck/cm-%C"])
    box(s, 470, 232, 330, 92, "Tiến trình ssh (master)", ["giữ 1 kết nối TCP đã xác thực",
                                                        "mở socket  cm-3f9a…  trên máy bạn"], "#1f3f66", A)
    box(s, 60, 232, 330, 92, "SshWatcher", ["mỗi 1 giây: tiến trình foreground của tab",
                                            "là ssh?  →  đọc host từ /proc/<pid>/cmdline"])
    box(s, 60, 400, 330, 100, "Panel Files + hàng đợi truyền", ["paramiko SFTPClient",
                                                                "đọc/ghi qua stdin/stdout của tiến trình con"])
    box(s, 470, 400, 330, 100, "Tiến trình ssh (slave)", ["ssh -S cm-3f9a… -s prod-api sftp",
                                                        "không hỏi mật khẩu, không bắt tay lại"])
    box(s, 930, 232, 320, 92, "sshd", ["1 kết nối, nhiều kênh (channel)"], "#1f3f66", A)
    box(s, 930, 84, 320, 92, "Kênh 1: shell", ["bash của bạn trên server"])
    box(s, 930, 400, 320, 100, "Kênh 2..n: sftp-server", ["liệt kê, tải lên, tải về, đổi tên, xoá"])
    s.arrow(390, 130, 468, 130, T); s.badge(430, 130, 1)
    s.arrow(635, 176, 635, 230, T); s.badge(635, 204, 2)
    s.arrow(800, 278, 928, 278, A, 2.5); s.badge(864, 278, 3)
    s.arrow(1090, 232, 1090, 178, T)
    s.arrow(225, 176, 225, 230, D, dash="5 4"); s.badge(225, 204, 4)
    s.arrow(225, 324, 225, 398, T); s.badge(225, 362, 5)
    s.arrow(390, 450, 468, 450, T); s.badge(430, 450, 6)
    s.arrow(635, 400, 635, 326, A, 2.5); s.badge(635, 362, 7)
    s.arrow(1090, 324, 1090, 398, T); s.badge(1090, 362, 8)
    s.save("09-ssh-flow.svg")


def fig_arch():
    s = Svg(1320, 600)
    layers = [("Giao diện (GTK4 / libadwaita) — termdeck/ui, termdeck/window.py", 30, 150),
              ("Dịch vụ (Python thuần, không import GTK, test bằng pytest)", 220, 190),
              ("Hệ thống", 450, 120)]
    for t, y, h in layers:
        s.rect(30, y, 1260, h, "none", 14, C["border"], 1.5, dash="6 5")
    ui = [("TerminalTab", ["VTE, tab, chia đôi", "kéo thả file"]),
          ("MonitorPanel · StatusBar", ["biểu đồ, bảng tiến trình", "cảnh báo"]),
          ("DiskPanel", ["phân vùng, cây thư mục"]), ("CleanerPanel · Dữ liệu rác", ["quét, xem trước, dọn"]),
          ("CleanerPanel · Tiến trình", ["gợi ý tiến trình thừa"]),
          ("FilesPanel", ["duyệt file remote", "hàng đợi truyền"])]
    sv = [("ShellHook / SshWatcher", ["bọc ssh, phát hiện host"]),
          ("ProcessSampler", ["lấy mẫu 2 giây", "gộp theo ứng dụng"]),
          ("DiskScanner", ["quét thư mục, huỷ được", "cache kết quả"]),
          ("CleanerEngine", ["rules.py: danh sách", "đường dẫn cho phép"]),
          ("IdleDetector", ["zombie, mồ côi", "ngủ lâu, trùng"]),
          ("SshMux / SftpClient", ["TransferQueue", "tiếp tục khi đứt"])]
    sysb = ["PTY / bash", "psutil  ·  /proc", "Hệ thống file · Gio", "pkexec termdeck-helper", "Tín hiệu (os.kill)",
            "OpenSSH (ssh, sftp)"]
    for i in range(6):
        xx = 145 + i * 205
        s.arrow(xx, 164, xx, 260, D)
        s.arrow(xx, 398, xx, 490, D)
    for t, y, h in layers:
        s.rect(44, y + 10, len(t) * 7.6 + 16, 24, C["page"])
        s.text(50, y + 26, t, 13.5, T, 700)
    for i, (t, l) in enumerate(ui):
        box(s, 50 + i * 205, 70, 190, 92, t, l)
    for i, (t, l) in enumerate(sv):
        box(s, 50 + i * 205, 262, 190, 92, t, l, "#1f3f66", A)
    s.rect(50, 368, 1215, 28, C["card"], 8)
    s.text(657, 387, "EventBus: dịch vụ chạy ở luồng nền, đẩy kết quả về luồng UI bằng GLib.idle_add — UI không bao giờ bị đứng",
           12, D, 400, "middle")
    for i, t in enumerate(sysb):
        s.rect(50 + i * 205, 492, 190, 56, C["card"], 10, C["border"], 1.5)
        s.text(145 + i * 205, 525, t, 12.5, T, 600, "middle")
    s.save("10-architecture.svg")


def fig_layouts():
    s = Svg(1320, 330)
    modes = [("Panel bên phải (mặc định)", "r"), ("Panel bên dưới", "b"), ("Ẩn panel — chỉ terminal", "n"),
             ("Chia đôi terminal + panel", "s")]
    for i, (t, m) in enumerate(modes):
        x, y, w, h = 30 + i * 320, 30, 300, 220
        s.rect(x, y, w, h, C["win"], 10, C["border"], 1.5)
        s.rect(x, y, w, 24, C["head"], 10); s.rect(x, y + 12, w, 12, C["head"])
        s.rect(x + 1, y + h - 16, w - 2, 15, C["head"], 8)
        bx, by, bw, bh = x + 1, y + 24, w - 2, h - 40
        if m == "r":
            s.rect(bx, by, bw * .6, bh, C["term"]); s.rect(bx + bw * .6, by, bw * .4, bh, C["panel"])
            s.text(bx + bw * .3, by + bh / 2 + 4, "Terminal", 12.5, D, 400, "middle")
            s.text(bx + bw * .8, by + bh / 2 + 4, "Panel", 12.5, D, 400, "middle")
        elif m == "b":
            s.rect(bx, by, bw, bh * .55, C["term"]); s.rect(bx, by + bh * .55, bw, bh * .45, C["panel"])
            s.text(bx + bw / 2, by + bh * .3, "Terminal", 12.5, D, 400, "middle")
            s.text(bx + bw / 2, by + bh * .8, "Panel", 12.5, D, 400, "middle")
        elif m == "n":
            s.rect(bx, by, bw, bh, C["term"])
            s.text(bx + bw / 2, by + bh / 2 + 4, "Terminal", 12.5, D, 400, "middle")
        else:
            s.rect(bx, by, bw * .6, bh, C["term"]); s.rect(bx + bw * .6, by, bw * .4, bh, C["panel"])
            s.line(bx, by + bh / 2, bx + bw * .6, by + bh / 2, C["border"], 2)
            s.text(bx + bw * .3, by + bh * .28, "Terminal A", 12.5, D, 400, "middle")
            s.text(bx + bw * .3, by + bh * .78, "Terminal B", 12.5, D, 400, "middle")
            s.text(bx + bw * .8, by + bh / 2 + 4, "Panel", 12.5, D, 400, "middle")
        s.text(x + w / 2, y + h + 28, t, 13, T, 600, "middle")
    s.text(660, 312, "Panel rộng 360–640 px, kéo mép để đổi; cửa sổ hẹp hơn 900 px thì panel tự chuyển xuống dưới.",
           12, D, 400, "middle")
    s.save("02-layouts.svg")



# ---------------------------------------------------------------- thanh Hosts
def host_row(s, x, y, w, label, sub, color, state=None, sel=False, right=None):
    if sel:
        s.rect(x + 6, y, w - 12, 44, C["sel"], 7)
    s.rect(x + 14, y + 8, 28, 28, color, 7, op=0.28)
    s.text(x + 28, y + 26.5, label[:2].upper(), 11, color, 700, "middle")
    s.text(x + 52, y + 19, label, 13, weight=600)
    s.text(x + 52, y + 35, sub, 11, C["dim"], mono=True)
    if state == "on":
        s.circle(x + w - 20, y + 22, 4.5, C["green"])
    if right:
        s.text(x + w - 14, y + 19, right, 10.5, C["dim"], anchor="end")


def hosts_sidebar(s, x, y, w, h, co=None, menu=True):
    co = co or (lambda n, yy: None)
    s.rect(x, y, w, h, C["panel"])
    s.line(x + w, y, x + w, y + h, "#1a1a1a")
    s.text(x + 14, y + 28, "Hosts", 15, weight=700)
    s.button(x + w - 12 - 30, y + 9, 30, 28, "+", "suggested", 16)
    yy = y + 46
    s.rect(x + 12, yy, w - 24, 28, C["card"], 6)
    s.text(x + 22, yy + 18.5, "Tìm host…", 12.5, C["dim"])
    s.text(x + w - 20, yy + 18.5, "Ctrl+Shift+K", 10.5, C["dim"], anchor="end")
    co(2, yy + 14)
    yy += 40

    def section(title, n=None):
        nonlocal yy
        s.text(x + 14, yy + 15, title.upper(), 10.5, C["dim"], 700)
        if n is not None:
            s.text(x + w - 14, yy + 15, str(n), 10.5, C["dim"], anchor="end")
        yy += 24

    section("Gần đây")
    co(3, yy - 12)
    host_row(s, x, yy, w, "prod-api", "deploy@10.0.3.21", C["red"], "on", right=""); yy += 46
    host_row(s, x, yy, w, "staging-web", "ubuntu@10.0.8.14", C["yellow"], right="hôm qua"); yy += 52
    section("▾ Production", 3)
    co(4, yy - 12)
    host_row(s, x, yy, w, "prod-api", "deploy@10.0.3.21", C["red"], "on"); co(5, yy + 22); yy += 46
    sel_y = yy
    host_row(s, x, yy, w, "prod-db", "postgres@10.0.3.40", C["red"], sel=True); yy += 46
    host_row(s, x, yy, w, "prod-worker", "deploy@10.0.3.22", C["red"]); yy += 52
    section("▸ Staging", 2)
    section("▾ Cá nhân", 1)
    host_row(s, x, yy, w, "pi-home", "pi@192.168.1.50:2222", C["green"]); yy += 52
    section("Chưa lưu", 1)
    co(7, yy - 12)
    host_row(s, x, yy, w, "54.169.12.7", "ubuntu@54.169.12.7", C["dim"])
    s.button(x + w - 12 - 50, yy + 9, 50, 26, "Lưu", "normal", 11.5)
    fy = y + h - 40
    s.line(x, fy, x + w, fy, "#1a1a1a")
    s.text(x + 14, fy + 25, "Nhập từ ~/.ssh/config", 12, C["accent"])
    s.text(x + w - 14, fy + 25, "6 host", 11.5, C["dim"], anchor="end")
    co(8, fy + 20)
    if menu:
        mx, my = x + w + 12, sel_y + 8
        items = ["Kết nối", "Kết nối ở tab chia đôi", "Chỉ mở Files (không mở shell)", None, "Sửa…", "Nhân đôi",
                 "Sao chép lệnh ssh", None, "Xoá"]
        mh = sum(26 if i else 9 for i in items) + 12
        s.rect(mx + 3, my + 4, 244, mh, "#000", 9, op=0.35)
        s.rect(mx, my, 244, mh, "#3a3a3a", 9, C["border"])
        iy = my + 6
        for it in items:
            if it is None:
                s.line(mx + 8, iy + 4.5, mx + 236, iy + 4.5); iy += 9; continue
            s.text(mx + 14, iy + 17.5, it, 12.5, C["red"] if it == "Xoá" else C["text"],
                   700 if it == "Kết nối" else 400)
            iy += 26
        return mx, my
    return None


def fig_hosts():
    s = Svg(1320, 800)
    x, y, w, h = 40, 24, 1240, 752
    cx, cy, cw, ch = window(s, x, y, w, h, ["~/Documents/unity", "ssh prod-api", "ssh prod-db"], 2, hosts_open=True)
    sw_ = 270
    R = C["yellow"]
    lines = [
        [("Đang kết nối tới ", D), ("prod-db", T), (" (postgres@10.0.3.40) qua jump host ", D), ("bastion", T), ("…", D)],
        [("Welcome to Ubuntu 24.04.1 LTS (GNU/Linux 6.8.0-49-generic x86_64)", T)],
        [("Last login: Tue Dec 15 09:12:44 2026 from 10.0.1.5", D)],
        [("postgres@prod-db", R), (":", T), ("~", A), ("$ ", T), ("df -h /var/lib/postgresql", T)],
        [("Filesystem      Size  Used Avail Use% Mounted on", T)],
        [("/dev/nvme1n1    500G  312G  188G  63% /var/lib/postgresql", T)],
        [("postgres@prod-db", R), (":", T), ("~", A), ("$ ", T), ("█", T)],
    ]
    terminal(s, cx + sw_ + 1, cy, cw - sw_ - 2, ch, lines)
    pos = {}
    def co(n, yy):
        pos[n] = yy
    m = hosts_sidebar(s, cx + 1, cy, sw_, ch, co)
    statusbar(s, x + 1, y + h - 30, w - 2, warn=None)
    s.badge(x + 27, y + 46, 1)
    for n in (2, 3, 4, 5, 7, 8):
        s.badge(cx + 1, pos[n], n)
    s.badge(m[0] + 244, m[1] + 18, 6)
    s.badge(x + 520, y + 46, 9)
    s.save("11-hosts.svg")


def field(s, x, y, w, label, value, mono=False, dim=False, h=32):
    s.text(x, y + 12, label, 11.5, C["dim"])
    s.rect(x, y + 20, w, h, "#2a2a2a", 6, C["border"])
    s.text(x + 10, y + 20 + h / 2 + 4.5, value, 12.5, C["dim"] if dim else C["text"], mono=mono)


def fig_host_editor():
    s = Svg(1320, 720)
    # ---- A. hộp thoại sửa host
    x, y, w, h = 40, 30, 560, 660
    dialog(s, x, y, w, h, "Sửa host")
    s.badge(x, y, "A")
    ix, iw = x + 28, w - 56
    yy = y + 58
    field(s, ix, yy, iw, "Tên hiển thị", "prod-api"); s.badge(x, yy + 36, 1); yy += 62
    field(s, ix, yy, iw - 250, "Địa chỉ", "10.0.3.21", mono=True)
    field(s, ix + iw - 238, yy, 130, "Người dùng", "deploy", mono=True)
    field(s, ix + iw - 96, yy, 96, "Cổng", "22", mono=True)
    s.badge(x, yy + 36, 2); yy += 62
    s.text(ix, yy + 12, "Xác thực", 11.5, C["dim"])
    seg = iw / 3
    s.rect(ix, yy + 20, iw, 32, "#2a2a2a", 6, C["border"])
    for i, l in enumerate(["Khoá SSH", "Mật khẩu", "SSH agent / mặc định"]):
        if i == 1:
            s.rect(ix + i * seg + 2, yy + 22, seg - 4, 28, C["accent"], 5)
        s.text(ix + i * seg + seg / 2, yy + 41, l, 12.5, C["text"], 600 if i == 1 else 400, "middle")
    s.badge(x, yy + 36, 3); yy += 62
    field(s, ix, yy, iw - 96, "Mật khẩu", "••••••••••••")
    s.button(ix + iw - 86, yy + 20, 86, 32, "Hiện")
    yy += 60
    s.check(ix, yy, True)
    s.text(ix + 26, yy + 13, "Lưu trong GNOME Keyring (mã hoá bằng mật khẩu đăng nhập máy)", 12.5)
    s.badge(x, yy + 8, 4); yy += 32
    field(s, ix, yy, iw - 190, "Nhóm", "Production  ▾")
    s.text(ix + iw - 176, yy + 12, "Màu", 11.5, C["dim"])
    for i, c in enumerate([C["red"], C["orange"], C["yellow"], C["green"], C["accent"], C["purple"]]):
        s.circle(ix + iw - 164 + i * 30, yy + 36, 10, c)
        if i == 0:
            s.circle(ix + iw - 164, yy + 36, 14, "none", C["text"], 2)
    s.badge(x, yy + 36, 5); yy += 66
    s.text(ix, yy + 12, "▾ Nâng cao", 12.5, C["text"], 700)
    s.badge(x, yy + 8, 6); yy += 22
    field(s, ix, yy, iw / 2 - 6, "Jump host", "bastion  ▾")
    field(s, ix + iw / 2 + 6, yy, iw / 2 - 6, "Thư mục mở sẵn", "/var/www/app", mono=True)
    yy += 60
    field(s, ix, yy, iw, "Lệnh chạy sau khi kết nối", "ví dụ: cd /var/www/app && git status", dim=True)
    by = y + h - 56
    s.button(ix, by, 86, 36, "Xoá", "destructive")
    s.button(ix + iw - 316, by, 70, 36, "Huỷ")
    s.button(ix + iw - 238, by, 70, 36, "Lưu")
    s.button(ix + iw - 160, by, 160, 36, "Lưu và kết nối", "suggested")
    s.badge(x, by + 18, 7)
    # ---- B. kết nối nhanh
    x, y, w, h = 660, 30, 620, 372
    s.rect(x + 4, y + 6, w, h, "#000", 14, op=0.4)
    s.rect(x, y, w, h, "#383838", 14, C["border"])
    s.badge(x, y, "B")
    s.rect(x + 16, y + 16, w - 32, 40, "#2a2a2a", 8, C["accent"], 1.5)
    s.text(x + 32, y + 41.5, "prod", 15)
    s.line(x + 67, y + 26, x + 67, y + 46, C["text"], 1.5)
    s.text(x + w - 32, y + 41, "Ctrl+Shift+K", 11, C["dim"], anchor="end")
    yy = y + 68
    rows = [("prod-api", "deploy@10.0.3.21", "Production · đang kết nối ở tab 2", C["red"], True),
            ("prod-db", "postgres@10.0.3.40", "Production · qua bastion", C["red"], False),
            ("prod-worker", "deploy@10.0.3.22", "Production", C["red"], False)]
    for label, sub, meta, col, sel in rows:
        if sel:
            s.rect(x + 10, yy, w - 20, 48, C["sel"], 8)
        s.rect(x + 22, yy + 10, 28, 28, col, 7, op=0.28)
        s.text(x + 36, yy + 28.5, label[:2].upper(), 11, col, 700, "middle")
        s.text(x + 62, yy + 21, label, 13.5, weight=600)
        s.text(x + 62, yy + 38, sub, 11.5, C["dim"], mono=True)
        s.text(x + w - 24, yy + 29, meta, 11.5, C["dim"], anchor="end")
        yy += 52
    s.line(x + 16, yy + 4, x + w - 16, yy + 4)
    yy += 12
    s.text(x + 24, yy + 26, "+", 18, C["accent"], 700)
    s.text(x + 62, yy + 21, "Kết nối tới địa chỉ mới", 13.5, weight=600)
    s.text(x + 62, yy + 38, "ssh prod", 11.5, C["dim"], mono=True)
    fy = y + h - 40
    s.line(x, fy, x + w, fy, "#2a2a2a")
    s.text(x + 24, fy + 25, "↵ kết nối   ·   Ctrl+↵ mở ở ô chia đôi   ·   Alt+↵ chỉ mở Files   ·   Esc đóng", 11.5,
           C["dim"])
    # ---- C. lưu host vừa kết nối
    x, y, w, h = 660, 440, 620, 250
    s.rect(x + 4, y + 6, w, h, "#000", 14, op=0.4)
    s.rect(x, y, w, h, "#383838", 14, C["border"])
    s.badge(x, y, "C")
    s.text(x + 24, y + 38, "Lưu host này?", 16, weight=700)
    s.text(x + 24, y + 62, "Bạn vừa đăng nhập thành công bằng lệnh gõ tay trong terminal:", 12.5, C["dim"])
    s.rect(x + 24, y + 76, w - 48, 38, "#2a2a2a", 8)
    s.text(x + 38, y + 100, "ssh -p 2222 -J bastion ubuntu@54.169.12.7", 13, mono=True)
    s.text(x + 24, y + 140, "Lần sau chỉ cần bấm vào host trong thanh Hosts. Mật khẩu không được lưu", 12.5)
    s.text(x + 24, y + 159, "trừ khi bạn tự nhập trong phần Sửa host.", 12.5)
    s.button(x + 24, y + h - 56, 170, 36, "Không hỏi lại host này", "normal", 12)
    s.button(x + w - 24 - 250, y + h - 56, 90, 36, "Để sau")
    s.button(x + w - 24 - 150, y + h - 56, 150, 36, "Lưu host", "suggested")
    s.save("12-host-editor.svg")


if __name__ == "__main__":
    fig_main()
    fig_layouts()
    fig_panel(monitor_panel, "03-monitor.svg", 700)
    fig_panel(disk_panel, "04-disk.svg", 700)
    fig_panel(cleaner_panel, "05-cleaner.svg", 700)
    fig_panel(idle_panel, "06-idle-processes.svg", 700)
    fig_panel(files_panel, "07b-files-panel.svg", 740, drop=True)
    fig_ssh()
    fig_dialogs()
    fig_ssh_flow()
    fig_arch()
    fig_hosts()
    fig_host_editor()
