#!/usr/bin/env python3
"""Browse git range-diff output commit by commit."""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from git import Repo

ANSI_PATTERN = re.compile(r"\x1b\[[0-9;]*m")
HEADER_PATTERN = re.compile(
    r"^\s*(?:\d+|-):\s+(?P<old_commit>\S+)\s+(?P<status>[<>!=])\s+"
    r"(?:\d+|-):\s+(?P<new_commit>\S+)\s+"
)
COMMIT_IN_HEADER = re.compile(r"(?<=:)\s{2}(?:[0-9a-f]{6,}|-{3,})")
COMMITS_PER_HEADER = 2
ONLY_IN_OLD = "<"
ONLY_IN_NEW = ">"
MISSING_COMMIT = "-"
SCRIPT_DIRECTORY = os.path.dirname(os.path.abspath(__file__))
COMMIT_DIFF_SCRIPT = os.path.join(SCRIPT_DIRECTORY, "range_diff_commit_diff.py")
FIELD_SEPARATOR = "\t"
BODY_INDENT = "    "
DEFAULT_PAGER = "less"
LIST_COLUMNS = 70
MINIMUM_PREVIEW_COLUMNS = 40
PREVIEW_WINDOW = "right,{columns},border-left"
DELTA_PAGER = "delta"
PREVIEW_WIDTH = "$FZF_PREVIEW_COLUMNS"
TERMINAL_WIDTH = "$(tput cols)"

# -+F keeps the pager from quitting on a patch that fits one screen, which would
# flash the view past on its way back to the menu.
FULL_VIEW_PAGER = "less -R -+F"

KEY_HELP = "r: raw range-diff   s: git show"


@dataclass
class Entry:
    old_commit: str
    new_commit: str
    status: str
    header_line: str
    body: list[str] = field(default_factory=list)

    @property
    def commit_to_show(self) -> str:
        return self.old_commit if self.status == ONLY_IN_OLD else self.new_commit

    @property
    def old_patch_commit(self) -> str:
        return MISSING_COMMIT if self.status == ONLY_IN_NEW else self.old_commit

    @property
    def new_patch_commit(self) -> str:
        return MISSING_COMMIT if self.status == ONLY_IN_OLD else self.new_commit


def drop_commits(header_line: str) -> str:
    """Both commits precede the subject, so the first two matches are always theirs."""
    return COMMIT_IN_HEADER.sub("", header_line, count=COMMITS_PER_HEADER)


def strip_ansi(line: str) -> str:
    return ANSI_PATTERN.sub("", line)


def run_range_diff(repo_dir: str, git_arguments: list[str]) -> str | None:
    command = ["git", "range-diff", "--color=always", "--no-dual-color", *git_arguments]
    result = subprocess.run(command, cwd=repo_dir, capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stderr, end="", file=sys.stderr)

        return None

    return result.stdout


def match_header(line: str) -> re.Match | None:
    """The body is indented, so an indented line is patch text even when it
    looks like a header."""
    plain_line = strip_ansi(line)
    if plain_line.startswith(BODY_INDENT):
        return None

    return HEADER_PATTERN.match(plain_line)


def parse_entries(output: str) -> list[Entry]:
    entries = []
    for line in output.splitlines():
        match = match_header(line)
        if match:
            entries.append(Entry(match["old_commit"], match["new_commit"],
                                 match["status"], line))
        elif entries:
            entries[-1].body.append(line)

    return entries


def get_pager(repo_dir: str) -> str:
    """The pager git itself would use, so patches are rendered by the user's diff tool."""
    if os.environ.get("GIT_PAGER"):
        return os.environ["GIT_PAGER"]

    result = subprocess.run(["git", "config", "core.pager"], cwd=repo_dir,
                            capture_output=True, text=True)
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()

    return os.environ.get("PAGER") or DEFAULT_PAGER


def write_patches(entries: list[Entry], directory: str) -> None:
    for index, entry in enumerate(entries):
        if not entry.body:
            continue

        lines = [entry.header_line, *entry.body]
        with open(os.path.join(directory, f"{index}.patch"), "w") as patch_file:
            patch_file.write("\n".join(lines) + "\n")


def build_fzf_input(entries: list[Entry]) -> str:
    lines = []
    for index, entry in enumerate(entries):
        fields = [entry.old_patch_commit, entry.new_patch_commit, str(index),
                  entry.commit_to_show, drop_commits(entry.header_line)]
        lines.append(FIELD_SEPARATOR.join(fields))

    return "\n".join(lines)


