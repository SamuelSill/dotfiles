"""Describes the latest step of a session from its transcript."""

import json
from pathlib import Path

import sessions

_TAIL_BYTES = 1_000_000
_FILE_ACTIONS = {"Read": "🔍 Reading", "Edit": "✏️ Editing", "Write": "✏️ Writing", "NotebookEdit": "✏️ Editing"}
_ACTIONS = {
    "Grep": "🔍 Searching the code",
    "Glob": "🔍 Searching for files",
    "WebSearch": "🔍 Searching the web",
    "WebFetch": "🔍 Reading a web page",
    "Workflow": "Running a workflow",
}


def describe_latest_step(session_id):
    transcript = sessions.find_transcript(session_id)
    if not transcript:
        return "💭 Starting"

    for line in reversed(_read_tail(transcript)):
        try:
            entry = json.loads(line)
        except ValueError:
            continue

        step = _describe_entry(entry)
        if step:
            return step

    return "💭 Thinking"


def _read_tail(transcript):
    with transcript.open("rb") as content:
        size = content.seek(0, 2)
        content.seek(max(0, size - _TAIL_BYTES))

        return content.read().splitlines()


def _describe_entry(entry):
    if entry.get("type") not in ("assistant", "user") or entry.get("isMeta"):
        return None

    content = entry["message"]["content"]
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]

    tool_calls = [block for block in content if block["type"] == "tool_use"]
    if tool_calls:
        return _describe_tool_call(tool_calls[-1]["name"], tool_calls[-1]["input"])

    is_message = any(block["type"] == "text" for block in content)

    return "💭 Reading the latest message" if entry["type"] == "user" and is_message else None


def _describe_tool_call(tool, arguments):
    """Return None for a tool that tells nothing about the work."""
    if tool in _FILE_ACTIONS:
        path = arguments.get("file_path") or arguments.get("notebook_path") or "a file"

        return f"{_FILE_ACTIONS[tool]} {Path(path).name}"

    if tool.startswith("mcp__"):
        server, _separator, action = tool.removeprefix("mcp__").partition("__")

        return f"Using {server.removeprefix('claude_ai_').replace('_', ' ')}: {action.replace('_', ' ')}"

    if tool == "Bash" and arguments.get("command", "").startswith("task-dashboard"):
        return None

    return _ACTIONS.get(tool) or arguments.get("description")
