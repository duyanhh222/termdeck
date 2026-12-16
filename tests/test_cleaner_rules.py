"""Safety tests: the engine must refuse anything outside a rule's roots."""
import os
import time
from pathlib import Path

import pytest

from termdeck.cleaner import engine as eng
from termdeck.cleaner.engine import CleanerEngine, Refused, check_path
from termdeck.cleaner.rules import (DELETE, Item, NodeModulesRule, OldCacheRule, PipCacheRule,
                                    ThumbnailRule, TrashRule, du)


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    (h / ".cache/thumbnails/normal").mkdir(parents=True)
    (h / ".cache/thumbnails/normal/a.png").write_bytes(b"x" * 9000)
    (h / ".cache/pip/http").mkdir(parents=True)
    (h / ".cache/pip/http/blob").write_bytes(b"y" * 9000)
    (h / "precious").mkdir()
    (h / "precious/data.txt").write_text("keep me")
    return h


def engine_for(rules, tmp_path):
    return CleanerEngine(rules, log_path=tmp_path / "cleaner.log")


def test_scan_and_clean_contents_only(home, tmp_path):
    rule = ThumbnailRule(home=home)
    items = rule.scan()
    assert len(items) == 1 and items[0].contents_only and items[0].checked
    res = engine_for([rule], tmp_path).clean(items)
    assert res[0].ok and res[0].freed > 0
    assert (home / ".cache/thumbnails").is_dir()                 # root kept
    assert not any((home / ".cache/thumbnails").iterdir())
    assert (home / "precious/data.txt").exists()
    assert "thumbnails" in (tmp_path / "cleaner.log").read_text()


def test_dry_run_deletes_nothing(home, tmp_path):
    rule = PipCacheRule(home=home)
    res = engine_for([rule], tmp_path).clean(rule.scan(), dry_run=True)
    assert res[0].freed > 0 and (home / ".cache/pip/http/blob").exists()


def test_refuses_path_outside_roots(home, tmp_path):
    rule = PipCacheRule(home=home)
    bad = Item(rule.id, "x", 1, path=str(home / "precious"))
    res = engine_for([rule], tmp_path).clean([bad])
    assert not res[0].ok and (home / "precious/data.txt").exists()


def test_refuses_symlink_pointing_outside(home, tmp_path):
    rule = PipCacheRule(home=home)
    link = home / ".cache/pip/evil"
    link.symlink_to(home / "precious")
    with pytest.raises(Refused):
        check_path(str(link), rule)
    # contents-only cleaning of the root must not follow the link either
    engine_for([rule], tmp_path).clean(rule.scan())
    assert (home / "precious/data.txt").exists()


def test_refuses_dotdot_escape_from_root(home, tmp_path):
    rule = ThumbnailRule(home=home)
    item = Item(rule.id, "x", 1, path=str(home / ".cache/thumbnails/../../precious"))
    with pytest.raises(Refused):
        check_path(item.path, rule)


def test_dotdot_and_hard_block(home):
    rule = PipCacheRule(home=home)
    with pytest.raises(Refused):
        check_path(str(home / ".cache/pip/../../precious"), rule)
    with pytest.raises(Refused):
        check_path("/", rule)
    with pytest.raises(Refused):
        check_path("/usr", rule)


def test_root_itself_not_removable_unless_contents_only(home):
    rule = PipCacheRule(home=home)
    with pytest.raises(Refused):
        check_path(str(home / ".cache/pip"), rule, contents_only=False)
    check_path(str(home / ".cache/pip"), rule, contents_only=True)


def test_reverify_before_delete(home, tmp_path):
    """Something swapped between scan and clean: the item now is a symlink out."""
    rule = PipCacheRule(home=home)
    target = home / ".cache/pip/http"
    item = Item(rule.id, "x", 1, path=str(target))
    import shutil
    shutil.rmtree(target)
    target.symlink_to(home / "precious")
    res = engine_for([rule], tmp_path).clean([item])
    assert not res[0].ok and (home / "precious/data.txt").exists()


def test_missing_item_reported(home, tmp_path):
    rule = PipCacheRule(home=home)
    res = engine_for([rule], tmp_path).clean([Item(rule.id, "x", 1,
                                                   path=str(home / ".cache/pip/nope"))])
    assert "không còn tồn tại" in res[0].errors[0]


def test_trash_rule_empties_files_and_info(tmp_path, monkeypatch):
    h = tmp_path / "home"
    t = h / ".local/share/Trash"
    (t / "files").mkdir(parents=True)
    (t / "info").mkdir()
    (t / "files/old.txt").write_text("x" * 5000)
    (t / "info/old.txt.trashinfo").write_text("[Trash Info]")
    rule = TrashRule(home=h)
    monkeypatch.setattr(rule, "trash_dirs", lambda: [t])
    items = rule.scan()
    assert {Path(i.path).name for i in items} == {"files", "info"}
    engine_for([rule], tmp_path).clean(items)
    assert not any((t / "files").iterdir()) and not any((t / "info").iterdir())


def test_old_cache_rule_uses_age(home, tmp_path):
    old = home / ".cache/oldtool"
    old.mkdir()
    (old / "f").write_text("x" * 5000)
    past = time.time() - 60 * 86400
    os.utime(old / "f", (past, past))
    os.utime(old, (past, past))
    (home / ".cache/fresh").mkdir()
    (home / ".cache/fresh/f").write_text("x" * 5000)
    names = {Path(i.path).name for i in OldCacheRule({"cache_old_days": 30}, home=home).scan()}
    assert "oldtool" in names and "fresh" not in names and "thumbnails" not in names


def test_node_modules_requires_real_project(home):
    past = time.time() - 200 * 86400
    proj = home / "work/app"
    (proj / "node_modules/x").mkdir(parents=True)
    (proj / "package.json").write_text("{}")
    (proj / "package-lock.json").write_text("{}")
    bundle = home / "apps2/Tool/resources/app"
    (bundle / "node_modules/y").mkdir(parents=True)
    (bundle / "package.json").write_text("{}")
    for p in (proj / "package.json", proj / "package-lock.json", bundle / "package.json"):
        os.utime(p, (past, past))
    found = {i.path for i in NodeModulesRule(home=home).scan()}
    assert str(proj / "node_modules") in found
    assert not any("resources/app" in f for f in found)
    assert all(not i.checked for i in NodeModulesRule(home=home).scan())


def test_helper_results_mapped(tmp_path):
    from termdeck.cleaner.rules import AptCacheRule, CrashRule
    a, c = AptCacheRule(), CrashRule()
    items = [Item(a.id, "deb", 100, helper=["apt-clean"]), Item(c.id, "crash", 50, helper=["crash-clean"])]
    calls = []

    def fake(sub):
        calls.append(sub)
        return 1, "apt-clean ok\ncrash-clean error Permission denied\n"
    res = {r.rule_id: r for r in engine_for([a, c], tmp_path).clean(items, run_helper=fake)}
    assert calls == [["apt-clean", ";", "crash-clean"]]           # one password prompt
    assert res["apt-cache"].ok and res["apt-cache"].freed == 100
    assert not res["crash"].ok


def test_helper_cancelled(tmp_path):
    from termdeck.cleaner.rules import AptCacheRule
    a = AptCacheRule()
    res = engine_for([a], tmp_path).clean([Item(a.id, "deb", 1, helper=["apt-clean"])],
                                          run_helper=lambda s: (126, ""))
    assert "huỷ" in res[0].errors[0]


def test_du_counts_blocks(tmp_path):
    (tmp_path / "f").write_bytes(b"x" * 10000)
    assert du(tmp_path) >= 10000
