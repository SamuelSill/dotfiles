"""SQLite storage shared by the dashboard server and the command line."""

import os
import re
import sqlite3
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

STATE_DIR = Path(
    os.environ.get("TASK_DASHBOARD_DIR", Path.home() / ".local/share/task-dashboard")
)
TASK_TYPES = ("review", "implementation", "research", "slack")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    owner TEXT,
    done INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tickets (
    jira TEXT PRIMARY KEY,
    task INTEGER NOT NULL REFERENCES tasks(id)
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    name TEXT,
    directory TEXT NOT NULL,
    current_task INTEGER REFERENCES tasks(id),
    detached_from INTEGER REFERENCES tasks(id),
    asks_user INTEGER NOT NULL DEFAULT 0,
    activity TEXT
);
CREATE TABLE IF NOT EXISTS task_sessions (
    task INTEGER NOT NULL REFERENCES tasks(id),
    session TEXT NOT NULL REFERENCES sessions(id),
    PRIMARY KEY (task, session)
);
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task INTEGER NOT NULL REFERENCES tasks(id),
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    branch TEXT NOT NULL DEFAULT '',
    title TEXT,
    state TEXT,
    url TEXT,
    review_requested INTEGER,
    awaited_reviewers TEXT,
    new_reviewers TEXT,
    head_branch TEXT,
    linked_at REAL NOT NULL,
    UNIQUE (task, kind, target, branch)
);
CREATE TABLE IF NOT EXISTS review_requests (
    url TEXT PRIMARY KEY
);
"""

_PULL_REQUEST = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")
_SLACK_LINK = re.compile(r"https://[\w.-]+\.slack\.com/\S+")
_JIRA_KEY = re.compile(r"\b[A-Za-z][A-Za-z0-9]+-\d+\b")


class DashboardError(Exception):
    """A problem to show to the caller as is."""


@contextmanager
def open_database():
    """Yield a connection whose changes commit together, or roll back on an exception."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(STATE_DIR / "tasks.db", timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(_SCHEMA)
        connection.execute("BEGIN IMMEDIATE")
        with connection:
            yield connection
    finally:
        connection.close()


def parse_tickets(text):
    """Return the ticket keys in a list of keys or ticket URLs, separated by commas or spaces."""
    tickets = []
    for word in re.split(r"[\s,]+", (text or "").strip()):
        match = _JIRA_KEY.search(word)
        if word and not match:
            raise DashboardError(f"Not a Jira ticket: {word}")

        if match and match.group(0).upper() not in tickets:
            tickets.append(match.group(0).upper())

    return tickets


def find_tickets(text):
    """Return the ticket keys that a text mentions."""
    return list(dict.fromkeys(match.upper() for match in _JIRA_KEY.findall(text)))


def find_task_of_ticket(database, jira):
    return database.execute(
        "SELECT tasks.* FROM tasks JOIN tickets ON task = tasks.id WHERE jira = ?", (jira,)
    ).fetchone()


def find_task_of_link(database, target):
    """Return the task that has a link, an open task first."""
    return database.execute(
        """SELECT tasks.* FROM tasks JOIN links ON task = tasks.id WHERE target = ?
           ORDER BY done, tasks.id DESC""",
        (target,),
    ).fetchone()


def find_pull_request(text):
    """Return the URL of the pull request that a text starts with, or None."""
    match = _PULL_REQUEST.match(text)

    return match.group(0) if match else None


def get_tickets(database, task_id):
    rows = database.execute("SELECT jira FROM tickets WHERE task = ? ORDER BY rowid", (task_id,))

    return [row["jira"] for row in rows]


def add_tickets(database, task_id, tickets):
    get_task(database, task_id)
    for jira in tickets:
        _require_unused_ticket(database, task_id, jira)
        database.execute("INSERT OR IGNORE INTO tickets VALUES (?, ?)", (jira, task_id))


def remove_tickets(database, task_id, tickets):
    for jira in tickets:
        cursor = database.execute("DELETE FROM tickets WHERE jira = ? AND task = ?", (jira, task_id))
        if not cursor.rowcount:
            raise DashboardError(f"Task #{task_id} does not have {jira}")


def _require_unused_ticket(database, task_id, jira):
    existing = database.execute(
        "SELECT tasks.* FROM tasks JOIN tickets ON task = tasks.id WHERE jira = ? AND task != ?",
        (jira, task_id),
    ).fetchone()
    if existing:
        suffix = " (done)" if existing["done"] else ""
        raise DashboardError(f"{jira} already belongs to task #{existing['id']}{suffix}")


def get_task(database, task_id):
    task = database.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if not task:
        raise DashboardError(f"No task #{task_id}")

    return task


def create_task(database, task_type, title, tickets=()):
    fields = _validated_fields({"type": task_type, "title": title})
    cursor = database.execute("INSERT INTO tasks (type, title) VALUES (:type, :title)", fields)
    add_tickets(database, cursor.lastrowid, tickets)

    return cursor.lastrowid


def update_task(database, task_id, changes):
    """Apply any of the type, title and done fields."""
    get_task(database, task_id)
    for name, value in _validated_fields(changes).items():
        database.execute(f"UPDATE tasks SET {name} = ? WHERE id = ?", (value, task_id))


