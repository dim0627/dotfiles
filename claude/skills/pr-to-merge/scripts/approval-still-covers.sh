#!/bin/bash
# Approve したコミットの後に入ったのが、base を取り込むマージだけかを確かめる。
# 使い方: approval-still-covers.sh <base のブランチ> <Approve の commit_id> <headRefOid>
# 終了コード 0: 取り込みだけ。1: それ以外のコミットがある、手で解いたマージがある、または確かめられなかった。
# 差分の比較（patch-id）は行の位置と空白を見ないので、Approve の後に行を動かした直しを見逃す。
set -euo pipefail
base=$1 approved=$2 head=$3
git fetch -q origin "$base" "$approved" "$head" 2>/dev/null || git fetch -q origin "$base"
git rev-parse -q --verify "$approved^{commit}" >/dev/null || exit 1
git rev-parse -q --verify "$head^{commit}" >/dev/null || exit 1
git merge-base --is-ancestor "$approved" "$head" || exit 1
[ -z "$(git rev-list --no-merges "$approved..$head" "^origin/$base")" ] || exit 1
for m in $(git rev-list --merges "$approved..$head" "^origin/$base"); do
  git merge-base --is-ancestor "$m^2" "origin/$base" || exit 1
  # merge-tree はコンフリクトで非0を返す。手で解いたマージは数えない
  t=$(git merge-tree --write-tree "$m^1" "$m^2") || exit 1
  [ "$t" = "$(git rev-parse "$m^{tree}")" ] || exit 1
done
