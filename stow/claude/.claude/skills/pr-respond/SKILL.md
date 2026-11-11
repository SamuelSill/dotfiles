---
name: pr-respond
description: Use when the user has received review comments on their PR and needs help addressing them. Goes through each comment interactively, validating and suggesting fixes.
---

# Replying to PR Comments

**STOP Never post anything to the PR yourself** — no replies, comments, reactions or
resolved threads, via `gh` or any other tool. Suggest the text to the user instead, and let
them post it.

# Viewing PR comments

Use `cr respond --list`. It reads the PR of the branch that is currently checked out, so make
sure the user's branch is checked out first. Run each command on its own (not chained with
`;`) so they get auto-approved.

* `cr respond --list` — every **unresolved** comment on the PR, inline threads and PR conversation
  comments alike. Already resolved threads are filtered out, and the results are paginated,
  so this is the complete list even on a PR with hundreds of threads.
* `cr respond --list --refresh` — the same, ignoring the locally cached snapshot. Use it when the
  reviewer has commented since the last run.
* `cr respond --list --reviews` — also include reviewers' review summary bodies. These are prose
  about the review rather than something to fix, and on repos with review bots they are
  mostly noise, so leave this off unless the user asks for it.

Each entry is printed as `<comment-id>  <author>  <path>:<line>`, followed by the comment's
URL and its body. `discussion` in place of a path means a PR conversation comment.

A trailing `[2 replies, thumbs_up]` marks a comment the user may have **already addressed** —
that is the signal for the skip rule below. Only the thread's first comment is listed, so
read the replies before deciding:
`gh api repos/{owner}/{repo}/pulls/<number>/comments --jq '.[] | select(.in_reply_to_id == <comment-id>) | "**\(.user.login)**: \(.body)"'`

* When showing PR comments/replies to the user, if the comment is about specific lines, **ALWAYS** show the user the lines in question for context.

# Fix Review Feedback

**STOP Before you open the user's PR, if the user asks you to fix their branch's review comments, you MUST:**

Go over each of the comments one by one, and for each one:
* **IMPORTANT:** If the user has already addressed it via a reply or a reaction, skip the comment and move on to the next one.

If it wasn't addressed yet - determine if the comment is valid and describes a real issue in the code:
* If it's not valid, explain why, and suggest a reply the user can post to the reviewer.
* If it's valid, determine a fix to the comment and suggest it to the user. Once they agree,
  apply it on the branch yourself:
  * If the fix belongs to an existing commit of the branch, fold it into that commit:
    `git commit --fixup=<commit>`, then `GIT_SEQUENCE_EDITOR=: git rebase -i --autosquash <base>`.
  * If it doesn't fit any commit and needs a new one, first suggest a commit message and wait
    for the user to confirm it before committing.

Wait for the user's confirmation before moving to the next comment - they might modify and push fixes before proceeding.

Note that some fixes may automatically fix the other comments - don't skip them.
Instead, explain why they were already resolved, and wait for confirmation.

* If a comment specifies multiple different issues, split the comment to those issues and do the above process for each of them.

**When you're done going over all the comments:**

If any changes were made, make sure to verify them via building/running tests.
If there are no relevant tests - give instructions to the user on how to verify the changes.
