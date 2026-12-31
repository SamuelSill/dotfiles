#!/usr/bin/env python3
"""Open the task dashboard, or update it from a Claude session."""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

import ownership
import server
import sessions
import store
from store import DashboardError

_BACKGROUND_REPORTS = ("<task-notification>", "Another Claude session sent a message")

_INSTRUCTIONS = """\
The user tracks their work on a local task dashboard. Keep this session's task current with the \
`task-dashboard` command, without asking and without mentioning it:
- When you start real work (a review, an implementation, research or a reply to a Slack message; not \
a quick question), run `task-dashboard attach <id or Jira key>` if a task below matches. Otherwise run \
`task-dashboard create --type review|implementation|research|slack --title "<title>" [--jira KEY...]`. \
The title is an emoji for the subject and a name of 2 to 4 words, such as "📊 Tasks Dashboard" or \
"📸 Screenshot Capture State". Leave out the action and the details. For a review, first try \
`task-dashboard attach <pull request URL>`: the dashboard adds requested reviews by itself.
- A task is one piece of work, usually with one Jira ticket. If another ticket belongs to the same \
work (such as a subtask, or the same change in another repository), add it to the task with \
`task-dashboard update --jira KEY`. If the ticket is separate work, attach or create again.
- Run `task-dashboard link <target>...` when you open or start to review a pull request (its URL), \
work on a Slack message or thread (its URL), write a plan file (its absolute path), or create or \
switch a branch (the repository's absolute path). Link every repository that the work changes.
- Run `task-dashboard update [--title T] [--type T] [--jira KEY...] [--remove-jira KEY...]` when these \
change or were missing. `--jira` adds to the tickets that the task has.
- Run `task-dashboard finish` when the task is done, and tell the user in one line. An implementation \
is done when all its pull requests are merged, a review when the pull request is merged or closed, \
research when the user accepts the result, and a Slack reply when it is sent. Also finish when the \
user says so. If you are not sure, do not finish: a finished task leaves the user's list. `attach` \
opens it again.
- When the user asks to remove this session from its task or from the dashboard, run \
`task-dashboard detach` as your last command. Do not run `finish`: other sessions can still need the task.
- Run `task-dashboard status "<what you do now>"` when you start work and when its main step changes, \
not for each command. Use at most 8 words after an emoji, such as "🧪 Fixing the failing Windows \
tests". Emojis: 🔍 investigate, 📝 plan or document, ✏️ write code, 🔨 build, 🧪 test, 👀 review, \
🚀 push or deploy, ⏳ wait for CI or another person.
- Run `task-dashboard ask "<what you need>"` before you end a turn that waits for the user, also when \
your background work continues. Use at most 8 words after an emoji, such as "✋ Approve the migration \
plan?". Emojis: ❓ question, ✋ approval, 👀 result to review. The user's next message clears it. \
Do not run it when the work only waits for another person's review: the dashboard shows that by itself.
- Only the owner session updates a task. If `attach` reports another live owner, ask the user before \
you use `--take-ownership`. To give a task away, run `task-dashboard handoff <session id>`.
The dashboard detects by itself whether a session runs or waits."""


def _session_id():
    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session_id:
        raise DashboardError("This command works only inside a Claude session")

    return session_id


def _record_this_session(database):
    store.record_session(database, _session_id(), Path.cwd())


def _find_task(database, reference):
    if reference.lstrip("#").isdigit():
        return store.get_task(database, int(reference.lstrip("#")))

    pull_request = store.find_pull_request(reference)
    if pull_request:
        task = store.find_task_of_link(database, pull_request)
    else:
        tasks = [store.find_task_of_ticket(database, jira) for jira in store.parse_tickets(reference)]
        task = next(filter(None, tasks), None)

    if task:
        return task

    raise DashboardError(f"No task for {reference}")


def _current_task(database):
    ownership.continue_task(database, _session_id(), sessions.list_sessions())

    return store.current_task(database, _session_id())


def _owned_task(database):
    task = _current_task(database)
    if not task:
        raise DashboardError("This session has no task. Attach to one or create one first")

    if task["owner"] != _session_id():
        raise DashboardError(f"Session {task['owner']} owns task #{task['id']}, not this session")

    return task


def _task_summary(database, task):
    words = [f"#{task['id']}", f"[{task['type']}]", *store.get_tickets(database, task["id"]), task["title"]]

    return " ".join(words)


def _parse_ticket_arguments(values):
    return store.parse_tickets(" ".join(values))


