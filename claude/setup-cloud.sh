#!/usr/bin/env bash
# クラウドのセッションで、dotfiles のスキルとエージェントと CLAUDE.md（グローバルの指示）を ~/.claude に張る。何度流しても同じ結果になる。
# スキルの一覧はセッションの開始時に読まれるので、環境の Setup script から流す。
# create_session の子はリポジトリを1つしか持てないので、Setup script は dotfiles が無ければ clone してからこれを流す。
set -euo pipefail
D=$(cd "$(dirname "$0")/.." && pwd)

for kind in skills agents; do
	mkdir -p "$HOME/.claude/$kind"
	for src in "$D/claude/$kind"/*; do
		dst="$HOME/.claude/$kind/$(basename "$src")"
		[ -e "$dst" ] && [ ! -L "$dst" ] && continue
		ln -sfn "$src" "$dst"
	done
done
# 手で置いたファイルがあれば上書きしない。
if [ ! -e "$HOME/.claude/CLAUDE.md" ] || [ -L "$HOME/.claude/CLAUDE.md" ]; then
	ln -sfn "$D/claude/CLAUDE.md" "$HOME/.claude/CLAUDE.md"
fi
# `npx skills` で入れた外部のスキルは dotfiles に入っていないので、agents/skill-lock.json の出所から取って張る。
# 取れなかったスキルは飛ばし、セットアップは止めない。
lock="$D/agents/skill-lock.json"
if [ -f "$lock" ] && command -v jq >/dev/null; then
	ext="$HOME/.cache/dotfiles-ext-skills"
	mkdir -p "$ext"
	jq -r '.skills | to_entries[] | select(.value.sourceType == "github") | "\(.key)\t\(.value.sourceUrl)\t\(.value.skillPath)"' "$lock" |
	while IFS=$'\t' read -r name url path; do
		repo="$ext/$(echo "$url" | sed 's#^https://github.com/##; s#\.git$##; s#/#__#')"
		[ -d "$repo/.git" ] || git clone -q --depth 1 "$url" "$repo" 2>/dev/null || { echo "外部スキルを取れなかった: $name" >&2; continue; }
		dir="$repo/$(dirname "$path")"
		dst="$HOME/.claude/skills/$name"
		[ -d "$dir" ] || { echo "外部スキルの場所が無い: $name" >&2; continue; }
		[ -e "$dst" ] && [ ! -L "$dst" ] && continue
		ln -sfn "$dir" "$dst"
	done
fi
