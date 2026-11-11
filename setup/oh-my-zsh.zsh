export ZSH="$HOME/.oh-my-zsh"
ZSH_THEME="robbyrussell"
plugins=(git zsh-syntax-highlighting zsh-autosuggestions)
source "$ZSH/oh-my-zsh.sh"

PROMPT_BACKGROUND=236

# $reset_color would also clear the background, so the colors are reset with %f/%b only.
# The background stops at the text rather than filling the line: terminals that
# reflow on resize treat background-filled blanks as text and rewrap them.
PROMPT='%K{$PROMPT_BACKGROUND} ${VIRTUAL_ENV:+(${VIRTUAL_ENV:t}) }%F{yellow}[%*]%f %B%F{cyan}%c%f%b$(git_prompt_info) %k
%(?:%B%F{green}❯%f%b :%B%F{red}❯%f%b )'
RPROMPT=""

ZSH_THEME_GIT_PROMPT_PREFIX=" (%F{magenta}"
ZSH_THEME_GIT_PROMPT_SUFFIX="%f)"
ZSH_THEME_GIT_PROMPT_DIRTY=" %F{yellow}✗%f"
ZSH_THEME_GIT_PROMPT_CLEAN=""

# Tick the clock in the prompt once a second, but only while the line is empty:
# reset-prompt redraws the whole line editor display, discarding whatever a
# widget drew over it — a completion listing, a menu selection, fzf.
TMOUT=1
TRAPALRM() {
    (( prompt_clock_armed )) || return 0
    zle reset-prompt

    [[ -n $__searching ]] && __searching=$LASTWIDGET

    # A non-zero return from this trap aborts the line editor, taking any
    # completion listing with it.
    return 0
}

typeset -g prompt_clock_armed=0

# zsh takes a completion listing down as soon as the buffer changes, so an empty
# buffer means there is nothing below the prompt left for a tick to discard.
arm_prompt_clock_while_buffer_empty() {
    if [[ -z $BUFFER ]]; then
        prompt_clock_armed=1
    else
        prompt_clock_armed=0
    fi
}

# reset-prompt does not fire line-pre-redraw, so the clock's own ticks never
# re-evaluate this.
autoload -Uz add-zsh-hook add-zle-hook-widget
add-zsh-hook precmd arm_prompt_clock_while_buffer_empty
add-zle-hook-widget line-pre-redraw arm_prompt_clock_while_buffer_empty

# That redraw only lands once a widget has returned, so a widget which shells out
# (fzf) has to disarm the clock up front.
run_widget_with_prompt_clock_disarmed() {
    local widget="$1"
    shift

    prompt_clock_armed=0
    "$widget" "$@"
}
