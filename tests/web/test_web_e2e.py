from __future__ import annotations

import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from webhelpers import TOKEN, WINDOWS, free_port, term_text, type_line, wait_text


def open_panel(page, name: str) -> None:
    page.click(f"#panel-nav button[data-panel='{name}']")


# ------------------------------------------------------------- security ----

def test_refuses_requests_without_the_token(server):
    for path in ("/", "/static/app.css", "/ws"):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(server.base + path, timeout=5)
        assert e.value.code == 403


def test_refuses_other_host_header_and_foreign_origin(server):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    c.request("GET", "/static/app.css", headers={"Host": "evil.example", "Cookie": f"td={TOKEN}"})
    assert c.getresponse().status == 403
    c = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    c.request("GET", "/ws", headers={
        "Cookie": f"td={TOKEN}", "Origin": "http://evil.example", "Upgrade": "websocket",
        "Connection": "Upgrade", "Sec-WebSocket-Version": "13",
        "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="})
    assert c.getresponse().status == 403


# ------------------------------------------------------------- terminal ----

def test_terminal_runs_commands(page):
    type_line(page, "echo hello-$(40+2)" if WINDOWS else "echo hello-$((40+2))")
    wait_text(page, "hello-42")


def test_terminal_unicode_roundtrip(page):
    type_line(page, "echo 'tiếng việt có dấu'")
    text = wait_text(page, "tiếng việt có dấu")
    # the typed line and its output; a long prompt may wrap the typed line
    assert text.replace("\n", "").count("tiếng việt có dấu") >= 2


def test_new_tab_close_tab_and_resize(page):
    assert page.locator("#tab-list .side-item").count() == 1
    page.click("#new-tab")
    page.wait_for_function("window.termdeck.tabs.length === 2")
    type_line(page, "echo second-tab")
    wait_text(page, "second-tab")
    cols_before = page.evaluate("window.termdeck.activeTab().term.cols")
    page.set_viewport_size({"width": 1100, "height": 700})
    page.wait_for_function(f"window.termdeck.activeTab().term.cols < {cols_before}")
    cols = page.evaluate("window.termdeck.activeTab().term.cols")
    # the pty really got the new size
    type_line(page, "$Host.UI.RawUI.WindowSize.Width" if WINDOWS else "tput cols")
    wait_text(page, f"\n{cols}")
    page.locator("#tab-list .side-item.active .x").click()
    page.wait_for_function("window.termdeck.tabs.length === 1")
    assert "second-tab" not in term_text(page)


def test_closed_shell_offers_to_close(page):
    type_line(page, "exit")
    wait_text(page, "Phiên đã kết thúc")
    page.keyboard.press("Enter")
    page.wait_for_function("window.termdeck.tabs.length === 0")
    assert page.locator("#no-tabs").is_visible()


# -------------------------------------------------------------- monitor ----

def test_monitor_lists_processes_and_ends_one(page, home):
    marker = "termdeck_victim_marker"
    exe = sys.executable.replace("\\", "/")
    call = "& " if WINDOWS else ""
    type_line(page, f"{call}'{exe}' -c 'import time; time.sleep(600)  # {marker}'")
    open_panel(page, "monitor")
    page.wait_for_selector("#p-monitor .trow", timeout=20000)
    assert page.locator("#p-monitor .trow").count() > 5          # the whole machine is listed
    assert "tiến trình" in page.locator("#p-monitor .foot").inner_text()
    # filter down to the one process this test started (the filter also matches command lines)
    page.fill("#p-monitor input[type=search]", marker)
    row = page.locator("#p-monitor .trow")
    page.wait_for_function("document.querySelectorAll('#p-monitor .trow').length === 1", timeout=20000)
    assert "python" in row.inner_text().lower()
    assert "MB" in row.inner_text() or "KB" in row.inner_text()
    row.locator("button").click()                                # ours: no admin prompt
    if page.locator(".modal .btn.danger").count():               # a venv launcher makes it two
        page.locator(".modal .btn.danger").click()
    page.wait_for_function("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('Đã kết thúc'))")
    page.wait_for_function("document.querySelector('#p-monitor .scroll').textContent.includes('Không có tiến trình nào khớp')",
                           timeout=20000)
    type_line(page, "echo back-at-prompt")                       # the shell itself survived
    wait_text(page, "\nback-at-prompt")


# ----------------------------------------------------------------- disk ----

