# Tab Group Shortcuts

Chrome extension with keyboard shortcuts for tab groups.

| Command | Default |
|---|---|
| Move current group one step left | unset |
| Move current group one step right | unset |
| Create a named group from the current tab | `Alt+Shift+G` |
| Rename the current group | `Alt+Shift+R` |
| Close the current group and its tabs | unset |
| Collapse the current group and move it to the start, or expand the collapsed group next to the current tab and move it after the last collapsed group | unset |
| Jump to the first tab of the group to the left (wrapping around), expanding it the same way if collapsed | `Alt+Shift+Left` |
| Jump to the first tab of the group to the right (wrapping around), expanding it the same way if collapsed | `Alt+Shift+Right` |

Chrome allows at most four default shortcuts per extension, so the rest are left unset.
Set or change any of them in `chrome://extensions/shortcuts`.

## Install

1. Open `chrome://extensions` and enable Developer mode.
2. Click "Load unpacked" and select this directory.
3. Optionally pin the extension, so the name prompt opens under its own icon instead
   of under the extensions menu.
