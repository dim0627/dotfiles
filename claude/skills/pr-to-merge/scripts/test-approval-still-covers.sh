#!/bin/bash
# approval-still-covers.sh を一時リポジトリの場面で流し、終了コードを確かめる。
set -uo pipefail
s=$(cd "$(dirname "$0")" && pwd)/approval-still-covers.sh
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
g() { git -c user.email=t@t -c user.name=t "$@"; }
fail=0
check() { # <期待値> <名前> <base> <approved> <head>
  local want=$1 name=$2; shift 2
  bash "$s" "$@" >/dev/null 2>&1; local got=$?
  if [ "$got" = "$want" ]; then echo "ok   $name"; else echo "FAIL $name: want $want got $got"; fail=1; fi
}

cd "$d" && git init -q -b main up && cd up
seq 1 20 > f && git add f && g commit -qm base
git checkout -qb pr && sed -i.bak '5s/.*/PR5/' f && rm f.bak && g commit -qam pr && A=$(git rev-parse HEAD)
git checkout -q main && sed -i.bak '7s/.*/M7/' f && rm f.bak && g commit -qam near
git checkout -q pr && g merge -q --no-edit main && M=$(git rev-parse HEAD)
echo e > e && git add e && g commit -qm own && OWN=$(git rev-parse HEAD)
git checkout -q "$M" && sed -i.bak '5d' f && sed -i.bak '15s/^/PR5\n/' f && rm f.bak && g commit -qam move && MOVE=$(git rev-parse HEAD)
git checkout -q "$M" && g commit -q --amend -m sneaky --no-edit && echo s >> f && g commit -q --amend -am sneaky && SNEAK=$(git rev-parse HEAD)
git checkout -q -b side "$A" && echo o > o && git add o && g commit -qm side && git checkout -q "$M" && g merge -q --no-edit side && OTHER=$(git rev-parse HEAD)
git checkout -q main && sed -i.bak '5s/.*/MAIN5/' f && rm f.bak && g commit -qam conflict
git checkout -q "$M" && { g merge -q main >/dev/null 2>&1 || true; } && git checkout --ours f && git add f && g commit -qm resolved && RESOLVED=$(git rev-parse HEAD)
git checkout -q main && git reset -q --hard HEAD~1
cd "$d" && git clone -q up full && git clone -q --single-branch -b pr up single

cd "$d/full"
check 0 "同じコミット" main "$A" "$A"
check 0 "近くを変えた base を取り込んだだけ" main "$A" "$M"
check 1 "Approve の後に普通のコミット" main "$A" "$OWN"
check 1 "Approve の後に行を動かした" main "$A" "$MOVE"
check 1 "取り込みのマージに変更を足した" main "$A" "$SNEAK"
check 1 "base 以外のブランチを取り込んだ" main "$A" "$OTHER"
check 1 "Approve の前に戻した" main "$M" "$A"
check 1 "無い base" nobranch "$A" "$M"
cd "$d/up" && git checkout -q main && sed -i.bak '5s/.*/MAIN5/' f && rm f.bak && g commit -qam conflict && cd "$d/full"
check 1 "コンフリクトを手で解いた" main "$A" "$RESOLVED"
cd "$d/single"
check 0 "single-branch: 取り込んだだけ" main "$A" "$M"
check 1 "single-branch: 普通のコミット" main "$A" "$OWN"
exit $fail
