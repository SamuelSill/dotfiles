"""The live state of Claude sessions, and opening them in a terminal."""

import json
import os
import re
import shlex
import shutil
import subprocess
from functools import cache
from pathlib import Path

from store import DashboardError

_START_DIRECTORY = os.environ.get("TASK_DASHBOARD_CLAUDE_DIRECTORY", str(Path.home()))
_WAITING_STATUSES = ("idle", "waiting")
_MESSAGE_ID = re.compile(r'(?<="uuid":")[\w-]+')


def list_sessions():
    """Return the sessions Claude Code reports, as {session id: [record, ...]}.

    A background session that is open in a terminal has more than one record.
    """
    result = subprocess.run(
        [_claude(), "agents", "--json", "--all"], capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        raise DashboardError(f"claude agents failed: {result.stderr.strip()}")

    sessions = {}
    for record in json.loads(result.stdout):
        sessions.setdefault(record.get("sessionId"), []).append(record)

    return sessions


def _claude():
    claude = shutil.which("claude")
    if not claude:
        raise DashboardError("claude is not on PATH")

    return claude


def start_session(name, prompt, allowed_tools):
    """Start a background session that can only read and use the given tools. Anything else is refused."""
    result = subprocess.run(
        [
            _claude(), "--bg", "--name", name, "--permission-mode", "dontAsk",
            "--allowedTools", *allowed_tools, "--", prompt,
        ],
        cwd=_START_DIRECTORY,
        env=clean_environment(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise DashboardError(f"Claude did not start: {(result.stderr or result.stdout).strip()}")


def is_live(records):
    return any("pid" in record for record in records)


def is_running(records):
    """Whether the session works by itself, including through shells and background agents."""
    return any("pid" in record and record.get("status") not in _WAITING_STATUSES for record in records)


def blocking_dialog(records):
    """Return what an open dialog in the session waits for, such as "permission prompt"."""
    return next((record["waitingFor"] for record in records if record.get("waitingFor")), None)


def is_same_conversation(session_id, other_session_id):
    """Whether one session continues the other under a new id, with a copy of its history.

    Claude Code does this when a session moves to the background. After a compaction, the copy
    starts in the middle of the original, so the first messages can differ.
    """
    transcripts = find_transcript(session_id), find_transcript(other_session_id)
    if None in transcripts:
        return False

    return _shares_history(*transcripts) or _shares_history(*reversed(transcripts))


def find_transcript(session_id):
    return next((Path.home() / ".claude/projects").glob(f"*/{session_id}.jsonl"), None)


def _shares_history(transcript, other_transcript):
    with transcript.open() as lines:
        first_message = next((match for match in map(_MESSAGE_ID.search, lines) if match), None)

    return bool(first_message) and _contains(other_transcript, first_message.group(0))


@cache
def _contains(transcript, message_id):
    return message_id in transcript.read_text()


def open_session(session_id, directory, name, records):
    """Show a session in the terminal. Return a message for the user."""
    live_record = next((record for record in records if "pid" in record), None)
    pane = _find_pane(session_id, live_record)
    if pane:
        _run_zellij(pane[0], "focus-pane-id", pane[1])

        return f"Switched to its pane in zellij session {pane[0]}"

    if live_record and live_record["kind"] == "interactive":
        raise DashboardError("The session is already open in another terminal")

    command = ["claude", "attach", live_record["id"]] if live_record else ["claude", "--resume", session_id]
    # An interactive shell, because `claude` is an alias that adds the user's settings.
    shell_command = ["zsh", "-ic", shlex.join(command)]
    zellij_session = next(filter(_has_client, _zellij_sessions()), None)
    if zellij_session:
        _run_zellij(
            zellij_session, "new-tab", "--cwd", directory, "--name", name, "--close-on-exit", "--", *shell_command
        )

        return f"Opened in a new tab of zellij session {zellij_session}"

    _open_terminal(directory, shell_command)

    return "Opened in a new terminal"


def _find_pane(session_id, live_record):
    """Return the zellij session and pane id that show a session, or None."""
    if not live_record:
        return None

    process = _displaying_process(session_id, live_record)
    environment = _process_environment(process) if process else {}
    if "ZELLIJ_PANE_ID" in environment:
        return environment["ZELLIJ_SESSION_NAME"], environment["ZELLIJ_PANE_ID"]

    commands = (f"claude attach {live_record.get('id')}", f"claude --resume {session_id}")
    for zellij_session in _zellij_sessions():
        for pane in json.loads(_run_zellij(zellij_session, "list-panes", "--json", "--command")):
            if any(command in (pane["terminal_command"] or "") for command in commands):
                return zellij_session, str(pane["id"])

    return None


def _displaying_process(session_id, live_record):
    """Return the process of the terminal that shows a session.

    A background session runs without a terminal, and inherits the environment of an unrelated
    pane. The terminal it came from keeps its own process, "parked" on the background session.
    """
    if live_record["kind"] == "interactive":
        return live_record["pid"]

    for path in (Path.home() / ".claude/sessions").glob("*.json"):
        process = json.loads(path.read_text())
        if process.get("parkedJobId") == live_record["id"]:
            return process["pid"]

    return None


def _process_environment(process_id):
    try:
        content = Path(f"/proc/{process_id}/environ").read_text()
    except OSError:
        return {}

    return dict(variable.split("=", 1) for variable in content.split("\0") if "=" in variable)


def _zellij_sessions():
    if not shutil.which("zellij"):
        return []

    result = subprocess.run(
        ["zellij", "list-sessions", "--no-formatting"], capture_output=True, text=True, timeout=5
    )

    return [line.split()[0] for line in result.stdout.splitlines() if "(EXITED" not in line]


def _has_client(zellij_session):
    header_and_clients = _run_zellij(zellij_session, "list-clients").splitlines()

    return len(header_and_clients) > 1


def _run_zellij(zellij_session, *arguments):
    result = subprocess.run(
        ["zellij", "--session", zellij_session, "action", *arguments],
        capture_output=True,
        text=True,
        timeout=5,
    )

    # Zellij exits with 0 when the session does not exist.
    if result.returncode != 0 or result.stdout.startswith("Session '") or "not found" in result.stderr:
        raise DashboardError(f"zellij could not run {arguments[0]}: {result.stderr.strip()}")

    return result.stdout


def _open_terminal(directory, command):
    if not shutil.which("kitty"):
        raise DashboardError(f"kitty is not installed. Run: cd {directory} && {command[-1]}")

    subprocess.Popen(
        ["kitty", "--directory", directory, *command],
        env=clean_environment(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def clean_environment():
    """The environment without the variables that tie a process to a session or a pane."""
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("CLAUDE", "ZELLIJ"))
    }

    # An interactive shell replaces itself with a new zellij session when this is not set.
    environment["ZELLIJ"] = "0"

    return environment
