#!/usr/bin/env python3
"""Interactive manager for the branches under review and their range-diff checkpoints."""

import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from git import Commit, GitCommandError, Head, Repo
from main_branch import get_main_branch
from range_diff_view import view_range_diff

CHECKPOINT_NAMESPACE = "crs"
CHECKPOINT_REFLOG_MESSAGE = "cr: checkpoint"
REVIEWS_FILE = "code-reviews.json"
LOCAL_POINT = "*"
ADD_REVIEW_ENTRY = "+ review another branch"
SHOW_ACTION = "show             range-diff checkpoints"
SET_ORIGIN_ACTION = "set from origin  checkpoint the pushed branch"
SET_LOCAL_ACTION = "set locally      checkpoint the local branch head"
DELETE_ACTION = "delete           drop this review and its checkpoints"


def get_namespace_prefix(repo: Repo) -> str:
    user_name = str(repo.config_reader().get_value("user", "name")).replace(" ", "_")

    return f"{user_name}/{CHECKPOINT_NAMESPACE}/"


def get_checkpoint_prefix(repo: Repo, branch_name: str) -> str:
    return f"{get_namespace_prefix(repo)}{branch_name}-"


def get_checkpoint_numbers(repo: Repo, branch_name: str) -> list[int]:
    prefix = get_checkpoint_prefix(repo, branch_name)
    numbers = []
    for branch in repo.heads:
        if not branch.name.startswith(prefix):
            continue

        suffix = branch.name[len(prefix):]
        if suffix.isdigit():
            numbers.append(int(suffix))

    return sorted(numbers)


def get_checkpoint_branch(repo: Repo, branch_name: str, number: int) -> Head:
    return repo.heads[f"{get_checkpoint_prefix(repo, branch_name)}{number}"]


def get_checkpoint_reflog_entry(repo: Repo, branch_name: str, number: int):
    entries = list(get_checkpoint_branch(repo, branch_name, number).log())

    return entries[0] if entries else None


def get_checkpoint_time(repo: Repo, branch_name: str, number: int) -> datetime:
    """The reflog dates the checkpoint; the tip's own date is the author's, not the reviewer's."""
    entry = get_checkpoint_reflog_entry(repo, branch_name, number)
    if entry:
        return datetime.fromtimestamp(entry.time[0])

    return get_checkpoint_branch(repo, branch_name, number).commit.committed_datetime


def get_checkpoint_name(repo: Repo, branch_name: str, number: int) -> str:
    entry = get_checkpoint_reflog_entry(repo, branch_name, number)
    if not entry or not entry.message.startswith(CHECKPOINT_REFLOG_MESSAGE):
        return ""

    return entry.message[len(CHECKPOINT_REFLOG_MESSAGE):].strip()


def clean_checkpoint_name(name: str) -> str:
    """A reflog message is one line, and its fields are tab separated."""
    return " ".join(name.split())


def fetch_branch(repo: Repo, branch_name: str) -> Commit | None:
    print(f"Fetching {branch_name} from origin...", file=sys.stderr)
    try:
        fetch_results = repo.remotes.origin.fetch(branch_name)
    except GitCommandError:
        return None

    return fetch_results[0].commit if fetch_results else None


def create_checkpoint(repo: Repo,
                      branch_name: str,
                      number: int,
                      commit: Commit,
                      name: str) -> None:
    logmsg = f"{CHECKPOINT_REFLOG_MESSAGE} {name}" if name else CHECKPOINT_REFLOG_MESSAGE
    repo.create_head(f"{get_checkpoint_prefix(repo, branch_name)}{number}", commit, logmsg=logmsg)


def delete_checkpoints(repo: Repo, branch_name: str, numbers: list[int]) -> None:
    prefix = get_checkpoint_prefix(repo, branch_name)
    for number in numbers:
        repo.delete_head(f"{prefix}{number}", force=True)


def show_range_diff(repo: Repo, first: str, second: str) -> int:
    return view_range_diff(repo.working_dir, [get_main_branch(repo), first, second])


