const TASK_TYPES = { implementation: "Implementation", review: "Code review", research: "Research", slack: "Slack reply" };
const SLACK_LINK = /^https:\/\/[\w.-]+\.slack\.com\/\S+$/;
const SECTIONS = [
  { status: "needs-attention", name: "Needs attention", emptyText: "Nothing waits only for you." },
  { status: "partial-attention", name: "Partially requires attention", emptyText: "Nothing waits for you while it runs." },
  { status: "in-progress", name: "In progress", emptyText: "Nothing is in progress." },
];
const MESSAGE_DURATION = 5000;
const SPLIT_SIDES = { left: "Left", none: "Not split", right: "Right" };
const DEFAULT_SPLITS = { left: [], right: ["review"] };

const expandedTasks = new Set();
let editedTask = null;
let isDoneListOpen = false;
let splits = JSON.parse(localStorage.getItem("splits")) ?? DEFAULT_SPLITS;
let tasks = [];
let renderedState = "";
let messageTimer;

function element(tag, properties = {}, ...children) {
  const node = Object.assign(document.createElement(tag), properties);
  node.append(...children.filter(Boolean));

  return node;
}

function showMessage(text, isPersistent = false) {
  const message = document.getElementById("message");
  clearTimeout(messageTimer);
  message.textContent = text;
  message.hidden = !text;
  message.dataset.persistent = isPersistent ? "yes" : "";
  if (text && !isPersistent) {
    messageTimer = setTimeout(() => showMessage(""), MESSAGE_DURATION);
  }
}

async function request(path, body) {
  const options = body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) {
    throw new Error(result.error);
  }

  return result;
}

async function act(path, body = {}) {
  try {
    const result = await request(path, body);
    if (result.message) {
      showMessage(result.message);
    }

    await refresh();

    return true;
  } catch (error) {
    showMessage(error.message);

    return false;
  }
}

async function refresh() {
  let response;
  try {
    response = await request("/api/tasks");
  } catch {
    showMessage("The dashboard server is not responding. Run td to start it.", true);
    return;
  }

  const isWarningShown = document.getElementById("message").dataset.persistent;
  if (response.warning) {
    showMessage(response.warning, true);
  } else if (isWarningShown) {
    showMessage("");
  }

  const isFirstLoad = !renderedState;
  if (!isFirstLoad) {
    notifyAboutChanges(tasks, response.tasks);
  }

  tasks = response.tasks;
  const state = JSON.stringify(tasks);
  if (state !== renderedState && !isUserTyping()) {
    render();
  }
}

function notifyAboutChanges(previousTasks, currentTasks) {
  if (Notification.permission !== "granted" || document.hasFocus()) {
    return;
  }

  const alreadyWaiting = new Set(previousTasks.filter(needsUser).map((task) => task.id));
  currentTasks
    .filter((task) => needsUser(task) && !alreadyWaiting.has(task.id))
    .forEach(notifyAboutTask);
}

function needsUser(task) {
  return task.status !== "in-progress" && !task.done;
}

function notifyAboutTask(task) {
  const notification = new Notification(task.title, {
    body: task.activity,
    tag: `task-${task.id}`,
    renotify: true,
  });
  notification.addEventListener("click", () => {
    window.focus();
    notification.close();
    expandedTasks.add(task.id);
    render();
  });
}

function updateNotificationButton() {
  document.getElementById("enable-notifications").hidden = Notification.permission !== "default";
}

function isUserTyping() {
  return document.getElementById("sections").contains(document.activeElement)
    && document.activeElement.matches("input");
}

function render() {
  const focusKey = document.activeElement?.dataset?.key;
  const openTasks = tasks.filter((task) => !task.done);
  const doneTasks = tasks.filter((task) => task.done);
  const sections = document.getElementById("sections");
  sections.replaceChildren(renderSplits(openTasks));
  if (doneTasks.length) {
    sections.append(renderDoneTasks(doneTasks));
  }

  renderedState = JSON.stringify(tasks);
  if (focusKey) {
    sections.querySelector(`[data-key="${focusKey}"]`)?.focus();
  }
}

