import os
import stat
import tomllib

import pytest

from termdeck.ssh import askpass
from termdeck.ssh.hosts import Host, HostStore, parse_ssh_config, parse_target


class FakeKeyring:
    def __init__(self):
        self.d = {}

    def store(self, hid, label, secret):
        self.d[hid] = secret

    def lookup(self, hid):
        return self.d.get(hid)

    def clear(self, hid):
        self.d.pop(hid, None)


@pytest.fixture
def store(tmp_path):
    return HostStore(tmp_path / "hosts.toml", tmp_path / "state.json", keyring=FakeKeyring())


def test_save_roundtrip_mode_600_and_no_secret(store, tmp_path):
    h = store.upsert(Host(name="prod-api", address="10.0.1.12", user="deploy", port=2222,
                          auth="password", save_secret=True, group="Production"), secret="s3cret!")
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    text = store.path.read_text()
    assert "s3cret" not in text
    assert store.keyring.lookup(h.id) == "s3cret!"
    again = HostStore(store.path, store.state_path, keyring=store.keyring)
    assert again.get(h.id).port == 2222 and again.groups == ["Production"]
    store.remove(h.id)
    assert store.keyring.lookup(h.id) is None


def test_parse_target():
    assert parse_target("deploy@10.0.1.12:2222") == ("deploy", "10.0.1.12", 2222)
    assert parse_target("ssh -p 2200 -l bob example.com") == ("bob", "example.com", 2200)
    assert parse_target("host") == ("", "host", None)
    assert parse_target("u@[::1]:22") == ("u", "::1", 22)


def test_ssh_config_parse(tmp_path):
    inc = tmp_path / "inc.conf"
    inc.write_text("Host inc1\n  HostName 1.2.3.4\n")
    cfg = tmp_path / "config"
    cfg.write_text(f"Host *\n  ServerAliveInterval 30\nHost a b\n  HostName x.com\n  User me\n"
                   f"  Port 2200\nInclude {inc}\nHost c*\n  User z\n")
    blocks = {b["alias"]: b for b in parse_ssh_config(cfg)}
    assert set(blocks) == {"a", "b", "inc1"}
    assert blocks["a"]["hostname"] == "x.com" and blocks["b"]["port"] == "2200"


def test_capture_unsaved_ignore(store):
    e = store.capture("deploy", "10.0.1.12", 22, alias="prod")
    assert e and store.unsaved()[0]["key"] == "deploy@10.0.1.12:22"
    assert store.capture("deploy", "10.0.1.12", 22) is None     # not twice
    h = store.save_unsaved(e["key"])
    assert h.address == "prod" and not store.unsaved()
    assert store.capture("deploy", "10.0.1.12", 22, alias="prod") is None   # now saved
    store.capture("x", "y", 22)
    store.ignore("x@y:22")
    assert store.capture("x", "y", 22) is None and not store.unsaved()


def test_shell_command_has_no_secret_and_quotes(store):
    j = store.upsert(Host(name="bastion", address="bastion.example.com", user="me"))
    h = store.upsert(Host(name="db", address="10.0.0.5", user="root", port=2200, auth="key",
                          identity="~/.ssh/id_db", jump=j.id, start_dir="/var/www/my app",
                          post_command="ls"), secret=None)
    line = store.shell_command(h, "/usr/libexec/termdeck-askpass", "ab" * 16)
    assert "SSH_ASKPASS_REQUIRE=force" in line and "TERMDECK_ASKPASS_TICKET=" in line
    assert "-J me@bastion.example.com" in line and "-p 2200" in line
    assert "'/var/www/my app'" in line
    assert line.index("-t") < line.index("root@10.0.0.5")
    assert store.copy_command(h).startswith("ssh -p 2200")


def test_recent_order(store):
    a = store.upsert(Host(address="a"))
    b = store.upsert(Host(address="b"))
    store.touch(a.id)
    store.touch(b.id)
    store.touch(a.id)
    assert [h.address for h, _ in store.recent()] == ["a", "b"]


def test_export_import_without_secrets(store, tmp_path):
    store.upsert(Host(address="a", save_secret=True), secret="pw")
    out = tmp_path / "export.toml"
    store.export_toml(out)
    data = tomllib.loads(out.read_text())
    assert data["host"][0]["save_secret"] is False and "pw" not in out.read_text()
    other = HostStore(tmp_path / "h2.toml", tmp_path / "s2.json", keyring=FakeKeyring())
    assert other.import_toml(out) == 1


def test_askpass_prompt_classification():
    assert askpass.is_secret_prompt("user@host's password: ")
    assert askpass.is_secret_prompt("Enter passphrase for key '/k': ")
    assert not askpass.is_secret_prompt(
        "Are you sure you want to continue connecting (yes/no/[fingerprint])? ")
    assert not askpass.is_secret_prompt("Verification code: ")


def test_askpass_ticket_single_use(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    t = askpass.create_ticket("host1")
    assert askpass.take_ticket(t) == "host1"
    assert askpass.take_ticket(t) is None
    assert askpass.take_ticket("../../etc/passwd") is None
