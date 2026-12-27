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

-- Rex Flow: start a conversation in the focused pane's project.
-- Pass the prompt as one argument so zsh preserves the literal skill name.
local codex_welcome = "$rex-orchestrator Be my Rex coordinator for this conversation. Start by asking what I want to work on. Wait for my goal before taking action."

local function coordinator_command(agent, prompt)
  return {
    "zsh", "-ic", [[ exec "$1" -- "$2" ]], "rex-coordinator", agent, prompt,
  }
end

local function coordinator_tab(ctx, agent, prompt)
  open_tab("Rex · " .. agent, terminal(focused_cwd(ctx), coordinator_command(agent, prompt)))
end

rex.action{
  name = "rex_flow_chat",
  title = "Rex: Talk to Codex",
  run = function(ctx, args)
    coordinator_tab(ctx, "codex", codex_welcome)
  end,
}

rex.action{
  name = "rex_flow_claude",
  title = "Rex: Talk to Claude",
  run = function(ctx, args)
    coordinator_tab(ctx, "claude", "Use the rex-orchestrator skill as my Rex coordinator for this conversation. Start by asking what I want to work on. Wait for my goal before taking action.")
  end,
}

rex.bind("ctrl+cmd+o", "rex_flow_chat")

-- Start at home and browse until the user explicitly opens a session.
local function folder_name(path)
  return path:match("([^/]+)$") or "Root"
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
      "/bin/zsh", "-f", "-c", [[
        [ -d "$1" ] && [ -r "$1" ] && [ -x "$1" ] || exit 3
        if [ "$2" = show ]; then setopt GLOB_DOTS; fi
        for dir in "$1"*(N-/); do printf "%s\0" "$dir"; done
      ]],
      "rex-folders", current == "/" and "/" or current .. "/", hidden and "show" or "hide",
    }
    if not listing then error(err, 0) end
    if not listing.ok and listing.code ~= 3 then error(listing.stderr, 0) end

    local items = {}
    if listing.ok then
      items[1] = { id = "open", title = "Open session here", subtitle = display_path(current), icon = "folder" }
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
    if choice == "toggle" then
      hidden = not hidden
    else
      current = choice
    end
  end
end

local function new_folder_session(with_codex)
  local dir = pick_session_folder(with_codex and "New Codex session" or "New terminal session")
  if not dir then return end
  local command = with_codex and coordinator_command("codex", codex_welcome) or nil
  local name = folder_name(dir)
  local session, err = rex.call("session.create", {
    label = #name <= 128 and name or nil,
    initial_windows = { { layout = terminal(dir, command) } },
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
    open_tab("Rex Flow", terminal(focused_cwd(ctx), {
      "zsh", "-ic", [[ "$HOME/.local/bin/rex-flow" board || { print "Open Rex Flow from a Git project. Press Return to close."; read -r; } ]],
    }))
  end,
}
