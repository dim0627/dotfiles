---
name: update-ticket
description: チケット（GitHub Issue / Linear / Notion）を、コードベースの現状に合わせて最新状態に更新する
user-invocable: true
allowed-tools: Bash(gh pr list*), Bash(gh pr view*), Bash(gh issue view*), Bash(gh issue edit*), Bash(gh issue close*), Bash(gh api repos*), Bash(git fetch*), Bash(git remote set-head*), Bash(git symbolic-ref*), Bash(git show*), Bash(git grep*), Bash(git log*), Read, Write, Grep, Glob
---

コードベースの進捗をもとに、指定された GitHub Issue / Linear / Notion のチケットを最新状態に同期する。

## 引数

- **URL or チケット番号**（必須）: 更新対象のチケット。受け付ける形は手順1の表の「判別パターン」

## 手順

### 1. 対象チケットの判別と取得

入力値からバックエンドを自動判別し、本文・コメントを取得する。

| バックエンド | 判別パターン | 取得コマンド |
| --- | --- | --- |
| GitHub | `github.com` URL / `owner/repo#N` / `#N` / 数字のみ | `gh issue view <番号> -R <owner>/<repo> --json number,title,body,labels,state,url` + `gh issue view <番号> -R <owner>/<repo> --comments` |
| Linear | `XXX-123` 形式 / `linear.app` URL | `mcp__claude_ai_Linear__RetrieveEntities` の `selectByType` で `title`・`url`・`status`・`team`・`description`・`comments`（`body`・`author`・`replies`）・`subIssues`（`title`・`status`・`team`・`assignee`）・`pullRequests`・`attachments` を選ぶ（選んだものしか返らない）。一覧には `offset` と `limit` を付け、`page.hasMore` が false になるまで読む |
| Notion | `notion.so` URL / 32桁hex / ハイフン付きUUID | `mcp__claude_ai_Notion__notion-fetch` + `mcp__claude_ai_Notion__notion-get-comments(include_resolved: true)`（決定は解決済みの議論に残りやすい） |
| 判別不能 | — | ユーザーに確認 |

GitHub の URL と `owner/repo#N` は、そこから owner/repo を取り、このスキルの `gh issue` のコマンドに全部 `-R <owner>/<repo>` を付けて番号で引く。番号だけだと、今のリポジトリの同じ番号を読むため。`#N` と数字だけなら、今のリポジトリのチケットとして扱う。`gh pr` の `-R` はチケットのリポジトリでなく、`gh pr view` なら PR の URL の owner/repo、`gh pr list` の検索なら担当のコードがあるリポジトリを付ける（Issue と PR のリポジトリが違うことがある）。

Linear の子は、親の項目がどこまで進んだかを知るために読む。書き換えるのは、引数で指定されたチケットだけ。

### 2. コードベース現状の確認

チケット内容を起点に、関連するコードの現状を把握する。読むのは、ユーザーの担当範囲の項目だけ。他チームや別のリポジトリが担当する項目（例: サーバーの担当ならアプリの項目）は読みに行かない。担当範囲がチケットと今のリポジトリから決まらなければ、読む前にユーザーに聞く。

コードは、デフォルトブランチの最新で読む。`git fetch origin` と `git remote set-head origin --auto`（`origin/HEAD` は fetch では更新されず、デフォルトブランチを変えたリポジトリでは古いブランチを指したまま残る。落ちたら古いブランチを読むことになるので、コードを読まずにそう報告して止まる）の後、`git symbolic-ref --short refs/remotes/origin/HEAD` で出た `origin/<ブランチ>` を、`git show origin/<ブランチ>:<パス>` と `git grep <語> origin/<ブランチ>` で読む。実装が入ったコミットは `git log origin/<ブランチ> -- <パス>` で引く。手元の作業ツリーにはマージ前の変更があり、それを「実装済み」と読まないため。

担当のコードが今のリポジトリに無ければ、上の git のコマンドの代わりに GitHub の API で読む（どれもデフォルトブランチを読む）。owner/repo は、2.1 で引くチケットの PR のうち、担当範囲の項目を実装した PR の URL から取る。そういう PR が無ければ、どのリポジトリかをユーザーに聞く。

- 中身: `gh api repos/<owner>/<repo>/contents/<パス> -H 'Accept: application/vnd.github.raw'`
- パスを探す: PR の変更ファイル。それで足りなければ `gh api "repos/<owner>/<repo>/git/trees/HEAD?recursive=1" --jq '.truncated, .tree[].path'` の一覧から選ぶ（1行目が `true` なら一覧は途中まで）
- 実装が入ったコミット: `gh api --paginate "repos/<owner>/<repo>/commits?path=<パス>&per_page=100" --jq '.[] | .sha[0:7] + " " + (.commit.message | split("\n")[0])'`

