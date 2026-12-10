const parameters = new URLSearchParams(location.search);
const action = parameters.get('action');
const tabId = Number(parameters.get('tabId'));
const groupId = Number(parameters.get('groupId'));
const input = document.getElementById('title');

const ACTIONS = {
    create: async title => {
        const newGroupId = await chrome.tabs.group({tabIds: [tabId]});
        await chrome.tabGroups.update(newGroupId, {title});
    },
    rename: title => chrome.tabGroups.update(groupId, {title}),
};

async function submit(event) {
    event.preventDefault();
    await ACTIONS[action](input.value.trim());
    window.close();
}

// The popup is only meant to open from a shortcut, so clicking the toolbar icon
// must not reopen it with a stale tab.
chrome.action.setPopup({popup: ''});

input.value = parameters.get('initialTitle');
input.select();

document.getElementById('form').addEventListener('submit', submit);