function renderSplits(openTasks) {
  const tasksOfType = (type) => openTasks.filter((task) => task.type === type);
  const hasTasks = (type) => tasksOfType(type).length > 0;
  const left = splits.left.filter(hasTasks);
  const right = splits.right.filter(hasTasks);
  const splitTypes = [...left, ...right];
  const isUnsplit = splitTypes.length === 0;
  const otherTasks = openTasks.filter((task) => !splitTypes.includes(task.type));
  const renderTypeSplit = (type) => renderSplit(TASK_TYPES[type], tasksOfType(type), `single-type ${type}`);

  return element(
    "div",
    { className: "splits" },
    ...left.map(renderTypeSplit),
    (isUnsplit || otherTasks.length > 0) && renderSplit(!isUnsplit && "Other tasks", otherTasks),
    ...right.map(renderTypeSplit),
  );
}

function renderSplit(name, splitTasks, className = "") {
  const heading = name && element("h2", { className: "split-name" }, name, element("span", { textContent: splitTasks.length }));
  const sections = SECTIONS.map(
    (section) => renderSection(section, splitTasks.filter((task) => task.status === section.status)),
  );

  return element("div", { className: `split ${className}` }, heading, ...sections);
}

function toggleSplitArranger() {
  const arranger = document.getElementById("splits");
  arranger.hidden = !arranger.hidden;
  document.getElementById("arrange-splits").ariaExpanded = String(!arranger.hidden);
  arranger.replaceChildren(
    element("p", { className: "empty", textContent: "Show a task type in its own split, while it has open tasks." }),
    ...Object.keys(TASK_TYPES).map(renderSplitChoice),
  );
}

function renderSplitChoice(type) {
  const currentSide = ["left", "right"].find((side) => splits[side].includes(type)) ?? "none";
  const choices = Object.entries(SPLIT_SIDES).map(([side, name]) => element(
    "label",
    {},
    element("input", {
      type: "radio",
      name: `split-${type}`,
      checked: side === currentSide,
      onchange: () => moveSplit(type, side),
    }),
    name,
  ));

  return element(
    "div",
    { className: `split-choice ${type}`, role: "group", ariaLabel: TASK_TYPES[type] },
    element("span", { className: "split-type", textContent: TASK_TYPES[type] }),
    element("div", { className: "types" }, ...choices),
  );
}

function moveSplit(type, side) {
  const left = splits.left.filter((other) => other !== type);
  const right = splits.right.filter((other) => other !== type);
  splits = {
    left: side === "left" ? [type, ...left] : left,
    right: side === "right" ? [...right, type] : right,
  };
  localStorage.setItem("splits", JSON.stringify(splits));
  render();
}

function renderSection({ status, name, emptyText }, sectionTasks) {
  const heading = element("h2", {}, name, element("span", { textContent: sectionTasks.length }));
  const content = sectionTasks.length
    ? renderTable(sectionTasks)
    : element("p", { className: "empty", textContent: emptyText });

  return element("section", { className: `section ${status}` }, heading, content);
}

function renderTable(tableTasks) {
  const header = element(
    "div",
    { className: "columns" },
    element(
      "div",
      { className: "cells" },
      element("span", { className: "column type-cell", textContent: "Type" }),
      element("span", { className: "column title-cell", textContent: "Title" }),
      element("span", { className: "column activity-cell", textContent: "Status" }),
      element(
        "div",
        { className: "branches" },
        element(
          "div",
          { className: "branch-row" },
          element("span", { className: "column", textContent: "Repository" }),
          element("span", { className: "column", textContent: "Branch" }),
        ),
      ),
    ),
    element("span", { className: "column", textContent: "Jira tickets" }),
  );

  return element("div", { className: "table" }, header, ...tableTasks.map(renderTask));
}

function renderDoneTasks(doneTasks) {
  const list = element("details", { className: "done", open: isDoneListOpen });
  list.append(element("summary", { textContent: `Done (${doneTasks.length})` }), renderTable(doneTasks));
  list.addEventListener("toggle", () => { isDoneListOpen = list.open; });

  return list;
}

