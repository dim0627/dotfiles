---
name: sync
description: デフォルトブランチに切り替えて最新を pull する
user-invocable: true
allowed-tools: Bash(git fetch*), Bash(git checkout*), Bash(git pull*), Bash(git remote set-head*), Bash(git symbolic-ref*)
---

## 現在の状態

- **デフォルトブランチ参照**:
!`git symbolic-ref refs/remotes/origin/HEAD`

## 手順

1. `git fetch` でリモートの最新情報を取得する。上の「デフォルトブランチ参照」が出ていない（`origin/HEAD` が無い）なら、`git remote set-head origin -a` で取ってから `git symbolic-ref refs/remotes/origin/HEAD` で引き直す
2. 上の「デフォルトブランチ参照」から `refs/remotes/origin/` を除いた残り全体をブランチ名にする（例: `refs/remotes/origin/main` → `main`、`refs/remotes/origin/release/stable` → `release/stable`）。`git checkout <ブランチ名>` で切り替え、`git pull` で最新を取得する。未コミットの変更で `git checkout` が断られたら、stash せずに止めて、断られた理由のファイルを報告する
3. 結果を簡潔に報告する。切り替えたブランチ名と、`git pull` の結果を書く
