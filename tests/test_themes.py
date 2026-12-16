import os
import subprocess

from termdeck.ui.tab_list import git_branch
from termdeck.ui.themes import THEMES, css_for


def test_every_theme_is_complete():
    for t in THEMES.values():
        if t.id == "adwaita":
            assert css_for(t) == ""
            continue
        assert len(t.palette) == 16 and t.term_bg and t.accent
        assert "@define-color window_bg_color" in css_for(t)


def test_accent_override_and_readable_text():
    css = css_for(THEMES["adwaita"], "#c88800")
    assert "accent_bg_color #c88800" in css and "accent_fg_color #000000" in css
    assert "accent_fg_color #ffffff" in css_for(THEMES["adwaita"], "#9141ac")


def test_git_branch(tmp_path):
    repo = tmp_path / "r"
    (repo / "a" / "b").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "feat/x", str(repo)], check=True)
    assert git_branch(str(repo / "a" / "b")) == "feat/x"
    assert git_branch(str(tmp_path)) == "" or os.path.exists("/.git")
