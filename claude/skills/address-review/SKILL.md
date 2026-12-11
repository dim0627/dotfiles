---
name: address-review
description: PRのレビューコメントを取得・分類し、対応計画を立てて修正する
user-invocable: true
allowed-tools: Bash(gh api *), Bash(git remote*), Bash(git branch*), Bash(git -C *), Bash(git log*), Bash(git add *), Bash(git commit *), Bash(git push*), Bash(git status*), Bash(git diff*), Read, Edit, Grep, Glob, Agent
---

PRのレビューコメントを精査し、対応計画を立てる。

`gh` は `gh api` の REST で打つ。クラウドのセッションは `gh pr` と GraphQL を断るため。REST の形と、手元だけ GraphQL で打つ道は `~/.claude/skills/create-pr/references/cloud-rest.md`（以下「REST の表」）。

## 手順

### 1. PR情報の確認

引数の有無に応じてPR情報を取得する:

- owner/repo は、引数が URL ならそこから、無ければ `git remote get-url origin` から取る
- 番号は、引数にあればそれ、無ければ REST の表の「今のブランチの PR を引く」で引く。ブランチに乗っていないか、何も出なければ、PR が見つからない

```bash
gh api repos/{owner}/{repo}/pulls/{number} --jq '{number, title, url: .html_url, state, merged, author: .user.login, base: .base.ref, head: .head.ref, head_sha: .head.sha}'
```

PRが見つからない場合はその旨を報告して終了。

### 2. レビューコメントの全量取得

#### 2.1 コードレビューコメントを2段階で取得

CodeRabbit などの bot は本文が非常に長い。全件の `body` を一度に取ると、出力はファイルに逃がされて一部しか目に入らず、後半のコメントを読み落としやすい。**件数を先に確定させるため、以下の2段階で取得すること**:

**第1段階** — まず ID とメタデータだけ取得して全件把握:
```bash
gh api "repos/{owner}/{repo}/pulls/{number}/comments?per_page=100&page=1" --jq '.[] | {id: .id, author: .user.login, path: .path, line: .line, original_line: .original_line, in_reply_to_id: .in_reply_to_id, created_at: .created_at}'
```

**第2段階** — 第1段階で取得した ID リストをもとに、各コメントの本文を個別取得:
```bash
gh api repos/{owner}/{repo}/pulls/comments/{id} --jq '{path: .path, line: .line, body: .body}'
```

100件ちょうど返ったら `page=2` 以降も読む（`--paginate` は1ページ目で止まることがある）。複数件ある場合は for ループで一括取得して構わない。第1段階の件数と第2段階で取得した件数が一致していることを必ず確認する。

#### 2.2 PR全体コメント・レビューサマリも並行取得

第1段階と同じタイミングで以下も並行取得する:

- **PR全体コメント**:
  ```bash
  gh api "repos/{owner}/{repo}/issues/{number}/comments?per_page=100&page=1" --jq '.[] | {id, author: .user.login, body, created_at}'
  ```
  100件ちょうど返ったら `page=2` 以降も読む

- **レビューサマリ**:
  ```bash
  gh api "repos/{owner}/{repo}/pulls/{number}/reviews?per_page=100&page=1" --jq '[.[] | select(.body != "" or .state != "COMMENTED")] | .[] | {author: .user.login, state: .state, body: .body, submittedAt: .submitted_at}'
  ```
  100件ちょうど返ったら `page=2` 以降も読む

### 3. コメントの分類

以下の接頭辞で優先度分類する。接頭辞がないコメントは内容から判断する。
プロジェクトに AGENTS.md がある場合はそちらのレビュー規約も参照すること。

レビュアーが付けた札（`ask:`・`IMO:`・`nits:`・`P1`・`P2` など、表に無い形も）は、計画と報告に書き写す。どの札がどの行に当たるかはレビュアーの意味で決める（`P1` は `[must]`、AI のレビューの `ask:` は `[ask]`）。

