---
name: triage-prs
description: 自分が出したPRの状態（レビュー・CI・コンフリクト）を一括確認し、対応が必要なものを優先度付きで報告する
user-invocable: true
allowed-tools: Bash(gh pr list*), Bash(gh pr view*), Bash(gh api repos*), Bash(gh repo view*), Bash(gh api user*), Bash(gh api graphql*), Bash(python3 -I ~/.claude/skills/create-pr/scripts/pr-open-reviews.py*), Read, Grep, Glob
---

自分が出したPRを一括トリアージし、ネクストアクションを明確にする。

手元（Mac）のセッションで使う。クラウドのセッションで呼ばれたら、手順に入らずに「`gh pr` と GraphQL の項目を使うので、手元のセッションで流してください」と返して止まる。REST に読み替えて進めると、`reviewDecision` などを推測で埋めることになる。

## 引数

- **引数なし**: 現在リポジトリの自分のPR全件を軽量チェック
- **`--with-comments`**: 未解決コメントを取得して分類（トークン消費 大）
- **`--with-comments --pr <番号>`**: 特定PRのコメントだけ深掘り（トークン消費 中）

## 手順

### 1. リポジトリ情報の取得

```bash
gh repo view --json nameWithOwner --jq '.nameWithOwner'
```

### 2. 自分のPR一覧を取得

```bash
gh pr list --author @me --json number,title,url,reviewDecision,mergeable,statusCheckRollup,updatedAt,headRefName,additions,deletions,reviewRequests,labels
```

PRが0件の場合はその旨を報告して終了。

### 3. 各PRの状態を判定

取得したデータから以下を判定する:

- **reviewDecision**:
  - `APPROVED` → 🟢 Approved
  - `CHANGES_REQUESTED` → 🔴 Changes Requested
  - `REVIEW_REQUIRED` → 🟡 Review待ち
  - 空 → 🟡 Review待ち
- **mergeable**:
  - `CONFLICTING` → 💥 コンフリクト
  - `MERGEABLE` → OK
  - `UNKNOWN` → 判定中
- **statusCheckRollup**: 各チェックの `conclusion` を集約
  - 全て `SUCCESS` → ✅ CI通過
  - いずれか `FAILURE` → 🔵 CI失敗
  - いずれか `PENDING` or `null` → ⏳ CI実行中
- **labels**:
  - `needs-manual-check` がある → 🧪 動作確認待ち。ユーザー本人が手で確かめる番なので、他の状態と別に数える

### 4. 未返信コメント数の取得（デフォルトモード）

各PRについて、作者がまだ対応していない指摘の数を取る:

```bash
python3 -I ~/.claude/skills/create-pr/scripts/pr-open-reviews.py {number} -R {owner}/{repo}
```

終了コード 0 なら0件、1 なら1行目の `N open` の N が件数。2 なら件数を「取得失敗」と書く。数えるのは、作者が返信していない未解決のスレッド・人のコメント・ボットのまとめ（何を数えるかはスクリプト冒頭のコメント）。

```bash
gh api repos/{owner}/{repo}/pulls/{number}/reviews --jq '[.[] | select(.state == "CHANGES_REQUESTED" or (.state == "COMMENTED" and .body != ""))] | length'
```

`--with-comments` が無くても、ここで件数だけは出す（中身は読まない）。

### 5. 出力（デフォルトモード）

優先度順に並べて報告する。並び順:
1. 💥 コンフリクト（マージブロック）
2. 🔴 Changes Requested（対応必要）
3. 🔵 CI失敗（修正必要）
4. 🧪 動作確認待ち（ラベルが付いている間は、Approved + CI通過でもマージ可能に入れない）
5. 🟢 Approved + CI通過（マージ可能！）
6. 🟡 Review待ち
7. ⏳ CI実行中

#### 出力フォーマット

