"""The dashboard's local web server."""

import json
import os
import re
import subprocess
import threading
import time
import unicodedata
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from functools import cache, partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import ownership
import reviews
import sessions
import slack
import steps
import store
from store import DashboardError

PORT = 4780
URL = f"http://localhost:{PORT}"
JIRA_URL = os.environ.get("TASK_DASHBOARD_JIRA_URL")

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_ALLOWED_HOSTS = (f"localhost:{PORT}", f"127.0.0.1:{PORT}")
_SESSIONS_MAX_AGE_SECONDS = 2
_LINKS_MAX_AGE_SECONDS = 60
_VIEWER_TIMEOUT_SECONDS = 30
_DEFAULT_BRANCHES = ("main", "master")


class LiveSessions:
    """Caches the session list, because every open tab polls for it."""

    def __init__(self):
        self._lock = threading.Lock()
        self._records = {}
        self._error = None
        self._read_at = float("-inf")

    def get(self):
        """Return the sessions and the error of the last read, if it failed."""
        with self._lock:
            if time.monotonic() - self._read_at > _SESSIONS_MAX_AGE_SECONDS:
                self._read()

            return self._records, self._error

    def _read(self):
        try:
            self._records = sessions.list_sessions()
            self._error = None
        except (DashboardError, OSError, ValueError, subprocess.TimeoutExpired) as error:
            self._error = f"Session status is out of date: {error}"

        self._read_at = time.monotonic()


