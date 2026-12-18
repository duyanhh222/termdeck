"""Where host passwords live in the web edition: the system credential store
(Windows Credential Manager, through the `keyring` package). Never a file.

`TERMDECK_WEB_SECRETS=memory` keeps them in memory for the run (tests)."""

from __future__ import annotations

import os

SERVICE = "TermDeck"


class NoKeyring:
    def available(self) -> bool:
        return False

    def store(self, host_id: str, label: str, secret: str) -> None:
        pass

    def lookup(self, host_id: str):
        return None

    def clear(self, host_id: str) -> None:
        pass


class MemoryKeyring(NoKeyring):
    def __init__(self):
        self.data: dict[str, str] = {}

    def available(self) -> bool:
        return True

    def store(self, host_id, label, secret):
        self.data[host_id] = secret

    def lookup(self, host_id):
        return self.data.get(host_id)

    def clear(self, host_id):
        self.data.pop(host_id, None)


class SystemKeyring(NoKeyring):
    def __init__(self, backend):
        self.kr = backend

    def available(self) -> bool:
        try:
            name = self.kr.get_keyring().__class__.__module__
        except Exception:
            return False
        return "fail" not in name and "null" not in name

    def store(self, host_id, label, secret):
        self.kr.set_password(SERVICE, host_id, secret)

    def lookup(self, host_id):
        try:
            return self.kr.get_password(SERVICE, host_id)
        except Exception:
            return None

    def clear(self, host_id):
        try:
            self.kr.delete_password(SERVICE, host_id)
        except Exception:
            pass


def make_keyring():
    if os.environ.get("TERMDECK_WEB_SECRETS") == "memory":
        return MemoryKeyring()
    try:
        import keyring
    except ImportError:
        return NoKeyring()
    return SystemKeyring(keyring)
