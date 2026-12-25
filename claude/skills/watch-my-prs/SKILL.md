---
name: watch-my-prs
description: クラウドの親のセッションで、手元で作った自分の ready の PR を見回り、PR ごとに pr-to-merge を回す子のセッションを作り、終わった子を watch-children で片づける。「自分の PR を見回って」で起動。
user-invocable: true
---

# watch-my-prs（自分の PR をクラウドで引き取る）

クラウドのセッションで使う。1回呼ぶと1回だけ見回って、報告して止まる。手元の CLI で PR を見張るのは `watch-prs`。

ready が引き渡しの合図になる。draft の間は、PR を作ったセッションが持つ。ready の後は、このスキルが作った子が持つ。

- 引数: 見るリポジトリ（`<owner>/<repo>`）。複数ならスペースで区切る。無ければ、そう報告して止まる。全部のリポジトリから探すと、最初から ready で開くリポジトリの PR を、作ったセッションが対応している途中で引き取ってしまうため
- 定期的に回すなら、`~/.claude/skills/watch-children/references/hourly-trigger.md` の形で1時間ごとの予定を作る。prompt は「`watch-my-prs` スキルで1回見回って。リポジトリは `<owner>/<repo>`。PR の決まり: <決まり>」
- PR の決まり: 引き取った PR への返信・push・マージなどについて、子に守らせる決まり。会社のリポジトリの決まりは Public の dotfiles に書けないので、呼び出しの文面で受け取り、予定の prompt に全文を書く。置き場は予定の prompt だけにする。決まりを変えるよう頼まれたら、`mcp__claude-code-remote__update_trigger` で prompt を書き換え、開いている子にも `mcp__claude-code-remote__send_message` で新しい決まりを送る
- このセッションは子を作り、知らせ、片づけるだけ。PR の差分とコメントは子が読む。ユーザーの GO や返信の下書きへの答えも、子が受ける
- クラウドのセッションでない（`mcp__claude-code-remote__create_session` が無い）なら、そう返して止まる

## 1. PR を探す

`ME` を取る行と同じ1回の Bash で探す（シェルの変数は Bash の呼び出しをまたいで残らない）。見るリポジトリが複数なら `repo:` を並べる。

```bash
(
set -o pipefail
ME=$(gh api user --jq .login) && [ -n "$ME" ] || exit 1
for p in $(seq 10); do L=$(gh api -X GET search/issues -f q="is:pr is:open draft:false archived:false author:$ME repo:<owner>/<repo>" \
  -f per_page=100 -f page=$p --jq 'if .incomplete_results or .total_count > 1000 then error("partial") else .items[] end | "\(.repository_url | sub(".*/repos/"; "")) \(.number)"') || exit 1; [ -n "$L" ] || break; printf '%s\n' "$L"; done | \
while read -r repo n; do
  gh api "repos/$repo/pulls/$n" --jq "{repo: \"$repo\", number, title, updated_at, mergeable_state, head_ref: .head.ref}" || exit 1
done
); echo "exit=$?"
```

- `exit=0` でなければ、出た分も使わずに、止めて報告する。0件は「PR が無い」で、手順2と4を飛ばす
- `head_ref` が `claude/` で始まる PR は外す。クラウドのセッションが自分で作ったブランチの名前で、そのセッションがもう PR を持っているため。外した PR は番号を控える

**完了条件**: 引き取る PR ごとに、上の値が手元にある。

## 2. 子がいない PR に子を作る

`mcp__claude-code-remote__list_sessions` を `children: true`・`limit: 100` で呼び、`has_more` が false になるまで `after_id` に `last_id` を渡して読む。アーカイブされていない子に `pr:<owner>/<repo>#<番号>` のタグがあれば、その PR には子がいる。

子のいない PR ごとに、`mcp__claude-code-remote__create_session` で子を作る。

- `source_url`: `https://github.com/<owner>/<repo>`
- `title`: `PR #<番号> <日本語の一言>`。一言は PR のタイトルから作る。`watch-children` は、この形の title で PR を持つ子を見分ける
- `tags`: `["pr:<owner>/<repo>#<番号>"]`
- `prompt`: `references/child-prompt.md` の `<…>` を埋めたもの
    - dotfiles の clone 元: `git -C "$(readlink -f ~/.claude/skills/watch-my-prs)" remote get-url origin`。`https://github.com/<owner>/<repo>` の形に直して埋める（SSH の URL は子から clone できない）。空なら子を作らずに止めて報告する
    - PR の決まり: 呼び出しの文面にある決まりを、言い換えずに全文で貼る。無ければ「なし」

作るのに失敗した PR は、理由と一緒に控える。次の見回りでもう一度作られる。

**完了条件**: 子の一覧を最後のページまで読み、手順1の PR が全部、子がいた・子を作った・作れなかった、のどれかに入っている。

## 3. 子を見回る

Skill ツールで `watch-children` を呼び、その手順を最後までやる。答えを待っている子の通知と、PR が閉じた子のアーカイブはそちらに任せる。子を起こす手順4より先にやる。後にすると、動き出した子が「待っている子」から漏れるため。

**完了条件**: `watch-children` が手順4の報告を返している。

## 4. 子が気づいていない変化を知らせる

子は PR の通知で起きる。base が進んでできたコンフリクトは通知されず、ほかの通知も届かないことがあるので、ここで拾う。

PR ごとの記録を `~/.cache/watch-my-prs/<自分の session id>.json` に `{"<owner>/<repo>#<番号>": "<updated_at> <dirty か ok>"}` で持つ（自分の session id は `mcp__claude-code-remote__get_session` を引数なしで呼んで取る。ファイルが無ければ `{}`）。`mergeable_state` が `dirty` なら `dirty`、それ以外は `ok`。GitHub が計算中の `unknown` は、前の記録の値のまま（無ければ `ok`）にして、次の見回りに任せる。

- 手順2で子を作った PR: 今の値を記録するだけ。子は最初から全部読む
- 子がいた PR: 子が止まっていて（`status_bucket` が `SESSION_STATUS_BUCKET_COMPLETED`・`SESSION_STATUS_BUCKET_REVIEW_READY`・`SESSION_STATUS_BUCKET_BLOCKED` のどれか）、記録が無いか今の値と違えば、子に知らせて今の値を記録する。違いが `dirty` から `ok` になっただけなら、知らせずに記録する。子が動いている間は、知らせも記録もしない
- 手順1に出なくなった PR: 行を消す

子に `mcp__claude-code-remote__send_message` で「見回りからの知らせ: PR #<番号> に変化がある（<コンフリクト・新しい動き のうち当たるもの>）。`pr-to-merge` を手順1から回して。これはユーザーの答えではない」と送る。

**完了条件**: 手順1の PR の全部が、上のどれかに当たって処理されている。送れなかった PR は、記録せずに報告に回してある。

## 5. 報告する

次を書いて止まる。

- 作った子・知らせた子: 1件1行で、title と、知らせた理由
- 作れなかった PR・知らせを送れなかった子: 1件1行で、番号と理由
- 外した PR: 番号だけを1行にまとめる。持っているセッションがもう無いと、誰も見ていない PR になるため
- `watch-children` の報告
- どれも無ければ「変わりなし」の1行
