#!/bin/bash
# Approve したコミットの後に入ったのが、base を取り込むマージだけかを確かめる。
# 使い方: approval-still-covers.sh <base のブランチ> <Approve の commit_id> <headRefOid>
# 終了コード 0: 取り込みだけ。1: それ以外のコミットがある、手で解いたマージがある、または確かめられなかった。
set -euo pipefail
trap 'exit 1' ERR
base=$1 approved=$2 head=$3
b=refs/remotes/origin/$base
# refspec を明示しないと、single-branch の clone では origin/<base> が作られない
git fetch -q origin "+refs/heads/$base:$b"
git fetch -q origin "$approved" "$head" 2>/dev/null || true
git rev-parse -q --verify "$approved^{commit}" >/dev/null
git rev-parse -q --verify "$head^{commit}" >/dev/null
git merge-base --is-ancestor "$approved" "$head"
# $(...) の失敗は [ ] の中では止まらないので、いったん変数に受ける
own=$(git rev-list --no-merges "$approved..$head" "^$b")
[ -z "$own" ]
merges=$(git rev-list --merges "$approved..$head" "^$b")
for m in $merges; do
  git merge-base --is-ancestor "$m^2" "$b"
  # 手で解いたマージは、merge-tree が非0を返すか、tree が一致しない
  t=$(git merge-tree --write-tree "$m^1" "$m^2")
  [ "$t" = "$(git rev-parse "$m^{tree}")" ]
done
