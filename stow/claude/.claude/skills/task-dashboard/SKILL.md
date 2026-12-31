---
name: task-dashboard
description: Attach this session to the user's task dashboard. Use when the user asks to track this session on the dashboard, to attach it to a task, to remove it from its task, or to pass ownership of a task between sessions.
argument-hint: "[task id | Jira key | PR URL]"
---

# Attach This Session to the Task Dashboard

Requested task: $ARGUMENTS

If the user asks to remove this session from its task, run `task-dashboard detach` and skip the steps
below.

1. Run `task-dashboard instructions`. It prints the rules, this session's task and the open tasks.
   Follow these rules for the rest of the session.
2. Attach to the requested task. If the user did not name one, find the open task that matches this
   session's work. If no task matches, create one.
3. If another live session owns the task, ask the user before you take ownership.
4. Fill in what the task does not have yet, from the work done so far in this session: the Jira
   ticket, open pull requests, plan files, and repositories at their work branch.
5. Tell the user in one line which task this session is attached to.