function renderTask(task) {
  const isExpanded = expandedTasks.has(task.id);
  const toggle = element(
    "button",
    { className: "toggle cells", ariaExpanded: String(isExpanded), onclick: () => toggleTask(task.id) },
    element("span", { className: "type type-cell", textContent: TASK_TYPES[task.type] }),
    element("span", { className: "title title-cell", textContent: task.title, title: task.title }),
    element("span", { className: "activity activity-cell", textContent: task.activity, title: task.activity }),
    renderBranches(task.branches, isExpanded),
  );
  toggle.dataset.key = `task-${task.id}`;

  const summary = element("div", { className: "summary" }, toggle, renderTickets(task.tickets, isExpanded));
  const className = `task ${task.type}${isExpanded ? " expanded" : ""}`;

  return element("article", { className }, summary, isExpanded && renderDetails(task));
}

function renderBranches(branches, isExpanded) {
  const shownBranches = isExpanded ? branches : branches.slice(0, 1);
  const hiddenBranches = branches.slice(shownBranches.length);
  const hiddenCount = renderHiddenCount(hiddenBranches.map((branch) => `${branch.repository} / ${branch.name}`));
  const rows = shownBranches.map((branch) => renderBranchRow(branch.repository, branch.name, hiddenCount));

  return element("span", { className: "branches" }, ...(rows.length > 0 ? rows : [renderBranchRow("", "")]));
}

function renderBranchRow(repository, name, hiddenCount) {
  return element(
    "span",
    { className: "branch-row" },
    element("span", { className: "repository", textContent: repository }),
    element("span", { className: "branch", textContent: name }, hiddenCount),
  );
}

function renderHiddenCount(hiddenNames) {
  return hiddenNames.length > 0 && element("span", {
    className: "more",
    textContent: `+${hiddenNames.length}`,
    title: hiddenNames.join("\n"),
  });
}

function renderTickets(tickets, isExpanded) {
  const shownTickets = isExpanded ? tickets : tickets.slice(0, 1);
  const hiddenCount = renderHiddenCount(tickets.slice(shownTickets.length).map((ticket) => ticket.key));

  return element("div", { className: "tickets" }, ...shownTickets.map(renderTicket), hiddenCount);
}

function renderTicket(ticket) {
  if (ticket.url) {
    return externalLink(ticket.key, ticket.url);
  }

  return element("span", { textContent: ticket.key });
}

function toggleTask(taskId) {
  if (!expandedTasks.delete(taskId)) {
    expandedTasks.add(taskId);
  }

  render();
}

function externalLink(text, url) {
  return element("a", { className: "label", href: url, target: "_blank", rel: "noopener", textContent: text, title: text });
}

function renderDetails(task) {
  if (editedTask === task.id) {
    return element("div", { className: "details" }, renderEditor(task, "Save", saveTask, closeEditor));
  }

  return element(
    "div",
    { className: "details" },
    element("div", { className: "groups" }, ...renderGroups(task)),
    renderActions(task),
  );
}

function renderGroups(task) {
  return [
    renderGroup("Sessions", task.sessions.map(renderSession)),
    renderGroup("Slack", task.slackLinks.map((link) => renderLink(task, link, externalLink(link.label, link.url)))),
    renderGroup("Open PRs", task.pullRequests.map((link) => renderLink(task, link, externalLink(link.label, link.url)))),
    renderGroup("Plans", task.plans.map((link) => renderLink(task, link, planButton(link)))),
    renderGroup("Branches", task.repositories.map((link) => renderLink(task, link, branchLabel(link)))),
  ].filter(Boolean);
}

function renderGroup(name, rows) {
  if (!rows.length) {
    return null;
  }

  return element("section", { className: "group" }, element("h3", { textContent: name }), element("ul", {}, ...rows));
}

function renderSession(session) {
  const state = session.running ? "running" : session.live ? "waiting" : "ended";
  const detail = [state, session.asksUser && "asks you", session.owner && "owner"].filter(Boolean).join(", ");
  const open = actionButton(session.name, () => act(`/api/sessions/${session.id}/open`));

  return element("li", {}, open, element("span", { className: "detail", textContent: detail }));
}

function actionButton(text, onclick) {
  return element("button", { className: "link label", textContent: text, title: text, onclick });
}

function planButton(link) {
  return actionButton(link.label, () => act(`/api/plans/${link.id}/open`));
}

function branchLabel(link) {
  if (link.url) {
    return externalLink(link.label, link.url);
  }

  return element("span", { className: "label", textContent: link.label, title: "This branch is not on GitHub" });
}

