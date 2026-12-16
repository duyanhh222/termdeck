"""Host passwords and key passphrases in GNOME Keyring (libsecret).

Nothing here ever writes a secret to disk or to a log. When no Secret Service
is reachable, `available()` is False and callers must not offer to save.
"""

from __future__ import annotations

import gi

gi.require_version("Secret", "1")
from gi.repository import Secret  # noqa: E402

SCHEMA = Secret.Schema.new(
    "com.kiaisoft.termdeck.Host",
    Secret.SchemaFlags.NONE,
    {"host_id": Secret.SchemaAttributeType.STRING},
)


def available() -> bool:
    try:
        return Secret.Service.get_sync(Secret.ServiceFlags.NONE, None) is not None
    except Exception:
        return False


def store(host_id: str, label: str, secret: str) -> None:
    Secret.password_store_sync(SCHEMA, {"host_id": host_id}, Secret.COLLECTION_DEFAULT,
                               f"TermDeck: {label}", secret, None)


def lookup(host_id: str) -> str | None:
    try:
        return Secret.password_lookup_sync(SCHEMA, {"host_id": host_id}, None)
    except Exception:
        return None


def clear(host_id: str) -> None:
    try:
        Secret.password_clear_sync(SCHEMA, {"host_id": host_id}, None)
    except Exception:
        pass
