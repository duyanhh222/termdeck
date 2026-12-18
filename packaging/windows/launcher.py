"""Entry point of TermDeck.exe.

A windowed program has no console, so errors would vanish: everything written
to stdout/stderr goes to %LOCALAPPDATA%\\TermDeck\\state\\termdeck.log instead.
"""

from __future__ import annotations

import os
import sys


def _message(text: str) -> None:
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "TermDeck", 0x10)
    except Exception:
        pass


def main() -> int:
    from termdeck import paths
    log = None
    if getattr(sys, "frozen", False) or sys.stdout is None:
        try:
            state = paths.ensure(paths.state_dir())
            log = open(state / "termdeck.log", "w", encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = log
        except OSError:
            pass
    try:
        from termdeck.web.__main__ import main as run
        return run(sys.argv[1:])
    except Exception as e:                                   # noqa: BLE001
        import traceback
        traceback.print_exc()
        _message(f"TermDeck không khởi động được:\n\n{e}\n\n"
                 f"Chi tiết trong {paths.state_dir() / 'termdeck.log'}")
        return 1
    finally:
        if log:
            log.flush()


if __name__ == "__main__":
    if os.name == "nt":
        try:                                                 # own taskbar group and icon
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Kiaisoft.TermDeck")
        except Exception:
            pass
    raise SystemExit(main())