#### 2.1 チケットに紐づくPR・ブランチの確認

チケットに GitHub PR のリンクやブランチ名が含まれている場合、PR から変更内容を把握する:

```bash
gh pr view <番号> -R <PR の URL の owner/repo> --json title,state,baseRefName,mergeCommit,files,commits
```

```bash
gh pr list -R <担当のコードの owner/repo> --state all --limit 100 --search "<チケットID or キーワード>" --json number,title,state,headRefName
```

チケットが別のリポジトリの Issue なら、検索語は `#42` でなく Issue の URL にする。`#42` だと、担当のコードのリポジトリの #42 に当たる。

100件返ってきたら続きが漏れているので、同じ検索語のまま `--limit 1000` で引き直す（検索語を絞ると、関係する PR まで外れる）。それでも1000件返ったら、GitHub の検索はそれより先を返さないので、引き直さずに、検索語が広すぎると報告して、更新案を出さずに止まる。

本文に PR のリンクがあっても、担当外の項目の PR は読まない。

PR を完了の根拠にするなら、`state` が `MERGED` のものに限る。`CLOSED` はマージされずに閉じたもの。`baseRefName` がデフォルトブランチでない PR（積んだ PR など）は、変更がデフォルトブランチのコードに入っているのを確かめてから根拠にする。

Linear は、チケット自身と子の `pullRequests` と `attachments`（`RetrieveEntities` で選ぶ。1回に10件まで）にある PR も読む。Canceled・Duplicate の子と担当範囲の外の子は読まず、担当範囲の外の子は手順3の「担当外なので未確認」に入れる。孫は引かない。

- 子が担当範囲に入るかは、題とチームで決める（例: ユーザーがサーバーの担当なら、サーバーの子は担当者が別の人でも入る）。題とチームで決まらない子は、担当者がユーザー本人（`GetCurrentUser` で引く）なら入り、それ以外は外とする
- 担当範囲の子は、1件を1項目として数える。子の状態が完了か、子の PR が全部 `MERGED`（マージされずに閉じた PR は数えない）なら実装済みとみなす。`MERGED` の PR が1本も無ければ、状態だけで決める。本文に書かれていない子は、更新案に載せるだけで、本文には足さない

GitHub Issueがバックエンドの場合は、Issue本文や `closedByPullRequestsReferences` から関連PRを辿るのが簡単:

```bash
gh issue view <番号> -R <owner>/<repo> --json closedByPullRequestsReferences,title,body
```

#### 2.2 関連ファイルの確認

チケットに記載されたタスク・TODO・仕様に関連するファイルを、手順2の頭のコマンドで確認する。
関連ファイルの特定はチケット内容から判断する（ファイル名、機能名、コンポーネント名等）。
PR の変更ファイル一覧がある場合はそれも参照する。

完了条件: 担当範囲の項目ごとに、現状の根拠にするファイルか PR が決まっていること（`MERGED` の PR が無い子は、状態を根拠にする）。

### 3. 乖離の特定

チケット記載内容とコード現状を突き合わせ、以下を特定する:

- **完了済み**: チケットに書かれているがコードでは既に実装済みの項目
- **変更あり**: チケットの前提・方針と異なる実装になっている箇所
- **新規判明**: チケットに記載がないが作業中に判明した事実・追加タスク
- **未着手**: チケットに書かれていてまだ未実装の項目

突き合わせるのは、手順2で読んだ担当範囲の項目だけ。担当外の項目はそのまま残し、更新案に「担当外なので未確認」と1行添える。

完了条件: 担当範囲の全項目が、上の4分類のどれかに入っていること。

### 4. 更新案の提示

乖離箇所をもとに更新案を作成し、ユーザーに提示する。

#### 出力フォーマット

```markdown
## 🔄 チケット更新案

**対象**: [チケットタイトル] (URL)

**✅ 完了に更新**
- 項目A — 実装済み（コミット abc1234）
- 項目B — 実装済み

**📝 内容変更**
- 項目C — チケット: 「〜する予定」→ 実態: 「〜の方式で実装済み」
  - 理由: 〜のため方針変更

**➕ 追加**
- 項目D — 作業中に判明した追加タスク

**⏳ 未着手（変更なし）**
- 項目E
- 項目F — 作業中（#123 が open）
```

