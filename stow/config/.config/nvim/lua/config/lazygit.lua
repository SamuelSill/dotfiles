-- config/lazygit.lua -- lazygit hosted in a full-screen Neovim terminal, so the
-- files it opens land in this instance: plugins and language servers stay warm
-- instead of being reloaded and re-indexed by a fresh editor per file. lazygit
-- reaches back through $NVIM to :LazygitEdit -- see the `os` section of its config.
--
-- The window is a float rather than a tabpage or split: it covers the topbar and
-- statusline (lazygit wants the whole pane) and leaves the window layout untouched.
--
-- Opening it on a changed line opens it on that line's hunk -- see navigation_steps
-- for how, lazygit taking no say in where it starts.

local M = {}

local COMMAND = 'lazygit'

-- lazygit's staging view renders `git diff` verbatim, so what that diff covers is
-- what the view covers -- as long as we ask git for the same amount of context
-- lazygit does (its `git.diffContextSize` default).
local DIFF_CONTEXT_LINES = 3

local ESCAPE = '\27'
local ENTER = '\r'
local RIGHT = '\27[C'

-- Keys sent while lazygit is still starting would reach panels it hasn't filled yet.
local READY_TIMEOUT_MS = 2000
local READY_POLL_MS = 30

-- Long enough for lazygit to have switched to the view the next keystroke is for.
local KEY_INTERVAL_MS = 120

-- quits_editor: this Neovim was started only to host lazygit (the `lg` alias), so
-- quitting lazygit should hand the pane back to the shell rather than leave an empty
-- editor behind. Not so for the editor pane, which merely opens on the git view.
local state = { buffer = nil, window = nil, job = nil, quits_editor = false }

local function geometry()
  return {
    relative = 'editor',
    row = 0,
    col = 0,
    width = vim.o.columns,
    height = math.max(vim.o.lines - vim.o.cmdheight, 1),
    style = 'minimal',
    zindex = 200,      -- above the topbar's reserved window
  }
end

local function is_visible()
  return state.window ~= nil and vim.api.nvim_win_is_valid(state.window)
end

local function is_running()
  return state.buffer ~= nil and vim.api.nvim_buf_is_valid(state.buffer)
end

--- Hide lazygit, leaving it running so reopening comes back to the same view.
function M.hide()
  if is_visible() then
    vim.api.nvim_win_close(state.window, true)
  end

  state.window = nil
end

local function on_exit()
  M.hide()
  if is_running() then
    vim.api.nvim_buf_delete(state.buffer, { force = true })
  end

  state.buffer = nil
  state.job = nil
  if state.quits_editor then
    -- Refuses, harmlessly, on unsaved changes: better to be left in the editor than
    -- to lose them.
    vim.schedule(function() pcall(vim.cmd, 'quitall') end)
  end
end

local function git(directory, arguments)
  local output = vim.fn.systemlist(vim.list_extend({ 'git', '-C', directory }, arguments))
  if vim.v.shell_error ~= 0 then return nil end

  return output
end

--- Which of `diff`'s hunks covers the file's line `cursor_line`, counting from 1.
--- A hunk to lazygit is a run of changed lines, several of which can live in one of
--- git's `@@` sections; an unchanged line between two of them belongs to the one
--- above it. nil unless the diff shows the line at all.
local function diff_hunk(diff, cursor_line)
  local hunk = 0
  local in_hunk = false
  local new_line = nil

  for _, text in ipairs(diff) do
    local section_start = text:match('^@@ %-[%d,]+ %+(%d+)')
    if section_start then
      new_line = tonumber(section_start)
      in_hunk = false
    elseif new_line then
      local prefix = text:sub(1, 1)
      local changed = prefix == '+' or prefix == '-'
      if changed and not in_hunk then hunk = hunk + 1 end

      in_hunk = changed
      if prefix == ' ' or prefix == '+' then
        if new_line == cursor_line then return math.max(hunk, 1) end

        new_line = new_line + 1
      end
    end
  end

  return nil
end

