"""Start TermDeck (web edition).

    python -m termdeck.web               open the app window (needs pywebview)
    python -m termdeck.web --no-window   only serve; prints the URL to open in a browser
"""

from __future__ import annotations

import argparse
import os
import sys
import time


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="termdeck")
    ap.add_argument("--no-window", action="store_true", help="serve only and print the URL")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--token", default=os.environ.get("TERMDECK_TOKEN") or None,
                    help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    from termdeck.web.server import ServerThread
    server = ServerThread(args.port, args.token).start()
    if not server.ready.is_set():
        print("TermDeck: server did not start", file=sys.stderr)
        return 1

    webview = None
    if not args.no_window:
        try:
            import webview
        except ImportError:
            print("pywebview is not installed; serving without a window.", file=sys.stderr)
    if webview is None:
        print(server.url, flush=True)
        try:
            while server.thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        server.stop()
        return 0

    from termdeck import paths
    state = paths.ensure(paths.state_dir())
    windows = os.name == "nt"
    if windows and not webview2_version():
        server.stop()
        raise RuntimeError(
            "Máy này chưa có Microsoft Edge WebView2 Runtime (Windows 11 có sẵn; Windows 10 "
            "cần cài thêm). Tải ở https://developer.microsoft.com/microsoft-edge/webview2/ "
            "(bản Evergreen Bootstrapper) rồi mở lại TermDeck.")
    window = webview.create_window("TermDeck", server.url, width=1360, height=860,
                                   min_size=(900, 560), background_color="#15171c",
                                   text_select=True)
    server.app.on_quit = window.destroy
    webview.start(private_mode=False, storage_path=str(state / "webview"),
                  gui="edgechromium" if windows else None)
    server.stop()
    return 0


def webview2_version() -> str:
    """Version of the installed WebView2 runtime, or "" when it is missing."""
    import winreg
    guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    keys = [(winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}")]
    for root, path in keys:
        try:
            with winreg.OpenKey(root, path) as k:
                v = winreg.QueryValueEx(k, "pv")[0]
                if v and v != "0.0.0.0":
                    return str(v)
        except OSError:
            continue
    return ""


if __name__ == "__main__":
    raise SystemExit(main())
