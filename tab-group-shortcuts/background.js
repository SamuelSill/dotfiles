async function activeTab() {
    const [tab] = await chrome.tabs.query({active: true, lastFocusedWindow: true});

    return tab;
}

function isGrouped(tab) {
    return tab.groupId !== chrome.tabGroups.TAB_GROUP_ID_NONE;
}

async function groupTabs(groupId) {
    return chrome.tabs.query({groupId});
}

async function neighborBlockSize(windowId, index) {
    const [neighbor] = await chrome.tabs.query({windowId, index});
    if (!neighbor || neighbor.pinned) {
        return 0;
    }

    if (!isGrouped(neighbor)) {
        return 1;
    }

    return (await groupTabs(neighbor.groupId)).length;
}

async function moveGroup(direction) {
    const tab = await activeTab();
    if (!isGrouped(tab)) {
        return;
    }

    const tabs = await groupTabs(tab.groupId);
    const firstIndex = tabs[0].index;
    const neighborIndex = direction < 0 ? firstIndex - 1 : tabs.at(-1).index + 1;
    const distance = await neighborBlockSize(tab.windowId, neighborIndex);
    if (distance === 0) {
        return;
    }

    await chrome.tabGroups.move(tab.groupId, {index: firstIndex + direction * distance});
}

async function closeGroup() {
    const tab = await activeTab();
    if (!isGrouped(tab)) {
        return;
    }

    const tabs = await groupTabs(tab.groupId);
    await chrome.tabs.remove(tabs.map(groupTab => groupTab.id));
}

async function collapsedGroupIds(windowId) {
    const groups = await chrome.tabGroups.query({windowId, collapsed: true});

    return new Set(groups.map(group => group.id));
}

function mostRecentlyAccessed(tabs) {
    return tabs.reduce((latest, tab) => tab.lastAccessed > latest.lastAccessed ? tab : latest);
}

async function collapseGroup(tab) {
    const tabs = await chrome.tabs.query({windowId: tab.windowId});
    const collapsedIds = await collapsedGroupIds(tab.windowId);
    const isVisibleOutsideGroup = candidate =>
        candidate.groupId !== tab.groupId && !collapsedIds.has(candidate.groupId);
    const nextTab = tabs.slice(tab.index).find(isVisibleOutsideGroup)
        ?? tabs.slice(0, tab.index).findLast(isVisibleOutsideGroup);

    // Unlike the tab strip UI, the API collapses a group without moving the active tab
    // out of it, so a tab outside the group is activated first, the same way the UI does.
    if (nextTab) {
        await chrome.tabs.update(nextTab.id, {active: true});
    } else {
        await chrome.tabs.create({windowId: tab.windowId, active: true});
    }

    const pinnedCount = tabs.filter(candidate => candidate.pinned).length;
    await chrome.tabGroups.move(tab.groupId, {index: pinnedCount});
    await chrome.tabGroups.update(tab.groupId, {collapsed: true});
}

async function expandGroup(windowId, groupId) {
    const collapsedIds = await collapsedGroupIds(windowId);
    if (!collapsedIds.has(groupId)) {
        return;
    }

    const tabs = await chrome.tabs.query({windowId});
    const tabsOutsideGroup = tabs.filter(candidate => candidate.groupId !== groupId);
    const lastCollapsedPosition = tabsOutsideGroup.findLastIndex(
        candidate => collapsedIds.has(candidate.groupId));
    const pinnedCount = tabsOutsideGroup.filter(candidate => candidate.pinned).length;
    await chrome.tabGroups.move(groupId, {index: Math.max(lastCollapsedPosition + 1, pinnedCount)});
    await chrome.tabGroups.update(groupId, {collapsed: false});
}

async function expandAdjacentGroup(tab) {
    const tabs = await chrome.tabs.query({windowId: tab.windowId});
    const collapsedIds = await collapsedGroupIds(tab.windowId);
    const neighbor = [tabs[tab.index - 1], tabs[tab.index + 1]]
        .find(candidate => candidate && collapsedIds.has(candidate.groupId));
    if (!neighbor) {
        return;
    }

    await expandGroup(tab.windowId, neighbor.groupId);
    const groupTabs = tabs.filter(candidate => candidate.groupId === neighbor.groupId);
    await chrome.tabs.update(mostRecentlyAccessed(groupTabs).id, {active: true});
}

async function toggleGroupCollapsed() {
    const tab = await activeTab();
    if (isGrouped(tab)) {
        await collapseGroup(tab);

        return;
    }

    await expandAdjacentGroup(tab);
}

async function jumpToGroup(direction) {
    const tab = await activeTab();
    const tabs = await chrome.tabs.query({windowId: tab.windowId});
    const isInOtherGroup = candidate => isGrouped(candidate) && candidate.groupId !== tab.groupId;
    const tabsAfter = tabs.slice(tab.index + 1);
    const tabsBefore = tabs.slice(0, tab.index);
    const tabsInDirection = direction < 0
        ? [...tabsBefore.reverse(), ...tabsAfter.reverse()]
        : [...tabsAfter, ...tabsBefore];
    const target = tabsInDirection.find(isInOtherGroup);
    if (!target) {
        return;
    }

    const firstTab = tabs.find(candidate => candidate.groupId === target.groupId);
    await expandGroup(tab.windowId, target.groupId);
    await chrome.tabs.update(firstTab.id, {active: true});
}

async function openPrompt(action, tab, initialTitle) {
    const parameters = new URLSearchParams({action, tabId: tab.id, groupId: tab.groupId, initialTitle});

    // Service workers cannot show dialogs, and injecting prompt() into the page fails on
    // chrome:// pages, so the name is asked for in the toolbar popup instead.
    await chrome.action.setPopup({popup: `prompt.html?${parameters}`});
    await chrome.action.openPopup({windowId: tab.windowId});
}

async function promptCreateGroup() {
    await openPrompt('create', await activeTab(), '');
}

async function promptRenameGroup() {
    const tab = await activeTab();
    if (!isGrouped(tab)) {
        return;
    }

    const group = await chrome.tabGroups.get(tab.groupId);
    await openPrompt('rename', tab, group.title ?? '');
}

const COMMANDS = {
    'move-group-left': () => moveGroup(-1),
    'move-group-right': () => moveGroup(1),
    'create-group': promptCreateGroup,
    'rename-group': promptRenameGroup,
    'close-group': closeGroup,
    'toggle-group-collapsed': toggleGroupCollapsed,
    'jump-to-group-left': () => jumpToGroup(-1),
    'jump-to-group-right': () => jumpToGroup(1),
};

chrome.commands.onCommand.addListener(command => COMMANDS[command]?.());
