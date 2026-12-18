"""Helpers shared by the web edition tests."""

from __future__ import annotations

import os
import socket
import time

WINDOWS = os.name == "nt"
TOKEN = "test-token-123"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def term_text(page) -> str:
    return page.evaluate("""() => {
        const t = window.termdeck.activeTab();
        if (!t) return '';
        const b = t.term.buffer.active, out = [];
        for (let i = 0; i < b.length; i++) { const l = b.getLine(i); if (l) out.push(l.translateToString(true)); }
        return out.join('\\n');
    }""")


def wait_text(page, needle: str, timeout: float = 20.0) -> str:
    deadline = time.time() + timeout
    text = ""
    while time.time() < deadline:
        text = term_text(page)
        if needle in text:
            return text
        time.sleep(0.15)
    raise AssertionError(f"{needle!r} not in terminal after {timeout}s. Terminal shows:\n{text[-1500:]}")


def type_line(page, line: str) -> None:
    page.locator(".term-pane:not(.hidden) .xterm-helper-textarea").focus()
    page.keyboard.type(line)
    page.keyboard.press("Enter")
