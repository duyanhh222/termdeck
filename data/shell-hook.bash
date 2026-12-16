# TermDeck shell hook for bash. Loaded with `bash --rcfile <this file>`.
# It sources your ~/.bashrc first, then adds three things:
#   1. reports the current directory with OSC 7 before every prompt;
#   2. wraps `ssh` to enable OpenSSH connection sharing (ControlMaster) so the
#      Files panel can reuse the login of the tab;
#   3. runs one command handed over by the app (a saved host was clicked).
# It never changes your prompt or writes to any file.

if [ -f "$HOME/.bashrc" ]; then
    # shellcheck disable=SC1091
    . "$HOME/.bashrc"
fi

__termdeck_osc7() {
    local i ch hex path=""
    local LC_ALL=C
    for (( i = 0; i < ${#PWD}; i++ )); do
        ch=${PWD:i:1}
        case $ch in
            [-/:_.!\'\(\)~[:alnum:]]) path+=$ch ;;
            *) printf -v hex '%%%02X' "'$ch"; path+=$hex ;;
        esac
    done
    printf '\033]7;file://%s%s\033\\' "${HOSTNAME:-localhost}" "$path"
}

if [[ ";${PROMPT_COMMAND[*]};" != *";__termdeck_osc7;"* ]]; then
    if [[ "$(declare -p PROMPT_COMMAND 2>/dev/null)" == "declare -a"* ]]; then
        PROMPT_COMMAND+=(__termdeck_osc7)
    else
        PROMPT_COMMAND="__termdeck_osc7${PROMPT_COMMAND:+;$PROMPT_COMMAND}"
    fi
fi

if [ -n "$TERMDECK_CM_DIR" ] && ! declare -F ssh >/dev/null && ! alias ssh >/dev/null 2>&1; then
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

if [ -n "$TERMDECK_AUTORUN" ]; then
    __termdeck_cmd=$TERMDECK_AUTORUN
    unset TERMDECK_AUTORUN
    eval "$__termdeck_cmd"
    unset __termdeck_cmd
fi
