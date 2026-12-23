SCRIPT_DIR := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
HOME_DIR := $(HOME)

.PHONY: all brew link link-dotfiles link-claude link-agents link-herdr link-rex test-mods

all: brew link

brew:
	/bin/bash -c "$$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
	brew update
	brew bundle --file=$(SCRIPT_DIR)Brewfile

link: link-dotfiles link-claude link-agents link-herdr link-rex

link-dotfiles:
	ln -sf $(SCRIPT_DIR).zshrc $(HOME_DIR)/.zshrc
	ln -sf $(SCRIPT_DIR).zlogout $(HOME_DIR)/.zlogout
	ln -sf $(SCRIPT_DIR).tmux.conf $(HOME_DIR)/.tmux.conf
	ln -sf $(SCRIPT_DIR).gitconfig $(HOME_DIR)/.gitconfig
	ln -sf $(SCRIPT_DIR).ignore $(HOME_DIR)/.ignore
	ln -sf $(SCRIPT_DIR)bin $(HOME_DIR)/bin

link-claude:
	mkdir -p $(HOME_DIR)/.claude
	ln -sf $(SCRIPT_DIR)claude/CLAUDE.md $(HOME_DIR)/.claude/CLAUDE.md
	ln -sf $(SCRIPT_DIR)claude/settings.json $(HOME_DIR)/.claude/settings.json
	ln -sf $(SCRIPT_DIR)claude/statusline-command.sh $(HOME_DIR)/.claude/statusline-command.sh
	ln -sf $(SCRIPT_DIR)claude/gcloud-auth-check.sh $(HOME_DIR)/.claude/gcloud-auth-check.sh
	ln -sf $(SCRIPT_DIR)claude/cs-offload-hook.sh $(HOME_DIR)/.claude/cs-offload-hook.sh
	ln -sf $(SCRIPT_DIR)claude/pr-ready-review-hook.py $(HOME_DIR)/.claude/pr-ready-review-hook.py
	ln -sf $(SCRIPT_DIR)claude/rex-ask-mark.py $(HOME_DIR)/.claude/rex-ask-mark.py
	@for skill_dir in $(SCRIPT_DIR)claude/skills/*/; do \
		skill_name=$$(basename "$$skill_dir"); \
		ln -snf "$$skill_dir" "$(HOME_DIR)/.claude/skills/$$skill_name"; \
	done
	mkdir -p $(HOME_DIR)/.claude/agents
	@for agent_file in $(SCRIPT_DIR)claude/agents/*.md; do \
		agent_name=$$(basename "$$agent_file"); \
		ln -snf "$$agent_file" "$(HOME_DIR)/.claude/agents/$$agent_name"; \
	done
	mkdir -p $(HOME_DIR)/.claude/mods
	@for mod_dir in $(SCRIPT_DIR)claude/mods/*/; do \
		mod_name=$$(basename "$$mod_dir"); \
		ln -snf "$$mod_dir" "$(HOME_DIR)/.claude/mods/$$mod_name"; \
	done

test-mods:
	@for mod_dir in $(SCRIPT_DIR)claude/mods/*/; do \
		claude plugin validate "$$mod_dir" && claude plugin test "$$mod_dir" || exit 1; \
	done

# skills CLI (npx skills) が管理する外部スキルのロックファイル。
# 実体は ~/.agents/skills/ で、復元は `npx skills update` に任せる。
link-agents:
	mkdir -p $(HOME_DIR)/.agents
	ln -sf $(SCRIPT_DIR)agents/skill-lock.json $(HOME_DIR)/.agents/.skill-lock.json

# ~/.config/herdr/ にはセッション・ログ・ソケットも同居するので、設定ファイルだけをリンクする。
# Herdr.app は編集済みの keys.json に新しいデフォルトを足さない。追加キーはアップデート時に手で取り込む。
link-herdr:
	mkdir -p $(HOME_DIR)/.config/herdr
	ln -sf $(SCRIPT_DIR)herdr/config.toml $(HOME_DIR)/.config/herdr/config.toml
	mkdir -p $(HOME_DIR)/.config/herdr-app
	ln -sf $(SCRIPT_DIR)herdr-app/keys.json $(HOME_DIR)/.config/herdr-app/keys.json

link-rex:
	mkdir -p $(HOME_DIR)/.config/rex
	ln -sf $(SCRIPT_DIR)rex/init.lua $(HOME_DIR)/.config/rex/init.lua
