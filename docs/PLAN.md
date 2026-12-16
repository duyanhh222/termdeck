# TermDeck — Kế hoạch chi tiết

> Terminal cho Ubuntu, tích hợp theo dõi tài nguyên, dọn rác và chuyển file qua SSH.
>
> Trạng thái: **đã code bản 1.0.0 theo kế hoạch này** (xem các điểm khác ở cuối README). Cập nhật: 2026-12-16.

## Mục lục

1. [Mục tiêu và phạm vi](#1-mục-tiêu-và-phạm-vi)
2. [Công nghệ](#2-công-nghệ)
3. [Kiến trúc](#3-kiến-trúc)
4. [Cửa sổ chính](#4-cửa-sổ-chính)
5. [Terminal](#5-terminal)
6. [Panel Monitor](#6-panel-monitor)
7. [Panel Ổ đĩa](#7-panel-ổ-đĩa)
8. [Panel Dọn dẹp — Dữ liệu rác](#8-panel-dọn-dẹp--dữ-liệu-rác)
9. [Panel Dọn dẹp — Tiến trình thừa](#9-panel-dọn-dẹp--tiến-trình-thừa)
10. [SSH: chuyển file và host đã lưu](#10-ssh-chuyển-file-và-host-đã-lưu)
11. [Hộp thoại](#11-hộp-thoại)
12. [Cài đặt](#12-cài-đặt)
13. [Phím tắt](#13-phím-tắt)
14. [Cấu trúc repo](#14-cấu-trúc-repo)
15. [Lộ trình thực hiện](#15-lộ-trình-thực-hiện)
16. [Kiểm thử](#16-kiểm-thử)
17. [Đóng gói và cài đặt](#17-đóng-gói-và-cài-đặt)
18. [Rủi ro và điểm cần thử trước](#18-rủi-ro-và-điểm-cần-thử-trước)
19. [Việc cần quyết](#19-việc-cần-quyết)

Hình trong tài liệu là mockup sinh từ `docs/mockups/gen.py`. Số liệu trong hình là ví dụ.

---

## 1. Mục tiêu và phạm vi

### 1.1 Năm việc app phải làm được

| # | Nhu cầu | Giải pháp trong app |
|---|---|---|
| 1 | Một terminal dùng hằng ngày | Terminal nhiều tab, chia đôi, dựa trên VTE (cùng lõi với GNOME Terminal) |
| 2 | Biết tiến trình, phần mềm nào đang ngốn RAM, CPU; chỗ nào đang chiếm ổ đĩa | Panel **Monitor** và panel **Ổ đĩa** nằm ngay cạnh terminal, cộng thanh trạng thái luôn hiển thị |
| 3 | Một nút lọc ra dữ liệu rác xoá được an toàn và các tiến trình thừa | Panel **Dọn dẹp** với nút **Quét**, hai mục: *Dữ liệu rác* và *Tiến trình thừa* |
| 4 | Khi SSH, kéo file về và đẩy file lên mà không cần `scp` | Panel **Files** tự hiện khi tab đang SSH, kéo thả hai chiều, dùng chung kết nối đã đăng nhập |
| 5 | Lưu lại các host đã SSH, lần sau chỉ cần bấm (kiểu Termius) | Thanh **Hosts** bên trái: host tự được ghi nhận sau lần SSH đầu, bấm một lần để kết nối, mật khẩu cất trong GNOME Keyring |

### 1.2 Nguyên tắc thiết kế

- **Không tự ý xoá hay kill.** App chỉ đề xuất; mọi thao tác phá huỷ đều qua xem trước và xác nhận.
- **Không bắt đổi thói quen.** Vẫn gõ `ssh host` như thường; không bắt buộc khai báo host trong app. Host gõ tay được ghi nhận lại để lần sau bấm là vào.
- **Terminal là trung tâm.** Panel có thể ẩn hoàn toàn; khi ẩn, app là một terminal bình thường.
- **Giao diện không bao giờ đứng.** Mọi việc nặng (quét đĩa, truyền file) chạy ở luồng nền và huỷ được.

### 1.3 Ngoài phạm vi (bản 1.0)

- Theo dõi tài nguyên của máy remote (chỉ theo dõi máy đang chạy app).
- Đồng bộ danh sách host giữa nhiều máy, tài khoản đám mây.
- Snippet lệnh, giao diện cấu hình port forwarding (vẫn dùng được qua `~/.ssh/config`).
- Hỗ trợ hệ điều hành khác ngoài Ubuntu 22.04 / 24.04 (GNOME, cả X11 và Wayland).
- Đồng bộ thư mục hai chiều, so sánh thư mục.
- Plugin, theme marketplace.

---

## 2. Công nghệ

| Thành phần | Lựa chọn | Gói apt |
|---|---|---|
| Ngôn ngữ | Python 3.12 | có sẵn |
| Giao diện | GTK 4 + libadwaita | `gir1.2-gtk-4.0`, `gir1.2-adw-1` (đã có trên máy) |
| Widget terminal | VTE cho GTK 4 | `gir1.2-vte-3.91` (**cần cài**) |
| Đọc thông tin tiến trình | psutil | `python3-psutil` (**cần cài**) |
| Giao thức SFTP | paramiko | `python3-paramiko` (**cần cài**) |
| Kết nối SSH | OpenSSH của hệ thống (`ssh`) | `openssh-client` (có sẵn) |
| Lưu mật khẩu host | GNOME Keyring qua libsecret | `gir1.2-secret-1` (đã có trên máy) |
| Quyền admin | polkit (`pkexec`) | có sẵn |
| Thùng rác | Gio (`Gio.File.trash`) | có sẵn |
| Kiểm thử | pytest | `python3-pytest` |

**Vì sao chọn bộ này:** app native, khởi động nhanh, dùng ít RAM (mục tiêu dưới 120 MB khi mở 3 tab), mọi phụ thuộc cài bằng `apt`, đóng gói `.deb` chỉ vài trăm KB. Phương án Electron/Tauri + xterm.js bị loại vì nặng hơn nhiều và phải tự nối PTY.

Lệnh cài phụ thuộc:

```bash
sudo apt install gir1.2-vte-3.91 python3-psutil python3-paramiko python3-pytest
```

---

## 3. Kiến trúc

![Sơ đồ kiến trúc](images/10-architecture.png)

Ba tầng, phụ thuộc một chiều từ trên xuống:

| Tầng | Nội dung | Quy tắc |
|---|---|---|
| Giao diện | Cửa sổ, tab terminal, thanh Hosts, bốn panel, thanh trạng thái | Chỉ hiển thị và nhận thao tác. Không tự đọc `/proc`, không tự xoá file. |
| Dịch vụ | `ProcessSampler`, `DiskScanner`, `CleanerEngine`, `IdleDetector`, `ShellHook`, `SshWatcher`, `HostStore`, `SshMux`, `SftpClient`, `TransferQueue` | Python thuần, **không import GTK**, test được bằng pytest không cần màn hình. |
| Hệ thống | PTY/bash, psutil, hệ thống file, `pkexec termdeck-helper`, tín hiệu, OpenSSH | — |

**Luồng dữ liệu:** dịch vụ chạy ở luồng nền (`threading`), mỗi khi có kết quả thì đẩy về luồng UI qua `GLib.idle_add`. UI đăng ký nhận sự kiện qua một `EventBus` nhỏ (`subscribe(topic, callback)`), nên panel nào ẩn thì dịch vụ tương ứng tự giảm tần suất hoặc dừng.

| Dịch vụ | Chạy khi nào | Tần suất |
|---|---|---|
| `ProcessSampler` | Luôn chạy (thanh trạng thái cần) | 2 giây khi panel Monitor mở; 5 giây khi đóng |
| `DiskScanner` | Khi người dùng bấm quét | Một lần, huỷ được |
| `CleanerEngine` | Khi bấm **Quét** | Một lần |
| `IdleDetector` | Dùng mẫu của `ProcessSampler` | Đánh giá lại mỗi 60 giây |
| `SshWatcher` | Khi có ít nhất một tab | 1 giây mỗi tab |
| `TransferQueue` | Khi có file trong hàng đợi | Tối đa 2 file song song mỗi host |

---

## 4. Cửa sổ chính

![Cửa sổ chính](images/01-main-window.png)

| # | Thành phần | Mô tả | Hành vi |
|---|---|---|---|
| 1 | **Tab** | Mỗi tab một phiên shell. Tên tab là thư mục hiện tại; khi đang SSH đổi thành `ssh <host>` kèm chấm xanh. | Bấm để chuyển. Kéo để đổi thứ tự. Bấm giữa hoặc `×` để đóng. Chuột phải: đổi tên, nhân đôi, chia ngang/dọc, đóng các tab khác. |
| 2 | **Nút +** | Mở tab mới tại thư mục của tab hiện tại. | Bấm giữ: chọn mở tại thư mục home, hoặc chọn một host đã lưu để mở tab SSH. |
| 3 | **Nút bật/tắt panel** | Ẩn/hiện panel bên phải. | `F9`. Trạng thái được nhớ giữa các lần mở app. |
| 4 | **Vùng terminal** | Widget VTE. | Xem [mục 5](#5-terminal). |
| 5 | **Bộ chuyển panel** | Bốn mục: Monitor, Ổ đĩa, Dọn dẹp, Files. | Bấm để chuyển. Mục **Files** mờ đi khi tab hiện tại không SSH. |
| 6 | **Thanh trạng thái** | CPU (số + biểu đồ mini 60 giây), RAM (đã dùng/tổng + thanh), ổ đĩa `/` (% + thanh), tiến độ truyền file nếu có. | Bấm vào từng mục sẽ mở panel tương ứng. Màu đổi theo ngưỡng: xanh dưới 70%, cam 70–90%, đỏ trên 90%. |
| 8 | **Nút Hosts** | Ẩn/hiện thanh Hosts bên trái: danh sách host đã lưu, bấm để kết nối. | `F8`. Xem [mục 10.6](#106-hosts-đã-lưu). |
| 7 | **Cảnh báo** | Hiện khi một tiến trình vượt ngưỡng (mặc định RAM > 2 GB hoặc CPU > 80% liên tục 30 giây), hoặc ổ đĩa còn dưới 10%. | Bấm để mở panel Monitor và chọn sẵn tiến trình đó. Chuột phải: tắt cảnh báo cho tiến trình này. |

Ngoài ra trên thanh tiêu đề: nút **tìm kiếm** (tìm trong nội dung terminal, `Ctrl+Shift+F`) và **menu ☰** (Cửa sổ mới, Cài đặt, Phím tắt, Giới thiệu).

### 4.1 Các chế độ bố cục

![Các chế độ bố cục](images/02-layouts.png)

| Chế độ | Khi nào |
|---|---|
| Panel bên phải | Mặc định. Rộng 360–640 px, kéo mép để đổi, mặc định 460 px. |
| Panel bên dưới | Chọn trong Cài đặt, hoặc tự động khi cửa sổ hẹp hơn 900 px. |
| Ẩn panel | `F9`. Thanh trạng thái vẫn hiện (tắt được trong Cài đặt). |
| Chia đôi terminal | `Ctrl+Shift+O` (ngang), `Ctrl+Shift+E` (dọc). Panel theo terminal đang được focus. |

**Kích thước:** cửa sổ tối thiểu 720 × 420 px, mặc định 1240 × 750 px. Vị trí, kích thước, độ rộng panel và panel đang mở được lưu khi thoát.

**Giao diện:** theo chế độ sáng/tối của hệ thống, đổi được trong Cài đặt. Ngôn ngữ giao diện: tiếng Việt và tiếng Anh (gettext), mặc định theo hệ thống.

---

## 5. Terminal

### 5.1 Chức năng

| Chức năng | Chi tiết |
|---|---|
| Shell | Shell mặc định của người dùng (`$SHELL`); hỗ trợ đầy đủ shell hook cho **bash** và **zsh**. Shell khác vẫn chạy nhưng không có tính năng theo dõi SSH. |
| Tab | Không giới hạn số tab. Tab mới thừa hưởng thư mục hiện tại. |
| Chia đôi | Chia ngang/dọc lồng nhau trong một tab; kéo thanh chia để đổi tỉ lệ. |
| Sao chép / dán | `Ctrl+Shift+C` / `Ctrl+Shift+V`; bôi đen tự sao chép (tuỳ chọn); dán nhiều dòng có hỏi xác nhận. |
| Tìm kiếm | Thanh tìm kiếm trượt xuống từ trên, hỗ trợ regex, phân biệt hoa thường, nhảy kết quả trước/sau. |
| Liên kết | Ctrl+bấm vào URL để mở trình duyệt; Ctrl+bấm vào đường dẫn file để mở bằng app mặc định. |
| Cuộn ngược | Mặc định 10.000 dòng, chỉnh được. |
| Phóng to chữ | `Ctrl` `+` / `Ctrl` `-` / `Ctrl` `0`. |
| Thông báo | Khi một lệnh chạy lâu hơn 30 giây kết thúc ở tab không được focus: chấm trên tab + thông báo hệ thống (tuỳ chọn). |
| Đóng an toàn | Đóng tab đang có tiến trình chạy thì hỏi xác nhận, nêu tên tiến trình. |

### 5.2 Shell hook

Khi mở tab, app khởi động shell kèm một file hook nhỏ (`data/shell-hook.bash`, `data/shell-hook.zsh`). Với bash dùng `--rcfile` trỏ tới hook, hook sẽ `source ~/.bashrc` trước rồi mới thêm phần của mình. Với zsh dùng `ZDOTDIR` tạm.

Hook làm đúng ba việc:

1. **Báo thư mục hiện tại** cho app bằng chuỗi OSC 7 sau mỗi lệnh (để tên tab và "Mở terminal tại đây" hoạt động).
2. **Bọc lệnh `ssh`** bằng một hàm shell thêm tuỳ chọn ghép kênh (chi tiết ở [mục 10.2](#102-cách-hoạt-động)).
3. **Báo lệnh bắt đầu/kết thúc** (OSC 133) để biết lệnh chạy bao lâu, phục vụ thông báo.

Hook không đổi prompt, không ghi vào `~/.bashrc`, không ảnh hưởng terminal khác. Tắt được hoàn toàn trong Cài đặt.

### 5.3 Kéo thả vào terminal

| Tình huống | Kết quả |
|---|---|
| Tab **không** SSH, thả file | Chèn đường dẫn (đã escape) vào dòng lệnh, giống GNOME Terminal. |
| Tab **đang** SSH, thả file | Hiện lớp phủ "Thả để tải lên `<thư mục remote>`"; thả là đưa vào hàng đợi tải lên. Giữ `Shift` khi thả để chèn đường dẫn thay vì tải lên. |

---

## 6. Panel Monitor

![Panel Monitor](images/03-monitor.png)

| # | Thành phần | Mô tả | Hành vi |
|---|---|---|---|
| 1 | **Biểu đồ CPU và RAM** | CPU: % tổng, số nhân, load average 1/5/15 phút. RAM: đã dùng/tổng, swap. Biểu đồ 60 giây gần nhất. | Bấm vào biểu đồ CPU để chuyển giữa "tổng" và "từng nhân". Rê chuột để xem giá trị tại thời điểm. |
| 2 | **Ô lọc và nút Gộp theo ứng dụng** | Lọc theo tên, dòng lệnh, PID, hoặc cổng (gõ `:5173`). | Lọc ngay khi gõ. Nút gộp bật mặc định. |
| 3 | **Tiêu đề cột** | Tên, CPU %, RAM, PID. | Bấm để sắp xếp; bấm lần nữa để đảo chiều. Mặc định sắp theo RAM giảm dần. Chuột phải để bật thêm cột: Người dùng, Thời gian chạy, Luồng, Đọc/ghi đĩa, Cổng. |
| 4 | **Dòng nhóm ứng dụng** | Các tiến trình cùng một ứng dụng gộp thành một dòng, hiện tổng CPU và RAM, số tiến trình trong ngoặc. | Bấm mũi tên để mở/đóng. Kết thúc dòng nhóm là kết thúc cả nhóm (có xác nhận). |
| 5 | **Menu chuột phải** | Kết thúc (SIGTERM) · Buộc dừng (SIGKILL) · Tạm dừng/Tiếp tục (SIGSTOP/SIGCONT) · Mở terminal tại thư mục làm việc · Sao chép dòng lệnh · Chi tiết. | Tiến trình của người dùng khác: các mục kết thúc bị mờ, kèm chú thích "cần quyền admin". |
| 6 | **Chân panel** | Tổng số tiến trình, chu kỳ cập nhật, nút **Kết thúc tiến trình** cho dòng đang chọn. | Nút mờ khi chưa chọn dòng nào. |

### 6.1 Quy tắc hiển thị

- **Thanh mini dưới cột RAM:** tỉ lệ so với tổng RAM của máy. Màu: đỏ trên 20%, cam 10–20%, vàng 5–10%, xám dưới 5%.
- **Số CPU màu cam** khi trên 30% một nhân; **màu đỏ** khi trên 80%.
- **RAM** là PSS khi đọc được (chia đều phần bộ nhớ dùng chung, cộng lại không bị trùng), nếu không thì dùng RSS. Trang *Chi tiết* ghi rõ đang dùng số nào.
- **CPU %** tính trên một nhân (100% = dùng hết một nhân), giống `top`. Đổi được sang "trên tổng số nhân" trong Cài đặt.
- Bảng giữ nguyên dòng đang chọn và vị trí cuộn giữa các lần cập nhật.

### 6.2 Cách gộp theo ứng dụng

Thứ tự ưu tiên để xác định một tiến trình thuộc ứng dụng nào:

1. Container Docker (cgroup `docker-<id>.scope`, hoặc `containerd-shim -id <id>`): gộp thành một nhóm mang tên container, ví dụ `dime-mysql`.
2. Lệnh gõ trong terminal: mọi tiến trình con cháu của một lệnh gõ vào shell tương tác thì gộp vào lệnh đó. Ví dụ một phiên `claude` cùng các MCP server nó mở ra. Dòng phụ ghi thư mục project và app terminal: `unity · Terminal`.
3. Cgroup của systemd (`app-<tên>-<id>.scope`) — chính xác nhất với app mở từ desktop.
4. Tiến trình tổ tiên gần nhất khớp với một file `.desktop` (lấy tên hiển thị và biểu tượng từ đó).
5. Cùng chương trình và cùng tiến trình cha.
6. Không khớp gì: hiện riêng lẻ.

**Tên và nguồn gốc của từng dòng.** Tiến trình chạy bằng trình thông dịch (`python`, `node`, `java`, `uv`, `npx`…) hiện tên script, module hoặc package npm thay vì tên trình thông dịch. Ví dụ `python /…/bin/mcp-proxy-for-aws` hiện là `mcp-proxy-for-aws`, `python -m localstack.runtime.main` hiện là `localstack`. Dưới tên có một dòng phụ ghi:

- trình thông dịch;
- tiến trình này do lệnh nào mở (`từ claude`);
- nơi nó chạy: thư mục project và app terminal, container Docker, `dịch vụ hệ thống …` hoặc `dịch vụ người dùng …`.

Ô lọc tìm được cả theo các thông tin này, ví dụ gõ `unity` hoặc `dime-mysql`. Tooltip hiện lệnh đầy đủ và thư mục làm việc.

### 6.3 Cửa sổ Chi tiết

Mở từ menu chuột phải. Gồm: dòng lệnh đầy đủ, thư mục làm việc, người dùng, thời điểm bắt đầu, cây tiến trình cha/con, số luồng, file đang mở (đếm), cổng đang lắng nghe, biến môi trường (ẩn mặc định, bấm mới hiện), biểu đồ CPU/RAM riêng của tiến trình từ lúc app bắt đầu quan sát.

### 6.4 Kết thúc tiến trình

1. Gửi SIGTERM.
2. Chờ 5 giây. Nếu tiến trình thoát: thông báo ngắn "Đã kết thúc `<tên>`".
3. Nếu chưa thoát: hiện [hộp thoại C](#11-hộp-thoại) hỏi chờ thêm, để yên, hay buộc dừng.

Danh sách bảo vệ (không cho kết thúc từ app, mục menu bị mờ): PID 1, `systemd --user`, `gnome-shell`, `Xorg`/`Xwayland`, `pipewire`, `dbus-daemon`, chính TermDeck và shell của các tab đang mở.

---

## 7. Panel Ổ đĩa

![Panel Ổ đĩa](images/04-disk.png)

| # | Thành phần | Mô tả | Hành vi |
|---|---|---|---|
| 1 | **Thẻ phân vùng** | Mỗi phân vùng thật một thẻ: điểm gắn, thiết bị, loại hệ thống file, đã dùng/tổng, %. | Bấm để đặt thư mục gốc của phân vùng đó làm điểm quét. Bỏ qua `tmpfs`, `squashfs` (snap), `overlay`. |
| 2 | **Ba chế độ xem** | *Thư mục* (cây theo dung lượng), *File lớn nhất* (100 file lớn nhất dưới thư mục đang quét), *Theo loại* (gom theo đuôi file: video, ảnh, nén, log…). | Dùng chung một kết quả quét, chuyển qua lại không quét lại. |
| 3 | **Đường dẫn và nút Quét lại** | Breadcrumb của thư mục đang xem. | Bấm từng phần để đi lên. Bấm vào khoảng trống để gõ đường dẫn. Mặc định khi mở: thư mục home. |
| 4 | **Cây thư mục** | Mỗi dòng: tên, thanh tỉ lệ so với thư mục đang quét, dung lượng, %. Sắp theo dung lượng giảm dần. | Bấm mũi tên để mở tại chỗ; bấm đôi để đi vào. Màu thanh: đỏ trên 50%, cam 15–50%, vàng 7–15%, xanh dưới 7%. |
| 5 | **Thao tác** | *Mở terminal tại đây* (tab mới tại thư mục đang chọn), *Mở trong Files* (Nautilus), *Vào thùng rác*. | Nút mờ khi chưa chọn. *Vào thùng rác* luôn hỏi xác nhận kèm dung lượng. |

### 7.1 Cách quét

- Duyệt bằng `os.scandir` ở luồng nền, tính **dung lượng thực trên đĩa** (`st_blocks × 512`), không tính trùng hard link.
- **Không vượt qua phân vùng khác** (so `st_dev`), không đi theo symlink.
- Thư mục không có quyền đọc: đánh dấu biểu tượng khoá, cộng vào dòng "Không đọc được" ở cuối, không báo lỗi liên tục.
- Trong lúc quét: hiện số mục đã quét và dung lượng tạm tính, cây cập nhật dần mỗi 300 ms; có nút **Dừng**.
- Kết quả được giữ trong bộ nhớ đến khi bấm **Quét lại** hoặc sau khi xoá một mục (chỉ trừ phần đã xoá, không quét lại toàn bộ).
- Mục tiêu tốc độ: thư mục home 200.000 mục trên SSD dưới 6 giây.

### 7.2 Xoá từ panel Ổ đĩa

- Mặc định **chuyển vào thùng rác** (khôi phục được).
- Nếu mục nằm trên phân vùng không có thùng rác: hỏi rõ "Mục này sẽ bị xoá hẳn".
- Chặn cứng các đường dẫn: `/`, `/home`, thư mục home, `/etc`, `/usr`, `/var`, `/boot` và mọi thứ không thuộc quyền người dùng.

---

## 8. Panel Dọn dẹp — Dữ liệu rác

![Panel Dọn dẹp — Dữ liệu rác](images/05-cleaner.png)

| # | Thành phần | Mô tả | Hành vi |
|---|---|---|---|
| 1 | **Hai mục con** | *Dữ liệu rác* và *Tiến trình thừa* (kèm số lượng tìm thấy). | Bấm để chuyển. |
| 2 | **Thẻ tóm tắt và nút Quét** | Tổng dung lượng dọn được, dung lượng đang chọn, thời điểm quét. | Lần đầu mở panel: chỉ có nút **Quét** lớn ở giữa và dòng giải thích. Trong lúc quét: thanh tiến độ theo nhóm, nút đổi thành **Dừng**. |
| 3 | **Nhóm cần quyền admin** | Nhãn `admin` cho biết nhóm này sẽ hỏi mật khẩu. | Mật khẩu chỉ hỏi **một lần** cho mọi nhóm admin trong một lượt dọn. |
| 4 | **Nhóm mở rộng** | Bấm mũi tên để xem từng mục con, đường dẫn và dung lượng. | Tick/bỏ tick từng mục con. Nhóm tick một phần hiện dấu gạch ngang. Chuột phải mục con: *Mở trong Files*, *Sao chép đường dẫn*. |
| 5 | **Nhóm không tick sẵn** | Mức *Cân nhắc* và *Chọn tay* không bao giờ được tick mặc định. | Rê chuột vào nhãn mức an toàn để xem hệ quả khi xoá. |
| 6 | **Chân panel** | Số nhóm và dung lượng đang chọn; nút **Xem trước** và **Dọn**. | **Xem trước** mở danh sách đầy đủ từng file sẽ bị xoá. **Dọn** mở [hộp thoại A](#11-hộp-thoại). |

### 8.1 Ba mức an toàn

| Mức | Ý nghĩa | Tick mặc định |
|---|---|---|
| **An toàn** (xanh) | Hệ thống hoặc công cụ tự tạo lại khi cần. Xoá không mất dữ liệu, không hỏng gì. | Có |
| **Cân nhắc** (vàng) | Không mất dữ liệu nhưng có hệ quả: phải tải lại, đăng nhập lại, lần chạy đầu chậm hơn. | Không |
| **Chọn tay** (cam) | Có thể chứa thứ bạn còn cần. Chỉ liệt kê; phải mở ra và tick từng mục. | Không, và không có ô tick ở cấp nhóm |

### 8.2 Danh sách quy tắc

| Nhóm | Mức | Vị trí | Cách đo | Cách dọn |
|---|---|---|---|---|
| Thùng rác | An toàn | `~/.local/share/Trash` và `.Trash-<uid>` trên các ổ khác | Duyệt thư mục | Xoá hẳn |
| Thumbnail cache | An toàn | `~/.cache/thumbnails` | Duyệt thư mục | Xoá hẳn |
| APT cache | An toàn · admin | `/var/cache/apt/archives/*.deb` | Duyệt thư mục | `apt-get clean` |
| Gói không còn cần | An toàn · admin | Kết quả `apt-get -s autoremove` | Đọc kích thước gói | `apt-get autoremove`; **giữ kernel đang chạy và một bản trước đó** |
| Journal log cũ | An toàn · admin | `/var/log/journal` | `journalctl --disk-usage` | `journalctl --vacuum-time=7d` |
| Báo cáo crash | An toàn · admin | `/var/crash` | Duyệt thư mục | Xoá hẳn |
| Bản snap cũ | An toàn · admin | Các revision có trạng thái `disabled` | `snap list --all` | `snap remove --revision` |
| Cache pip | An toàn | `~/.cache/pip` | Duyệt thư mục | `pip cache purge`, không có pip thì xoá thư mục |
| Cache npm / yarn / pnpm | An toàn | `~/.npm/_cacache`, `~/.cache/yarn`, pnpm store | Duyệt thư mục | Lệnh `cache clean` của từng công cụ |
| File tạm cũ | An toàn | File của bạn trong `/tmp`, `/var/tmp` không đụng tới hơn 7 ngày và không tiến trình nào đang mở | Duyệt + kiểm tra `/proc/*/fd` | Xoá hẳn |
| Cache trình duyệt | Cân nhắc | `~/.cache/google-chrome`, `~/.cache/mozilla`, `~/.cache/chromium`, bản snap tương ứng | Duyệt thư mục | Xoá hẳn; **bỏ qua nếu trình duyệt đang chạy** và nói rõ lý do |
| `~/.cache` còn lại | Cân nhắc | Thư mục con của `~/.cache` không đụng tới hơn 30 ngày | Duyệt thư mục | Thùng rác |
| Cache của công cụ dev | Cân nhắc | `~/.gradle/caches`, `~/.cargo/registry/cache`, `~/.cache/go-build`, `~/.nuget/packages` | Duyệt thư mục | Xoá hẳn |
| Docker treo | Chọn tay | Image `dangling`, container đã dừng, build cache | `docker system df -v` | `docker image prune`, `container prune`, `builder prune` — từng mục riêng. **Không đụng volume.** |
| `node_modules` cũ | Chọn tay | `node_modules` trong project không sửa hơn 90 ngày | Tìm dưới thư mục home, sâu tối đa 6 cấp | Thùng rác |
| Thư mục build của Unity | Chọn tay | `Library`, `Temp`, `Logs`, `obj` trong project Unity không mở hơn 30 ngày | Nhận diện qua `ProjectSettings/ProjectVersion.txt` | Thùng rác |

Nhóm nào không có trên máy (ví dụ không cài Docker) thì không hiện.

### 8.3 Cơ chế an toàn

1. **Danh sách cho phép viết cứng.** Mỗi quy tắc là một lớp trong `cleaner/rules.py` với đường dẫn gốc cố định. Engine từ chối xoá bất kỳ đường dẫn nào không nằm dưới gốc của quy tắc sau khi đã `realpath` (chống symlink trỏ ra ngoài).
2. **Không nhận pattern từ người dùng.** Không có ô "nhập đường dẫn để dọn".
3. **Kiểm tra lại ngay trước khi xoá.** Giữa lúc quét và lúc dọn, file có thể đổi; engine kiểm tra lại từng mục (còn tồn tại, vẫn đúng chủ sở hữu, vẫn nằm trong gốc).
4. **Quyền admin qua helper hẹp.** `pkexec termdeck-helper <lệnh>` chỉ nhận một trong các lệnh cố định (`apt-clean`, `apt-autoremove`, `journal-vacuum`, `crash-clean`, `snap-remove-old`), **không nhận đường dẫn tuỳ ý**. App không bao giờ chạy bằng root.
5. **Nhật ký.** Mỗi lượt dọn ghi vào `~/.local/state/termdeck/cleaner.log`: thời điểm, quy tắc, đường dẫn, dung lượng, kết quả. Xem được từ menu của panel.
6. **Chạy thử.** Engine có chế độ `dry_run`; nút **Xem trước** chính là chạy thử và hiện kết quả.

### 8.4 Sau khi dọn

Thẻ tóm tắt đổi thành "Đã dọn 9,4 GB" kèm danh sách nhóm thành công / thất bại. Nhóm thất bại (ví dụ huỷ nhập mật khẩu) ghi rõ lý do và có nút **Thử lại**. Thanh trạng thái cập nhật % ổ đĩa ngay.

---

## 9. Panel Dọn dẹp — Tiến trình thừa

![Panel Dọn dẹp — Tiến trình thừa](images/06-idle-processes.png)

| # | Thành phần | Mô tả | Hành vi |
|---|---|---|---|
| 1 | **Thẻ tóm tắt** | Số tiến trình bị nghi là thừa, tổng RAM chúng đang giữ, số đang chọn. | Cập nhật mỗi 60 giây khi panel mở. |
| 2 | **Thẻ tiến trình** | Ô tick, dòng lệnh rút gọn, RAM; dòng dưới: PID, thư mục làm việc, cổng đang lắng nghe. | Bấm vào thẻ để mở cửa sổ *Chi tiết* (dùng chung với Monitor). |
| 3 | **Nhãn lý do** | Một trong bốn loại (bảng dưới), kèm một câu giải thích cụ thể cho tiến trình này. | — |
| 4 | **Mục không tick sẵn** | Ứng dụng có giao diện (ví dụ Unity Hub) được liệt kê nhưng không tick mặc định. | — |
| 5 | **Chân panel** | *Không gợi ý mục này nữa* (thêm vào danh sách bỏ qua theo tên lệnh + thư mục) và **Kết thúc N tiến trình**. | Kết thúc theo quy trình ở [mục 6.4](#64-kết-thúc-tiến-trình): SIGTERM, chờ 5 giây, mới hỏi buộc dừng. |

### 9.1 Bốn loại gợi ý

| Loại | Điều kiện phát hiện | Tick mặc định |
|---|---|---|
| **Zombie** | Trạng thái `Z`. Thẻ ghi rõ tiến trình cha, vì thứ cần xử lý là tiến trình cha. | Có (gửi SIGCHLD cho tiến trình cha; không tự kill tiến trình cha) |
| **Mồ côi** | Tiến trình cha là PID 1 hoặc `systemd --user`; **không** còn terminal điều khiển; **không** thuộc systemd service nào; tên khớp danh sách công cụ dev (`node`, `python`, `ruby`, `php`, `java`, `go`, `cargo`, `vite`, `webpack`, `next`, `uvicorn`, `gunicorn`…) hoặc đang lắng nghe một cổng. | Có |
| **Trùng** | Từ hai tiến trình trở lên có cùng file thực thi, cùng thư mục làm việc, cùng dòng lệnh (bỏ qua số cổng). Giữ lại cái mới nhất, gợi ý các cái còn lại. | Có |
| **Ngủ lâu** | CPU tích luỹ không tăng trong N giờ (mặc định 6), RAM trên ngưỡng (mặc định 150 MB), không có kết nối mạng đang mở, không có cửa sổ đang hiển thị. | Có với tiến trình nền; **không** với ứng dụng có giao diện |

### 9.2 Những gì không bao giờ bị gợi ý

- Tiến trình của người dùng khác và của hệ thống.
- Danh sách bảo vệ ở [mục 6.4](#64-kết-thúc-tiến-trình).
- Mọi thứ do systemd quản lý (service, timer), Docker container, tiến trình trong `tmux`/`screen` (chúng "mồ côi" có chủ đích).
- Tiến trình con cháu của các tab TermDeck đang mở.
- Tiến trình đang chạy `nohup`, `disown` có chủ đích vẫn có thể bị xếp loại *Mồ côi*; vì vậy loại này luôn kèm thư mục và cổng để bạn nhận ra, và có nút *Không gợi ý mục này nữa*.

### 9.3 Giới hạn cần biết

Loại **Ngủ lâu** cần quan sát theo thời gian. App lưu mẫu CPU tích luỹ của từng tiến trình (theo PID + thời điểm khởi tạo) vào `~/.local/state/termdeck/proc-samples.json` để dùng lại giữa các lần mở. Với tiến trình app chưa từng quan sát, app chỉ ước lượng được từ tỉ lệ *CPU tích luỹ / thời gian sống* và ghi rõ "ước lượng" trên thẻ.

---

## 10. SSH: chuyển file và host đã lưu

### 10.1 Trải nghiệm

![Cửa sổ khi đang SSH](images/07-ssh-files.png)

| # | Thành phần | Mô tả |
|---|---|---|
| 1 | **Tab SSH** | Bạn gõ `ssh prod-api` như bình thường. Khi đăng nhập xong, tab có chấm xanh và đổi tên. |
| 2 | **Thả vào terminal** | Kéo file từ Nautilus thả vào vùng terminal là tải lên thư mục remote hiện tại. Lớp phủ chỉ hiện trong lúc đang kéo. |
| 3 | **Thẻ kết nối** | Panel Files tự mở (tắt được trong Cài đặt) và cho biết đang nối tới đâu, dùng chung kết nối của tab nào. |
| 4 | **Danh sách file remote** | Duyệt, chọn, kéo ra ngoài để tải về. |
| 5 | **Hàng đợi truyền** | Tiến độ từng file. |
| 6 | **Thanh trạng thái** | Tổng tiến độ, vẫn thấy khi panel ẩn hoặc đang ở tab khác. |

Chuyển sang tab không SSH thì panel Files mờ đi và panel quay về mục đang mở trước đó; hàng đợi truyền vẫn chạy tiếp.

### 10.2 Cách hoạt động

![Luồng kết nối SSH](images/09-ssh-flow.png)

| Bước | Diễn giải |
|---|---|
| 1 | Bạn gõ `ssh prod-api`. Shell hook đã định nghĩa một **hàm `ssh`** nên lệnh đi qua hàm này trước. |
| 2 | Hàm gọi `ssh` thật kèm ba tuỳ chọn: `ControlMaster=auto`, `ControlPath=$XDG_RUNTIME_DIR/termdeck/cm-%C`, `ControlPersist=10m`. Đây là tính năng **ghép kênh** có sẵn của OpenSSH. |
| 3 | Tiến trình `ssh` đăng nhập như thường (mật khẩu, khoá, 2FA, jump host đều do OpenSSH xử lý) và mở một socket điều khiển trên máy bạn. |
| 4 | `SshWatcher` mỗi giây kiểm tra tiến trình foreground của tab (`tcgetpgrp` trên PTY). Nếu là `ssh`, đọc tham số từ `/proc/<pid>/cmdline`, hỏi `ssh -G` để ra user, host, cổng thật, rồi `ssh -O check` để biết đã đăng nhập xong chưa. |
| 5 | Khi socket sẵn sàng, panel Files được kích hoạt cho tab đó. |
| 6 | Panel chạy `ssh -S <socket> -s <host> sftp`: một tiến trình `ssh` phụ, mở thêm **một kênh** trên kết nối sẵn có. |
| 7 | Tiến trình phụ đi nhờ kết nối của tiến trình chính, **không đăng nhập lại**, mở trong vài chục mili giây. |
| 8 | Phía server, `sshd` khởi động `sftp-server` cho kênh mới. `paramiko.SFTPClient` nói giao thức SFTP qua stdin/stdout của tiến trình phụ. |

**Hệ quả của thiết kế này:**

- Với lệnh `ssh` gõ tay, app **không thấy và không lưu mật khẩu hay khoá** của bạn. Mật khẩu chỉ được lưu khi bạn tự nhập trong phần Sửa host ([mục 10.7](#107-thêm-và-sửa-host)).
- Mọi cấu hình trong `~/.ssh/config` (alias, `ProxyJump`, `IdentityFile`, cổng lạ) tự động hoạt động.
- Server chỉ cần có `sftp-server` (mặc định có trên mọi bản OpenSSH). Không cần cài gì lên server.
- Đóng tab SSH: kết nối chính còn sống thêm 10 phút (`ControlPersist`) để các file đang truyền kịp xong, rồi tự đóng. Nút **Ngắt** đóng ngay (`ssh -O exit`).
- Nếu `~/.ssh/config` của bạn đã tự đặt `ControlPath` cho host đó, app tôn trọng và dùng socket của bạn.

**Trường hợp không tự nhận được** (gọi `ssh` bằng đường dẫn tuyệt đối, SSH lồng trong SSH, `mosh`, shell hook bị tắt): panel Files hiện nút **Kết nối tới host này**, app tự mở một kết nối chính riêng; khi đó có thể bị hỏi mật khẩu lại trong một hộp thoại.

### 10.3 Panel Files

![Panel Files](images/07b-files-panel.png)

| # | Thành phần | Mô tả | Hành vi |
|---|---|---|---|
| 1 | **Thẻ kết nối** | `user@host`, địa chỉ IP, tab nguồn. Chấm xanh: đã nối; vàng: đang nối lại; đỏ: mất kết nối. | **Ngắt** đóng kết nối SFTP và socket. Khi mất kết nối: nút đổi thành **Nối lại**. |
| 2 | **Thanh điều hướng** | Lên một cấp, làm mới, về thư mục home; ô đường dẫn gõ được (có gợi ý tự hoàn thành); nút **Theo terminal**. | Xem [mục 10.4](#104-theo-thư-mục-của-terminal). |
| 3 | **Thao tác** | **Tải lên** (mở hộp chọn file/thư mục), **Tải về** (mục đang chọn, về `~/Downloads`), **Thư mục mới**, **Hiện file ẩn**. | *Tải về* mờ khi chưa chọn. Bấm giữ *Tải về* để chọn nơi lưu khác. |
| 4 | **Danh sách file** | Tên, kích thước, thời điểm sửa. Thư mục xếp trước. Bật thêm cột Quyền, Chủ sở hữu qua chuột phải vào tiêu đề. | Xem bảng thao tác bên dưới. Khi đang kéo file từ ngoài vào: viền nét đứt và dòng "Thả để tải lên `<đường dẫn>`". |
| 5 | **Hàng đợi truyền** | Mỗi dòng: chiều (↑ lên, ↓ về), tên, %, tốc độ, thời gian còn lại, nút huỷ. | Thu gọn/mở rộng bằng cách bấm tiêu đề. *Xoá mục đã xong* dọn các dòng hoàn tất. |
| 6 | **Dòng lỗi** | Nêu nguyên văn lỗi từ server và nút **Thử lại**. | Lỗi quyền: gợi ý tải lên `/tmp` rồi tự `sudo mv` trong terminal. |

**Thao tác trên danh sách file:**

| Thao tác | Kết quả |
|---|---|
| Bấm đôi thư mục | Đi vào |
| Bấm đôi file | Tải về `~/Downloads` (đổi được thành "mở để sửa" trong Cài đặt) |
| Kéo file/thư mục ra Nautilus hoặc desktop | Tải về vị trí thả |
| Kéo file từ Nautilus vào | Tải lên thư mục đang xem; thả lên một dòng thư mục thì tải vào thư mục đó |
| `Ctrl`/`Shift` + bấm | Chọn nhiều |
| `F2` | Đổi tên |
| `Delete` | Xoá trên server (luôn hỏi xác nhận; server không có thùng rác) |
| `Ctrl+C` trên file | Sao chép đường dẫn remote |
| Chuột phải | Tải về · Tải về tới… · Mở để sửa · Đổi tên · Xoá · Đổi quyền (chmod) · Sao chép đường dẫn · `cd` tới đây trong terminal |

**Mở để sửa:** tải file về thư mục tạm, mở bằng trình soạn thảo mặc định, theo dõi thay đổi; mỗi lần bạn lưu, app tự tải lên lại và báo ngắn "Đã lưu lên server". Giới hạn file dưới 20 MB.

### 10.4 Theo thư mục của terminal

Nút **Theo terminal** (bật mặc định) giữ panel Files ở cùng thư mục với shell remote. Hai cách lấy thư mục, thử theo thứ tự:

1. **OSC 7 từ server.** Nếu shell trên server có phát chuỗi báo thư mục (nhiều bản phân phối bật sẵn qua `vte.sh`), app đọc trực tiếp, tức thời.
2. **Hỏi qua kênh phụ.** Chạy trên server một lệnh ngắn tìm shell tương tác cùng phiên `sshd` rồi đọc `/proc/<pid>/cwd`. Thực hiện mỗi khi prompt quay lại. Chỉ áp dụng cho server Linux.

Khi cả hai không dùng được, nút tự tắt kèm chú thích; bạn điều hướng bằng tay và dùng mục chuột phải **`cd` tới đây trong terminal** cho chiều ngược lại.

App **không tự chèn gì vào shell của server**.

### 10.5 Hàng đợi truyền file

| Tính chất | Chi tiết |
|---|---|
| Song song | Tối đa 2 file cùng lúc cho mỗi host (chỉnh 1–4). |
| Thư mục | Duyệt đệ quy, giữ cấu trúc; hiện một dòng tổng, mở ra thấy từng file. |
| Tiếp tục khi đứt | Lưu vị trí đã truyền; khi nối lại thì truyền tiếp từ đó (kiểm tra kích thước và thời điểm sửa của file nguồn không đổi). |
| Toàn vẹn | Ghi vào `<tên>.termdeck-part`, xong mới đổi tên. So kích thước sau khi truyền. |
| Trùng tên | Hỏi qua [hộp thoại B](#11-hộp-thoại): Ghi đè · Bỏ qua · Giữ cả hai · Huỷ tất cả. |
| Giữ thuộc tính | Giữ thời điểm sửa; quyền file giữ khi tải lên (tuỳ chọn). |
| Huỷ | Dừng ngay, xoá file `.termdeck-part`. |
| Thoát app khi đang truyền | Hỏi xác nhận, nêu số file còn dở. |
| Thông báo | File trên 50 MB hoặc lượt truyền lâu hơn 30 giây: thông báo hệ thống khi xong. |

### 10.6 Hosts đã lưu

Mục tiêu: SSH một lần, lần sau chỉ cần bấm.

![Thanh Hosts](images/11-hosts.png)

| # | Thành phần | Mô tả | Hành vi |
|---|---|---|---|
| 1 | **Nút Hosts** | Ẩn/hiện thanh Hosts. | `F8`. Thanh rộng 220–360 px, kéo mép để đổi; trạng thái được nhớ. |
| 2 | **Ô tìm** | Lọc theo tên, địa chỉ, người dùng, nhóm. | Lọc ngay khi gõ; `↵` kết nối tới kết quả đầu tiên. `Ctrl+Shift+K` mở bảng kết nối nhanh ở giữa cửa sổ, dùng được cả khi thanh Hosts đang ẩn. |
| 3 | **Gần đây** | 5 host kết nối gần nhất, kèm thời điểm. | Thứ tự tự cập nhật sau mỗi lần kết nối. |
| 4 | **Nhóm** | Host xếp theo nhóm tự đặt (Production, Staging…), kèm số host. | Bấm tiêu đề để thu gọn/mở. Kéo host sang nhóm khác. Chuột phải tiêu đề: đổi tên, xoá nhóm, kết nối tất cả. |
| 5 | **Dòng host** | Ô màu với hai chữ đầu, tên hiển thị, `user@địa-chỉ[:cổng]`. Chấm xanh: đang có tab kết nối. | **Bấm một lần: mở tab mới và SSH vào host.** Nếu đã có tab đang nối tới host đó thì chuyển sang tab ấy; giữ `Ctrl` khi bấm để luôn mở tab mới. |
| 6 | **Menu chuột phải** | Kết nối · Kết nối ở tab chia đôi · Chỉ mở Files · Sửa · Nhân đôi · Sao chép lệnh ssh · Xoá. | *Chỉ mở Files*: mở kết nối nền và panel Files, không mở shell. *Xoá* hỏi xác nhận và xoá luôn mật khẩu trong Keyring. |
| 7 | **Chưa lưu** | Host bạn vừa SSH bằng lệnh gõ tay mà chưa có trong danh sách. | Nút **Lưu** thêm vào danh sách ngay với thông tin đã dò được. Mục tự mất sau 7 ngày nếu không lưu. |
| 8 | **Nhập từ `~/.ssh/config`** | Đọc các khối `Host` trong file cấu hình SSH và cho chọn host nào muốn đưa vào danh sách. | Chỉ đọc; app **không ghi** vào `~/.ssh/config`. |
| 9 | **Tab vừa mở** | Kết quả của một lần bấm: tab mới đã SSH xong, tên tab là tên host, panel Files sẵn sàng. | — |

**Ba cách một host vào được danh sách:**

| Cách | Diễn giải |
|---|---|
| Tự ghi nhận | Bạn gõ `ssh …` trong terminal và đăng nhập thành công. `SshWatcher` dò ra người dùng, địa chỉ, cổng, jump host thật (qua `ssh -G`) và đưa vào mục *Chưa lưu*, đồng thời hỏi một lần qua hộp thoại C bên dưới. |
| Thêm tay | Nút **+** trên thanh Hosts mở hộp thoại Sửa host trống. |
| Nhập | Từ `~/.ssh/config`, hoặc từ file `hosts.toml` xuất ra ở máy khác. |

**Khi bấm vào một host, app làm gì:**

1. Mở tab mới, chạy lệnh `ssh` dựng từ thông tin đã lưu, đi qua cùng hàm bọc ở [mục 10.2](#102-cách-hoạt-động). Nhờ vậy ghép kênh, panel Files và kéo thả hoạt động y như khi gõ tay.
2. Nếu host có mật khẩu (hoặc passphrase của khoá) trong Keyring: app tự trả lời câu hỏi mật khẩu của `ssh` qua cơ chế `SSH_ASKPASS`. Mật khẩu **không** xuất hiện trong dòng lệnh, trong lịch sử shell hay trong danh sách tiến trình.
3. Mọi câu hỏi khác vẫn hiện trong terminal để bạn tự trả lời: xác nhận fingerprint lần đầu, mã 2FA, cảnh báo host key thay đổi. App không bao giờ tự trả lời "yes".
4. Đăng nhập xong: `cd` tới *Thư mục mở sẵn* và chạy *Lệnh sau khi kết nối* nếu có.
5. Mật khẩu đã lưu bị từ chối: app không thử lại lần hai (tránh bị khoá tài khoản), để `ssh` hỏi trực tiếp trong terminal và đề nghị cập nhật mật khẩu sau khi vào được.

### 10.7 Thêm và sửa host

![Sửa host, kết nối nhanh và lưu host](images/12-host-editor.png)

**A — Hộp thoại Sửa host**

| # | Trường | Mô tả |
|---|---|---|
| 1 | **Tên hiển thị** | Tên trên thanh Hosts và trên tab. Để trống thì dùng địa chỉ. |
| 2 | **Địa chỉ, Người dùng, Cổng** | Địa chỉ nhận IP, tên miền, hoặc một alias trong `~/.ssh/config` (khi đó các tuỳ chọn trong file cấu hình vẫn áp dụng). Cổng mặc định 22. Dán cả chuỗi `user@host:port` vào ô Địa chỉ thì app tự tách. |
| 3 | **Xác thực** | *Khoá SSH*: chọn file khoá riêng, tuỳ chọn lưu passphrase. *Mật khẩu*: nhập mật khẩu. *SSH agent / mặc định*: không lưu gì, để OpenSSH tự xử lý như khi gõ tay. |
| 4 | **Lưu trong GNOME Keyring** | Bật: mật khẩu/passphrase cất trong Keyring của hệ thống. Tắt: app hỏi mỗi lần kết nối. |
| 5 | **Nhóm và Màu** | Chọn nhóm có sẵn hoặc gõ tên nhóm mới. Màu dùng cho ô chữ trên thanh Hosts và một vạch màu trên tab, giúp nhận ra đang ở máy production. |
| 6 | **Nâng cao** | *Jump host*: chọn một host đã lưu làm trạm trung chuyển (`ProxyJump`). *Thư mục mở sẵn*: nơi shell và panel Files bắt đầu. *Lệnh chạy sau khi kết nối*. |
| 7 | **Nút** | Xoá · Huỷ · Lưu · **Lưu và kết nối**. Trước khi lưu, nút *Kiểm tra kết nối* (trong phần Nâng cao) thử đăng nhập và báo kết quả. |

**B — Bảng kết nối nhanh** (`Ctrl+Shift+K`): gõ vài chữ để lọc, `↑` `↓` để chọn, `↵` kết nối, `Ctrl+↵` mở ở ô chia đôi, `Alt+↵` chỉ mở Files. Nếu chuỗi gõ không khớp host nào, dòng cuối cho phép kết nối thẳng tới chuỗi đó như một địa chỉ mới.

**C — Lưu host vừa kết nối**: hiện một lần, dạng thông báo nhỏ ở góc, sau khi bạn đăng nhập thành công tới một host chưa có trong danh sách. *Không hỏi lại host này* đưa host vào danh sách bỏ qua. Tắt hẳn được trong Cài đặt.

### 10.8 Lưu trữ và bảo mật của Hosts

| Dữ liệu | Lưu ở đâu | Ghi chú |
|---|---|---|
| Tên, địa chỉ, người dùng, cổng, nhóm, màu, đường dẫn file khoá, tuỳ chọn nâng cao | `~/.config/termdeck/hosts.toml`, quyền 600 | File văn bản, sao lưu và chép sang máy khác được. **Không chứa mật khẩu.** |
| Mật khẩu, passphrase | GNOME Keyring (libsecret), gắn với mã định danh của host | Mã hoá bằng mật khẩu đăng nhập máy; xem/xoá được bằng app *Passwords and Keys*. |
| Lịch sử *Gần đây*, mục *Chưa lưu*, danh sách bỏ qua | `~/.local/state/termdeck/hosts-state.json` | Xoá được từ Cài đặt. |
| Khoá riêng SSH | Không sao chép | App chỉ lưu đường dẫn tới file khoá của bạn. |

- **Xuất/nhập:** menu của thanh Hosts có *Xuất danh sách host* (ra `hosts.toml`, không kèm mật khẩu) và *Nhập*.
- **Không có Keyring** (phiên không có dịch vụ Secret Service): lựa chọn lưu mật khẩu bị tắt, kèm giải thích; app không bao giờ lùi về lưu mật khẩu dạng văn bản.
- **Trợ giúp `termdeck-askpass`:** chương trình nhỏ mà `ssh` gọi khi cần mật khẩu. Nó chỉ trả mật khẩu cho đúng host đang được app kết nối, chỉ một lần cho mỗi lượt kết nối, và chỉ khi câu hỏi là câu hỏi mật khẩu/passphrase (không trả lời câu hỏi xác nhận host key).

---

## 11. Hộp thoại

![Các hộp thoại xác nhận](images/08-dialogs.png)

| | Hộp thoại | Hiện khi nào | Nội dung và nút |
|---|---|---|---|
| A | **Xác nhận dọn rác** | Bấm **Dọn** ở panel Dọn dẹp. | Liệt kê từng nhóm, dung lượng, cách xoá (xoá hẳn / thùng rác / cần mật khẩu). Nói trước sẽ hỏi mật khẩu mấy lần. Nút mặc định là **Huỷ**; **Dọn** là nút đỏ. |
| B | **File đã tồn tại** | Truyền file gặp trùng tên. | So sánh kích thước và thời điểm sửa hai bên, đánh dấu bên mới hơn. Ô "Áp dụng cho N file còn lại". Nút: Ghi đè · Bỏ qua · Giữ cả hai (thêm hậu tố ` (1)`) · Huỷ tất cả. |
| C | **Tiến trình chưa thoát** | 5 giây sau SIGTERM mà tiến trình còn sống. | Giải thích hậu quả của buộc dừng. Nút: Chờ thêm 10 giây · Để yên · **Buộc dừng** (đỏ). |

Các hộp thoại khác, cùng khuôn mẫu:

- **Đóng tab đang chạy lệnh:** nêu tên tiến trình; nút Huỷ · Đóng tab.
- **Xoá trên server:** nêu số file/thư mục và cảnh báo không khôi phục được; nút Huỷ · Xoá.
- **Dán nhiều dòng:** hiện nội dung sắp dán; nút Huỷ · Dán.
- **Thoát khi đang truyền file:** nút Ở lại · Thoát và huỷ.

Quy ước chung: nút phá huỷ màu đỏ và **không bao giờ** là nút mặc định khi nhấn Enter; `Esc` luôn là huỷ.

---

## 12. Cài đặt

Cửa sổ Cài đặt (`Ctrl+,`) theo mẫu `AdwPreferencesWindow`, năm trang. Lưu tại `~/.config/termdeck/config.toml`.

| Trang | Tuỳ chọn | Mặc định |
|---|---|---|
| **Giao diện** | Chế độ màu (theo hệ thống / sáng / tối) | Theo hệ thống |
| | Bảng màu terminal (5 bảng dựng sẵn + nhập file) | Theo GNOME Terminal |
| | Font và cỡ chữ terminal | Font monospace của hệ thống, 12 |
| | Vị trí panel (phải / dưới) | Phải |
| | Hiện thanh trạng thái | Bật |
| | Ngôn ngữ | Theo hệ thống |
| **Terminal** | Shell | `$SHELL` |
| | Số dòng cuộn ngược | 10.000 |
| | Bôi đen tự sao chép | Tắt |
| | Hỏi trước khi dán nhiều dòng | Bật |
| | Thông báo khi lệnh dài kết thúc (ngưỡng giây) | Bật, 30 |
| | Shell hook | Bật |
| **Monitor** | Chu kỳ cập nhật (1 / 2 / 5 giây) | 2 |
| | CPU % tính trên (một nhân / tổng) | Một nhân |
| | Ngưỡng cảnh báo RAM một tiến trình | 2 GB |
| | Ngưỡng cảnh báo CPU và thời gian | 80%, 30 giây |
| | Ngưỡng cảnh báo ổ đĩa còn trống | 10% |
| **Dọn dẹp** | Journal: giữ lại bao nhiêu ngày | 7 |
| | `~/.cache`: coi là cũ sau bao nhiêu ngày | 30 |
| | Ngủ lâu: số giờ và ngưỡng RAM | 6 giờ, 150 MB |
| | Danh sách bỏ qua (tiến trình và đường dẫn) | Trống |
| | Thư mục tìm project (`node_modules`, Unity) | Thư mục home |
| **SSH** | Tự mở panel Files khi SSH | Bật |
| | Theo thư mục của terminal | Bật |
| | Thư mục tải về | `~/Downloads` |
| | Số file truyền song song mỗi host | 2 |
| | Giữ kết nối sau khi đóng tab | 10 phút |
| | Bấm đôi file (tải về / mở để sửa) | Tải về |
| | Tự ghi nhận host gõ tay vào mục *Chưa lưu* | Bật |
| | Hỏi lưu host sau lần đăng nhập đầu | Bật |
| | Bấm vào host đang kết nối (chuyển tới tab đó / mở tab mới) | Chuyển tới tab đó |
| | Cho phép lưu mật khẩu vào Keyring | Bật |
| | Xoá lịch sử *Gần đây* | (nút) |

---

## 13. Phím tắt

| Phím | Chức năng |
|---|---|
| `Ctrl+Shift+T` | Tab mới |
| `Ctrl+Shift+W` | Đóng tab |
| `Ctrl+PgUp` / `Ctrl+PgDn` | Tab trước / sau |
| `Alt+1` … `Alt+9` | Tới tab số N |
| `Ctrl+Shift+O` / `Ctrl+Shift+E` | Chia ngang / chia dọc |
| `Alt+mũi tên` | Chuyển focus giữa các ô chia |
| `Ctrl+Shift+C` / `Ctrl+Shift+V` | Sao chép / dán |
| `Ctrl+Shift+F` | Tìm trong terminal |
| `Ctrl` `+` / `-` / `0` | Phóng to / thu nhỏ / về mặc định |
| `F8` | Bật/tắt thanh Hosts |
| `Ctrl+Shift+K` | Kết nối nhanh tới host đã lưu |
| `F9` | Bật/tắt panel |
| `Ctrl+Shift+1` … `4` | Mở panel Monitor / Ổ đĩa / Dọn dẹp / Files |
| `Ctrl+Shift+U` | Tải lên (khi tab đang SSH) |
| `Ctrl+,` | Cài đặt |
| `F11` | Toàn màn hình |

Mọi phím tắt của app đều có `Shift` hoặc phím chức năng để không tranh với phím của chương trình chạy trong terminal. Đổi được trong Cài đặt (bản sau 1.0).

---

## 14. Cấu trúc repo

```
termdeck/
├── README.md
├── pyproject.toml
├── termdeck/
│   ├── __main__.py              # điểm vào: python3 -m termdeck
│   ├── app.py                   # Adw.Application, action, phím tắt
│   ├── window.py                # cửa sổ chính, bố cục, lưu trạng thái
│   ├── config.py                # đọc/ghi config.toml
│   ├── events.py                # EventBus, cầu nối luồng nền -> luồng UI
│   ├── terminal/
│   │   ├── tab.py               # TerminalTab: VTE, chia đôi, kéo thả
│   │   ├── shell_hook.py        # sinh rcfile, khởi động shell
│   │   └── ssh_watcher.py       # phát hiện tab đang ssh tới đâu
│   ├── monitor/
│   │   ├── sampler.py           # ProcessSampler
│   │   ├── grouping.py          # gộp theo ứng dụng
│   │   └── disk.py              # DiskScanner, phân vùng
│   ├── cleaner/
│   │   ├── rules.py             # danh sách quy tắc và đường dẫn cho phép
│   │   ├── engine.py            # quét, chạy thử, dọn, nhật ký
│   │   └── idle.py              # IdleDetector
│   ├── ssh/
│   │   ├── hosts.py             # HostStore: hosts.toml, Keyring, nhập ~/.ssh/config
│   │   ├── askpass.py           # termdeck-askpass: trả mật khẩu cho ssh
│   │   ├── mux.py               # SshMux: socket điều khiển, check, exit
│   │   ├── sftp.py              # SftpClient qua tiến trình ssh phụ
│   │   └── transfers.py         # TransferQueue
│   └── ui/
│       ├── statusbar.py
│       ├── monitor_panel.py
│       ├── disk_panel.py
│       ├── cleaner_panel.py
│       ├── files_panel.py
│       ├── hosts_sidebar.py
│       ├── host_editor.py
│       ├── dialogs.py
│       └── preferences.py
├── data/
│   ├── shell-hook.bash
│   ├── shell-hook.zsh
│   ├── termdeck-helper          # script chạy qua pkexec
│   ├── com.kiaisoft.termdeck.policy
│   ├── com.kiaisoft.termdeck.desktop
│   └── icons/
├── po/                          # bản dịch vi, en
├── tests/
│   ├── test_grouping.py
│   ├── test_disk_scanner.py
│   ├── test_cleaner_rules.py
│   ├── test_idle.py
│   ├── test_ssh_watcher.py
│   ├── test_hosts.py
│   ├── test_transfers.py
│   └── sshd/                    # sshd cục bộ dùng cho test tích hợp
├── packaging/
│   └── build-deb.sh
└── docs/
    ├── PLAN.md                  # tài liệu này
    ├── images/                  # mockup (SVG + PNG)
    └── mockups/                 # gen.py, render.sh
```

---

## 15. Lộ trình thực hiện

Mỗi giai đoạn kết thúc bằng một bản chạy được và được kiểm tra trên app thật trước khi sang giai đoạn sau.

### Giai đoạn 0 — Thử nghiệm kỹ thuật

Bốn điểm chưa chắc chắn cần thử bằng script ngắn trước khi viết app (xem [mục 18](#18-rủi-ro-và-điểm-cần-thử-trước)).

| Việc | Xong khi |
|---|---|
| VTE GTK4 chạy được shell với rcfile tuỳ biến | Cửa sổ trống có terminal, hàm `ssh` đã được bọc, OSC 7 đọc được |
| `paramiko.SFTPClient` nói chuyện qua `ssh -S … -s host sftp` | Script liệt kê thư mục và tải một file 100 MB qua `sshd` cục bộ, không hỏi mật khẩu |
| Tìm đúng socket từ tiến trình `ssh` của tab | Script nhận PID của `ssh`, in ra đường dẫn socket và trạng thái `-O check` |
| `ssh` nhận mật khẩu từ Keyring qua askpass | Script lưu một mật khẩu vào Keyring rồi đăng nhập `sshd` cục bộ trong một PTY mà không gõ gì |

### Giai đoạn 1 — Khung app và terminal

| Việc | Chi tiết |
|---|---|
| Khung `Adw.Application`, cửa sổ, thanh tiêu đề | Lưu/khôi phục kích thước |
| Tab (`Adw.TabView`) và `TerminalTab` | Tab mới thừa hưởng thư mục |
| Chia đôi ngang/dọc | `Gtk.Paned` lồng nhau |
| Sao chép/dán, tìm kiếm, phóng to chữ, liên kết | |
| Shell hook bash + zsh | OSC 7, OSC 133 |
| Đóng tab an toàn | |
| Cài đặt: trang Giao diện và Terminal | |

**Xong khi:** dùng thay được GNOME Terminal trọn một ngày làm việc (vim, htop, tmux, git đều hiển thị đúng).

### Giai đoạn 2 — Monitor và thanh trạng thái

| Việc | Chi tiết |
|---|---|
| `ProcessSampler` + test | CPU %, PSS/RSS, cổng |
| Gộp theo ứng dụng + test | cgroup, `.desktop` |
| Khung panel bên phải và bộ chuyển | |
| Panel Monitor: biểu đồ, bảng, lọc, sắp xếp | |
| Menu chuột phải, kết thúc tiến trình, hộp thoại C | |
| Thanh trạng thái và cảnh báo | |
| Cửa sổ Chi tiết | |

**Xong khi:** số liệu khớp với `top`/`htop` (sai lệch RAM dưới 5%); kết thúc được một tiến trình thử; app tự dùng dưới 1% CPU khi panel mở.

### Giai đoạn 3 — Ổ đĩa

| Việc | Chi tiết |
|---|---|
| `DiskScanner` + test | huỷ được, không vượt phân vùng, hard link |
| Thẻ phân vùng | |
| Ba chế độ xem | Thư mục, File lớn nhất, Theo loại |
| Thao tác: mở terminal, mở Files, thùng rác | |

**Xong khi:** tổng dung lượng thư mục home khớp `du -sx` (sai lệch dưới 1%); quét 200.000 mục dưới 6 giây; giao diện vẫn mượt trong lúc quét.

### Giai đoạn 4 — Dọn dẹp

| Việc | Chi tiết |
|---|---|
| `CleanerEngine` + khung quy tắc + chạy thử | |
| Các quy tắc mức An toàn không cần admin | Thùng rác, thumbnail, pip/npm/yarn, file tạm |
| `termdeck-helper` + polkit policy + các quy tắc admin | apt, journal, crash, snap |
| Các quy tắc mức Cân nhắc và Chọn tay | |
| Panel Dữ liệu rác, Xem trước, hộp thoại A, nhật ký | |
| `IdleDetector` + test, panel Tiến trình thừa | |

**Xong khi:** bộ test chứng minh engine từ chối mọi đường dẫn ngoài danh sách cho phép (kể cả qua symlink); dọn thật trên máy giải phóng đúng dung lượng đã báo (sai lệch dưới 5%); bốn loại tiến trình thừa đều được phát hiện với tiến trình giả lập.

### Giai đoạn 5 — Chuyển file qua SSH

| Việc | Chi tiết |
|---|---|
| Hàm bọc `ssh`, `SshWatcher`, `SshMux` + test | |
| `SftpClient` | liệt kê, stat, đổi tên, xoá, mkdir, chmod |
| Panel Files: duyệt, điều hướng, thao tác | |
| `TransferQueue`: lên/về, thư mục, tiến độ, huỷ | |
| Kéo thả hai chiều (panel và terminal) | |
| Trùng tên (hộp thoại B), tiếp tục khi đứt | |
| Theo thư mục của terminal | |
| Mở để sửa | |
| Kết nối thủ công khi không tự nhận được | |
| `HostStore` + test: `hosts.toml`, Keyring, nhập `~/.ssh/config`, tự ghi nhận host gõ tay | |
| Thanh Hosts, hộp thoại Sửa host, bảng kết nối nhanh | |
| `termdeck-askpass` và kết nối một lần bấm | |

**Xong khi:** gõ `ssh host` (có mật khẩu hoặc 2FA) → panel hiện ra mà không hỏi lại; kéo thả một thư mục 1.000 file và một file 1 GB cả hai chiều, kết quả khớp checksum; rút mạng giữa chừng rồi cắm lại, truyền tiếp được; gõ tay `ssh` tới một host mới → host hiện ở *Chưa lưu* → lưu kèm mật khẩu → đóng tab → bấm vào host là vào thẳng shell không phải gõ gì; mật khẩu không xuất hiện trong `ps`, lịch sử shell hay `hosts.toml`.

### Giai đoạn 6 — Hoàn thiện và đóng gói

| Việc | Chi tiết |
|---|---|
| Các trang Cài đặt còn lại | |
| Bản dịch vi/en | |
| Biểu tượng, file `.desktop`, "Mở TermDeck tại đây" trong Nautilus | |
| `build-deb.sh`, kiểm tra cài/gỡ sạch | |
| README: cài đặt, ảnh chụp thật, câu hỏi thường gặp | |

**Xong khi:** `sudo apt install ./termdeck_1.0.0_all.deb` trên Ubuntu 24.04 sạch → mở từ menu ứng dụng → cả bốn nhóm chức năng chạy được.

### Thứ tự

Giai đoạn 0 → 1 là bắt buộc trước. Sau đó 2, 3, 4 và 5 độc lập với nhau (chỉ 4 phần *Tiến trình thừa* cần `ProcessSampler` của 2). Nếu chuyển file qua SSH là thứ cần dùng sớm nhất, làm 5 ngay sau 1. Trong giai đoạn 5, phần Hosts (ba dòng cuối của bảng) không phụ thuộc phần truyền file nên có thể làm trước.

---

## 16. Kiểm thử

| Loại | Phạm vi | Công cụ |
|---|---|---|
| Unit | Toàn bộ tầng dịch vụ: gộp ứng dụng, quét đĩa, quy tắc dọn, phát hiện tiến trình thừa, hàng đợi truyền | pytest, thư mục tạm, tiến trình giả lập |
| An toàn | Engine dọn rác: đường dẫn ngoài danh sách, symlink trỏ ra ngoài, file đổi chủ giữa quét và dọn, đường dẫn bị chặn cứng | pytest, mỗi quy tắc có test "không được xoá" |
| Tích hợp SSH | `sshd` cục bộ chạy cổng riêng bằng khoá tạm: ghép kênh, liệt kê, truyền, đứt/nối lại | pytest + script trong `tests/sshd/` |
| Hosts | Đọc/ghi `hosts.toml`, phân tích `~/.ssh/config`, dựng lệnh `ssh` từ host; askpass chỉ trả lời đúng câu hỏi mật khẩu, đúng một lần | pytest, Keyring giả lập |
| Helper root | `termdeck-helper` từ chối mọi tham số ngoài danh sách lệnh | pytest gọi trực tiếp script, không cần root |
| Giao diện | Mở app thật, đi qua từng luồng trong tài liệu này, chụp ảnh đối chiếu mockup | Thủ công theo checklist; chạy không màn hình bằng `xvfb-run` để bắt lỗi khởi động |
| Hiệu năng | CPU khi rảnh, RAM, thời gian quét, tốc độ truyền so với `scp` | Script đo, ghi kết quả vào `docs/` |

Quy ước: quy tắc dọn rác mới **không được merge** nếu thiếu test an toàn đi kèm.

---

## 17. Đóng gói và cài đặt

- Gói `.deb` kiến trúc `all`, dựng bằng `packaging/build-deb.sh` (dùng `dpkg-deb`, không cần công cụ ngoài).
- `Depends`: `python3 (>= 3.10)`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`, `gir1.2-vte-3.91`, `python3-gi`, `python3-psutil`, `python3-paramiko`, `gir1.2-secret-1`, `openssh-client`, `policykit-1 | polkitd`.

| Cài vào | Nội dung |
|---|---|
| `/usr/lib/python3/dist-packages/termdeck/` | Mã nguồn |
| `/usr/bin/termdeck` | Lệnh khởi động |
| `/usr/libexec/termdeck-helper` | Helper chạy qua `pkexec` (chủ sở hữu root, quyền 755) |
| `/usr/libexec/termdeck-askpass` | Trợ giúp trả mật khẩu đã lưu cho `ssh` |
| `/usr/share/polkit-1/actions/` | Policy cho helper |
| `/usr/share/applications/` | File `.desktop` |
| `/usr/share/icons/hicolor/` | Biểu tượng |
| `/usr/share/termdeck/` | Shell hook |

Dữ liệu người dùng: cấu hình và danh sách host ở `~/.config/termdeck/`, mật khẩu host trong GNOME Keyring, nhật ký và mẫu tiến trình ở `~/.local/state/termdeck/`, socket SSH ở `$XDG_RUNTIME_DIR/termdeck/` (quyền 700, tự mất khi đăng xuất). Gỡ gói không xoá dữ liệu người dùng.

Chạy khi phát triển, không cần cài: `python3 -m termdeck` từ thư mục repo.

---

## 18. Rủi ro và điểm cần thử trước

| Rủi ro | Mức | Cách xử lý |
|---|---|---|
| `paramiko.SFTPClient` không chạy ổn qua stdin/stdout của tiến trình `ssh` phụ | Cao — **chưa kiểm chứng** | Thử ở giai đoạn 0. Phương án dự phòng: điều khiển `sftp -b -` qua cùng socket; chậm hơn và phải tự phân tích kết quả, nhưng chắc chắn chạy. |
| Không suy ra được đường dẫn socket từ tiến trình `ssh` của tab (token `%C` phụ thuộc phiên bản OpenSSH) | Trung bình — **chưa kiểm chứng** | Thử ở giai đoạn 0. Dự phòng: hàm bọc `ssh` tự chọn đường dẫn socket và báo cho app bằng một chuỗi OSC riêng. |
| Server tắt ghép kênh (`MaxSessions 1`) hoặc tắt SFTP | Trung bình | Phát hiện qua lỗi mở kênh; báo rõ nguyên nhân và đề nghị kết nối riêng. Không có SFTP thì báo không hỗ trợ. |
| Hàm bọc `ssh` xung đột với alias/hàm `ssh` sẵn có của người dùng | Thấp | Hook kiểm tra trước; nếu đã có thì không ghi đè, dùng chế độ kết nối thủ công và báo trong Cài đặt. |
| "Theo thư mục của terminal" không hoạt động trên server không phải Linux hoặc shell lạ | Trung bình | Đã thiết kế là tính năng "được thì tốt": tự tắt, không báo lỗi. |
| `SSH_ASKPASS` không được `ssh` gọi khi đang chạy trong terminal (cần `SSH_ASKPASS_REQUIRE=force`, có từ OpenSSH 8.4) | Trung bình — **chưa kiểm chứng** | Thử ở giai đoạn 0. Ubuntu 22.04 và 24.04 đều có OpenSSH mới hơn 8.4. Dự phòng: app tự gõ mật khẩu vào PTY khi thấy dấu nhắc mật khẩu. |
| Mật khẩu đã lưu bị lộ | Cao về hậu quả | Chỉ cất trong Keyring; không ghi ra file, dòng lệnh, log; askpass chỉ trả lời đúng host, một lần; lưu mật khẩu là lựa chọn bật tay cho từng host. |
| Dọn nhầm thứ người dùng còn cần | Cao về hậu quả | Danh sách cho phép viết cứng, ba mức an toàn, xem trước, thùng rác khi có thể, test an toàn bắt buộc, nhật ký. |
| Gợi ý kill nhầm tiến trình đang cần | Trung bình | Không bao giờ tự kill; lý do cụ thể trên từng thẻ; danh sách bỏ qua; ứng dụng có giao diện không tick sẵn. |
| Kéo thả giữa Nautilus và app khác nhau trên X11 và Wayland | Trung bình | Thử cả hai ở giai đoạn 5; luôn có nút Tải lên/Tải về làm đường thay thế. |
| Gộp theo ứng dụng sai với app Flatpak/Snap | Thấp | Chỉ ảnh hưởng hiển thị; có nút tắt gộp. |
| `gir1.2-vte-3.91` không có trên Ubuntu 22.04 | Trung bình | Kiểm tra ở giai đoạn 6; nếu thiếu thì chỉ hỗ trợ chính thức 24.04 trở lên. |

---

## 19. Việc cần quyết

| # | Câu hỏi | Đề xuất |
|---|---|---|
| 1 | Tên app | **TermDeck** (đang dùng tạm trong toàn bộ tài liệu và tên repo) |
| 2 | Thứ tự sau giai đoạn 1 | Theo số thứ tự 2 → 5; đổi 5 lên trước nếu cần chuyển file SSH sớm |
| 3 | Ngôn ngữ giao diện mặc định | Theo hệ thống, có cả tiếng Việt và tiếng Anh |
| 4 | Đẩy repo lên GitHub | Chưa; hiện chỉ là repo cục bộ |
| 5 | Hỗ trợ Ubuntu 22.04 | Quyết sau khi kiểm tra gói VTE ở giai đoạn 6 |
| 6 | Mã định danh app (`com.kiaisoft.termdeck`) | Đang dùng tạm trong tên file `.desktop` và policy; đổi nếu muốn tên khác |
