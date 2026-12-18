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

## Bản Windows

Windows không có VTE (terminal của GTK), nên bản Windows dùng lại phần lõi Python và có giao diện riêng viết bằng web: `termdeck/web/` (server cục bộ + xterm.js, terminal chạy qua ConPTY), hiển thị trong cửa sổ WebView2.

### Cài trên Windows

Yêu cầu: Windows 10 hoặc 11 bản 64-bit. Không cần cài Python.

1. **Tải bộ cài.** Mở repo trên GitHub, vào tab **Actions**, chọn workflow **Windows build**, mở lần chạy mới nhất có dấu tích xanh. Kéo xuống mục **Artifacts** và tải `TermDeck-Setup`. Phải đăng nhập GitHub bằng tài khoản có quyền vào repo; GitHub giữ artifact 90 ngày.
2. **Giải nén** file `TermDeck-Setup.zip` vừa tải, bên trong có `TermDeck-Setup-1.0.0.exe`.
3. **Chạy `TermDeck-Setup-1.0.0.exe`.** File chưa ký số nên Windows có thể hiện "Windows protected your PC": bấm **More info** rồi **Run anyway**.
4. **Chọn kiểu cài.** Chọn *Install for me only* để cài cho riêng tài khoản đang dùng, không cần quyền admin (vào `%LOCALAPPDATA%\Programs\TermDeck`). Chọn *Install for all users* thì Windows hỏi quyền admin.
5. **Bấm Next cho tới Finish.** Có thể tích ô tạo biểu tượng ngoài Desktop. Ô *Launch TermDeck* ở bước cuối mở ứng dụng ngay.

Lần sau mở TermDeck từ Start Menu.

Nếu mở lên báo thiếu WebView2 (hay gặp trên Windows 10 chưa cập nhật): cài [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) bản *Evergreen Bootstrapper* rồi mở lại.

**Cập nhật:** tải bộ cài mới và chạy đè lên bản cũ, cài đặt và danh sách host được giữ nguyên.

**Gỡ:** Settings → Apps → Installed apps → TermDeck → Uninstall. Dữ liệu riêng không bị xoá theo; muốn xoá hẳn thì xoá hai thư mục dưới đây.

| Thứ | Nơi lưu |
| --- | --- |
| Cài đặt, danh sách host | `%APPDATA%\TermDeck` |
| Trạng thái, file log `termdeck.log` | `%LOCALAPPDATA%\TermDeck` |
| Mật khẩu host | Windows Credential Manager |

Ứng dụng không mở được thì xem `%LOCALAPPDATA%\TermDeck\state\termdeck.log`.

### Chạy từ mã nguồn

Dùng được trên Windows hoặc Linux:

```
pip install -r requirements-windows.txt     # trên Linux bỏ pywinpty, pywebview
python -m termdeck.web                      # mở cửa sổ ứng dụng
python -m termdeck.web --no-window          # chỉ chạy server, in ra URL để mở bằng trình duyệt
```

### Tự build bộ cài trên Windows

```
pip install -r requirements-windows.txt pyinstaller
pyinstaller packaging/windows/termdeck.spec --noconfirm
iscc packaging\windows\termdeck.iss          # cần Inno Setup 6, ra dist\TermDeck-Setup-1.0.0.exe
```

### Khác bản Ubuntu

- Bảng File mở kết nối SFTP riêng tới máy mà tab đang SSH (OpenSSH trên Windows không có ControlMaster). Dùng khoá, ssh-agent hoặc mật khẩu đã lưu; nếu không có thì hỏi mật khẩu một lần.
- Mật khẩu host lưu trong Windows Credential Manager.
- Kết thúc tiến trình cần quyền admin thì hiện hộp thoại UAC của Windows.
- Dọn dẹp có bộ quy tắc riêng cho Windows (Temp, thùng rác, cache trình duyệt, pip/npm, crash dump…); chưa có mục cần quyền admin (Windows Update, `C:\Windows\Temp`).
- Chưa có: chia đôi cửa sổ terminal, gợi ý tiến trình nhàn rỗi, bảng File tự đi theo thư mục hiện tại của shell từ xa.

Server chỉ nghe trên 127.0.0.1, mỗi lần chạy sinh một token ngẫu nhiên; trang web khác trong trình duyệt không gọi được vào.

## Test

Bản web: `pip install pytest playwright && python -m playwright install chromium && python -m pytest tests/web` (mở trình duyệt thật, chạy shell thật; workflow chạy bộ này trên Windows).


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
