# TermDeck shell hook for zsh. Loaded from a private ZDOTDIR whose .zshrc
# restores your ZDOTDIR and sources this file; this file then sources your
# own .zshrc and adds: OSC 7 current directory, the `ssh` wrapper for
# connection sharing, and a one-shot command handed over by the app.

[ -f "$ZDOTDIR/.zshrc" ] && . "$ZDOTDIR/.zshrc"

__termdeck_osc7() {
    emulate -L zsh
    setopt extendedglob
    local path=${PWD//(#m)[^A-Za-z0-9\/._~:-]/%${(l:2::0:)$(([##16]#MATCH))}}
    printf '\033]7;file://%s%s\033\\' "${HOST:-localhost}" "$path"
}
autoload -Uz add-zsh-hook
add-zsh-hook precmd __termdeck_osc7

if [[ -n "$TERMDECK_CM_DIR" ]] && (( ! $+functions[ssh] )) && (( ! $+aliases[ssh] )); then
    ssh() {
        # Tag the remote shell with this pane's id so the Files panel can find
        # its directory. LC_* passes AcceptEnv on Debian/Ubuntu servers; SendEnv
        # is cumulative, so it never overrides the user's own settings.
        local __tag=()
        [ -n "$LC_TERMDECK_PANE" ] && __tag=(-o SendEnv=LC_TERMDECK_PANE)
        # Respect a ControlPath the user configured for this host.
        if command ssh -G "$@" 2>/dev/null | grep -qiE '^controlpath (/|~)'; then
            command ssh "${__tag[@]}" "$@"
        else
            command ssh "${__tag[@]}" -o ControlMaster=auto \
                -o "ControlPath=$TERMDECK_CM_DIR/cm-%C" \
                -o "ControlPersist=${TERMDECK_CM_PERSIST:-10m}" "$@"
        fi
    }
    export TERMDECK_SSH_WRAPPED=1
else
    export TERMDECK_SSH_WRAPPED=0
fi

if [[ -n "$TERMDECK_AUTORUN" ]]; then
    __termdeck_cmd=$TERMDECK_AUTORUN
    unset TERMDECK_AUTORUN
    eval "$__termdeck_cmd"
    unset __termdeck_cmd
fi