def _validated_fields(changes):
    fields = {}
    if "type" in changes:
        if changes["type"] not in TASK_TYPES:
            raise DashboardError(f"The type must be one of: {', '.join(TASK_TYPES)}")

        fields["type"] = changes["type"]

    if "title" in changes:
        fields["title"] = " ".join((changes["title"] or "").split())
        if not fields["title"]:
            raise DashboardError("The title is empty")

    if "done" in changes:
        fields["done"] = int(bool(changes["done"]))

    return fields


def add_link(database, task_id, text):
    """Link a pull request URL, a Slack URL, a repository directory (at its current branch) or a plan file."""
    get_task(database, task_id)
    kind, target, branch = _classify_link(text.strip())
    database.execute(
        """INSERT INTO links (task, kind, target, branch, linked_at) VALUES (?, ?, ?, ?, ?)
           ON CONFLICT DO UPDATE SET linked_at = excluded.linked_at""",
        (task_id, kind, target, branch, time.time()),
    )


def _classify_link(text):
    pull_request = find_pull_request(text)
    if pull_request:
        return "pull_request", pull_request, ""

    if _SLACK_LINK.fullmatch(text):
        return "slack", text, ""

    path = Path(text).expanduser()
    if not path.is_absolute():
        raise DashboardError("Expected a GitHub pull request URL, a Slack link or an absolute path")

    if path.is_dir():
        repository = run_git(path, "rev-parse", "--show-toplevel")
        if not repository:
            raise DashboardError(f"Not a git repository: {path}")

        branch = run_git(path, "branch", "--show-current")
        if not branch:
            raise DashboardError(f"No branch is checked out in {repository}. Link the repository of the work branch")

        return "repository", repository, branch

    if path.is_file():
        return "plan", str(path.resolve()), ""

    raise DashboardError(f"No such file or directory: {path}")


def run_git(directory, *arguments):
    """Return the command's output, or an empty string when it fails."""
    result = subprocess.run(
        ["git", "-C", str(directory), *arguments], capture_output=True, text=True, timeout=10
    )

    return result.stdout.strip() if result.returncode == 0 else ""


def remove_link(database, task_id, link_id):
    cursor = database.execute("DELETE FROM links WHERE id = ? AND task = ?", (link_id, task_id))
    if not cursor.rowcount:
        raise DashboardError(f"Task #{task_id} has no link {link_id}")


def record_session(database, session_id, directory):
    database.execute("INSERT OR IGNORE INTO sessions (id, directory) VALUES (?, ?)", (session_id, str(directory)))


def attach_session(database, session_id, task_id):
    """Make this the session's current task. A session owns at most its current task."""
    get_task(database, task_id)
    database.execute("UPDATE tasks SET owner = NULL WHERE owner = ? AND id != ?", (session_id, task_id))
    database.execute(
        """UPDATE sessions SET current_task = ?, detached_from = NULL, asks_user = 0, activity = NULL
           WHERE id = ? AND current_task IS NOT ?""",
        (task_id, session_id, task_id),
    )
    database.execute("INSERT OR IGNORE INTO task_sessions VALUES (?, ?)", (task_id, session_id))


def detach_session(database, session_id, task_id):
    database.execute("DELETE FROM task_sessions WHERE task = ? AND session = ?", (task_id, session_id))
    database.execute("UPDATE tasks SET owner = NULL WHERE id = ? AND owner = ?", (task_id, session_id))
    database.execute(
        """UPDATE sessions SET current_task = NULL, detached_from = ?, asks_user = 0, activity = NULL
           WHERE id = ?""",
        (task_id, session_id),
    )


def is_detached(database, session_id):
    return bool(
        database.execute(
            "SELECT 1 FROM sessions WHERE id = ? AND detached_from IS NOT NULL", (session_id,)
        ).fetchone()
    )


def get_session_ids(database, task_id):
    """Return the task's sessions, newest first."""
    rows = database.execute("SELECT session FROM task_sessions WHERE task = ? ORDER BY rowid DESC", (task_id,))

    return [row["session"] for row in rows]


def set_owner(database, session_id, task_id):
    attach_session(database, session_id, task_id)
    database.execute("UPDATE tasks SET owner = ? WHERE id = ?", (session_id, task_id))


def set_activity(database, session_id, activity):
    """Set the sentence that tells what the session does. It does not replace an open question."""
    database.execute(
        "UPDATE sessions SET activity = ? WHERE id = ? AND NOT asks_user", (activity, session_id)
    )


def ask_user(database, session_id, question):
    database.execute("UPDATE sessions SET asks_user = 1, activity = ? WHERE id = ?", (question, session_id))


def clear_question(database, session_id):
    database.execute(
        "UPDATE sessions SET asks_user = 0, activity = NULL WHERE id = ? AND asks_user", (session_id,)
    )


def current_task(database, session_id):
    return database.execute(
        "SELECT tasks.* FROM tasks JOIN sessions ON current_task = tasks.id WHERE sessions.id = ?",
        (session_id,),
    ).fetchone()
