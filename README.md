# dotfiles

My personal setup - all in one repo.

## Install (standalone)

```sh
git clone --recursive git@github.com:SamuelSill/dotfiles.git
cd dotfiles
./install.py
```

### Uninstall

```sh
stow -D --dir "$PWD/stow" --target "$HOME" config   # remove the ~/.config symlinks
```
Then remove the `# >>> dotfiles hook >>>` block from `~/.zshrc`.

## Task dashboard

`td` starts a local server and opens the dashboard at http://localhost:4780. `td stop` stops it.

- A task is one piece of work: its Jira tickets, Claude sessions, open PRs, Slack links, plan
  files and branches. A ticket belongs to one task.
- The row shows the repository and branch that were linked last, from a repository or a PR, and how
  many more there are. Expand the task to see them all. `main` or `master` comes last, and is hidden
  when the same repository has a feature branch.
- To track a Slack message that you must answer, copy its link and paste it anywhere on the dashboard.
  A background Claude session then explains the thread and drafts a reply. It can only read,
  so you send the reply yourself.
- **Needs attention**: the task waits only for you, because none of its sessions runs. Shells and
  background agents count as running.
- **Partially requires attention**: the task waits for you, but something also runs. Either one
  session waits while another runs, or a session asked you something while its background work
  continues.
- Each row shows what the task does or waits for. Sessions report it with `task-dashboard status` and
  `task-dashboard ask`; a `UserPromptSubmit` hook clears a question when you reply. Without a report,
  the row shows what is known, such as "Waiting for the author" or the session's latest step. An emoji
  at the start tells the kind of status.
- A code review task that has PRs waits for you while a review is requested from you by name. Team
  requests do not count.
- A task whose open PRs all wait for a review from someone you requested by name is in progress. It
  needs your attention when that person submits a review. If its session asks you something
  meanwhile, it partially requires attention.
- A pull request that requests your review by name becomes a task within about a minute, while the
  dashboard is open in a tab. If you close the task, it comes back only after a new request. A review
  without an owner session closes when its pull requests are merged or closed.
- **Split view** shows a task type in its own split, to the left or the right of the other tasks.
  Code reviews are on the right by default. A split is hidden while it has no open tasks. The browser
  remembers the choice.
- **Enable notifications** makes the browser notify you when a task starts to need attention. It works
  while the dashboard is open in a tab, also in the background.
- The `SessionStart` hook tells each Claude session to create or update its task through the
  `task-dashboard` command. `/task-dashboard [id | Jira key | PR URL]` attaches a session that is already open.
- A session opens where it already runs: its zellij pane, else a new tab in the open zellij session,
  else a new `kitty` window. GNOME does not let the dashboard raise the terminal window itself.
- One session owns a task, and only the owner updates it. `task-dashboard handoff <session id>`
  passes ownership.
- Ask a session to remove itself from its task to take only that session off (`task-dashboard detach`).
  Another live session becomes the owner. A task without other sessions is done. Your next message to
  the removed session attaches it again.
- The owner closes its task when the PRs are merged, the user accepts the research, or the
  Slack reply is sent. A closed task moves to the "Done" list, where you can reopen it.

Set `TASK_DASHBOARD_CLAUDE_DIRECTORY` to the folder where Claude sessions for Slack messages start
(default: your home folder). Claude Code must already trust it.

Set `TASK_DASHBOARD_JIRA_URL` (such as `https://example.atlassian.net/browse`) to link the Jira
keys. The dashboard needs `gh` (logged in) for PR states and `kitty` to open sessions. Markdown
plans open with `mdview`. The data is in `~/.local/share/task-dashboard`.