def get_preview_columns() -> int:
    terminal_columns = os.get_terminal_size(sys.stdout.fileno()).columns

    return max(terminal_columns - LIST_COLUMNS, MINIMUM_PREVIEW_COLUMNS)


def build_resize_binding() -> str:
    """An absolute preview size survives a resize untouched, so the list would absorb
    the new columns; fzf also leaves the stale preview in place until it is refreshed."""
    preview_columns = (f"FZF_COLUMNS - {LIST_COLUMNS} > {MINIMUM_PREVIEW_COLUMNS} "
                       f"? FZF_COLUMNS - {LIST_COLUMNS} : {MINIMUM_PREVIEW_COLUMNS}")
    window = PREVIEW_WINDOW.format(columns="%s")

    return (f'resize:transform:printf "change-preview-window({window})+refresh-preview" '
            f"$(( {preview_columns} ))")


def with_pager_width(pager: str, width: str) -> str:
    """delta falls back to 80 columns when it writes to a pipe, leaving the pane
    half empty."""
    if os.path.basename(shlex.split(pager)[0]) != DELTA_PAGER:
        return pager

    return f"{pager} --width={width}"


def build_commit_diff_command(pager: str) -> str:
    interpreter = shlex.quote(sys.executable)

    return f'{interpreter} {shlex.quote(COMMIT_DIFF_SCRIPT)} {{1}} {{2}} "{pager}"'


def build_show_command(pager: str) -> str:
    return f"git show --color=always --patch {{4}} | {pager}"


def build_raw_range_diff_command(directory: str, pager: str) -> str:
    patch = f"{shlex.quote(directory)}/{{3}}.patch"

    return (f"if [ -s {patch} ]; then {pager} < {patch}; "
            f"else {build_show_command(pager)}; fi")


def build_full_view_command(command: str) -> str:
    return f"{command} | {FULL_VIEW_PAGER}"


def build_fzf_command(directory: str, pager: str, preview_columns: int) -> list[str]:
    full_view_pager = with_pager_width(pager, TERMINAL_WIDTH)
    preview = build_commit_diff_command(with_pager_width(pager, PREVIEW_WIDTH))
    commit_diff = build_full_view_command(build_commit_diff_command(full_view_pager))
    raw_range_diff = build_full_view_command(
        build_raw_range_diff_command(directory, full_view_pager))
    show = build_full_view_command(build_show_command(full_view_pager))

    return [
        "fzf", "--ansi", "--no-input", "--layout=reverse", "--cycle",
        "--delimiter", FIELD_SEPARATOR, "--with-nth=5..",
        "--preview", preview,
        "--preview-window", PREVIEW_WINDOW.format(columns=preview_columns),
        "--header", KEY_HELP, "--header-first",
        "--bind", build_resize_binding(),
        "--bind", "j:down,k:up,ctrl-j:preview-down,ctrl-k:preview-up,"
                  "ctrl-d:preview-half-page-down,ctrl-u:preview-half-page-up,"
                  "h:abort,q:abort",
        "--bind", f"l:execute({commit_diff})",
        "--bind", f"enter:execute({commit_diff})",
        "--bind", f"r:execute({raw_range_diff})",
        "--bind", f"s:execute({show})",
    ]


def browse_entries(repo_dir: str, entries: list[Entry], pager: str) -> int:
    with tempfile.TemporaryDirectory(prefix="range-diff-view-") as directory:
        write_patches(entries, directory)
        command = build_fzf_command(directory, pager, get_preview_columns())
        process = subprocess.Popen(command, cwd=repo_dir, stdin=subprocess.PIPE,
                                   stdout=subprocess.DEVNULL, text=True)
        process.communicate(input=build_fzf_input(entries))

    return 0


def show_plain(repo_dir: str, git_arguments: list[str]) -> int:
    return subprocess.run(["git", "range-diff", *git_arguments], cwd=repo_dir).returncode


def view_range_diff(repo_dir: str, git_arguments: list[str]) -> int:
    if not sys.stdout.isatty() or not shutil.which("fzf"):
        return show_plain(repo_dir, git_arguments)

    output = run_range_diff(repo_dir, git_arguments)
    if output is None:
        return 1

    entries = parse_entries(output)
    if not entries:
        print("The two ranges are identical.", file=sys.stderr)

        return 0

    return browse_entries(repo_dir, entries, get_pager(repo_dir))


def main() -> int:
    try:
        repo = Repo(search_parent_directories=True)

        return view_range_diff(repo.working_dir, sys.argv[1:])
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)

        return 1


if __name__ == "__main__":
    sys.exit(main())