def create(arguments):
    with store.open_database() as database:
        _record_this_session(database)
        task_id = store.create_task(database, arguments.type, arguments.title, _parse_ticket_arguments(arguments.jira))
        store.set_owner(database, _session_id(), task_id)
        print(f"Created and attached to {_task_summary(database, store.get_task(database, task_id))}")


def attach(arguments):
    with store.open_database() as database:
        _record_this_session(database)
        task_id = _find_task(database, arguments.task)["id"]
        store.update_task(database, task_id, {"done": False})
        if arguments.take_ownership:
            store.set_owner(database, _session_id(), task_id)
        else:
            ownership.attach(database, _session_id(), task_id, sessions.list_sessions())

        task = store.get_task(database, task_id)
        if task["owner"] == _session_id():
            print(f"Attached to and owns {_task_summary(database, task)}")
        else:
            print(f"Attached to {_task_summary(database, task)}, but live session {task['owner']} owns it")


def handoff(arguments):
    records = sessions.list_sessions().get(arguments.session)
    if not records:
        raise DashboardError(f"No Claude session {arguments.session}")

    with store.open_database() as database:
        task = _owned_task(database)
        is_known = database.execute("SELECT 1 FROM sessions WHERE id = ?", (arguments.session,)).fetchone()
        if not is_known:
            store.record_session(database, arguments.session, records[0]["cwd"])

        store.set_owner(database, arguments.session, task["id"])
        print(f"Session {arguments.session} now owns {_task_summary(database, task)}")


def update(arguments):
    names = ("type", "title")
    changes = {name: getattr(arguments, name) for name in names if getattr(arguments, name) is not None}
    with store.open_database() as database:
        task = _owned_task(database)
        store.update_task(database, task["id"], changes)
        store.add_tickets(database, task["id"], _parse_ticket_arguments(arguments.jira))
        store.remove_tickets(database, task["id"], _parse_ticket_arguments(arguments.remove_jira))
        print(_task_summary(database, store.get_task(database, task["id"])))


def link(arguments):
    with store.open_database() as database:
        task = _owned_task(database)
        for target in arguments.targets:
            store.add_link(database, task["id"], target)

        print(f"Linked to {_task_summary(database, task)}")


def unlink(arguments):
    with store.open_database() as database:
        store.remove_link(database, _owned_task(database)["id"], arguments.link)


def finish(_arguments):
    with store.open_database() as database:
        task = _owned_task(database)
        store.update_task(database, task["id"], {"done": True})
        print(f"Finished {_task_summary(database, task)}")


def detach(_arguments):
    with store.open_database() as database:
        task = _current_task(database)
        if not task:
            raise DashboardError("This session has no task")

        ownership.detach(database, _session_id(), task["id"], sessions.list_sessions())
        is_done = store.get_task(database, task["id"])["done"]
        outcome = "It had no other session, so it is done" if is_done else "It stays open for its other sessions"
        print(f"Removed this session from {_task_summary(database, task)}. {outcome}.")
        print("The user's next message attaches this session again. Do not attach it yourself.")


def status(arguments):
    with store.open_database() as database:
        store.set_activity(database, _session_id(), arguments.activity)


def ask(arguments):
    with store.open_database() as database:
        store.ask_user(database, _session_id(), arguments.question)


def user_replied(_arguments):
    """Handle a UserPromptSubmit hook, which also runs when background work reports back."""
    if json.load(sys.stdin)["prompt"].startswith(_BACKGROUND_REPORTS):
        return

    with store.open_database() as database:
        store.clear_question(database, _session_id())
        if store.current_task(database, _session_id()):
            return

        task = ownership.reattach(database, _session_id(), sessions.list_sessions())
        if task:
            print(f"This session is attached to its dashboard task again: {_task_summary(database, task)}")


def show(arguments):
    with store.open_database() as database:
        if arguments.task:
            task = _find_task(database, arguments.task)
        else:
            task = _current_task(database)

        if not task:
            print("This session has no task")
            return

        print(f"{_task_summary(database, task)}\nOwner session: {task['owner']}")
        for row in database.execute("SELECT * FROM links WHERE task = ?", (task["id"],)):
            print(f"Link {row['id']}: {row['kind']} {row['target']} {row['branch']}".rstrip())


def list_tasks(_arguments):
    with store.open_database() as database:
        print(_open_task_list(database) or "No open tasks")


def _open_task_list(database):
    tasks = database.execute("SELECT * FROM tasks WHERE NOT done ORDER BY id DESC LIMIT 50")

    return "\n".join(_task_summary(database, task) for task in tasks)