```
## 📋 PR トリアージ結果

### 💥 要対応
- **#42 「認証リファクタ」** — コンフリクト & Changes Requested (未返信コメント3件)
  → コンフリクト解消 → コメント対応
- **#38 「API追加」** — 🔴 Changes Requested (未返信コメント2件)
  → コメント対応

### 🔵 CI失敗
- **#39 「テスト追加」** — CI失敗 (test-unit: FAILURE)
  → 失敗ログを見て修正

### 🧪 動作確認待ち
- **#43 「決済画面の文言変更」** — 🟢 Approved, ✅ CI通過, チェックリスト 1/3
  → 本文のチェックリストを確かめて、終わったら `needs-manual-check` を外す

### 🚀 マージ可能
- **#35 「バグ修正」** — 🟢 Approved, ✅ CI通過
  → マージ！

### 🟡 待ち
- **#41 「画面改善」** — Review待ち (3日経過, 未返信コメント0件)
  → レビュアーにリマインド検討

### ⏳ 進行中
- **#40 「設定変更」** — CI実行中
  → 待機
```

**完了条件**: 全PRがどれかの区分に入り、それぞれに具体的なネクストアクションが1行付いている。

---

## `--with-comments` モード

引数に `--with-comments` が含まれる場合、以下の追加手順を実行する。

### 6. 対象PRの決定

- `--pr <番号>` 指定あり → そのPRのみ
- `--pr` 指定なし → ステップ5の出力で「💥 要対応」に入れた全PR

### 7. コメントの取得

ステップ8で使う自分のユーザー名を、先に `gh api user --jq '.login'` で取る。address-review スキルと同様の2段階取得を行う:

**第1段階** — ID とメタデータ:
```bash
gh api repos/{owner}/{repo}/pulls/{number}/comments --paginate --jq '.[] | {id: .id, author: .user.login, path: .path, line: .line, in_reply_to_id: .in_reply_to_id, created_at: .created_at}'
```

**第2段階** — 各コメントの本文を個別取得:
```bash
gh api repos/{owner}/{repo}/pulls/comments/{id} --jq '{path: .path, line: .line, body: .body}'
```

PR全体コメントも取得:
```bash
gh pr view {number} --json comments --jq '.comments[] | {author: .author.login, body: .body, createdAt: .createdAt}'
```

### 8. コメントのフィルタリング

以下を除外:
- 自分自身のコメント
- resolved 済みスレッド。resolve の状態は REST の comments に無いので、`~/.claude/skills/create-pr/references/cloud-rest.md` の「行へのコメントのスレッドと resolve の状態」の形で取る
- 通知系 bot（github-actions, circleci, vercel, netlify, dependabot, renovate）
- 自分が返信済みのスレッド（`in_reply_to_id` で判定）

以下は対象に含める:
- コードレビュー bot（coderabbitai, sonarcloud, codacy 等）
- `path` フィールドを持つインラインコメント

### 9. コメントの分類

未対応コメントを、書き手が作者に何を求めているかで分類する:

- 🔴 **修正依頼** — コードの変更を求めている
- 🟡 **質問** — 答えを求めている → 返答必要
- 🟢 **感想/LGTM** — 何も求めていない → 対応不要
- ⚪ **情報共有** — 知っておいてほしいだけ → 認識のみ

### 10. `--with-comments` 出力

デフォルト出力のPR一覧に加え、各PRのコメント詳細を表示:

```
### 💥 #42 「認証リファクタ」 — コンフリクト & Changes Requested

**未対応コメント:**
- 🔴 @tanaka: "nullチェックが抜けている" (`src/auth.ts:42`)
- 🟡 @suzuki: "この設計の意図は？" (`src/middleware.ts:15`)
- 🟢 @yamada: "いい感じ 👍" ← 対応不要

**ネクストアクション:**
1. コンフリクト解消
2. `src/auth.ts:42` nullチェック追加
3. @suzuki に設計意図を返信
```

## このスキルの範囲

- このスキルは状況を報告するところまで。コード修正やコミットは行わない。修正が必要なPRには、次の一手として `/address-review <番号>` や、CI失敗ログを読んでの修正を提案する