該当がないセクションは省略する。コミットの SHA は、PR から取るなら `mergeCommit` の先頭7文字。完了・内容変更・追加のどれも無ければ、本文に書き戻すものは無いと1行添え、手順5の書き戻しを飛ばす（閉じるかを聞く決まりと「🖼 図」の節は、そのまま当てる）。

Linear の本文に `*-order-v<N>.png` の図（[ticket-order-diagram](../ticket-order-diagram/SKILL.md) が置いたもの）があれば、更新案の最後に「🖼 図」の節を足し、状態・担当・PR が変わる箱を並べる。

提示した後に書き込むかは、書き先で分ける:

- GitHub Issue・Linear: 承認を待たずに手順5へ進む。チケット本文の更新は、聞かずにやってよい書き込みだから
  - 例外: 他の人も本文を編集するチケットは、本文を書き換えずにコメントで足す。形を詰めている最中の Epic など、皆で本文を育てる前提のチケットは本文を書き換える
    - 他の人が本文を編集しているかが、チケットの内容と会話から分からなければ、書き込む前にユーザーに聞く
    - コメントは人宛ての書き込みなので、下書きを見せて承認を待つ。承認されたら、その文面のまま投稿する（GitHub は `gh issue comment`、Linear は `mcp__claude_ai_Linear__PostComment`）
    - 閉じるかを聞く条件は手順5と同じ。聞くのはコメントの投稿後で、投稿を断られたらその返事の後
    - コメントで足すときは、図の差し替えも本文を書き換えることになるので、「🖼 図」の節があっても `ticket-order-diagram` は呼ばず、図が古いことを報告に書く
- Notion: 書き込む前にユーザーの承認を待つ。会社の Notion は既定で読むだけだから

### 5. 反映

バックエンドごとの書き戻しコマンドでチケットを更新する。

| バックエンド | 書き戻しコマンド | 補足 |
| --- | --- | --- |
| GitHub | `gh issue edit <番号 or URL> --body-file <一時ファイル>` | 他リポジトリは URL 直指定か `--repo owner/repo` を併用。改行・コードブロックを含むため `--body` 直渡しは避け、一時ファイル経由が安全 |
| Linear | `mcp__claude_ai_Linear__UpdateIssue` | チケットの UUID（`RetrieveEntities` の `id`）を指定し、`description` に `[{"type": "patch", "value": "@@\n <残す行>\n-<消す行>\n+<足す行>"}]`（残す行は頭に半角スペース。2か所に当たると最初の場所が書き換わるので、1か所に決まる行を選ぶ） を渡して変更箇所だけ更新する（全置換はしない。罠は CLAUDE.md の「外部ドキュメント記法」） |
| Notion | `mcp__claude_ai_Notion__notion-update-page` | ページIDを指定して本文を更新 |

更新時の注意:
- 既存の構造・フォーマットを維持し、変更箇所だけを更新する
- バックエンドごとのレンダリング差:
  - GitHub: GitHub Flavored Markdown。テーブルも安定して使える
  - Linear / Notion: テーブル記法はレンダリング互換性が低いため、箇条書き・見出し・太字を優先する
- フラットな構造を保つ
- チケットを閉じる・Done・Canceled にするのは、ユーザーに聞いてから行う。閉じると一覧から消えるのに、コードからは残りの作業が無いと言い切れないため
  - チケットが既に閉じているか完了の状態なら、聞かない（PR のマージで Linear が先に動かしていることがある）。担当範囲に未着手の項目が残っていれば、完了なのに残っていると報告に書く
  - 聞くのは、担当範囲の項目が全部実装済みで（「変更あり」でも、今の形で実装済みなら入る）、担当範囲の子も Canceled・Duplicate を除いて全部が完了の状態のとき。PR が全部マージ済みでも開いたままの子があれば、確認などの作業が残っていることがあるので聞かない。1回だけ聞き、担当外で未確認の項目があれば添える。聞くのは、本文を書き戻した後。書き戻すものが無ければ更新案を出した後、Notion で書き戻しを断られたらその返事の後に聞く。答えが無ければ開けたまま終える
  - GitHub は `gh issue close <URL>`（番号だけだと、別リポジトリの Issue のときに今のリポジトリの同じ番号を閉じる）、Linear は `UpdateIssue` の `state` に、そのチームの完了の状態名（`RetrieveEntities` で Team の `issueStates` を選んで引く）を `{"name": "<状態名>"}` で渡す。Notion は状態のプロパティを、`notion-fetch` で見た選択肢の名前で `notion-update-page` に渡す
- 更新案に「🖼 図」の節があれば、本文を書き戻した後に `ticket-order-diagram` スキルを呼んで図を差し替える
