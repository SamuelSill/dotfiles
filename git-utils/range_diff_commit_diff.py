#!/usr/bin/env python3
"""Diff the message and the code two versions of a commit produce, over the
regions they touch."""

import os
import shlex
import subprocess
import sys
import tempfile

CONTEXT_LINES = 3
MISSING_COMMIT = "-"
OLD_SIDE = "old"
NEW_SIDE = "new"
DEVNULL_PATH = "/dev/null"
FILE_HEADER_PREFIX = "diff --git "
OLD_PATH_PREFIX = "--- "
NEW_PATH_PREFIX = "+++ "
HUNK_PREFIX = "@@"
KEPT_LINE_PREFIXES = (" ", "+")
MESSAGE_FILE_SUFFIX = "-message"
IDENTICAL_MESSAGE = "Both versions of the commit produce the same code."


def get_message(commit: str) -> str:
    command = ["git", "log", "-1", "--format=%B", commit]

    return subprocess.run(command, capture_output=True, text=True).stdout


def get_patch(commit: str) -> str:
    command = ["git", "show", "--format=", "--no-color",
               f"--unified={CONTEXT_LINES}", commit]

    return subprocess.run(command, capture_output=True, text=True).stdout


def get_path(header_line: str) -> str | None:
    path = header_line.split(maxsplit=1)[1]
    if path == DEVNULL_PATH:
        return None

    return path[2:]


def get_hunk_separator(hunk_header: str) -> str:
    """A hunk header's line numbers shift between versions; only its context is stable."""
    sections = hunk_header.split(HUNK_PREFIX)
    context = sections[2].strip() if len(sections) > 2 else ""

    return f"{HUNK_PREFIX} {context}".rstrip()


def get_post_images(patch: str) -> dict[str, list[str]]:
    """The post-image of a hunk is what the commit leaves behind: its context and added lines."""
    post_images = {}
    old_path = None
    lines = None
    in_hunk = False

    for line in patch.splitlines():
        if line.startswith(FILE_HEADER_PREFIX):
            old_path, lines, in_hunk = None, None, False
        elif not in_hunk and line.startswith(OLD_PATH_PREFIX):
            old_path = get_path(line)
        elif not in_hunk and line.startswith(NEW_PATH_PREFIX):
            new_path = get_path(line)
            post_images.setdefault(new_path or old_path, [])
            lines = post_images[new_path] if new_path else None
        elif lines is not None and line.startswith(HUNK_PREFIX):
            in_hunk = True
            lines.append(get_hunk_separator(line))
        elif in_hunk and lines is not None and line[:1] in KEPT_LINE_PREFIXES:
            lines.append(line[1:])

    return post_images


def write_side(directory: str, side: str, post_images: dict[str, list[str]],
               paths: list[str]) -> None:
    for path in paths:
        target = os.path.join(directory, side, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w") as extracted_file:
            extracted_file.write("\n".join(post_images.get(path, [])) + "\n")


def write_message(directory: str, side: str, commit: str) -> str:
    name = f"{side}{MESSAGE_FILE_SUFFIX}"
    with open(os.path.join(directory, name), "w") as message_file:
        message_file.write(get_message(commit))

    return name


def show_commit(commit: str, pager: str) -> int:
    command = f"git show --color=always --patch {shlex.quote(commit)} | {pager}"

    return subprocess.run(command, shell=True).returncode


def show(text: str, pager: str) -> int:
    process = subprocess.Popen(pager, shell=True, stdin=subprocess.PIPE, text=True)
    process.communicate(text)

    return process.returncode


def diff_paths(directory: str, old_path: str, new_path: str) -> str:
    command = ["git", "diff", "--no-index", "--color=always", old_path, new_path]

    return subprocess.run(command, cwd=directory, capture_output=True, text=True).stdout


def get_message_diff(directory: str, old_commit: str, new_commit: str) -> str:
    old_path = write_message(directory, OLD_SIDE, old_commit)
    new_path = write_message(directory, NEW_SIDE, new_commit)

    return diff_paths(directory, old_path, new_path)


def get_code_diff(directory: str) -> str:
    return diff_paths(directory, OLD_SIDE, NEW_SIDE) or f"{IDENTICAL_MESSAGE}\n"


def diff_versions(old_commit: str, new_commit: str, pager: str) -> int:
    old_images = get_post_images(get_patch(old_commit))
    new_images = get_post_images(get_patch(new_commit))
    paths = sorted(set(old_images) | set(new_images))

    with tempfile.TemporaryDirectory(prefix="range-diff-commit-") as directory:
        write_side(directory, OLD_SIDE, old_images, paths)
        write_side(directory, NEW_SIDE, new_images, paths)
        sections = [get_message_diff(directory, old_commit, new_commit),
                    get_code_diff(directory)]

        return show("".join(section for section in sections if section), pager)


def main() -> int:
    old_commit, new_commit, pager = sys.argv[1:4]
    if MISSING_COMMIT not in (old_commit, new_commit):
        return diff_versions(old_commit, new_commit, pager)

    commit = new_commit if old_commit == MISSING_COMMIT else old_commit

    return show_commit(commit, pager)


if __name__ == "__main__":
    sys.exit(main())
