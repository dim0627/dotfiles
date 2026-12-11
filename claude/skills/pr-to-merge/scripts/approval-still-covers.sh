#!/bin/bash
# Approve したコミットの後に、PR 自身の差分が変わっていないかを確かめる。
# 使い方: approval-still-covers.sh <base のブランチ> <Approve の commit_id> <headRefOid>
# 終了コード 0: 変わっていない（base の取り込みだけ）。1: 変わった、または確かめられなかった。
# patch-id は index の行と行番号を無視する。-U0 で前後の行も外すので、base が PR の変更のすぐ近くを変えても同じになる。
set -euo pipefail
base=$1 approved=$2 head=$3
git fetch -q origin "$base" "$approved" "$head" 2>/dev/null || git fetch -q origin "$base"
git rev-parse -q --verify "$approved^{commit}" >/dev/null || exit 1
git rev-parse -q --verify "$head^{commit}" >/dev/null || exit 1
pid() {
  local mb
  mb=$(git merge-base "origin/$base" "$1") || exit 1
  git diff -U0 "$mb" "$1" | git patch-id --stable | cut -d' ' -f1
}
a=$(pid "$approved")
h=$(pid "$head")
[ -n "$a" ] && [ "$a" = "$h" ]
