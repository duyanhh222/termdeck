# TermDeck

Terminal cho Ubuntu, tích hợp:

- theo dõi tiến trình và phần mềm đang ngốn RAM, CPU;
- phân tích chỗ nào đang chiếm ổ đĩa;
- một nút quét ra dữ liệu rác xoá được an toàn và các tiến trình thừa;
- kéo thả file lên/xuống server ngay trong phiên SSH, không cần `scp`;
- lưu lại các host đã SSH, lần sau bấm một lần là vào.

**Trạng thái:** bản 1.0.0 đầu tiên, đã code theo [kế hoạch](docs/PLAN.md); chưa dùng thật hằng ngày. Các điểm khác so với kế hoạch ghi ở cuối file này.

![Cửa sổ chính (mockup)](docs/images/01-main-window.png)

## Chạy

Cần Ubuntu 24.04 (hoặc bản có GTK 4.14, libadwaita 1.5, VTE GTK4):

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-vte-3.91 \
    gir1.2-secret-1 python3-psutil python3-paramiko zenity
python3 -m termdeck                  # chạy thẳng từ thư mục repo, không cần cài
python3 -m termdeck -w ~/project     # mở tab tại thư mục
```

Cài thành gói:

```bash
packaging/build-deb.sh               # ra dist/termdeck_1.0.0_all.deb
sudo apt install ./dist/termdeck_1.0.0_all.deb
```

Khi chạy từ repo, phần dọn rác cần quyền admin gọi `pkexec data/termdeck-helper`. Polkit sẽ hỏi mật khẩu với thông báo chung "chạy chương trình với quyền admin". Bản cài từ `.deb` dùng helper ở `/usr/libexec` (thuộc root) và policy riêng.

## Test

```bash
python3 -m pytest -q    # cần /usr/sbin/sshd (openssh-server) cho test SSH; test tự dựng sshd tạm trên 127.0.0.1
```

Chụp màn hình không cần màn hình thật (Broadway):

```bash
spikes/shot.sh /tmp/main.png --delay 4000 --run clear
spikes/shot.sh /tmp/disk.png --delay 9000 --demo scan-disk --run clear
```

## Tài liệu

- [Kế hoạch chi tiết](docs/PLAN.md): định nghĩa từng màn hình, từng chức năng, kiến trúc và lộ trình.

## Sinh lại hình mockup

```bash
python3 docs/mockups/gen.py     # ghi SVG vào docs/images/
docs/mockups/render.sh          # đổi SVG sang PNG (cần google-chrome)
```

## Khác so với kế hoạch

- **Theo dõi lệnh dài:** VTE 0.76 chưa cho đọc OSC 133, nên app dò tiến trình foreground của PTY mỗi giây. Thư mục hiện tại vẫn lấy từ OSC 7.
- **Kéo file từ panel Files ra Nautilus:** chỉ với file ≤ 20 MB, vì GTK cần dữ liệu ngay lúc thả. File lớn hơn dùng nút "Tải về".
- **Biểu đồ** vẽ bằng GSK, không qua cairo (máy chưa có `python3-gi-cairo`, và gói `.deb` cũng không cần nó).
- **Cache npm/yarn/pnpm** được xoá thẳng thư mục cache, không gọi `npm cache clean`.
- **Ô đường dẫn trong panel Files** chưa có gợi ý tự hoàn thành.
- **Màu host trên tab** hiện bằng chấm màu, không phải dải màu.
- **Quét ổ đĩa:** mỗi thư mục chỉ giữ 20 file lớn nhất (≥ 1 MB); phần còn lại gộp thành một dòng "(N file nhỏ)". Tổng dung lượng vẫn đúng. Nhờ vậy quét cả home 2,8 triệu mục chỉ tốn khoảng 185 MB RAM.
- **Chưa làm:** bản dịch tiếng Anh (`po/`), mục "Mở TermDeck tại đây" trong menu chuột phải của Nautilus.
