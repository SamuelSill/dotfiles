export EDITOR=nvim
export VISUAL=nvim

# The interpreter the alias scripts run under. Not `python3`: that is a pyenv
# shim, so a project virtualenv would shadow the deps installed for them.
export DOTFILES_PYTHON="$HOME/.local/share/dotfiles/venv/bin/python"
[ -x "$DOTFILES_PYTHON" ] || export DOTFILES_PYTHON=python3
