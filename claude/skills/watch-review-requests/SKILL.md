---
name: watch-review-requests
description: 自分宛てのレビュー依頼を見回り、依頼ごとに review-pr を回す子のセッションを作り、終わった子を watch-children で片づける。「レビュー依頼を見て」で起動。
user-invocable: true
---

# watch-review-requests（レビュー依頼を見回る）

クラウドのセッションで使う。1回呼ぶと1回だけ見回って、報告して止まる。

- 定期的に回すなら、`~/.claude/skills/watch-children/references/hourly-trigger.md` の形で1時間ごとの予定を作る。prompt は「`watch-review-requests` スキルで1回見回って。リポジトリは `<owner>/<repo>`」（リポジトリを指定されなければ、「。リポジトリは…」を付けない）
  - 見つかった予定の prompt のリポジトリが今回頼まれたものと違えば、新しく作らず `mcp__claude-code-remote__update_trigger` で prompt のリポジトリを足す。その回も、足した後の予定のリポジトリ全部を見回る
  - リポジトリを指定されず、予定がもうあれば、予定は変えない。その回も予定の prompt のリポジトリを見回る（次の回からと範囲をそろえる）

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

- 見回るリポジトリ（引数か、上の予定の prompt のリポジトリ）が複数なら `repo:` を並べる。どちらにも無ければ `repo:` を外す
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

- 見回ったリポジトリ（全部なら「全部」）
- 作った子: 1件1行で、title
- 作れなかった依頼: 1件1行で、PR の番号と理由
- このセッションで初めて呼ばれたときだけ: チームへの依頼は見ていないこと
- `watch-children` の報告
- 作った子も作れなかった依頼も無く、`watch-children` が「変わりなし」なら、見回ったリポジトリと「変わりなし」の1行
