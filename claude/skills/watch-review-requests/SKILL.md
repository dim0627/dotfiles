---
name: watch-review-requests
description: 自分宛てのレビュー依頼を見回り、依頼ごとに review-pr を回す子のセッションを作り、終わった子を watch-children で片づける。「レビュー依頼を見て」で起動。
user-invocable: true
---

# watch-review-requests（レビュー依頼を見回る）

クラウドのセッションで使う。1回呼ぶと1回だけ見回って、報告して止まる。

- 定期的に回すなら、`mcp__claude-code-remote__create_trigger` でこのセッションに向けた1時間ごとの予定を作る（`cron_expression: "0 * * * *"`、`persistent_session_id` と `create_new_session_on_fire` は渡さない）。prompt は「`watch-review-requests` スキルで1回見回って。リポジトリは `<owner>/<repo>`」（リポジトリを指定されなければ、「。リポジトリは…」を付けない）
  - 作る前に `mcp__claude-code-remote__list_triggers` を全ページ引き、このセッションの予定があれば作らない。このセッションの予定は、`persistent_session_id` が自分の id（`mcp__claude-code-remote__get_session` を引数なしで引く）で、`enabled` が true、prompt に `watch-review-requests` を含むもの。二重に作ると1時間に2回見回る
  - 見つかった予定の prompt のリポジトリが今回頼まれたものと違えば、新しく作らず `mcp__claude-code-remote__update_trigger` で prompt のリポジトリを足す
  - 予定が無い・止まっていると分かったら（「次はいつ？」と聞かれて引いたときも）、聞かずに作り直し、次の時刻（`next_run_at`）と一緒に報告する。予定が無いと、待っている子に誰も気づかない
  - `/loop` は使わない。前に `/loop` で回していたセッションは、`CronList` に残っている見回りを `CronDelete` で止めてから予定を作る（残すと両方が見回る）。クラウドの親のセッションで、`/loop` の予定が知らないうちに消えていた（コンテナの作り直しで消えると見ている）。`create_trigger` の予定はサーバーにある
  - 間隔の下限は1時間（それより短い cron は断られる）。もっと短く頼まれても、聞かずに1時間で作り、そう報告する

- 引数: 見るリポジトリ（`<owner>/<repo>`）。複数ならスペースで区切る。無ければ、自分が見られる全部のリポジトリから探す
- このセッションは子を作って片づけるだけで、PR の中身は読まない。レビューは子が `review-pr` で回し、ユーザーは子と話して送るかを答える
- クラウドのセッションでない（`mcp__claude-code-remote__create_session` が無い）なら、そう返して止まる

## 1. 依頼を探す

`ME` を取る行と同じ1回の Bash で探す（シェルの変数は Bash の呼び出しをまたいで残らない）。`ME` が空なら止めて報告する。

```bash
ME=$(gh api user --jq .login) && [ -n "$ME" ] && \
for p in 1 2 3; do gh api -X GET search/issues -f q="is:pr is:open draft:false archived:false user-review-requested:$ME repo:<owner>/<repo>" \
  -f sort=updated -f order=desc -f per_page=100 -f page=$p \
  --jq '.items[] | {number, title, author: .user.login, repo: (.repository_url | sub(".*/repos/"; ""))}'; done
```

- リポジトリが複数なら `repo:` を並べる。引数が無ければ `repo:` を外す
- `user-review-requested:` に当たるのは、自分が個人として頼まれた PR だけ。チームへの依頼は見ない。チームへの依頼はレビューを送った後も残ることがあり、`watch-children` がアーカイブするたびに子を作り直しうるため

**完了条件**: 3ページ分のコマンドが終わり、依頼ごとの番号・リポジトリ・作者が手元にある。

## 2. 子がいない依頼に子を作る

`mcp__claude-code-remote__list_sessions` を `children: true`・`limit: 100` で呼び、`has_more` が false になるまで `after_id` に `last_id` を渡して読む。アーカイブされていない子に `review:<owner>/<repo>#<番号>` のタグがあれば、その PR には子がいるので作らない。

子のいない PR ごとに、`mcp__claude-code-remote__create_session` で子を作る。

- `source_url`: `https://github.com/<owner>/<repo>`
- `title`: `review-pr` の手順1で付け直す形（`PR #<番号> のレビュー: <日本語の一言>`）。`watch-children` はこの形の title でレビューの子を見分ける
- `tags`: `["review:<owner>/<repo>#<番号>"]`
- `prompt`: `references/child-prompt.md` の `<…>` を埋めたもの
    - dotfiles の clone 元: `git -C "$(readlink -f ~/.claude/skills/watch-review-requests)" remote get-url origin`。空なら子を作らずに止めて報告する
    - レビューに使う決まり: このセッションのリポジトリの決まり（`CLAUDE.md`・`AGENTS.md`）から、中身を読んで「判定に渡すもの」「コメントの言語」「送るときの本文」の3つの見出しに分けて貼る。子のセッションには、このセッションのリポジトリも決まりも無いため。決まりが別のファイル（その節）を読めと指していれば、そのファイルを読んで中身を貼る。子は「コメントの言語」だけを盲検の仕上げのサブエージェントに渡すので、そこに作者の情報を混ぜない。決まりがリポジトリや作者で中身を変えるなら、手順1の `repo` と `author` で PR ごとに選ぶ。何も無ければ「なし」

作るのに失敗した PR は、作り直さずに理由と一緒に控える。次の見回りでもう一度作られる。

**完了条件**: 子の一覧を最後のページまで読み、手順1の依頼が全部、子がいた・子を作った・作れなかった、のどれかに入っている。

## 3. 子を見回る

Skill ツールで `watch-children` を呼び、その手順を最後までやる。答えを待っている子の通知と、終わった子のアーカイブはそちらに任せる。

- レビューの子は、ユーザーがレビューを送って頼み直されていなければアーカイブされる。後で頼み直されたら、手順2が新しい子を作る

**完了条件**: `watch-children` が手順4の報告を返している。

## 4. 報告する

次を書いて止まる。

- 作った子: 1件1行で、title
- 作れなかった依頼: 1件1行で、PR の番号と理由
- このセッションで初めて呼ばれたときだけ: チームへの依頼は見ていないこと
- `watch-children` の報告
- 作った子も作れなかった依頼も無く、`watch-children` が「変わりなし」なら「変わりなし」の1行
