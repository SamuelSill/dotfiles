"""The rules for which session is in charge of a task."""

import sessions
import store


def attach(database, session_id, task_id, live_sessions):
    """Attach a session, as the owner unless another live session owns the task."""
    owner = store.get_task(database, task_id)["owner"]
    has_live_owner = owner not in (None, session_id) and sessions.is_live(live_sessions.get(owner, []))
    if has_live_owner:
        store.attach_session(database, session_id, task_id)
    else:
        store.set_owner(database, session_id, task_id)


def detach(database, session_id, task_id, live_sessions):
    """Remove a conversation from a task. A task without other sessions is done."""
    for other in store.get_session_ids(database, task_id):
        if other == session_id or sessions.is_same_conversation(session_id, other):
            store.detach_session(database, other, task_id)

    remaining = store.get_session_ids(database, task_id)
    if not remaining:
        store.update_task(database, task_id, {"done": True})
        return

    new_owner = next((other for other in remaining if sessions.is_live(live_sessions.get(other, []))), None)
    if new_owner and not store.get_task(database, task_id)["owner"]:
        store.set_owner(database, new_owner, task_id)


def reattach(database, session_id, live_sessions):
    """Attach a detached conversation to its task again. Return the task, or None if it was not detached."""
    detached = database.execute("SELECT id, detached_from FROM sessions WHERE detached_from IS NOT NULL").fetchall()
    task_id = next(
        (
            other["detached_from"]
            for other in detached
            if other["id"] == session_id or sessions.is_same_conversation(session_id, other["id"])
        ),
        None,
    )
    if task_id is None or store.current_task(database, session_id):
        return None

    if not store.get_session_ids(database, task_id):
        store.update_task(database, task_id, {"done": False})

    attach(database, session_id, task_id, live_sessions)

    return store.get_task(database, task_id)


def continue_task(database, session_id, live_sessions):
    """Give a session the task of the session that it continues under a new id, if there is one.

    This cannot happen when the session starts, because its copied history does not exist yet.
    """
    task = store.current_task(database, session_id)
    if task:
        is_continued = task["owner"] not in (None, session_id) and sessions.is_same_conversation(
            session_id, task["owner"]
        )
        if is_continued:
            attach(database, session_id, task["id"], live_sessions)

        return

    if store.is_detached(database, session_id):
        return

    others = database.execute(
        "SELECT id, current_task FROM sessions WHERE current_task IS NOT NULL ORDER BY rowid DESC"
    ).fetchall()
    for other in others:
        if sessions.is_same_conversation(session_id, other["id"]):
            attach(database, session_id, other["current_task"], live_sessions)
            return
