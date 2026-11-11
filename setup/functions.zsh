_open_url() {
  local url=$1
  case "$OSTYPE" in
    darwin*)        open "$url" ;;                 # macOS
    *)                                             # Linux / WSL / BSD
      if command -v xdg-open >/dev/null 2>&1; then
        xdg-open "$url"
      elif command -v explorer.exe >/dev/null 2>&1; then   # WSL without xdg-open
        explorer.exe "$url"
      else
        print -u2 "mdview: open this in your browser -> $url"
      fi ;;
  esac >/dev/null 2>&1
}

mdview() {
  emulate -L zsh
  local file=$1
  [[ -n $file ]] || { print -u2 "usage: mdview <file.md>"; return 1 }
  [[ -f $file ]] || { print -u2 "mdview: no such file: $file"; return 1 }

  local state=${MDVIEW_DIR:-$HOME/.cache/md-preview}
  local port=${MDVIEW_PORT:-8642}
  local root=${file:A:h} base=${file:t}
  mkdir -p $state

  # One server owns the port, so previewing a file from another directory restarts it.
  [[ $(cat $state/.served-dir 2>/dev/null) == $root ]] || mdview-stop >/dev/null

  if ! _mdview_is_up $port; then
    # markserv 1.20.x fails to install: its postinstall runs patch-package, which it does not depend on.
    ( cd $root && nohup npx --yes markserv@1.17.4 --port $port . >$state/.markserv.log 2>&1 & )
    print -r -- $root >$state/.served-dir
    local i=0
    while ! _mdview_is_up $port && (( i++ < 40 )); do
      sleep 0.25
    done
  fi

  local url="http://localhost:$port/$base"
  print "mdview: $url"
  _open_url "$url"
}

_mdview_is_up() {
  curl -s -o /dev/null "http://localhost:$1/" 2>/dev/null
}

mdview-stop() {
  emulate -L zsh
  local port=${MDVIEW_PORT:-8642}
  local pids
  pids=(${(f)"$(lsof -ti "tcp:$port" -sTCP:LISTEN 2>/dev/null)"})
  (( $#pids )) || { print "mdview: not running"; return }

  kill $pids
  local i=0
  while lsof -ti "tcp:$port" -sTCP:LISTEN >/dev/null 2>&1 && (( i++ < 40 )); do
    sleep 0.25
  done
  print "mdview: stopped ($pids)"
}

clip() {
  emulate -L zsh
  local as_file=0
  [[ $1 == -f ]] && { as_file=1; shift; }
  local file=$1
  [[ -n $file && -f $file ]] || { print -u2 "usage: clip [-f] <file>"; return 1; }
  local abs=${file:A} mime
  mime=$(file -b --mime-type -- "$abs" 2>/dev/null)

  case "$OSTYPE" in
    darwin*)
      if (( as_file )); then
        osascript -e "set the clipboard to POSIX file \"$abs\"" \
          && print "clip: copied file reference — $file:t"
      elif [[ $mime == image/* ]]; then
        # AppleScript only reliably handles PNG image data on the clipboard.
        osascript -e "set the clipboard to (read (POSIX file \"$abs\") as «class PNGf»)" \
          && print "clip: copied image — paste into Slack" \
          || print -u2 "clip: macOS image copy works best with PNG"
      else
        pbcopy < "$abs" && print "clip: copied text contents of $file:t"
      fi
      ;;
    *)
      local tool
      if   command -v wl-copy >/dev/null 2>&1; then tool=wl
      elif command -v xclip   >/dev/null 2>&1; then tool=x
      else print -u2 "clip: need wl-copy or xclip on Linux"; return 1; fi

      if (( as_file )); then
        local uri="file://$abs"
        if [[ $tool == wl ]]; then printf '%s\r\n' "$uri" | wl-copy --type text/uri-list
        else printf '%s\r\n' "$uri" | xclip -selection clipboard -t text/uri-list; fi
        print "clip: copied file reference ($uri)"
        print "clip: note — Slack may not attach this on paste; use drag-drop for binaries"
      elif [[ $mime == image/* ]]; then
        if [[ $tool == wl ]]; then wl-copy --type "$mime" < "$abs"
        else xclip -selection clipboard -t "$mime" -i "$abs"; fi
        print "clip: copied image ($mime) — paste into Slack"
      else
        if [[ $tool == wl ]]; then wl-copy < "$abs"
        else xclip -selection clipboard -i "$abs"; fi
        print "clip: copied text contents of $file:t"
      fi
      ;;
  esac
}
