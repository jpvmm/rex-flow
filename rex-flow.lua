-- Optional Rex Flow shortcuts. Load once from init.lua.
--
-- Rex for Mac runs every action on the Mac, even when the focused session is on a
-- remote host, while API calls go to the server that owns the session. host_exec
-- keeps commands on the session's host, so both ends agree on sessions and folders.
local shell_flavor = "com.superlogical.terminal.shell"
local terminal_creator = "com.superlogical.terminal"

local b64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
local b64_value = {}
for i = 1, #b64 do b64_value[b64:sub(i, i)] = i - 1 end

local function b64_decode(data)
  local out, bits, count = {}, 0, 0
  for char in data:gmatch("[%w+/]") do
    bits, count = bits * 64 + b64_value[char], count + 6
    if count >= 8 then
      count = count - 8
      local byte = math.floor(bits / 2 ^ count)
      out[#out + 1] = string.char(byte)
      bits = bits - byte * 2 ^ count
    end
  end
  return table.concat(out)
end

-- Run argv in a hidden terminal on the session's host. Base64 carries the exact
-- bytes through the terminal, including NUL separators and long lines.
local function remote_exec(ctx, argv)
  if not ctx.session_id then return nil, "Focus a terminal on " .. ctx.server .. " first." end
  local command = { "/bin/sh", "-c", [[
    t=$(mktemp -d) || exit 1
    "$@" >"$t/out" 2>"$t/err" </dev/null
    code=$?
    printf 'RF<%s|' "$code"; base64 <"$t/out"; printf '|'; base64 <"$t/err"; printf '>FR'
    rm -rf "$t"
    exec sleep 30
  ]], "rex-flow-exec" }
  for _, arg in ipairs(argv) do command[#command + 1] = arg end
  local block, err = rex.call("session.new_block", {
    session_id = ctx.session_id, flavor = shell_flavor, label = "RF exec",
    options = { command = command },
  })
  if not block then return nil, err end
  local result
  for _ = 1, 80 do
    local screen = rex.call(terminal_creator .. ".format", {
      session_id = ctx.session_id, block_id = block.block_id, format = "text",
    })
    local text = screen and screen.content or ""
    local code, out, errors = text:gsub("%s", ""):match("RF<(%d+)|([%w+/=]*)|([%w+/=]*)>FR")
    if code then
      code = tonumber(code)
      result = { ok = code == 0, code = code, stdout = b64_decode(out), stderr = b64_decode(errors) }
      break
    end
    rex.exec{ "/bin/sleep", "0.15" }
  end
  rex.call("block.close", { session_id = ctx.session_id, block_id = block.block_id })
  if not result then return nil, "No answer from " .. ctx.server .. ". Check that session and try again." end
  return result
end

local function host_exec(ctx, argv)
  if ctx.server then return remote_exec(ctx, argv) end
  return rex.exec(argv)
end

-- Home folder of the machine that owns the session.
local function host_home(ctx)
  if not ctx.server then return os.getenv("HOME") or "/" end
  local result, err = remote_exec(ctx, { "/bin/sh", "-c", [[printf %s "$HOME"]] })
  if not result then error(err, 0) end
  if not result.ok or result.stdout == "" then error("Could not find the home folder on " .. ctx.server .. ".", 0) end
  return result.stdout
end

local function flow_exec(ctx, ...)
  local result, err = host_exec(ctx, {
    "/bin/sh", "-c", [[
      launcher="$HOME/.local/bin/rex-flow"
      [ -x "$launcher" ] || { echo "Rex Flow is not installed on this machine: $launcher" >&2; exit 127; }
      exec "$launcher" "$@"
    ]], "rex-flow", ...
  })
  if not result then error(err, 0) end
  if not result.ok then error(result.stderr, 0) end
  return result.stdout
end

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
local function flow_terminal(ctx, cwd, script, ...)
  local launcher = host_home(ctx) .. "/.local/bin/rex-flow"
  local shell = flow_exec(ctx, "shell"):gsub("\n$", "")
  local command = { shell, "-ic", script, "rex-flow", launcher, ... }
  return rex.layout.block{ flavor = shell_flavor, options = { shell = "none", login = false, command = command, cwd = cwd } }
end

local function coordinator_terminal(ctx, cwd, agent)
  return flow_terminal(ctx, cwd, [[ exec "$@" ]], "chat", agent)
end

local function coordinator_tab(ctx, agent)
  open_tab("Rex · " .. agent, coordinator_terminal(ctx, focused_cwd(ctx), agent))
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
  local choices = rex.json.decode(flow_exec(ctx, "conversations", session))
  local selection = rex.ui.pick{
    title = "Codex conversation · " .. choices.directory,
    placeholder = "Switch, resume or start a conversation", items = choices.items,
  }
  if not selection then return end
  flow_exec(ctx, "conversations", session, "--open", selection, "--directory", choices.directory)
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
    open_tab("DeepSeek", flow_terminal(ctx, focused_cwd(ctx), [[ exec "$@" ]], "terminal", "deepseek"))
  end,
}
rex.bind("ctrl+cmd+shift+d", "deepseek")

rex.action{
  name = "rex_flow_agents",
  title = "Rex Flow: Show Agents",
  run = function(ctx)
    if not ctx.block_id then error("Focus a project terminal to open Agents.", 0) end
    flow_exec(ctx, "monitor", "--beside", ctx.block_id)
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

local function create_session_folder(ctx, parent, display_parent)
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
      local result, err = host_exec(ctx, { "/bin/mkdir", path })
      if not result then error(err, 0) end
      if result.ok then return path end
      prompt = result.stderr:gsub("%s+$", "")
      if prompt == "" then prompt = "Could not create folder in " .. display_parent end
    end
    previous = name
  end
end

local folder_limit = 2000 - 6 -- Open, Create, Go, Up, Filter and the hidden toggle.

local function native_folders(ctx, path, prefix)
  return rex.call(terminal_creator .. ".list_dir", {
    session_id = ctx.session_id, block_id = ctx.block_id,
    args = { path = path, prefix = prefix, limit = folder_limit },
  })
end

local function legacy_folders(ctx, path, prefix, hidden)
  path = path:gsub("([^/])/+$", "%1")
  local listing, err = host_exec(ctx, {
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
    ]], "rex-folders", path == "/" and "/" or path .. "/", hidden and "show" or "hide",
  })
  if not listing then return nil, err end
  if not listing.ok and listing.code ~= 3 then return nil, listing.stderr end
  local entries, truncated = {}, false
  prefix = prefix and prefix:lower()
  for dir in listing.stdout:gmatch("([^%z]+)") do
    local name = folder_name(dir)
    if not prefix or name:lower():sub(1, #prefix) == prefix then
      if #entries == folder_limit then
        truncated = true
        break
      end
      entries[#entries + 1] = { name = name }
    end
  end
  return { path = path, status = listing.ok and "ok" or "unavailable", entries = entries, truncated = truncated }
end

local function listing_unsupported(err)
  local message = tostring(err):lower()
  return message:find("method_not_found", 1, true) or message:find("revision_too_low", 1, true)
    or message:find("method not found", 1, true) or message:find("unknown method", 1, true)
    or message:match('method "[^"]+" not found')
    or message:find("has no method", 1, true) or message:find("exposes no methods", 1, true)
    or message:find("not a terminal", 1, true)
end

local folder_errors = {
  missing = "Folder missing", not_dir = "Not a folder", denied = "Access denied",
}

local function pick_session_folder(ctx, title)
  local list, listing, err = native_folders
  if ctx.session_id and ctx.block_id then
    listing, err = list(ctx, "~")
    if not listing and not listing_unsupported(err) then error(err or "Rex could not list folders.", 0) end
  end
  local home
  if listing then
    home = listing.home and listing.home ~= "" and listing.home or listing.path
  else
    list = legacy_folders
    home = host_home(ctx)
  end
  local current, hidden, prefix, notice = home, false, nil, nil
  local function display_path(path)
    if path == home then return "~" end
    if home == "/" then return "~" .. path end
    if path:sub(1, #home + 1) == home .. "/" then return "~" .. path:sub(#home + 1) end
    return path
  end
  while true do
    if not listing then
      listing, err = list(ctx, current, prefix, hidden)
      if not listing then error(err or "Rex could not list folders.", 0) end
    end
    current = listing.path
    local ok = listing.status == "ok"
    local heading = ok and title or folder_errors[listing.status] or "Folder unavailable"

    local items = {}
    if ok then
      items[1] = { id = "open", title = "Open session here", subtitle = display_path(current), icon = "folder" }
      items[2] = { id = "create", title = "Create new folder…", subtitle = display_path(current), icon = "folder" }
    end
    items[#items + 1] = { id = "goto", title = "Go to folder…" }
    if current ~= "/" then
      local parent = current:match("^(.+)/[^/]+$") or "/"
      items[#items + 1] = { id = parent, title = "↑ Up one level", subtitle = display_path(parent) }
    end
    if ok then
      if listing.truncated then heading = "Too many folders · Filter by prefix" end
      if listing.truncated or prefix then
        items[#items + 1] = { id = "filter", title = "Filter folders by prefix…", subtitle = prefix }
      end
      items[#items + 1] = { id = "toggle", title = hidden and "Hide hidden folders" or "Show hidden folders" }
      if not listing.truncated then
        local entries = type(listing.entries) == "table" and listing.entries or {}
        table.sort(entries, function(a, b) return a.name < b.name end)
        local base = current == "/" and "/" or current .. "/"
        for _, entry in ipairs(entries) do
          if hidden or entry.name:sub(1, 1) ~= "." then
            items[#items + 1] = { id = base .. entry.name, title = entry.name .. "  ›", icon = "folder" }
          end
        end
      end
    elseif current == "/" then
      error(heading .. " · /", 0)
    end

    local choice = rex.ui.pick{
      title = (notice or heading) .. " · " .. display_path(current),
      placeholder = "Search or select a folder to browse", items = items,
    }
    if not choice then return end
    notice = nil
    if choice == "open" then return current end
    if choice == "create" then
      local created = create_session_folder(ctx, current, display_path(current))
      if created then return created end
      listing = nil
    elseif choice == "goto" then
      local path = rex.ui.input{
        title = "Go to folder", placeholder = "/absolute/path or ~/folder", confirm = "Browse",
      }
      if path ~= nil then
        local absolute = path:sub(1, 1) == "/"
        local from_home = path == "~" or path:sub(1, 2) == "~/"
        if path:find("%z") or not (absolute or from_home) then
          notice = "Enter an absolute path or a path starting with ~/"
        else
          if from_home and list == legacy_folders then
            path = path == "~" and home or home:gsub("/$", "") .. path:sub(2)
          end
          local target, failure = list(ctx, path, nil, hidden)
          if target and target.status == "ok" then
            listing, prefix = target, nil
          elseif target then
            notice = folder_errors[target.status] or "Folder unavailable"
          else
            notice = tostring(failure or "Rex could not list folders.")
          end
        end
      end
    elseif choice == "toggle" then
      hidden, listing = not hidden, nil
    elseif choice == "filter" then
      local value = rex.ui.input{
        title = "Filter folders by prefix", placeholder = "Beginning of folder name",
        value = prefix or "", confirm = "Filter",
      }
      if value ~= nil then prefix = value ~= "" and value or nil end
      listing = nil
    else
      current, prefix, listing = choice, nil, nil
    end
  end
end

local function new_folder_session(ctx, with_codex)
  local dir = pick_session_folder(ctx, with_codex and "New Codex session" or "New terminal session")
  if not dir then return end
  local layout = with_codex and coordinator_terminal(ctx, dir, "codex") or terminal(dir)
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
  run = function(ctx) new_folder_session(ctx, false) end,
}
rex.action{
  name = "new_codex_folder_session",
  title = "New Session: Choose Folder and Start Codex",
  run = function(ctx) new_folder_session(ctx, true) end,
}
rex.bind("cmd+n", "new_folder_session")
rex.bind("ctrl+cmd+n", "new_codex_folder_session")

-- The optional dashboard remains available from the command palette.
rex.action{
  name = "rex_flow_board",
  title = "Rex Flow: Open Project Dashboard",
  run = function(ctx, args)
    open_tab("Rex Flow", flow_terminal(ctx, focused_cwd(ctx), [[
      "$@" || { printf '%s\n' 'Open Rex Flow from a Git project. Press Return to close.'; read -r reply; }
    ]], "board"))
  end,
}
