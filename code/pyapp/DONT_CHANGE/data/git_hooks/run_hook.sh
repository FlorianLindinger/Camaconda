#!/bin/sh
# The app's Git hooks. git_hooks in developer_settings.py chooses the checks; Setup points Git
# here (core.hooksPath). Each hook runs, stopping at the first failure:
#   1. the launcher's checks (pyapp_tools/src/run_app_hooks.py: "leaks", "ruff", "tests"),
#   2. the app's own hook code/git_hooks/<hook>, if there is one (committed: every clone has it),
#   3. .git/hooks/<hook>, if there is one (this clone only; core.hooksPath would hide it otherwise).
# To skip them once: git commit --no-verify, git push --no-verify

hook="$1"
shift
root="$(git rev-parse --show-toplevel)" || exit 1
launcher="$root/code/pyapp/DONT_CHANGE"
action="Commit"
skip="git commit --no-verify"
if [ "$hook" = pre-push ]; then
    action="Push"
    skip="git push --no-verify"
fi
# pre-push gets the refs being pushed on stdin, one per line; the later hooks need them too.
input=""
[ "$hook" = pre-push ] && input="$(cat)"
feed() { [ -z "$input" ] || printf '%s\n' "$input"; }

python=""
if [ -f "$launcher/tmp/runtime.cmd" ]; then
    python="$(sed -n 's/^set "PYAPP_PYTHON=\(.*\)"[[:space:]]*$/\1/p' "$launcher/tmp/runtime.cmd")"
fi
if [ -z "$python" ] || [ ! -x "$python" ]; then
    python="$(command -v python3 || command -v python || command -v py)"
fi
if [ -z "$python" ]; then
    echo "$action blocked: the app's Git hooks cannot find Python. Run Setup, restart your Git client and retry." >&2
    echo "To skip the hooks once: $skip" >&2
    exit 1
fi

# Git clients show stderr when a hook fails; stdout can be left out of their error dialog.
if [ -f "$launcher/pyapp_tools/src/run_app_hooks.py" ]; then
    "$python" -B "$launcher/pyapp_tools/src/run_app_hooks.py" "$hook" < /dev/null >&2 || exit 1
fi

common="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
for own in "$root/code/git_hooks/$hook" "${common:+$common/hooks/$hook}"; do
    [ -n "$own" ] && [ -f "$own" ] || continue
    if [ -x "$own" ]; then
        feed | "$own" "$@" || exit 1
    else
        feed | sh "$own" "$@" || exit 1
    fi
done
exit 0
