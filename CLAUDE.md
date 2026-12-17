# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

macOS向けのdotfilesリポジトリ。`Makefile` でHomebrewのインストール、各種ツールのセットアップ、シンボリックリンクの作成を行う。

## Structure

- `Makefile` — セットアップ。`make` で全実行、`make link-claude` 等で部分実行可能
- `.zshrc`, `.tmux.conf`, `.gitconfig` — ホームディレクトリにシンボリックリンクされる設定ファイル
- `claude/` — `~/.claude/` にシンボリックリンクされるClaude Code設定（CLAUDE.md, settings.json）
- `claude/mods/` — Claude CodeのMod（function hooksのプラグイン）。各Modを `~/.claude/mods/` にリンクし、`settings.json` の `env.CLAUDE_CODE_PLUGIN_DIRS` 経由で全セッションに読み込む。編集後は `make test-mods`
- `agents/skill-lock.json` — `~/.agents/.skill-lock.json` にリンク。`npx skills` で入れた外部スキルの出所リスト。新環境では `make link-agents` 後に `npx skills update` で復元
- `bin/` — `~/bin` にシンボリックリンクされるユーティリティスクリプト

## Conventions

- シンボリックリンクは `Makefile` で一元管理する
- このリポジトリの PR は、Claude が作ったものなら Claude がマージしてよい（squash）。force push はしない
- レビューのボットは CodeRabbit だけで、push ごとに自動でレビューする。ボットのレビューは頼み直さない
  - 例外: 無料枠の上限でスキップされたとき（CodeRabbit のコメントに `Review limit reached` と出る）は、同じコメントにある残り時間がコメントの更新時刻から過ぎるのを待って、PR に `@coderabbitai review` とコメントして1回だけ頼む。また上限なら、ボットのレビュー無しで進める