| 接頭辞 | 優先度 | 意味 | 対応 |
|--------|--------|------|------|
| `[must]` | 🔴 最高 | 必ず変更 | コード修正必須 |
| `[ask]` | 🟡 中 | 質問 | 回答が必要 |
| `[imo]` | 🟡 中 | 意見 | 同意できるなら直す。同意できなければ理由を返信 |
| `[nits]` | 🔵 低 | 些細な指摘 | 直す。直さないなら理由を返信 |
| `[fyi]` | ⚪ 情報 | 参考情報 | 対応不要（認識のみ） |

### 4. 対応済みの判別

- PR作者自身のコメント（返信・説明）は指摘から除外
- `in_reply_to_id` があるコメントはスレッドとしてグループ化
- スレッド内で作者が返信済み、GitHub 上で resolve 済み、または議論が収束しているものは「対応済み」とする。resolve の状態は REST の comments に無いので、REST の表の「行へのコメントのスレッドと resolve の状態」で取る
- **bot コメントの扱い**:
  - **除外対象**: CI/CD通知（github-actions, circleci）、デプロイ通知（vercel, netlify）、依存関係更新通知（dependabot, renovate）など、actionable でない通知系 bot
  - **対象に含める**: コードレビュー bot（coderabbitai, sonarcloud, codacy, sourcegraph, snyk, deepsource など）。これらはインライン `/comments` API 経由で actionable な指摘を投稿するため、人間レビュアーと同等に扱う
  - 迷ったら `path` フィールドを持つインラインコメントは対象に含める方針で判断する
- **コメント本文を grep などで filter しない**。CodeRabbit 等の冗長な bot コメントは出力が巨大になりがちだが、`grep -v` で除外すると見落としが発生する。代わりに `--jq` で `body` フィールドを切り詰める（例: `.body[:500]`）か、まず `id` と `path` だけ取得して全件 ID を把握してから個別に取得する

### 5. 関連ファイルの確認

対応が必要なコードレビューコメントに紐づくファイルパスがある場合:
1. Read でファイルの該当箇所を確認
2. コメントの文脈を理解した上で具体的な修正方針を提案

### 6. 対応計画の出力

以下の形式でまとめて報告する:

#### 出力フォーマット

```
## PR概要
- タイトル: {title}
- URL: {url}
- 状態: {state}

## レビュー状態
- Approved: N件
- Changes Requested: N件
- Commented: N件

## 対応が必要なコメント

### 🔴 [must] 必須対応 (N件)
1. **{ファイルパス}:{行番号}** by @{author}
   > コメント内容
   → 修正方針: ...

### 🟡 [ask] 回答が必要 (N件)
1. ...

### 🟡 [imo] 検討事項 (N件)
1. ...

### 🔵 [nits] 軽微な指摘 (N件)
1. ...

### ⚪ [fyi] 参考情報 (N件)
1. ...

### ✅ 対応不要 (N件)
- 対応済み・bot・自己コメント等

## 推奨対応順序
1. ...
2. ...
```

### 7. 対応の実行

計画を報告した後、ユーザーに対応を実行するか確認する。

承認された場合、以下の順序で対応する:

1. **🔴 [must] から順に対応**: 優先度の高いものから修正を実施する
2. **該当ファイルを Read で確認** → コメントの文脈を理解した上で修正
3. **修正ごとに差分を報告**: 何を・なぜ変えたかを簡潔に説明する
4. **[ask] への回答案を作成**: ユーザーが PR 上で返信できるよう回答のドラフトを提示する
5. **[imo]・[nits] も今直す**: 同意できるなら直す。迷ったら直す側に寄せる。同意できないものだけ、理由を添えてユーザーに判断を委ねる
   - 「CI が回り直す」「push が増える」は、直さない理由にしない
   - 直すか直さないかは今決める。「後の push で直す」と返信して先送りしない。別の PR に回すなら、回す先（Issue・チケット）を作ってから、そう返信する
