local actions, bindings = {}, {}
local fixture
local local_ctx = { session_id = "session:local", block_id = "block:local" }
local remote_ctx = { session_id = "session:remote", block_id = "block:remote", server = "remote" }

local function equal(actual, expected)
  assert(actual == expected, ("expected %q, got %q"):format(tostring(expected), tostring(actual)))
end

local function has(picker, id, title)
  for _, item in ipairs(picker.items) do
    if item.id == id then
      if title then equal(item.title, title) end
      return item
    end
  end
  error("missing row " .. id)
end

local function lacks(picker, id)
  for _, item in ipairs(picker.items) do assert(item.id ~= id, "unexpected row " .. id) end
end

rex = {
  action = function(action) actions[action.name] = action.run end,
  bind = function(key, name) bindings[key] = name end,
  call = function(method, request)
    if method == "com.superlogical.terminal.list_dir" then
      equal(request.session_id, fixture.ctx.session_id)
      equal(request.block_id, fixture.ctx.block_id)
      assert(request.args)
      equal(request.args.files, nil)
      return assert(fixture.list, "unexpected native listing")(request.args)
    elseif method == "session.create" then
      assert(fixture.allow_open, "session created without confirmation")
      equal(fixture.session, nil)
      fixture.session = request
      return { session_id = "session:opened" }
    end
    return assert(fixture.api, "unexpected Rex method " .. method)(method, request)
  end,
  exec = function(argv) return assert(fixture.exec, "unexpected local command: " .. argv[1])(argv) end,
  layout = { block = function(spec) return spec end },
  client = {
    queue = function(method, request)
      equal(method, "session.select")
      assert(fixture.session, "selection without session creation")
      fixture.selected = request.session_id
    end,
  },
  ui = {
    pick = function(picker)
      assert(#picker.items <= 2000, "picker exceeded Rex's row limit")
      local step = table.remove(fixture.picks, 1)
      assert(step, "unexpected picker " .. picker.title)
      local id = step(picker)
      if id then has(picker, id) end
      if id == "open" then fixture.allow_open = true end
      return id
    end,
    input = function(prompt)
      return assert(fixture.input, "unexpected input " .. prompt.title)(prompt)
    end,
  },
}

dofile("rex-flow.lua")

local function run(scenario, cwd, failure)
  fixture = scenario
  local action = assert(actions[bindings[scenario.key or "cmd+n"]])
  local ok, err = pcall(action, scenario.ctx)
  if failure then
    equal(ok, false)
    assert(tostring(err):find(failure, 1, true), tostring(err))
  else
    assert(ok, err)
  end
  equal(#scenario.picks, 0)
  if cwd then
    equal(scenario.selected, "session:opened")
    local options = assert(scenario.session).initial_windows[1].layout.options
    equal(options.cwd, cwd)
    return options
  end
  equal(scenario.session, nil)
end

local function listing(home, path, entries, status, truncated)
  return { home = home, path = path, entries = entries, status = status or "ok", truncated = truncated or false }
end

for _, ctx in ipairs{ local_ctx, remote_ctx } do
  local home = ctx.server and "/srv/remote" or "/Users/fixture"
  local link = home .. "/café 100% $ work"
  local hidden = home .. "/.hidden"
  run({
    ctx = ctx,
    list = function(args)
      equal(args.prefix, nil)
      if args.path == "~" or args.path == home then
        return listing(home, home, {
          { name = "z-last" }, { name = "café 100% $ work", symlink = true }, { name = ".hidden" },
        })
      end
      assert(args.path == link or args.path == hidden, args.path)
      return listing(home, args.path, nil)
    end,
    picks = {
      function(p)
        equal(p.title, "New terminal session · ~")
        lacks(p, hidden)
        has(p, link, "café 100% $ work  ›")
        equal(p.items[3].title, "Go to folder…")
        equal(p.items[5].title, "Show hidden folders")
        equal(p.items[6].id, link)
        return "toggle"
      end,
      function(p) return hidden end,
      function(p)
        equal(has(p, "open").subtitle, "~/.hidden")
        return home
      end,
      function(p)
        has(p, hidden)
        equal(has(p, "toggle").title, "Hide hidden folders")
        return "toggle"
      end,
      function(p)
        lacks(p, hidden)
        return link
      end,
      function(p)
        equal(has(p, "open").subtitle, "~/café 100% $ work")
        return "open"
      end,
    },
  }, link)
  equal(fixture.session.label, "café 100% $ work")
end

for _, ctx in ipairs{ local_ctx, remote_ctx } do
  local home = ctx.server and "/srv/jump" or "/Users/jump"
  local hidden = home .. "/.hidden work"
  local literal = "/mnt/.Archive/café %20 $HOME $(literal) * "
  local entries = {}
  for i = 1, 20 do entries[#entries + 1] = { name = ("project-%02d"):format(i) } end
  for i = 1, 19 do entries[#entries + 1] = { name = (".project-%02d"):format(i) } end
  local inputs = { false, "relative", "/denied", "/missing", "/file", "/offline", "~/.hidden work", literal }
  if ctx.server then inputs[#inputs + 1] = "~" end
  local heading = ctx.server and "New Codex session" or "New terminal session"
  run({
    key = ctx.server and "ctrl+cmd+n" or "cmd+n", ctx = ctx,
    list = function(args)
      equal(args.prefix, nil)
      if args.path == "~" or args.path == home then return listing(home, home, entries) end
      if args.path == "/denied" then return listing(home, args.path, nil, "denied") end
      if args.path == "/missing" then return listing(home, args.path, nil, "missing") end
      if args.path == "/file" then return listing(home, args.path, nil, "not_dir") end
      if args.path == "/offline" then return nil, "Could not reach terminal" end
      if args.path == "~/.hidden work" or args.path == hidden then
        return listing(home, hidden, { { name = ".child" } })
      end
      equal(args.path, literal)
      return listing(home, literal, { { name = ".child" } })
    end,
    picks = {
      function(p)
        equal(p.title, heading .. " · ~")
        has(p, home .. "/project-20")
        lacks(p, home .. "/.project-19")
        equal(p.items[5].title, "Show hidden folders")
        return "toggle"
      end,
      function(p)
        equal(#p.items, 44)
        has(p, home .. "/.project-19")
        return "toggle"
      end,
      function(p)
        lacks(p, home .. "/.project-19")
        return "goto"
      end,
      function(p)
        equal(p.title, heading .. " · ~")
        return "goto"
      end,
      function(p)
        equal(p.title, "Enter an absolute path or a path starting with ~/ · ~")
        return "goto"
      end,
      function(p)
        equal(p.title, "Access denied · ~")
        return "goto"
      end,
      function(p)
        equal(p.title, "Folder missing · ~")
        return "goto"
      end,
      function(p)
        equal(p.title, "Not a folder · ~")
        return "goto"
      end,
      function(p)
        equal(p.title, "Could not reach terminal · ~")
        has(p, home .. "/project-20")
        return "goto"
      end,
      function(p)
        equal(has(p, "open").subtitle, "~/.hidden work")
        lacks(p, hidden .. "/.child")
        return "toggle"
      end,
      function(p)
        has(p, hidden .. "/.child")
        return "goto"
      end,
      function(p)
        equal(has(p, "open").subtitle, literal)
        has(p, literal .. "/.child")
        has(p, "toggle", "Hide hidden folders")
        if not ctx.server then return "open" end
        return "goto"
      end,
      ctx.server and function(p)
        equal(has(p, "open").subtitle, "~")
        has(p, home .. "/.project-19")
      end,
    },
    input = function(prompt)
      equal(prompt.title, "Go to folder")
      equal(prompt.confirm, "Browse")
      assert(#inputs > 0)
      return table.remove(inputs, 1) or nil
    end,
  }, not ctx.server and literal or nil)
  equal(#inputs, 0)
end

do
  local home = "/srv/large"
  local target = home .. "/café room"
  local entries = { { name = "z-cutoff" }, { name = "café room" } }
  for i = 1, 1993 do entries[#entries + 1] = { name = ("c-%04d"):format(i) } end
  local prefixes = { { "", "c" }, { "c", "café " }, { "café ", "" }, { "", "café " } }
  run({
    ctx = remote_ctx,
    list = function(args)
      if args.path == "/missing" then
        equal(args.prefix, nil)
        return listing(home, args.path, nil, "missing")
      end
      if args.path == target then
        equal(args.prefix, nil)
        return listing(home, target, {})
      end
      assert(args.path == "~" or args.path == home, args.path)
      local matches, truncated = {}, false
      for _, entry in ipairs(entries) do
        if not args.prefix or entry.name:sub(1, #args.prefix) == args.prefix then
          if #matches == (args.limit or 2000) then
            truncated = true
            break
          end
          matches[#matches + 1] = entry
        end
      end
      return listing(home, home, matches, "ok", truncated)
    end,
    picks = {
      function(p)
        assert(p.title:find("Too many folders", 1, true))
        lacks(p, home .. "/z-cutoff")
        return "filter"
      end,
      function(p)
        equal(#p.items, 2000)
        equal(has(p, "filter").subtitle, "c")
        return "filter"
      end,
      function(p)
        has(p, target)
        return "goto"
      end,
      function(p)
        equal(p.title, "Folder missing · ~")
        equal(has(p, "filter").subtitle, "café ")
        has(p, target)
        return "filter"
      end,
      function(p)
        lacks(p, target)
        return "filter"
      end,
      function(p) return target end,
      function(p) return "open" end,
    },
    input = function(prompt)
      if prompt.title == "Go to folder" then return "/missing" end
      local change = table.remove(prefixes, 1)
      equal(prompt.value, change[1])
      return change[2]
    end,
  }, target)
end

for status, title in pairs{ denied = "Access denied", missing = "Folder missing", not_dir = "Not a folder" } do
  local home = "/home/fixture"
  local broken = home .. "/stale"
  run({
    ctx = remote_ctx,
    list = function(args)
      if args.path == "~" or args.path == home then return listing(home, home, { { name = "stale" } }) end
      equal(args.path, broken)
      return listing(home, broken, nil, status)
    end,
    picks = {
      function() return broken end,
      function(p)
        equal(p.title, title .. " · ~/stale")
        lacks(p, "open")
        lacks(p, "create")
        return home
      end,
      function(p) has(p, "open") end,
    },
  })
end

run({
  ctx = remote_ctx, picks = {},
  list = function() return nil, "connection lost" end,
}, nil, "connection lost")

run({
  ctx = remote_ctx, picks = {},
  list = function() return listing("/", "/", nil, "denied") end,
}, nil, "Access denied · /")

run({
  ctx = local_ctx,
  list = function(args)
    if args.path == "~" then return listing("/fixture", "/fixture", nil) end
    equal(args.path, "/")
    return listing("/fixture", "/", { { name = "fixture" } })
  end,
  picks = {
    function(p) return has(p, "/", "↑ Up one level").id end,
    function(p)
      lacks(p, "/")
      equal(has(p, "open").subtitle, "/")
      has(p, "/fixture")
    end,
  },
})

for _, ctx in ipairs{ {}, local_ctx } do
  local home = os.getenv("HOME") or "/"
  local prefix = home == "/" and "/" or home .. "/"
  local target = prefix .. "legacy name"
  local jump = prefix .. ".legacy $(literal)"
  run({
    ctx = ctx,
    list = ctx.block_id and function() return nil, "method_not_found" end,
    exec = function(argv)
      equal(argv[1], "/bin/sh")
      equal(argv[4], "rex-folders")
      assert(argv[5] == prefix or argv[5] == target .. "/" or argv[5] == jump .. "/", argv[5])
      equal(argv[6], "hide")
      return { ok = true, stdout = argv[5] == prefix and target .. "\0" or "" }
    end,
    picks = {
      function(p)
        lacks(p, prefix .. ".hidden")
        return target
      end,
      function(p)
        equal(has(p, "open").subtitle, "~/legacy name")
        return "goto"
      end,
      function(p)
        equal(has(p, "open").subtitle, "~/.legacy $(literal)")
        return "open"
      end,
    },
    input = function() return "~/.legacy $(literal)/" end,
  }, jump)
end

do
  local home = os.getenv("HOME") or "/"
  local base = home == "/" and "/" or home .. "/"
  local entries = { base .. "last folder" }
  for i = 1, 2000 do entries[#entries + 1] = base .. ("project-%04d"):format(i) end
  run({
    ctx = {},
    exec = function(argv)
      equal(argv[4], "rex-folders")
      equal(argv[5], base)
      return { ok = true, stdout = table.concat(entries, "\0") .. "\0" }
    end,
    picks = {
      function(p)
        assert(p.title:find("Too many folders", 1, true))
        lacks(p, base .. "last folder")
        return "filter"
      end,
      function(p)
        has(p, base .. "last folder")
        lacks(p, base .. "project-0001")
      end,
    },
    input = function() return "LAST" end,
  })
end

for _, ctx in ipairs{ remote_ctx, { session_id = remote_ctx.session_id, server = remote_ctx.server } } do
  local frames = { "L3Nydi9sZWdhY3k=", "L3Nydi9sZWdhY3kvY2Fmw6kgc3BhY2UA" }
  run({
    ctx = ctx,
    list = ctx.block_id and function() return nil, "block exposes no methods" end,
    api = function(method, request)
      equal(request.session_id, "session:remote")
      if method == "session.new_block" then
        local command = request.options.command
        local frame = table.remove(frames, 1)
        assert(frame, "unexpected legacy command")
        if #frames == 1 then
          assert(command[7]:find("$HOME", 1, true), command[7])
        else
          equal(command[8], "rex-folders")
          equal(command[9], "/srv/legacy/")
          equal(command[10], "hide")
        end
        fixture.frame = frame
        return { block_id = "block:legacy" }
      end
      equal(request.block_id, "block:legacy")
      if method == "com.superlogical.terminal.format" then
        return { content = "RF<0|" .. assert(fixture.frame) .. "|>FR" }
      end
      equal(method, "block.close")
      fixture.frame = nil
    end,
    picks = {
      function(p)
        equal(p.title, "New terminal session · ~")
        equal(has(p, "/srv/legacy/café space").title, "café space  ›")
        lacks(p, "/srv/legacy/.hidden")
        return "open"
      end,
    },
  }, "/srv/legacy")
  equal(#frames, 0)
  equal(fixture.frame, nil)
end

run({ ctx = { server = "remote" }, picks = {} }, nil, "Focus a terminal on remote first.")

do
  local home = "/Users/picker-fixture"
  local path = home .. "/café $HOME"
  local inputs = { "..", "existing", "café $HOME" }
  local result = run({
    key = "ctrl+cmd+n", ctx = local_ctx,
    list = function(args)
      equal(args.path, "~")
      return listing(home, home, { { name = "existing" } })
    end,
    picks = {
      function(p)
        equal(p.title, "New Codex session · ~")
        return "create"
      end,
    },
    input = function(prompt)
      if #inputs == 2 then assert(prompt.title:find("single folder name", 1, true)) end
      if #inputs == 1 then equal(prompt.title, "already exists") end
      return assert(table.remove(inputs, 1))
    end,
    exec = function(argv)
      if argv[1] == "/bin/mkdir" then
        if #inputs == 1 then
          equal(argv[2], home .. "/existing")
          return { ok = false, stderr = "already exists\n" }
        end
        equal(argv[2], path)
        equal(#argv, 2)
        fixture.allow_open = true
        return { ok = true }
      end
      equal(argv[1], "/bin/sh")
      equal(argv[5], "shell")
      return { ok = true, stdout = "/bin/zsh\n" }
    end,
  }, path)
  equal(result.command[1], "/bin/zsh")
  equal(result.command[6], "chat")
  equal(result.command[7], "codex")
end

print("Picker behavior passed")