def select(lines: list[str],
           header: str,
           multi: bool = False,
           allow_new: bool = False) -> list[str] | None:
    command = ["fzf", "--height=40%", "--border", "--ansi", "--tiebreak=index",
               "--layout=reverse", "--header", header, "--header-first"]

    # With no candidates this is a plain text prompt, where space is part of what
    # is being typed rather than a way to pick a line.
    if lines:
        picks = "toggle" if multi else "accept"
        command += ["--bind", f"tab:down,shift-tab:up,space:{picks}"]

    if multi:
        command.append("--multi")

    if allow_new:
        command.append("--print-query")

    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=None, text=True)
    output, _ = process.communicate(input="\n".join(lines))
    results = output.splitlines()

    if not allow_new:
        return results if process.returncode == 0 and results else None

    # --print-query prints the query even on abort, so only a match (0) or an
    # accepted non-match (1) counts as a choice; anything else is escape or error.
    if process.returncode not in (0, 1):
        return None

    query, selections = results[0] if results else "", results[1:]
    if selections:
        return selections

    return [query] if query else None


def confirm(question: str) -> bool:
    selection = select(["no", "yes"], question)

    return bool(selection) and selection[0] == "yes"


def get_reviews_path(repo: Repo) -> Path:
    return Path(repo.git_dir) / REVIEWS_FILE


def load_reviews(repo: Repo) -> list[str]:
    path = get_reviews_path(repo)
    if not path.exists():
        return []

    return json.loads(path.read_text())


def save_reviews(repo: Repo, reviews: list[str]) -> None:
    get_reviews_path(repo).write_text(json.dumps(sorted(set(reviews)), indent=2) + "\n")


def discover_reviewed_branches(repo: Repo) -> list[str]:
    """Checkpoints live in the branches, so a review survives losing the stored list."""
    prefix = get_namespace_prefix(repo)
    branches = set()
    for head in repo.heads:
        if not head.name.startswith(prefix):
            continue

        branch_name, separator, suffix = head.name[len(prefix):].rpartition("-")
        if separator and suffix.isdigit():
            branches.add(branch_name)

    return sorted(branches)


def get_reviews(repo: Repo) -> list[str]:
    return sorted({*load_reviews(repo), *discover_reviewed_branches(repo)})


def exists_on_origin(repo: Repo, branch_name: str) -> bool:
    result = subprocess.run(["git", "ls-remote", "--heads", "origin", branch_name],
                            cwd=repo.working_dir, capture_output=True, text=True)

    return bool(result.stdout.strip())


def add_review(repo: Repo) -> tuple[str | None, str]:
    fetched = {reference.remote_head for reference in repo.remotes.origin.refs}
    reviewed = get_reviews(repo)
    candidates = [name for name in fetched if name != "HEAD" and name not in reviewed]

    selection = select(sorted(candidates),
                       "branch to review (type a name that is not fetched yet)",
                       allow_new=True)
    if not selection:
        return None, ""

    branch_name = selection[0]
    if branch_name not in fetched and not exists_on_origin(repo, branch_name):
        return None, f"origin has no branch {branch_name}"

    save_reviews(repo, [*load_reviews(repo), branch_name])

    return branch_name, ""


def format_checkpoint(repo: Repo, branch_name: str, number: int) -> str:
    line = f"{number:>3}  {get_checkpoint_time(repo, branch_name, number):%Y-%m-%d %H:%M}"

    name = get_checkpoint_name(repo, branch_name, number)
    if name:
        return f"{line}  {name}"

    return line


def format_local_point(branch_name: str) -> str:
    return f"{LOCAL_POINT:>3}  {branch_name} (local branch, committed work)"


def is_checked_out(repo: Repo, branch_name: str) -> bool:
    return not repo.head.is_detached and repo.active_branch.name == branch_name


def get_point_order(field: str) -> tuple[int, int]:
    """The local branch holds the newest work, so it sorts after every checkpoint."""
    if field == LOCAL_POINT:
        return 1, 0

    return 0, int(field)


def get_point_revision(repo: Repo, branch_name: str, field: str) -> str:
    if field == LOCAL_POINT:
        return branch_name

    return f"{get_checkpoint_prefix(repo, branch_name)}{field}"


def get_point_field(line: str) -> str:
    return line.split()[0]


def describe_point(field: str) -> str:
    return "the local branch" if field == LOCAL_POINT else f"checkpoint {field}"