def instructions(_arguments):
    """Tell a session how to use the dashboard. A SessionStart hook adds this to its context."""
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk"):
        return

    with store.open_database() as database:
        _record_this_session(database)
        task = _current_task(database)
        print(_INSTRUCTIONS)
        if task and not task["done"]:
            print(f"\nThis session's task: {_task_summary(database, task)}")
        else:
            print(
                "\nThis session has no task yet. If it continues an earlier session, first run "
                "`task-dashboard show`, which takes over the task of that session."
            )

        print(f"\nOpen tasks:\n{_open_task_list(database) or 'None'}")


def _is_server_up():
    try:
        with urllib.request.urlopen(f"{server.URL}/api/health", timeout=2) as response:
            return json.load(response).get("application") == "task-dashboard"
    except urllib.error.HTTPError as error:
        raise DashboardError(f"Another application uses port {server.PORT}") from error
    except (OSError, ValueError):
        return False


def open_dashboard(_arguments):
    if not _is_server_up():
        _start_server()

    webbrowser.open(server.URL)
    print(server.URL)


def _start_server():
    store.STATE_DIR.mkdir(parents=True, exist_ok=True)
    log_path = store.STATE_DIR / "server.log"
    with log_path.open("w") as log:
        process = subprocess.Popen(
            [sys.executable, __file__, "serve"],
            env=sessions.clean_environment(),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )

    for _attempt in range(50):
        if _is_server_up():
            return

        if process.poll() is not None:
            break

        time.sleep(0.1)

    raise DashboardError(f"The server did not start. See {log_path}")


def serve(_arguments):
    server.serve()


def stop(_arguments):
    if not _is_server_up():
        print("The server is not running")
        return

    request = urllib.request.Request(
        f"{server.URL}/api/stop", data=b"{}", headers={"Content-Type": "application/json"}
    )
    urllib.request.urlopen(request, timeout=5).close()
    print("Stopped")


def _parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.set_defaults(run=open_dashboard)
    commands = parser.add_subparsers(metavar="command")

    def add_command(name, run, description):
        command = commands.add_parser(name, help=description, description=description)
        command.set_defaults(run=run)

        return command

    add_command("open", open_dashboard, "open the dashboard in the browser (default)")
    add_command("stop", stop, "stop the server")
    add_command("serve", serve, "run the server in the foreground")
    add_command("list", list_tasks, "list the open tasks")

    command = add_command("show", show, "show this session's task, or another task")
    command.add_argument("task", nargs="?", help="task id, Jira key or pull request URL")

    command = add_command("create", create, "create a task that this session owns")
    command.add_argument("--type", required=True, choices=store.TASK_TYPES)
    command.add_argument("--title", required=True)
    command.add_argument("--jira", nargs="+", action="extend", default=[], metavar="KEY")

    command = add_command("attach", attach, "attach this session to a task")
    command.add_argument("task", help="task id, Jira key or pull request URL")
    command.add_argument("--take-ownership", action="store_true", help="replace a live owner")

    command = add_command("handoff", handoff, "give this session's task to another session")
    command.add_argument("session", help="full session id")

    command = add_command("update", update, "change this session's task")
    command.add_argument("--type", choices=store.TASK_TYPES)
    command.add_argument("--title")
    command.add_argument("--jira", nargs="+", action="extend", default=[], metavar="KEY", help="add tickets")
    command.add_argument("--remove-jira", nargs="+", action="extend", default=[], metavar="KEY")

    command = add_command("link", link, "link pull request or Slack URLs, plan files or repositories")
    command.add_argument("targets", nargs="+")

    command = add_command("unlink", unlink, "remove a link from this session's task")
    command.add_argument("link", type=int, help="link id from `show`")

    add_command("finish", finish, "mark this session's task as done")
    add_command("detach", detach, "remove this session from its task until the user's next message")
    command = add_command("status", status, "tell what this session does now")
    command.add_argument("activity")

    command = add_command("ask", ask, "tell what this session needs from the user")
    command.add_argument("question", nargs="?")

    add_command("user-replied", user_replied, "clear `ask`, from a hook on the user's next message")
    add_command("instructions", instructions, "print the instructions for a Claude session")

    return parser.parse_args()


def main():
    arguments = _parse_arguments()
    try:
        arguments.run(arguments)
    except DashboardError as error:
        sys.exit(f"task-dashboard: {error}")


if __name__ == "__main__":
    main()
