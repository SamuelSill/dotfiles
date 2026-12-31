"""Keeps review tasks in step with the review requests on GitHub."""

import re
import textwrap

import store

_TITLE_MAX_LENGTH = 60
_TITLE_PREFIX = re.compile(r"^(?:\[?[A-Z][A-Z0-9]+-\d+\]?[\s:-]*)?(?:\w+(?:\([^)]*\))?!?:\s*)?")


def add_requested_reviews(database, pull_requests):
    """Add a task for each new request. The pull requests are all the open ones that request the user.

    A request counts as new only once, so a task that the user closes does not come back until
    the author requests another review.
    """
    known = {row["url"] for row in database.execute("SELECT url FROM review_requests")}
    for pull_request in pull_requests:
        if pull_request["url"] not in known:
            _add_requested_review(database, pull_request)

    database.execute("DELETE FROM review_requests")
    database.executemany("INSERT INTO review_requests VALUES (?)", [(request["url"],) for request in pull_requests])


def _add_requested_review(database, pull_request):
    tickets = store.find_tickets(pull_request["title"])
    task = store.find_task_of_link(database, pull_request["url"]) or _find_review_of_tickets(database, tickets)
    if task and task["type"] != "review":
        return

    if task:
        task_id = task["id"]
        store.update_task(database, task_id, {"done": False})
    else:
        unused_tickets = [jira for jira in tickets if not store.find_task_of_ticket(database, jira)]
        task_id = store.create_task(database, "review", _task_title(pull_request["title"]), unused_tickets)

    store.add_link(database, task_id, pull_request["url"])
    database.execute(
        "UPDATE links SET title = ?, state = NULL, review_requested = 1 WHERE task = ? AND target = ?",
        (pull_request["title"], task_id, pull_request["url"]),
    )


def _find_review_of_tickets(database, tickets):
    tasks = [store.find_task_of_ticket(database, jira) for jira in tickets]

    return next((task for task in tasks if task and task["type"] == "review"), None)


def _task_title(pull_request_title):
    title = _TITLE_PREFIX.sub("", pull_request_title) or pull_request_title

    return "👀 " + textwrap.shorten(title[0].upper() + title[1:], _TITLE_MAX_LENGTH, placeholder="…")


def close_ended_reviews(database):
    """Close the reviews whose pull requests are all merged or closed. An owner session does it itself."""
    database.execute(
        """UPDATE tasks SET done = 1
           WHERE type = 'review' AND NOT done AND owner IS NULL
           AND EXISTS (SELECT 1 FROM links WHERE task = tasks.id AND kind = 'pull_request')
           AND NOT EXISTS (
               SELECT 1 FROM links WHERE task = tasks.id AND kind = 'pull_request'
               AND (state IS NULL OR state NOT IN ('MERGED', 'CLOSED'))
           )"""
    )
