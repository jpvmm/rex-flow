-- Optional Rex Flow shortcuts for macOS. Load once from init.lua.
local shell_flavor = "com.superlogical.terminal.shell"

-- The focused pane's working directory, or nil when Rex doesn't know it.
local function focused_cwd(ctx)
  if not ctx.block_id then return nil end
  local p = rex.block.call("com.superlogical.terminal", "process", { block_id = ctx.block_id })
  return p and p.foreground and p.foreground.cwd
end

local function terminal(cwd, command)
  return rex.layout.block{ flavor = shell_flavor, options = { command = command, cwd = cwd } }
end

local function open_tab(name, layout)
  local w, err = rex.session.new_window{ window_label = name, layout = layout }
  if err ~= nil then error(err, 0) end
end

-- Use the same interactive shell for shortcuts, restored chats and workers.
local function flow_terminal(cwd, script, ...)
  local launcher = os.getenv("HOME") .. "/.local/bin/rex-flow"
  local result, err = rex.exec{ launcher, "shell" }
  if not result then error(err, 0) end
  if not result.ok then error(result.stderr, 0) end
  local shell = result.stdout:gsub("\n$", "")
  local command = { shell, "-ic", script, "rex-flow", launcher, ... }
  return rex.layout.block{ flavor = shell_flavor, options = { shell = "none", login = false, command = command, cwd = cwd } }
end

local function coordinator_terminal(cwd, agent)
  return flow_terminal(cwd, [[ exec "$@" ]], "chat", agent)
end

local function coordinator_tab(ctx, agent)
  open_tab("Rex · " .. agent, coordinator_terminal(focused_cwd(ctx), agent))
end

local function codex_choices(...)
  local result, err = rex.exec{ os.getenv("HOME") .. "/.local/bin/rex-flow", "conversations", ... }
  if not result then error(err, 0) end
  if not result.ok then error(result.stderr, 0) end
  return result.stdout
end

local function choose_codex(ctx)
  local list, err = rex.call("session.list", {})
  if not list then error(err, 0) end
  local sessions = {}
  for _, session in ipairs(list.sessions or {}) do
    local id = session.session_id
    local current = id == ctx.session_id
    local item = {
      id = id, title = session.label ~= "" and session.label or id,
      subtitle = (current and "Current session · " or "Rex · ") .. id:sub(-8),
    }
    if current then table.insert(sessions, 1, item) else table.insert(sessions, item) end
  end
  local session = rex.ui.pick{
    title = "Open Orchestrator · Rex session", placeholder = "Search sessions", items = sessions,
  }
  if not session then return end
  local choices = rex.json.decode(codex_choices(session))
  local selection = rex.ui.pick{
    title = "Codex conversation · " .. choices.directory,
    placeholder = "Switch, resume or start a conversation", items = choices.items,
  }
  if not selection then return end
  codex_choices(session, "--open", selection, "--directory", choices.directory)
  if session ~= ctx.session_id then
    rex.client.queue("session.select", { session_id = session })
  end
end

rex.action{
  name = "rex_flow_chat",
  title = "Rex Flow: Choose Session and Codex Conversation",
  run = choose_codex,
}

rex.action{
  name = "rex_flow_claude",
  title = "Rex: Talk to Claude",
  run = function(ctx, args)
    coordinator_tab(ctx, "claude")
  end,
}

rex.bind("ctrl+cmd+o", "rex_flow_chat")

rex.action{
  name = "deepseek",
  title = "New Tab: DeepSeek",
  run = function(ctx)
    open_tab("DeepSeek", flow_terminal(focused_cwd(ctx), [[ exec dsh tui --new ]]))
  end,
}
rex.bind("ctrl+cmd+shift+d", "deepseek")

rex.action{
  name = "rex_flow_agents",
  title = "Rex Flow: Show Agents",
  run = function(ctx)
    if not ctx.block_id then error("Focus a project terminal to open Agents.", 0) end
    local result, err = rex.exec{
      os.getenv("HOME") .. "/.local/bin/rex-flow", "monitor", "--beside", ctx.block_id,
    }
    if not result then error(err, 0) end
    if not result.ok then error(result.stderr, 0) end
    local restored, zoom_err = rex.call("session.zoom_block", {
      session_id = ctx.session_id, block_id = ctx.block_id, zoom = false,
    })
    if not restored then error(zoom_err, 0) end
  end,
}

rex.bind("ctrl+cmd+b", "rex_flow_agents")

-- Start at home and browse until the user explicitly opens a session.
local function folder_name(path)
  return path:match("([^/]+)$") or "Root"