6. **直したものを手順9で振り分ける**: 次の `/review-code` の前にやる。手順9の1で足す検査・テスト・ルールも、直しと一緒に次の `/review-code` と push に入れる
7. **修正は `/review-code` にかける**: 対象は修正の差分だけ（未コミットなら作業ツリー、コミット済みなら修正コミット以降）。文言・コメント・テストだけの修正も流す。残った指摘を報告に含め、下のチケットへの書き戻しが要るならそれも済ませた時点で完了
   - 理由: 指摘への修正はレビューの後に書かれるので、PR の中でいちばん新しく、誰も見ていないコードになる。実例: 盲検レビューの指摘を直したコミットで新しいバグが2件入り、次のレビュアーが見るまで誰も気づかなかった
   - 指摘を受けてスコープや決めたことを変えたら、チケットの本文を今の PR に合わせて書き戻す。書くのはリポジトリかユーザーの決まりが許しているときだけで、許されていなければ直す文面を報告に添える

対応完了後、コミット・プッシュするかユーザーに確認する。

### 8. 返信

指摘の全部に、直したか直さないかの返信を付ける。返信の無いスレッドは、まだ対応していない指摘として残る。

- 直したものには、何を変えたかを1文と SHA で返信する。push の後に送る
    - 例: `Fixed in c566291: added tests for paging and thread fallback.`
    - 理由・テストの中身・直した場所の一覧は書かない。聞かれたら答える
- ボット宛ての返信は、直さないものも含めてそのまま投稿する
- 人宛ての返信は、直したと伝えるだけのものも含めて全部、下書きを見せてユーザーの承認を待つ。返信が長くなることがあり、まず質を人が見る
    - グローバルの CLAUDE.md の「直したと伝えるだけの返信は人宛でも投稿してよい」という例外は、ここでは使わない
    - リポジトリの決まり（AGENTS.md・そのリポジトリの CLAUDE.md）か依頼文が、直したと伝える返信を聞かずに送ってよいと書いているときだけ、それを聞かずに送る
- 直したと返信したスレッドは resolve する（REST の表の「スレッドを resolve する」）。質問への答え・直さない理由を返したスレッドは、相手が読んで閉じるので開けたままにする
- 人の指摘を直して push し、その人への返信を送ったら、その人にレビューを頼み直す。自分の PR なら聞かずに、ほかの人の PR なら返信と同じ承認で打つ。コマンドは `gh api -X POST repos/{owner}/{repo}/pulls/{number}/requested_reviewers -f 'reviewers[]=<login>'`。指摘を書いた人はもうこの PR に関わっているので、頼み直しの通知で驚かない。もう `requested_reviewers` にいれば頼まない

### 9. 学びの振り分け

手順7の6で、直した後・`/review-code` の前にやる。人とボットの指摘で、コードを直したものを1件ずつ、次のどれかに振り分ける。同じ形の見落としを、次からは書く前か `review-code` で止めるため。

1. リポジトリに、指摘から学ぶ決まりがある（AGENTS.md の「Addressing a Review Finding」など）→ その決まりどおりに、同じ PR で検査・テスト・ルールを足す
2. `review-code` のレンズが担当しているのに拾えなかった → 既存のレンズの見落とし
3. どのレンズも担当していない種類 → 新しいレンズの候補
4. `review-code` に渡す入力（差分・仕様・規約）からは分からない（本番のデータ・環境・口頭の決定）→ 記録しない

2と3は、`review-code` の学びを集める Issue に1件1コメントで置く。Issue は dotfiles の 69 番（`git -C "$(readlink -f ~/.claude/skills/address-review)" remote get-url origin` のリポジトリ）。

- コメントの形と、同じ型が既にあるときの扱い（👍 を付ける）は Issue の本文に従う。書く前に Issue のコメントを全部読む
- dotfiles は公開なので、会社・人・サービス・リポジトリの名前と、コードの中身の引用を書かない。言語と場面だけで一般化する
- このセッションから dotfiles に書けない（`gh api` が断る）ときは、コメントの文面を報告に入れ、手順7の7に戻る

**完了条件**: コードを直した指摘の全部に、1〜4のどれかが付いている。1で足した変更は手順7の `/review-code` を通って push され、2と3は Issue に置いたか報告に入れた。
