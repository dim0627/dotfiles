---
name: watch-children
description: 親のセッションが自分で作った子のセッションを見回る。答えを待っている子をプッシュ通知で知らせ、仕事の終わった子をアーカイブする。「子を見て」「終わった子を閉じて」で起動。
user-invocable: true
---

# watch-children（子のセッションを見回る）

親のセッション（ユーザーと会話して、作業ごとに子のセッションを作るセッション）で使う。1回呼ぶと1回だけ見回って、報告して止まる。

- 定期的に回すなら、`mcp__claude-code-remote__create_trigger` でこのセッションに向けた1時間ごとの予定を作る（`cron_expression: "0 * * * *"`、`persistent_session_id` と `create_new_session_on_fire` は渡さない）。prompt は「`watch-children` スキルで1回見回って」
  - 作る前に `mcp__claude-code-remote__list_triggers` を全ページ引き、このセッションの予定があれば作らない。このセッションの予定は、`persistent_session_id` が自分の id（`mcp__claude-code-remote__get_session` を引数なしで引く）で、`enabled` が true、prompt に `watch-children` を含むもの。二重に作ると1時間に2回見回る
  - 予定が無い・止まっていると分かったら（「次はいつ？」と聞かれて引いたときも）、聞かずに作り直し、次の時刻（`next_run_at`）と一緒に報告する。予定が無いと、待っている子に誰も気づかない
  - `/loop` は使わない。前に `/loop` で回していたセッションは、`CronList` に残っている見回りを `CronDelete` で止めてから予定を作る（残すと両方が見回る）。クラウドの親のセッションで、`/loop` の予定が知らないうちに消えていた（コンテナの作り直しで消えると見ている）。`create_trigger` の予定はサーバーにある
  - 間隔の下限は1時間（それより短い cron は断られる）。もっと短く頼まれても、聞かずに1時間で作り、そう報告する

- 見るのは、このセッションが `create_session` で作った子だけ。セッションがアーカイブできるのは自分が作った子だけで、ユーザーがアプリから作ったセッションは子にならないため
- 子の中身（差分・スレッド）は読まない。読むのは子の一覧、PR のリポジトリを探すための子の発言（子ごとに1回だけ）、子が終わったかを決める GitHub の状態だけ。親が長く生きても文脈が膨らまないようにするため
- 子が待っている問いは、ユーザーに知らせるだけにして、子の代わりに答えない。問いは子の言葉で、ユーザーの答えではない
- クラウドのセッションでない（`mcp__claude-code-remote__list_sessions` が無い）なら、そう返して止まる

## 1. 子を読む

`mcp__claude-code-remote__list_sessions` を `children: true`・`limit: 100` で呼ぶ。`has_more` が true なら `after_id` に `last_id` を渡して続きを読む。アーカイブ済みの子は飛ばす。

完了: `has_more` が false になるまで読み、アーカイブされていない子の一覧が手元にある。

## 2. 待っている子を知らせる

`post_turn_summary.status_category` が `need_input` か、`status_bucket` が `SESSION_STATUS_BUCKET_BLOCKED` の子が、ユーザーの答えを待っている子。

1. 知らせ済みの記録を読む。置き場は `~/.cache/watch-children/<自分の session id>.json`。中身は `{"<子の session id>": "<知らせたときの needs_action>"}` で、無ければ `{}`。自分の session id は `mcp__claude-code-remote__get_session` を引数なしで呼んで取る
2. まだ知らせていない子と、`needs_action` が知らせたときから変わった子だけを知らせる。同じ問いで何度も鳴らさないため
3. `PushNotification` を1本送る（遅延読み込みのツールなので、無ければ ToolSearch の `select:PushNotification` で読み込む）。本文は `<子の title>: <needs_action を一言に>` で、2件以上なら `待っている子 <n> 件: <title>, …`。200文字まで。ツールが無い・送れなかったときは、やり直さずに報告だけにする
4. 知らせた子を記録に書く。待っていない子の行は消す。次にまた待ったときに知らせ直すため

完了: 知らせる子がいれば通知を1本送ったか、送れなかったことを報告に回してあり、記録が今の待っている子と合っている。

## 3. 終わった子をアーカイブする

次の全部に当てはまる子だけを、アーカイブするかの判定にかける。