--- What the cursor is on, as lazygit addresses it: the file's path from the repo
--- root, and the hunk of its unstaged diff the cursor's line falls in -- nil unless
--- the cursor is on a line that diff shows.
local function cursor_target()
  if vim.bo.buftype ~= '' then return nil end

  local file = vim.api.nvim_buf_get_name(0)
  local directory = vim.fn.fnamemodify(file, ':h')
  if file == '' or vim.fn.isdirectory(directory) == 0 then return nil end

  local root = git(directory, { 'rev-parse', '--show-toplevel' })
  if not root or not root[1] then return nil end

  local path = vim.fn.fnamemodify(file, ':p'):sub(#root[1] + 2)
  local diff = git(root[1], { 'diff', '--no-ext-diff', '--no-color',
    '-U' .. DIFF_CONTEXT_LINES, '--', path })
  if not diff then return nil end

  local hunk = diff_hunk(diff, vim.api.nvim_win_get_cursor(0)[1])
  if not hunk then return nil end

  return { path = path, hunk = hunk }
end

-- lazygit has no way to be told where to open, so we drive its keyboard instead:
-- filter the files panel down to the one file (`>` picks it out of the tree the
-- filter leaves behind), drop the filter, open its staging view -- which lands on
-- the first hunk -- and step across to the one wanted. Each step leaves lazygit
-- listening in a different view, and keys that arrive before it has got there are
-- dropped -- hence steps, sent apart, rather than one burst.
local function navigation_steps(target)
  return {
    ESCAPE,
    '/',
    target.path .. ENTER,
    '>' .. ESCAPE,
    ENTER,
    string.rep(RIGHT, target.hunk - 1),
  }
end

--- Send `steps` an interval apart, and after one as well: showing the window resizes
--- the terminal, and lazygit drops keys until it has redrawn.
local function send_steps(steps, index)
  if not steps[index] then return end

  vim.defer_fn(function()
    if not is_running() then return end

    vim.api.nvim_chan_send(state.job, steps[index])
    send_steps(steps, index + 1)
  end, KEY_INTERVAL_MS)
end

local function terminal_shows(text)
  for _, line in ipairs(vim.api.nvim_buf_get_lines(state.buffer, 0, -1, false)) do
    if line:find(text, 1, true) then return true end
  end

  return false
end

--- Run `callback` once lazygit has drawn the file it is about to be asked for, or
--- once waiting for it has gone on long enough to no longer be worth it.
local function when_ready(marker, callback)
  local deadline = vim.uv.now() + READY_TIMEOUT_MS
  local function poll()
    if not is_running() then return end

    if terminal_shows(marker) or vim.uv.now() > deadline then
      callback()

      return
    end

    vim.defer_fn(poll, READY_POLL_MS)
  end

  poll()
end

local function navigate_to(target, just_started)
  local function send() send_steps(navigation_steps(target), 1) end

  if not just_started then
    send()

    return
  end

  when_ready(vim.fn.fnamemodify(target.path, ':t'), send)
end

local function start(options)
  state.quits_editor = options.quits_editor or false
  state.buffer = vim.api.nvim_create_buf(false, true)
  state.window = vim.api.nvim_open_win(state.buffer, true, geometry())
  -- Without 'hide' the job would be killed the moment the window closes, which is
  -- what happens every time lazygit hands a file over.
  vim.bo[state.buffer].bufhidden = 'hide'
  state.job = vim.fn.jobstart(vim.list_extend({ COMMAND }, options.arguments or {}),
    { term = true, on_exit = on_exit })
  -- Neither lazygit nor zellij binds <C-x>, so it reaches us here.
  vim.keymap.set({ 'n', 't' }, '<C-x>', M.hide,
    { buffer = state.buffer, desc = 'Hide lazygit (leave it running)' })
end

--- Show lazygit, starting it if it isn't running yet, on the line under the cursor
--- if that line is one lazygit can show. `options` (start only): quits_editor, and
--- arguments to pass lazygit.
function M.show(options)
  local target = cursor_target()
  local just_started = not is_running()

  if is_visible() then
    vim.api.nvim_set_current_win(state.window)
  elseif is_running() then
    state.window = vim.api.nvim_open_win(state.buffer, true, geometry())
  else
    start(options or {})
  end

  vim.cmd.startinsert()
  if target then
    navigate_to(target, just_started)
  end
end

function M.toggle()
  if is_visible() then
    M.hide()

    return
  end

  M.show()
end

-- A sidebar or terminal window would swallow the file lazygit just handed over.
local function focus_code_window()
  if vim.bo.buftype == '' then return end

  for _, window in ipairs(vim.api.nvim_tabpage_list_wins(0)) do
    if vim.bo[vim.api.nvim_win_get_buf(window)].buftype == '' then
      vim.api.nvim_set_current_win(window)

      return
    end
  end
end

-- Not `:edit`: that rereads the file, which fails on unsaved changes -- and the
-- file handed over is often the one just edited.
local function open(path)
  local buffer = vim.fn.bufadd(vim.fn.fnamemodify(path, ':p'))

  vim.fn.bufload(buffer)
  vim.bo[buffer].buflisted = true
  vim.api.nvim_set_current_buf(buffer)
end

--- Open what lazygit asked for: `[+{line}] {path}`, lazygit itself left running
--- behind the file, one toggle away.
function M.edit(argument)
  local line, path = argument:match('^%+(%d+)%s+(.*)$')
  if not line then path = argument end

  M.hide()
  focus_code_window()
  open(path)
  if line then
    vim.api.nvim_win_set_cursor(0, { math.min(tonumber(line), vim.fn.line('$')), 0 })
    vim.cmd('normal! zz')
  end
end

-- With a bang, quitting lazygit quits Neovim with it: `lg` starts an editor for
-- lazygit to live in, and the shell is what you expect back. Arguments go to lazygit.
vim.api.nvim_create_user_command('Lazygit', function(arguments)
  M.show({ quits_editor = arguments.bang, arguments = arguments.fargs })
end, { bang = true, nargs = '*', desc = 'Open lazygit (! to quit Neovim when it exits)' })

vim.api.nvim_create_user_command('LazygitEdit', function(arguments) M.edit(arguments.args) end,
  { nargs = '+', complete = 'file', desc = 'Open a file lazygit asked for' })

vim.api.nvim_create_autocmd('VimResized', {
  group = vim.api.nvim_create_augroup('lazygit_resize', { clear = true }),
  callback = function()
    if is_visible() then
      vim.api.nvim_win_set_config(state.window, geometry())
    end
  end,
})

return M
