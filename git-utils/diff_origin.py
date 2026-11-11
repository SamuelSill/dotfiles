#!/usr/bin/env python3
"""Range-diff the current branch against its remote counterpart."""

import subprocess
import sys
from pathlib import Path
from git import Repo
from git_utils import get_branch_base

REVIEWER = Path(__file__).resolve().parent / "range-diff-reviewer/target/release/cr"


def view_range_diff(working_dir, git_arguments):
    if not REVIEWER.exists():
        print(f"Error: {REVIEWER} is not built. Run install.py.", file=sys.stderr)
        return 1

    return subprocess.run([REVIEWER, "range-diff", *git_arguments],
                          cwd=working_dir).returncode


def main():
    try:
        repo = Repo(search_parent_directories=True)
        branch_name = repo.active_branch.name

        try:
            remote_ref = repo.remotes.origin.refs[branch_name]
        except (AttributeError, IndexError):
            print(f"Remote branch origin/{branch_name} does not exist.", file=sys.stderr)
            return 1

        base = get_branch_base(repo)
        if not base:
            return 1

        git_arguments = [*sys.argv[1:], base, remote_ref.name, branch_name]

        return view_range_diff(repo.working_dir, git_arguments)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