def show_checkpoints(repo: Repo, branch_name: str, numbers: list[int]) -> str:
    lines = [format_checkpoint(repo, branch_name, number) for number in reversed(numbers)]
    if is_checked_out(repo, branch_name):
        lines = [format_local_point(branch_name), *lines]

    if len(lines) < 2:
        return f"need two points to compare, found {len(lines)}"

    selection = select(lines, "tab/shift-tab: move   space: mark   enter: compare", multi=True)
    if not selection:
        return ""

    if len(selection) > 2:
        return f"marked {len(selection)}, need one or two"

    if len(selection) == 1:
        index = lines.index(selection[0])
        if index + 1 == len(lines):
            return f"nothing below {describe_point(get_point_field(selection[0]))}"

        selection = [*selection, lines[index + 1]]

    first, second = sorted((get_point_field(line) for line in selection), key=get_point_order)
    show_range_diff(repo,
                    get_point_revision(repo, branch_name, first),
                    get_point_revision(repo, branch_name, second))

    return f"compared {describe_point(first)} and {describe_point(second)}"


def ask_checkpoint_name() -> str:
    selection = select([], "name for this checkpoint (enter for none)", allow_new=True)
    if not selection:
        return ""

    return clean_checkpoint_name(selection[0])


def take_checkpoint(repo: Repo, branch_name: str, commit: Commit) -> str:
    numbers = get_checkpoint_numbers(repo, branch_name)
    if numbers and get_checkpoint_branch(repo, branch_name, numbers[-1]).commit == commit:
        return f"no new commits since checkpoint {numbers[-1]}"

    number = numbers[-1] + 1 if numbers else 1
    create_checkpoint(repo, branch_name, number, commit, ask_checkpoint_name())

    return f"took checkpoint {number}"


def take_origin_checkpoint(repo: Repo, branch_name: str) -> str:
    commit = fetch_branch(repo, branch_name)
    if commit is None:
        return f"could not fetch {branch_name} from origin"

    return take_checkpoint(repo, branch_name, commit)


def take_local_checkpoint(repo: Repo, branch_name: str) -> str:
    return take_checkpoint(repo, branch_name, repo.head.commit)


def delete_review(repo: Repo, branch_name: str, numbers: list[int]) -> bool:
    if not confirm(f"delete {branch_name} and its {len(numbers)} checkpoint(s)?"):
        return False

    delete_checkpoints(repo, branch_name, numbers)
    save_reviews(repo, [name for name in load_reviews(repo) if name != branch_name])

    return True


def run_review_menu(repo: Repo, branch_name: str) -> None:
    status = ""
    while True:
        numbers = get_checkpoint_numbers(repo, branch_name)
        header = f"{branch_name}  [{len(numbers)} checkpoint(s)]"
        if status:
            header = f"{header}  {status}"

        actions = [SHOW_ACTION, SET_ORIGIN_ACTION]
        if is_checked_out(repo, branch_name):
            actions.append(SET_LOCAL_ACTION)

        selection = select([*actions, DELETE_ACTION], header)
        if not selection:
            return

        action = selection[0]
        if action == SHOW_ACTION:
            status = show_checkpoints(repo, branch_name, numbers)
        elif action == SET_ORIGIN_ACTION:
            status = take_origin_checkpoint(repo, branch_name)
        elif action == SET_LOCAL_ACTION:
            status = take_local_checkpoint(repo, branch_name)
        elif action == DELETE_ACTION and delete_review(repo, branch_name, numbers):
            return


def run_review_manager(repo: Repo) -> int:
    status = ""
    while True:
        header = "reviews in progress"
        if status:
            header = f"{header}  {status}"

        selection = select([*get_reviews(repo), ADD_REVIEW_ENTRY], header)
        if not selection:
            return 0

        branch_name, status = selection[0], ""
        if branch_name == ADD_REVIEW_ENTRY:
            branch_name, status = add_review(repo)

        if branch_name:
            run_review_menu(repo, branch_name)


def main() -> int:
    if not shutil.which("fzf"):
        print("Error: fzf not found. Please install fzf.", file=sys.stderr)

        return 1

    try:
        repo = Repo(search_parent_directories=True)

        return run_review_manager(repo)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)

        return 1


if __name__ == "__main__":
    sys.exit(main())
