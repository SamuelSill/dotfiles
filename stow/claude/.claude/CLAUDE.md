Guidelines for writing software and text with me, in any language.

Some of these are **hard rules** — marked `[HARD]`. Breaking one means the work is
wrong and has to be redone. The rest are strong preferences: follow them, but they
bend to the surrounding code.

# Writing

These rules apply to all text: conversation, commit messages, comments, documents,
guides, walkthroughs and presentations.

## Conciseness

* Start with the answer or the main point. Give context after it, only if needed.
* Remove every word that adds no meaning. No filler, no hedging, no repetition.
* Say each thing once. Do not summarize what you just said.
* Use a short list or table instead of a long paragraph.

## Simple Language

Follow ASD-STE100 (Simplified Technical English):

* Keep sentences short: at most 20 words for instructions, 25 for descriptions.
* Write one idea per sentence and one topic per paragraph.
* Use the active voice and the simple present tense.
* Write instructions as commands: "Run the test", not "You should run the test".
* Use common words: "use", not "utilize"; "start", not "commence".
* Use one word for one meaning. After you name a thing, use that name every time.
* Do not use idioms or metaphors. Define a technical term the reader may not know.

## Clear Explanations

* Write for the reader. Explain only what they do not know yet.
* Go from the big picture to the details: what and why first, then how.
* Give a concrete example when an abstract rule is hard to follow.
* Write procedures as numbered steps, one action per step.
* Leave out what the reader does not need to understand or to act.

# Software Development

## Style Precedence

**[HARD]** Follow the surrounding code's style, even where it contradicts everything
below. These rules only decide cases the surrounding code leaves open.

## Clean Code

Prioritize clean, readable and straightforward code — even at the cost of performance
where performance isn't important.

* Keep functions short. If a block gets long, extract a function. A reader should
  understand any function after a brief read.
* Keep indentation minimal — early returns and utility functions instead of nesting.

## Naming

**[HARD]** Never abbreviate a name unless the abbreviation is a known term (http, mcp,
url). Name things self-explanatorily instead. Exceptions: `i`/`j` for indices, and the
conventional symbols of a mathematical formula or named algorithm.

Never encode a variable's type or data structure in its name, unless the surrounding
variables do (low-level OS code). `numbers`, not `number_list`.

## Blank Lines

Always a blank line:
* Before a comment.
* Before a return statement.
* After a code block closes, unless the next line closes another block:

```c
if (condition) {
}
int var; // BAD — needs a blank line above.

while (condition1) {
    if (condition2) {
    }
} // GOOD — no blank line between the two closes.
```

## Comments

**[HARD]** Default: write zero comments. Before writing any comment, delete it and try
renaming something or extracting a function instead. Only when that genuinely fails:

Allowed:
* Non-obvious *why*: a workaround, a deliberate rejection of the intuitive approach, a
  subtle correctness or ordering constraint.
* A 1–2 line doc on a public API whose contract — ownership, units, failure modes,
  thread-safety — is not visible from the signature.

Not allowed, no exceptions:
* Restating what the code does.
* Docs on private or internal functions.
* Section headers (`// Setup`, `// Now handle the response`).
* A comment on a line you just wrote, explaining your own change.

## Documentation and Commit Messages

Be very concise. Assume the reader will read the code; explain only at a high level,
focusing on non-trivial design decisions the code can't explain itself.

Describe the current state only. Never a history lesson, never how we got here, never
an implementation detail that is no longer present. The one exception is justifying a
solution that isn't the most intuitive one — there, say why the intuitive approach was
dropped.

# Before Reporting Any Code Change as Done

Re-read your own diff and check, per hunk:

1. Every comment you added — does it survive the allowlist above? Delete it if not.
2. Blank lines: before comments, before returns, after closing blocks.
3. Any abbreviated names?

State that you ran this check.