def test_disk_scan_multi_select_and_trash(page, home, tmp_path):
    data = tmp_path / "scanme"
    for i, mb in enumerate((3, 2, 1)):
        d = data / f"dir{i}"
        d.mkdir(parents=True)
        (d / "big.bin").write_bytes(os.urandom(1024) * 1024 * mb)
    open_panel(page, "disk")
    page.fill("#p-disk input.mono", str(data))
    page.click("#p-disk .toolbar .btn")
    page.wait_for_selector("#p-disk .trow[data-key]")
    page.wait_for_function("document.querySelector('#p-disk .foot').textContent.includes('3,0 MB') || "
                           "document.querySelector('#p-disk .foot').textContent.includes('6,0 MB')")
    rows = page.locator("#p-disk .scroll .trow[data-key]")
    assert rows.count() == 3
    assert "dir0" in rows.nth(0).inner_text()               # biggest first
    rows.nth(0).click()
    rows.nth(1).click(modifiers=["Control"])
    assert page.locator("#p-disk .trow.sel").count() == 2
    time.sleep(2.5)                                         # a selection must survive refreshes
    assert page.locator("#p-disk .trow.sel").count() == 2
    assert "Thùng rác (2)" in page.locator("#p-disk .foot").inner_text()
    page.click("#p-disk .foot .btn")
    dlg = page.locator(".modal")
    assert "Chuyển 2 mục vào thùng rác?" in dlg.inner_text()
    dlg.locator(".btn.danger").click()
    page.wait_for_function("document.querySelectorAll('#p-disk .scroll .trow[data-key]').length === 1")
    assert not (data / "dir0").exists() and not (data / "dir1").exists()
    assert (data / "dir2" / "big.bin").exists()
    # shift-click and drag select a range
    page.fill("#p-disk input.mono", str(tmp_path))
    page.click("#p-disk .toolbar .btn")
    page.locator("#p-disk .scroll .trow[data-key]", has_text="scanme").wait_for()
    first = page.locator("#p-disk .scroll .trow[data-key]").first
    first.locator(".tw").click()                            # expand: children load on demand
    page.locator("#p-disk .scroll .trow[data-key]", has_text="dir2").wait_for()


def test_disk_refuses_to_trash_system_folders(page, home):
    r = page.evaluate("(p) => window.termdeck.rpc('disk.trash', {paths: [p]})", str(home))
    assert r["removed"] == [] and "hệ thống" in r["failed"][0][1]
    assert home.exists()


# -------------------------------------------------------------- cleaner ----

def test_cleaner_finds_and_removes_only_cache(page, home):
    if WINDOWS:
        cache = home / "AppData" / "Local" / "pip" / "Cache"
    else:
        cache = home / ".cache" / "pip"
    (cache / "http").mkdir(parents=True, exist_ok=True)
    (cache / "http" / "blob").write_bytes(b"x" * 300_000)
    keep = home / "Documents" / "important.txt"
    keep.parent.mkdir(exist_ok=True)
    keep.write_text("keep me")
    open_panel(page, "cleaner")
    page.click("#p-cleaner .toolbar .btn")
    page.wait_for_selector("#p-cleaner .clean-group", timeout=60000)
    group = page.locator("#p-cleaner .clean-group", has_text="Cache pip")
    group.wait_for()
    # tick only pip
    page.evaluate("""() => { for (const b of document.querySelectorAll('#p-cleaner .clean-head input')) if (b.checked) b.click(); }""")
    page.locator("#p-cleaner .clean-group", has_text="Cache pip").locator(".clean-head input").check()
    page.click("#p-cleaner .foot .btn.danger")
    page.locator(".modal .btn.danger").click()
    page.wait_for_function("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('Đã giải phóng'))",
                           timeout=60000)
    assert not (cache / "http" / "blob").exists()
    assert cache.exists()                                   # only the contents go
    assert keep.read_text() == "keep me"


# ---------------------------------------------------------------- hosts ----

