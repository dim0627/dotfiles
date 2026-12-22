-- Migrated from ~/.tmux.conf and ~/.config/herdr/config.toml (prefix ctrl+t).

-- Programs that use ctrl+t themselves still receive it.
rex.bind("ctrl+t>ctrl+t", "pane.send_key", { key = "ctrl+t" })

-- Herdr (wins over tmux for ctrl+t>r, ctrl+t>v, ctrl+t>s)
rex.bind("ctrl+t>r", "client.config.reload")
rex.bind("ctrl+t>v", "pane.split", { direction = "right" })
rex.bind("ctrl+t>s", "pane.split", { direction = "down" })
rex.bind("ctrl+t>shift+s", "client.settings")
rex.bind("ctrl+t>shift+t", "pane.rename")
rex.bind("ctrl+t>,", "client.tab.rename")
rex.bind("ctrl+t>shift+7", "client.tab.close")
-- Needs Settings > Developer > Experimental Features > New quick switcher.
rex.bind("ctrl+t>w", "pane.go_to")

-- Herdr resize mode
rex.mode("resize", { exclusive = true })
rex.bind("resize/enter", "client.mode.exit")
rex.bind("resize/escape", "client.mode.exit")
rex.bind("ctrl+t>shift+r", "client.mode.enter", { name = "resize" })
rex.bind("resize/left", "pane.resize", { direction = "left" })
rex.bind("resize/down", "pane.resize", { direction = "down" })
rex.bind("resize/up", "pane.resize", { direction = "up" })
rex.bind("resize/right", "pane.resize", { direction = "right" })

-- Herdr.app (herdr-app/keys.json)
-- pane.close does nothing on a tab's last pane; client.close falls back to the tab.
rex.bind("ctrl+t>x", "client.close")
rex.bind("ctrl+t>shift+x", "client.tab.close")
rex.bind("ctrl+t>n", "client.tab.next")
rex.bind("ctrl+t>p", "client.tab.previous")
for i = 1, 9 do
  rex.bind("ctrl+t>" .. i, "client.tab.goto", { index = i })
end
rex.bind("ctrl+t>h", "pane.focus", { direction = "left" })
rex.bind("ctrl+t>j", "pane.focus", { direction = "down" })
rex.bind("ctrl+t>k", "pane.focus", { direction = "up" })
rex.bind("ctrl+t>l", "pane.focus", { direction = "right" })
rex.bind("ctrl+t>z", "pane.zoom")
rex.bind("ctrl+t>b", "client.sidebar.toggle")
rex.bind("ctrl+t>a", "client.sidebar.activity.toggle")
rex.bind("ctrl+t>shift+n", "session.new")
rex.bind("ctrl+t>shift+w", "session.rename")
rex.bind("ctrl+t>shift+d", "session.close")

-- tmux
rex.bind("ctrl+t>=", "pane.balance")
rex.bind("ctrl+t>shift+=", "pane.balance")
rex.bind("ctrl+t>t", "pane.balance")
rex.bind("ctrl+t>c", "client.tab.new")

-- Machine-local bindings (for example, for work repositories) live in local.lua, outside this repo.
local ok, err = pcall(dofile, os.getenv("HOME") .. "/.config/rex/local.lua")
if not ok and not tostring(err):find("no such file") then print("local.lua: " .. tostring(err)) end