class LinkRefresher:
    """Keeps pull requests, review requests and branch URLs current while a viewer is connected."""

    def __init__(self):
        self._viewed_at = float("-inf")
        self._refreshed_at = float("-inf")

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def note_viewer(self):
        self._viewed_at = time.monotonic()

    def _run(self):
        while True:
            if time.monotonic() - self._viewed_at < _VIEWER_TIMEOUT_SECONDS:
                self._refresh()

            time.sleep(2)

    def _refresh(self):
        everything = time.monotonic() - self._refreshed_at > _LINKS_MAX_AGE_SECONDS
        condition = "1" if everything else "state IS NULL"
        with store.open_database() as database:
            links = database.execute(
                f"""SELECT links.* FROM links JOIN tasks ON tasks.id = task
                    WHERE NOT done AND kind IN ('repository', 'pull_request') AND {condition}"""
            ).fetchall()

        with ThreadPoolExecutor(max_workers=4) as executor:
            details = list(executor.map(self._read_link_details, links))

        with store.open_database() as database:
            for link, changes in zip(links, details):
                for name, value in changes.items():
                    database.execute(f"UPDATE links SET {name} = ? WHERE id = ?", (value, link["id"]))

            reviews.close_ended_reviews(database)

        if everything:
            self._add_requested_reviews()
            self._refreshed_at = time.monotonic()

    def _add_requested_reviews(self):
        try:
            pull_requests = _run_gh(
                "search", "prs", "user-review-requested:@me", "--state=open", "--limit=100", "--json=url,title"
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            return

        with store.open_database() as database:
            reviews.add_requested_reviews(database, pull_requests)

    def _read_link_details(self, link):
        """Return the link's columns to change."""
        if link["kind"] == "repository":
            return {
                "title": _repository_name(link["target"]),
                "state": "KNOWN",
                "url": _branch_url(link["target"], link["branch"]),
            }

        try:
            pull_request = _run_gh("pr", "view", link["target"], "--json", "title,state,reviewRequests,headRefName")
            reviewers = [request.get("login") for request in pull_request["reviewRequests"]]

            return {
                "title": pull_request["title"],
                "state": pull_request["state"],
                "head_branch": pull_request["headRefName"],
                "review_requested": self._github_login() in reviewers,
            }
        except (OSError, ValueError, subprocess.SubprocessError):
            return {"state": link["state"] or "UNKNOWN"}

    @cache
    def _github_login(self):
        return _run_gh("api", "user")["login"]


def _run_gh(*arguments):
    result = subprocess.run(["gh", *arguments], capture_output=True, text=True, timeout=20, check=True)

    return json.loads(result.stdout)


def _branch_url(repository, branch):
    """Return the branch's GitHub page, or None if the branch is not pushed."""
    if not store.run_git(repository, "rev-parse", "--verify", f"refs/remotes/origin/{branch}"):
        return None

    slug = _github_slug(repository)

    return f"https://github.com/{slug}/tree/{branch}" if slug else None


def _repository_name(repository):
    slug = _github_slug(repository)

    return slug.split("/")[-1] if slug else Path(repository).name


def _github_slug(repository):
    remote = store.run_git(repository, "remote", "get-url", "origin")
    match = re.search(r"github\.com[:/](.+?)(?:\.git)?$", remote)

    return match.group(1) if match else None


def describe_tasks(database, live_sessions):
    """Return every task with its sessions and links, newest first."""
    tasks = []
    for task in database.execute("SELECT * FROM tasks ORDER BY id DESC"):
        task_sessions = _describe_sessions(database, task, live_sessions)
        links = database.execute("SELECT * FROM links WHERE task = ? ORDER BY id", (task["id"],)).fetchall()
        open_pull_requests = [
            link for link in links if link["kind"] == "pull_request" and link["state"] not in ("MERGED", "CLOSED")
        ]
        tasks.append(
            {
                "id": task["id"],
                "type": task["type"],
                "title": task["title"],
                "tickets": [
                    {"key": jira, "url": f"{JIRA_URL}/{jira}" if JIRA_URL else None}
                    for jira in store.get_tickets(database, task["id"])
                ],
                "branches": _describe_branches(links),
                "done": bool(task["done"]),
                "status": _task_status(task, task_sessions, open_pull_requests),
                "activity": _describe_activity(task, task_sessions, open_pull_requests),
                "sessions": task_sessions,
                "pullRequests": [_describe_pull_request(link) for link in open_pull_requests],
                "slackLinks": [_describe_slack_link(link) for link in links if link["kind"] == "slack"],
                "plans": [_describe_path(link) for link in links if link["kind"] == "plan"],
                "repositories": [_describe_path(link) for link in links if link["kind"] == "repository"],
            }
        )

    return tasks


def _task_status(task, task_sessions, open_pull_requests):
    is_running = any(session["running"] for session in task_sessions)
    if not _needs_user(task, task_sessions, open_pull_requests):
        return "in-progress"

    return "partial-attention" if is_running else "needs-attention"


def _needs_user(task, task_sessions, open_pull_requests):
    if any(session["asksUser"] for session in task_sessions):
        return True

    is_review_requested = _is_review_requested(task, open_pull_requests)
    if is_review_requested is not None:
        return is_review_requested

    is_running = any(session["running"] for session in task_sessions)

    return not is_running or any(session["waiting"] for session in task_sessions)


def _is_review_requested(task, open_pull_requests):
    """Tell who has the next move in a review, or None if GitHub does not tell."""
    review_requests = [link["review_requested"] for link in open_pull_requests]
    if task["type"] != "review" or not review_requests or None in review_requests:
        return None

    return any(review_requests)


def _describe_activity(task, task_sessions, open_pull_requests):
    """Return a short sentence on what the task does or waits for."""
    asking = next((session for session in task_sessions if session["asksUser"]), None)
    if asking:
        return _with_emoji(asking["activity"] or "Waiting for your answer", "❓")

    dialog = next((session["dialog"] for session in task_sessions if session["dialog"]), None)
    if dialog:
        return f"✋ Waiting for you: {dialog}"

    running = [session for session in task_sessions if session["running"]]
    if running:
        reported = next((session["activity"] for session in running if session["activity"]), None)

        return _with_emoji(reported or steps.describe_latest_step(running[0]["id"]), "⚙️")

    is_review_requested = _is_review_requested(task, open_pull_requests)
    if is_review_requested is not None:
        return "👀 Your review is requested" if is_review_requested else "⏳ Waiting for the author"

    if any(session["waiting"] for session in task_sessions):
        return "💬 Waiting for your next message"

    if task["type"] == "slack":
        return "💬 Waiting for your reply"

    return "💤 No open session" if task_sessions else "💤 Not started"


def _with_emoji(text, default_emoji):
    has_emoji = unicodedata.category(text[0]) == "So"

    return text if has_emoji else f"{default_emoji} {text}"


def _describe_branches(links):
    """Return the linked branches, the latest first. Default branches say little, so they come last."""
    branches = []
    for link in sorted(links, key=lambda link: link["linked_at"], reverse=True):
        if link["kind"] == "repository":
            branches.append((link["title"] or Path(link["target"]).name, link["branch"]))
        elif link["kind"] == "pull_request" and link["head_branch"]:
            branches.append((_parse_pull_request_url(link["target"])[0], link["head_branch"]))

    feature_branches = [branch for branch in branches if branch[1] not in _DEFAULT_BRANCHES]
    described_repositories = {repository for repository, _name in feature_branches}
    default_branches = [
        branch for branch in branches if branch[1] in _DEFAULT_BRANCHES and branch[0] not in described_repositories
    ]

    return [
        {"repository": repository, "name": name}
        for repository, name in dict.fromkeys(feature_branches + default_branches)
    ]


def _describe_sessions(database, task, live_sessions):
    rows = database.execute(
        """SELECT sessions.* FROM sessions JOIN task_sessions ON session = sessions.id
           WHERE task = ? ORDER BY task_sessions.rowid DESC""",
        (task["id"],),
    ).fetchall()
    described = []
    for row in _without_continued_sessions(rows, live_sessions):
        records = live_sessions.get(row["id"], [])
        is_live = sessions.is_live(records)
        is_current = row["current_task"] == task["id"]
        is_running = is_current and sessions.is_running(records)
        described.append(
            {
                "id": row["id"],
                "name": _session_name(records) or row["name"] or f"Session {row['id'][:8]}",
                "owner": row["id"] == task["owner"],
                "live": is_live,
                "running": is_running,
                "waiting": is_current and is_live and not is_running,
                "asksUser": is_current and is_live and bool(row["asks_user"]),
                "activity": row["activity"],
                "dialog": sessions.blocking_dialog(records) if is_current else None,
            }
        )

    return described


def _without_continued_sessions(rows, live_sessions):
    """Drop an ended session when a newer one continues its conversation."""
    kept = []
    for row in rows:
        is_continued = any(sessions.is_same_conversation(row["id"], newer["id"]) for newer in kept)
        if sessions.is_live(live_sessions.get(row["id"], [])) or not is_continued:
            kept.append(row)

    return kept


def _session_name(records):
    return next((record["name"] for record in records if record.get("name")), None)


def _save_session_names(database, live_sessions):
    """Keep the names, because Claude Code stops reporting a session after it ends."""
    for row in database.execute("SELECT id, name FROM sessions").fetchall():
        name = _session_name(live_sessions.get(row["id"], []))
        if name and name != row["name"]:
            database.execute("UPDATE sessions SET name = ? WHERE id = ?", (name, row["id"]))


def _continue_tasks(database, live_sessions):
    for row in database.execute("SELECT id FROM sessions").fetchall():
        if sessions.is_live(live_sessions.get(row["id"], [])):
            ownership.continue_task(database, row["id"], live_sessions)


def _describe_pull_request(link):
    repository, number = _parse_pull_request_url(link["target"])

    return {
        "id": link["id"],
        "label": link["title"] or link["target"],
        "detail": f"{repository} #{number}" + (", review requested" if link["review_requested"] else ""),
        "url": link["target"],
    }


def _start_reply_session(task_id, link):
    """Return a message for the user. The task stays useful when Claude does not start."""
    try:
        slack.start_reply_session(task_id, link)
    except (DashboardError, OSError, subprocess.SubprocessError) as error:
        return f"The task is created, but Claude does not help with it. {error}"

    return "Claude reads the thread and drafts a reply"


def _describe_slack_link(link):
    return {
        "id": link["id"],
        "label": "Slack thread" if "thread_ts=" in link["target"] else "Slack message",
        "detail": urlsplit(link["target"]).hostname,
        "url": link["target"],
    }


def _parse_pull_request_url(url):
    return re.search(r"github\.com/[^/]+/([^/]+)/pull/(\d+)", url).groups()


def _describe_path(link):
    path = link["target"].replace(str(Path.home()), "~", 1)
    if link["kind"] == "repository":
        return {"id": link["id"], "label": link["branch"], "detail": path, "url": link["url"]}

    return {"id": link["id"], "label": Path(path).name, "detail": str(Path(path).parent), "url": None}


def _open_plan(path):
    if not Path(path).is_file():
        raise DashboardError(f"The file no longer exists: {path}")

    if not path.endswith(".md"):
        webbrowser.open(Path(path).as_uri())
        return

    subprocess.Popen(
        ["zsh", "-ic", 'mdview "$1"', "zsh", path],
        env=sessions.clean_environment(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, live_sessions, link_refresher, *arguments):
        self._live_sessions = live_sessions
        self._link_refresher = link_refresher
        super().__init__(*arguments, directory=str(_STATIC_DIR))

    def log_message(self, *arguments):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self):
        if self.headers.get("Host") not in _ALLOWED_HOSTS:
            self.send_error(403)
        elif self.path == "/api/health":
            self._send_json({"application": "task-dashboard"})
        elif self.path == "/api/tasks":
            self._respond(self._get_tasks)
        else:
            super().do_GET()

    def do_POST(self):
        # Another website can reach this server through the browser. The custom content
        # type forces a preflight request, which this server never approves.
        is_json = self.headers.get("Content-Type") == "application/json"
        if self.headers.get("Host") not in _ALLOWED_HOSTS or not is_json:
            self.send_error(403)
            return

        self._respond(self._run_action)

    def _respond(self, action):
        try:
            self._send_json(action())
        except DashboardError as error:
            self._send_json({"error": str(error)}, status=400)
        except Exception as error:
            self._send_json({"error": f"{type(error).__name__}: {error}"}, status=500)
            raise

    def _send_json(self, value, status=200):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _get_tasks(self):
        self._link_refresher.note_viewer()
        live_sessions, error = self._live_sessions.get()
        with store.open_database() as database:
            _save_session_names(database, live_sessions)
            _continue_tasks(database, live_sessions)

            return {"tasks": describe_tasks(database, live_sessions), "warning": error}

    def _run_action(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}")
        actions = (
            (r"/api/tasks", self._create_task),
            (r"/api/tasks/(\d+)", self._update_task),
            (r"/api/tasks/(\d+)/links", self._add_link),
            (r"/api/tasks/(\d+)/links/(\d+)/remove", self._remove_link),
            (r"/api/plans/(\d+)/open", self._open_plan),
            (r"/api/sessions/([\w-]+)/open", self._open_session),
            (r"/api/stop", self._stop),
        )
        for pattern, action in actions:
            match = re.fullmatch(pattern, self.path)
            if match:
                return action(body, *match.groups()) or {}

        raise DashboardError(f"Unknown action: {self.path}")

    def _create_task(self, body):
        with store.open_database() as database:
            tickets = store.parse_tickets(body.get("jira"))

            task_id = store.create_task(database, body.get("type"), body.get("title"), tickets)
            if body.get("link"):
                store.add_link(database, task_id, body["link"])

        if body.get("type") == "slack" and body.get("link"):
            return {"id": task_id, "message": _start_reply_session(task_id, body["link"].strip())}

        return {"id": task_id}

    def _update_task(self, body, task_id):
        with store.open_database() as database:
            store.update_task(database, int(task_id), body)
            if "jira" in body:
                self._replace_tickets(database, int(task_id), store.parse_tickets(body["jira"]))

    def _replace_tickets(self, database, task_id, tickets):
        removed = [jira for jira in store.get_tickets(database, task_id) if jira not in tickets]
        store.remove_tickets(database, task_id, removed)
        store.add_tickets(database, task_id, tickets)

    def _add_link(self, body, task_id):
        with store.open_database() as database:
            store.add_link(database, int(task_id), body.get("text", ""))

    def _remove_link(self, _body, task_id, link_id):
        with store.open_database() as database:
            store.remove_link(database, int(task_id), int(link_id))

    def _open_plan(self, _body, link_id):
        with store.open_database() as database:
            link = database.execute(
                "SELECT target FROM links WHERE id = ? AND kind = 'plan'", (link_id,)
            ).fetchone()

        if not link:
            raise DashboardError(f"No plan {link_id}")

        _open_plan(link["target"])

    def _open_session(self, _body, session_id):
        with store.open_database() as database:
            session = database.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()

        if not session:
            raise DashboardError(f"No session {session_id}")

        live_sessions, _error = self._live_sessions.get()

        records = live_sessions.get(session_id, [])
        name = _session_name(records) or session["name"] or "claude"

        return {"message": sessions.open_session(session_id, session["directory"], name, records)}

    def _stop(self, _body):
        threading.Thread(target=self.server.shutdown).start()


def serve():
    link_refresher = LinkRefresher()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), partial(Handler, LiveSessions(), link_refresher))
    # Closing the server then waits for open requests, so the stop request gets its answer.
    server.daemon_threads = False
    link_refresher.start()
    with server:
        server.serve_forever()