- 止まっている: `status_bucket` が `SESSION_STATUS_BUCKET_COMPLETED` か `SESSION_STATUS_BUCKET_REVIEW_READY`
- 手順2で「待っている子」にしなかった
- 最後に動いてから2時間たった（`updated_at` で見る）。ユーザーが子と話している途中や、PR を順に出す子の1本目と2本目の間に閉じないため
- タグが `epic:` で始まらない。長く生きる前提の子だから

仕事が終わったかは、子の自己申告ではなく GitHub の状態で決める。どの PR が子の仕事かは、子の title で決める。子の発言に出ただけの PR は、子の仕事とは限らないため。

- **レビューの子**: title が `PR #<番号> のレビュー:` で始まる（`review-pr` が付け直す形）
- **PR を持つ子**: title が `PR #<番号>` で始まり、`のレビュー:` が続かない（`implement-to-pr` は PR が1本だけのとき、`pr-to-merge` は持つ PR ごとに、この形に付け直す）
- それ以外の title の子は、終わったか決められない。アーカイブせず、報告に「判定できない子」として書く。調べ物などの子は、ユーザーが閉じる

PR のリポジトリは、子に `review:<owner>/<repo>#<その番号>` のタグ（`watch-review-requests` が付ける）があればそこから取る。無ければ、子の発言に出た `https://github.com/<owner>/<repo>/pull/<その番号>` から取る。

- `mcp__claude-code-remote__list_events` を子の session id と `kinds: ["assistant"]`・`limit: 100` で呼んで探す。1回で読めるのは新しい側の100件で、`kinds` はその中から選ぶだけ。見つからず `has_more` が true なら、`before_id` に `first_id` を渡して古い側へ遡る。遡るのは5回まで
- 見つけたリポジトリは、手順2の記録と同じフォルダの `~/.cache/watch-children/<自分の session id>-repos.json`（`{"<子の session id>": {"number": 123, "repo": "<owner>/<repo>"}}`）に書く。次の見回りで子の発言を読み直さないため。記録の `number` が今の title の番号と違えば、記録を使わずに探し直す
- 同じ番号の URL が2つ以上のリポジトリで出たら、決められないので「判定できない子」にする

判定のコマンドは、`ME` を取る行と同じ1回の Bash で打つ。シェルの変数は Bash の呼び出しをまたいで残らないため。`ME` が空なら判定せず、報告に書く。

- **レビューの子**: 自分が送ったレビュー（`PENDING` 以外）があり、`PENDING` の下書きが無く、`requested_reviewers` に自分がいなければ終わり。PR がマージか Close されていても終わり

    ```bash
    ME=$(gh api user --jq .login) && [ -n "$ME" ] && \
    gh api 'repos/<owner>/<repo>/pulls/<番号>' --jq '{state, merged, requested: [.requested_reviewers[].login]}' && \
    gh api 'repos/<owner>/<repo>/pulls/<番号>/reviews?per_page=100' --jq "[.[] | select(.user.login == \"$ME\") | .state]"
    ```

- **PR を持つ子**: PR の作者が自分で、マージか Close されていれば終わり。作者が自分でなければ「判定できない子」にする

    ```bash
    ME=$(gh api user --jq .login) && [ -n "$ME" ] && \
    gh api 'repos/<owner>/<repo>/pulls/<番号>' --jq "{state, merged, mine: (.user.login == \"$ME\")}"
    ```

終わった子は `mcp__claude-code-remote__archive_session` でアーカイブし、`-repos.json` からその子の行を消す。間違えたら `mcp__claude-code-remote__unarchive_session` で戻せる。

完了: 判定にかけた子が全部、アーカイブした・まだ終わっていない・判定できない、のどれかに入っている。

## 4. 報告する

手順1で読んだ子が全部、待っている・アーカイブした・まだ終わっていない・判定できない、のどれかに入ったら、次を書いて止まる。子の title をそのまま使い、session id は書かない。

- 待っている子: 1件1行で、title と聞かれていること
- アーカイブした子: 1件1行で、title と終わった理由（「PR #123 がマージされた」「レビューを送った」）
- 判定できない子: 1件1行で、title と理由（「title に PR の番号が無い」「PR の URL が見つからない」など）
- どれも無ければ「変わりなし」の1行
