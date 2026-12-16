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

-- tmux
rex.bind("ctrl+t>=", "pane.balance")
rex.bind("ctrl+t>shift+=", "pane.balance")
rex.bind("ctrl+t>t", "pane.balance")
rex.bind("ctrl+t>c", "client.tab.new")
