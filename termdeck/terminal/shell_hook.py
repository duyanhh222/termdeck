"""Build the argv and environment for a tab's shell, with the TermDeck hook."""

from __future__ import annotations

import os
import pwd
import shutil
import tempfile
from pathlib import Path

from termdeck import paths


def user_shell(configured: str = "") -> str:
    if configured and shutil.which(configured):
        return shutil.which(configured)
    sh = os.environ.get("SHELL")
    if not sh:
        try:
            sh = pwd.getpwuid(os.getuid()).pw_shell
        except KeyError:
            sh = "/bin/bash"
    return sh or "/bin/bash"


_zdotdir: Path | None = None


def _zsh_dotdir() -> Path:
    """A private ZDOTDIR whose .zshenv/.zshrc load the user's files, then our hook."""
    global _zdotdir
    if _zdotdir is None:
        d = Path(tempfile.mkdtemp(prefix="zdot-", dir=paths.runtime_dir()))
        hook = paths.data_file("shell-hook.zsh")
        (d / ".zshenv").write_text(
            'TERMDECK_ZDOTDIR="$ZDOTDIR"\n'
            'ZDOTDIR="${TERMDECK_USER_ZDOTDIR:-$HOME}"\n'
            '[ -f "$ZDOTDIR/.zshenv" ] && . "$ZDOTDIR/.zshenv"\n'
            'ZDOTDIR="$TERMDECK_ZDOTDIR"\n')
        (d / ".zshrc").write_text(
            'ZDOTDIR="${TERMDECK_USER_ZDOTDIR:-$HOME}"\n'
            f'. "{hook}"\n')
        _zdotdir = d
    return _zdotdir


def build(shell: str, hook_enabled: bool, extra_env: dict[str, str] | None = None,
          persist_minutes: int = 10) -> tuple[list[str], list[str], bool]:
    """Return (argv, envv, hooked)."""
    env = dict(os.environ)
    from termdeck.terminal.ime import InlineIme
    if InlineIme.env_module:        # taken out of our own environment by InlineIme
        env["GTK_IM_MODULE"] = InlineIme.env_module
    for k in ("TERMDECK_AUTORUN", "TERMDECK_ASKPASS_TICKET", "SSH_ASKPASS_REQUIRE"):
        env.pop(k, None)
    env["TERM"] = "xterm-256color"
    env["COLORTERM"] = "truecolor"
    env["TERM_PROGRAM"] = "TermDeck"
    env["TERMDECK"] = "1"
    hooked = False
    name = os.path.basename(shell)
    argv = [shell]
    if hook_enabled:
        env["TERMDECK_CM_DIR"] = str(paths.runtime_dir())
        env["TERMDECK_CM_PERSIST"] = f"{int(persist_minutes)}m"
        if name == "bash":
            argv = [shell, "--rcfile", str(paths.data_file("shell-hook.bash")), "-i"]
            hooked = True
        elif name == "zsh":
            if "ZDOTDIR" in env:
                env["TERMDECK_USER_ZDOTDIR"] = env["ZDOTDIR"]
            env["ZDOTDIR"] = str(_zsh_dotdir())
            hooked = True
    if not hooked:
        env.pop("TERMDECK_CM_DIR", None)
    if extra_env:
        env.update(extra_env)
    return argv, [f"{k}={v}" for k, v in env.items()], hooked