function renderLink(task, link, label) {
  const remove = element("button", {
    className: "remove",
    textContent: "×",
    title: "Remove link",
    ariaLabel: `Remove ${link.label}`,
    onclick: () => act(`/api/tasks/${task.id}/links/${link.id}/remove`),
  });

  return element("li", {}, label, element("span", { className: "detail", textContent: link.detail, title: link.detail }), remove);
}

function renderActions(task) {
  const input = element("input", {
    placeholder: "Add a PR or Slack URL, plan file or repository path",
    ariaLabel: "Add a link",
  });
  const form = element("form", {}, input);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (input.value.trim() && await act(`/api/tasks/${task.id}/links`, { text: input.value })) {
      render();
    }
  });

  return element(
    "div",
    { className: "actions" },
    form,
    element("button", { textContent: "Edit", onclick: () => openEditor(task.id) }),
    element("button", {
      textContent: task.done ? "Reopen" : "Mark as done",
      onclick: () => act(`/api/tasks/${task.id}`, { done: !task.done }),
    }),
  );
}

function openEditor(taskId) {
  editedTask = taskId;
  render();
  document.querySelector(".details .editor [name=title]").focus();
}

function closeEditor() {
  editedTask = null;
  render();
}

async function saveTask(fields, task) {
  if (await act(`/api/tasks/${task.id}`, fields)) {
    closeEditor();
  }
}

function renderEditor(task, submitText, submit, cancel) {
  const types = Object.entries(TASK_TYPES).map(([type, name]) => element(
    "label",
    { className: type },
    element("input", { type: "radio", name: "type", value: type, checked: type === task.type }),
    name,
  ));
  const form = element(
    "form",
    { className: "editor" },
    element("div", { className: "types" }, ...types),
    element(
      "div",
      { className: "fields" },
      element("input", { name: "title", required: true, placeholder: "Title", ariaLabel: "Title", value: task.title, autocomplete: "off" }),
      element("input", { name: "jira", placeholder: "Jira (optional)", ariaLabel: "Jira tickets, separated by commas", value: task.tickets.map((ticket) => ticket.key).join(", "), autocomplete: "off" }),
      task.link !== undefined && element("input", { name: "link", className: "slack-link", placeholder: "Slack link (optional)", ariaLabel: "Slack link", value: task.link, autocomplete: "off" }),
    ),
    element(
      "div",
      { className: "buttons" },
      element("button", { className: "primary", textContent: submitText }),
      element("button", { type: "button", textContent: "Cancel", onclick: cancel }),
    ),
  );
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submitButton = form.querySelector(".primary");
    if (submitButton.disabled) {
      return;
    }

    submitButton.disabled = true;
    await submit(Object.fromEntries(new FormData(form)), task);
    submitButton.disabled = false;
  });
  form.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      cancel();
    }
  });

  return form;
}

function openCreator(suggestion = {}) {
  const newTask = { type: "implementation", title: "", tickets: [], link: "", ...suggestion };
  document.getElementById("create").replaceChildren(renderEditor(newTask, "Create task", createTask, closeCreator));
  document.querySelector("#create [name=title]").select();
}

function createFromPastedLink(event) {
  const link = event.clipboardData.getData("text").trim();
  const isLinkField = event.target.matches("input:not([name=title])");
  if (!SLACK_LINK.test(link) || isLinkField || event.target.closest(".details")) {
    return;
  }

  event.preventDefault();
  openCreator({ type: "slack", title: event.target.value || "💬 Slack reply", link });
}

function closeCreator() {
  document.getElementById("create").replaceChildren();
}

async function createTask(fields) {
  if (await act("/api/tasks", fields)) {
    closeCreator();
  }
}

document.getElementById("arrange-splits").addEventListener("click", toggleSplitArranger);
document.getElementById("new-task").addEventListener("click", () => openCreator());
document.addEventListener("paste", createFromPastedLink);
document.addEventListener("keydown", (event) => {
  const hasModifier = event.ctrlKey || event.metaKey || event.altKey;
  if (event.key === "n" && !hasModifier && !event.target.matches("input")) {
    event.preventDefault();
    openCreator();
  }
});

document.getElementById("enable-notifications").addEventListener("click", async () => {
  await Notification.requestPermission();
  updateNotificationButton();
});
updateNotificationButton();

// Browsers slow down the timers of a hidden page, but not those of a worker.
new Worker("ticker.js").addEventListener("message", refresh);
refresh();
