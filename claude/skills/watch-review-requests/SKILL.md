---
name: watch-review-requests
description: クラウドの親のセッションで、自分宛てのレビュー依頼を平日の日中に1時間おきに見張り、依頼ごとに /code-review を回す子のセッションを作り、終わった子を watch-children で片づける。リポジトリを渡して起動すると見張りが始まる。「レビュー依頼を見て」で起動。
user-invocable: true
---

# watch-review-requests（レビュー依頼を見張る）

クラウドのセッションで使う。`/watch-review-requests <owner>/<repo>` で、1回目の見回りと、続きの予定の両方が始まる。

- 引数
    - 見るリポジトリ（`<owner>/<repo>`）。複数ならスペースで区切る。引数にも予定にも無ければ、自分が見られる全部のリポジトリから探す
- どちらの起動でも、最初に `~/.claude/skills/pr-to-merge/references/cloud-session.md` の「スキルの置き場を最新にする」をやる。親は長く生きるので、やらないと後で入ったルールが届かない
- 起動のしかたは2つある
    - 予定から起こされた（文面が下の「予定の prompt」の形）: 手順1から1回見回る
    - それ以外（ユーザーが起動した）: 先に `~/.claude/skills/watch-children/references/hourly-trigger.md` の形で予定を作ってから、手順1に進む。予定がもうあって引数も無ければ、予定を変えずにその prompt のリポジトリで見回る。引数があれば、予定の prompt をその引数で書き換える
- 予定の prompt: 「`watch-review-requests` スキルで1回見回って。引数: `<リポジトリを起動されたまま>`」。引数が無ければ「引数: なし」
- このセッションは子を作って片づけるだけで、PR の差分は読まない。レビューは子が `/code-review` で回して下書きを置き、ユーザーは子と話して送るかを答える
- クラウドのセッションでない（`mcp__claude-code-remote__create_session` が無い）なら、そう返して止まる

## 1. 依頼を探す

`ME` を取る行と同じ1回の Bash で探す（シェルの変数は Bash の呼び出しをまたいで残らない）。`ME` が空なら止めて報告する。

```bash
ME=$(gh api user --jq .login) && [ -n "$ME" ] && \
for p in 1 2 3; do gh api -X GET search/issues -f q="is:pr is:open draft:false archived:false user-review-requested:$ME repo:<owner>/<repo>" \
  -f sort=updated -f order=desc -f per_page=100 -f page=$p \
  --jq '.items[] | {number, title, author: .user.login, repo: (.repository_url | sub(".*/repos/"; ""))}'; done
```

- 見回るリポジトリが複数なら `repo:` を並べる。指定が無ければ `repo:` を外す
- `user-review-requested:` に当たるのは、自分が個人として頼まれた PR だけ。チームへの依頼は見ない。チームへの依頼はレビューを送った後も残ることがあり、`watch-children` がアーカイブするたびに子を作り直しうるため

- 自動生成のファイルだけの PR は、ここで外す。人が読んでも直す所が無いため。タイトルか作者から、ワークフローが作った PR に見えるものだけ、次で確かめる

    ```bash
    gh api repos/<owner>/<repo>/pulls/<番号> --jq '{head: .head.ref, body: (.body // "")[:500]}'
    gh api --paginate 'repos/<owner>/<repo>/pulls/<番号>/files?per_page=100' --jq '.[].filename'
    ```

    - 外すのは、次の両方に当たるときだけ
        - 本文かタイトルに、ほかの PR かコマンドの結果から作り直した更新だと書いてある（例「Updates … docs based on the changes made by #12」「triggered by #12」）
        - 変わったファイルが全部、その生成物の置き場にある（例: スキーマから作ったドキュメントのフォルダ）
    - 依存の更新（ロックファイルを含む）は外さない。迷ったら外さない

**完了条件**: 3ページ分のコマンドが終わり、外さなかった依頼ごとの番号・リポジトリ・作者が手元にある。

## 2. 子がいない依頼に子を作る

`mcp__claude-code-remote__list_sessions` を `children: true`・`limit: 100` で呼び、`has_more` が false になるまで `after_id` に `last_id` を渡して読む。アーカイブされていない子に `review:<owner>/<repo>#<番号>` のタグがあれば、その PR には子がいるので作らない。

子のいない PR ごとに、`mcp__claude-code-remote__create_session` で子を作る。

- `source_url`: `https://github.com/<owner>/<repo>`
- `title`: `PR #<番号> のレビュー: <日本語の一言>`。一言は PR のタイトルから作る。`watch-children` はこの形の title でレビューの子を見分ける
- `tags`: `["review:<owner>/<repo>#<番号>"]`
- `prompt`: `references/child-prompt.md` の `<owner>`・`<repo>`・`<番号>` を埋めたもの。ほかの `<…>` は子が動くときに埋めるので、そのまま渡す

作るのに失敗した PR は、作り直さずに理由と一緒に控える。次の見回りでもう一度作られる。

**完了条件**: 子の一覧を最後のページまで読み、手順1の依頼が全部、子がいた・子を作った・作れなかった、のどれかに入っている。

## 3. 子を見回る

Skill ツールで `watch-children` を呼び、その手順を最後までやる。答えを待っている子の通知と、終わった子のアーカイブはそちらに任せる。

- レビューの子は、ユーザーがレビューを送って頼み直されていなければアーカイブされる。後で頼み直されたら、手順2が新しい子を作る

**完了条件**: `watch-children` が手順4の報告を返している。

## 4. 報告する

次を書いて止まる。

- 見回ったリポジトリ（全部なら「全部」）
- 予定を作ったか書き換えたときだけ: 次の時刻（`next_run_at`）
- 自動生成のファイルだけなので外した PR: 初めて外したときだけ、番号
- 作った子: 1件1行で、title
- 作れなかった依頼: 1件1行で、PR の番号と理由
- このセッションで初めて呼ばれたときだけ: チームへの依頼は見ていないこと
- `watch-children` の報告
- 作った子も作れなかった依頼も無く、`watch-children` が「変わりなし」なら、見回ったリポジトリと「変わりなし」の1行