end

local function create_session_folder(parent, display_parent)
  local prompt = "Create folder in " .. display_parent
  local previous = ""
  while true do
    local name = rex.ui.input{
      title = prompt, placeholder = "Folder name", value = previous,
      confirm = "Create and open session",
    }
    if name == nil then return nil end
    if name:match("^%s*$") or name == "." or name == ".." or name:find("[/%c]") then
      prompt = "Enter a single folder name in " .. display_parent
    else
      local path = (parent == "/" and "/" or parent .. "/") .. name
      -- Pass the literal path to mkdir. Never reuse an existing directory.
      local result, err = rex.exec{ "/bin/mkdir", path }
      if not result then error(err, 0) end
      if result.ok then return path end
      prompt = result.stderr:gsub("%s+$", "")
      if prompt == "" then prompt = "Could not create folder in " .. display_parent end
    end
    previous = name
  end
end

local function pick_session_folder(title)
  local home = os.getenv("HOME") or "/"
  local current, hidden = home, false
  local function display_path(path)
    if path == home then return "~" end
    if path:sub(1, #home + 1) == home .. "/" then return "~" .. path:sub(#home + 1) end
    return path
  end
  while true do
    -- Pass the path as data. NUL separators preserve whitespace in folder names.
    local listing, err = rex.exec{
      "/bin/sh", "-c", [[
        [ -d "$1" ] && [ -r "$1" ] && [ -x "$1" ] || exit 3
        if [ "$2" = show ]; then
          set -- "$1"* "$1".[!.]* "$1"..?*
        else
          set -- "$1"*
        fi
        for dir do
          if [ -d "$dir" ]; then printf "%s\0" "$dir"; fi
        done
      ]],
      "rex-folders", current == "/" and "/" or current .. "/", hidden and "show" or "hide",
    }
    if not listing then error(err, 0) end
    if not listing.ok and listing.code ~= 3 then error(listing.stderr, 0) end

    local items = {}
    if listing.ok then
      items[1] = { id = "open", title = "Open session here", subtitle = display_path(current), icon = "folder" }
      items[2] = { id = "create", title = "Create new folder…", subtitle = display_path(current), icon = "folder" }
    end
    if current ~= "/" then
      local parent = current:match("^(.+)/[^/]+$") or "/"
      items[#items + 1] = { id = parent, title = "↑ Up one level", subtitle = display_path(parent) }
    end
    for dir in listing.stdout:gmatch("([^%z]+)") do
      items[#items + 1] = { id = dir, title = folder_name(dir) .. "  ›", icon = "folder" }
    end
    if listing.ok then
      items[#items + 1] = { id = "toggle", title = hidden and "Hide hidden folders" or "Show hidden folders" }
    elseif current == "/" then
      error("Cannot access the filesystem root.", 0)
    end

    local choice = rex.ui.pick{
      title = (listing.ok and title or "Folder unavailable") .. " · " .. display_path(current),
      placeholder = "Search or select a folder to browse", items = items,
    }
    if not choice then return end
    if choice == "open" then return current end
    if choice == "create" then
      local created = create_session_folder(current, display_path(current))
      if created then return created end
    elseif choice == "toggle" then
      hidden = not hidden
    else
      current = choice
    end
  end
end

local function new_folder_session(with_codex)
  local dir = pick_session_folder(with_codex and "New Codex session" or "New terminal session")
  if not dir then return end
  local layout = with_codex and coordinator_terminal(dir, "codex") or terminal(dir)
  local name = folder_name(dir)
  local session, err = rex.call("session.create", {
    label = #name <= 128 and name or nil,
    initial_windows = { { layout = layout } },
  })
  if not session then error(err, 0) end
  rex.client.queue("session.select", { session_id = session.session_id })
end

rex.action{
  name = "new_folder_session",
  title = "New Session: Choose Folder",
  run = function() new_folder_session(false) end,
}
rex.action{
  name = "new_codex_folder_session",
  title = "New Session: Choose Folder and Start Codex",
  run = function() new_folder_session(true) end,
}
rex.bind("cmd+n", "new_folder_session")
rex.bind("ctrl+cmd+n", "new_codex_folder_session")

-- The optional dashboard remains available from the command palette.
rex.action{
  name = "rex_flow_board",
  title = "Rex Flow: Open Project Dashboard",
  run = function(ctx, args)
    open_tab("Rex Flow", flow_terminal(focused_cwd(ctx), [[
      "$@" || { printf '%s\n' 'Open Rex Flow from a Git project. Press Return to close.'; read -r reply; }
    ]], "board"))
  end,
}