def test_save_host_and_click_to_connect(page):
    port = free_port()                                      # nothing listens here
    page.click("#host-add")
    page.fill("#hf-address", f"tester@127.0.0.1:{port}")
    page.fill("#hf-name", "Máy thử")
    page.locator("#hf-name").press("Tab")
    assert page.input_value("#hf-user") == "tester"
    assert page.input_value("#hf-port") == str(port)
    page.locator(".modal .btn.primary").click()             # "Lưu và kết nối"
    page.wait_for_function("window.termdeck.tabs.length === 2")
    item = page.locator("#host-list .side-item", has_text="Máy thử")
    item.wait_for()
    assert f"tester@127.0.0.1:{port}" in item.inner_text()
    text = wait_text(page, "Phiên đã kết thúc", timeout=40)
    assert "refused" in text.lower() or "connect" in text.lower()
    assert page.locator("#tab-list .side-item.active").inner_text().startswith("SSH")
    # the host survives a reload
    page.reload()
    page.wait_for_selector("html[data-ready='1']")
    page.locator("#host-list .side-item", has_text="Máy thử").wait_for()
    # and can be removed
    page.locator("#host-list .side-item", has_text="Máy thử").click(button="right")
    page.locator(".menu button", has_text="Xoá").click()
    page.locator(".modal .btn.danger").click()
    page.wait_for_function("!document.querySelector('#host-list .side-item')")


# ------------------------------------------------------------ ssh files ----

@pytest.mark.skipif(WINDOWS or not Path("/usr/sbin/sshd").exists(), reason="needs a local sshd")
def test_files_follow_ssh_tab_upload_download_delete(page, home, tmp_path, sshd):
    remote = tmp_path / "remote"
    remote.mkdir()
    for i in range(12):
        (remote / f"file{i:02d}.txt").write_text(f"remote {i}")
    (home / "up.txt").write_text("uploaded by test")
    type_line(page, f"ssh -F {sshd.client_config} testhost")
    page.wait_for_function("window.termdeck.activeTab().target !== null", timeout=30000)
    # the Files panel opens by itself and shows the remote home
    page.wait_for_selector("#p-files:not([hidden]) .crumbs", timeout=30000)
    assert "127.0.0.1" in page.locator("#tab-list .side-item.active .t2").inner_text()
    page.click("#p-files button[title='Nhập đường dẫn…']")
    page.fill(".modal input", str(remote))
    page.locator(".modal .btn.primary").click()
    page.wait_for_selector("#p-files .trow[data-key$='file00.txt']")
    rows = page.locator("#p-files .scroll .trow[data-key]")
    assert rows.count() == 12
    # select everything and wait: the selection must stay (regression: it used to vanish)
    rows.nth(0).click()
    rows.nth(11).click(modifiers=["Shift"])
    assert page.locator("#p-files .trow.sel").count() == 12
    time.sleep(4)
    assert page.locator("#p-files .trow.sel").count() == 12
    assert "Tải về (12)" in page.locator("#p-files .foot").inner_text()
    # download two files
    rows.nth(0).click()
    rows.nth(1).click(modifiers=["Control"])
    page.click("#p-files .foot .btn:has-text('Tải về')")
    deadline = time.time() + 20
    while time.time() < deadline and not (home / "Downloads" / "file01.txt").exists():
        time.sleep(0.2)
    assert (home / "Downloads" / "file00.txt").read_text() == "remote 0"
    assert (home / "Downloads" / "file01.txt").read_text() == "remote 1"
    # upload through the local picker
    page.click("#p-files .foot .btn.primary")
    page.locator(".modal .picker-list .trow", has_text="up.txt").click()
    page.locator(".modal .btn.primary").click()
    page.wait_for_selector("#p-files .trow[data-key$='up.txt']", timeout=20000)
    assert (remote / "up.txt").read_text() == "uploaded by test"
    # delete it on the server
    page.locator("#p-files .trow[data-key$='up.txt']").click()
    page.keyboard.press("Delete")
    page.locator(".modal .btn.danger").click()
    page.wait_for_function("!document.querySelector(\"#p-files .trow[data-key$='up.txt']\")")
    assert not (remote / "up.txt").exists()
    assert (remote / "file05.txt").exists()
    # leaving ssh empties the panel
    type_line(page, "exit")
    page.wait_for_function("window.termdeck.activeTab().target === null", timeout=20000)
    page.wait_for_selector("#p-files .empty-title")


# -------------------------------------------------------------- settings ----

def test_theme_change_applies_and_persists(page, home):
    before = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--window')")
    page.click("#open-settings")
    page.locator(".swatch[title='Dracula']").click()
    page.wait_for_function("getComputedStyle(document.documentElement).getPropertyValue('--window').trim() === '#282a36'")
    assert before.strip() != "#282a36"
    assert page.evaluate("window.termdeck.activeTab().term.options.theme.background") == "#282a36"
    page.locator(".modal .btn.primary").click()
    page.reload()
    page.wait_for_selector("html[data-ready='1']")
    assert page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--window').trim()") == "#282a36"
    page.evaluate("window.termdeck.rpc('config.set', {section: 'appearance', key: 'theme', value: 'midnight'})")
