export PYENV_ROOT="$HOME/.pyenv"

# The prompt shows the active virtualenv itself, inside its background bar.
export PYENV_VIRTUALENV_DISABLE_PROMPT=1

[ -d "$PYENV_ROOT/bin" ] && export PATH="$PYENV_ROOT/bin:$PATH"
if command -v pyenv >/dev/null 2>&1; then
    eval "$(pyenv init - zsh)"
    eval "$(pyenv virtualenv-init - zsh)"
fi
