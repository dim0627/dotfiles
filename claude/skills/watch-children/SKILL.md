---
name: watch-children
description: 親のセッションが自分で作った子のセッションを見回る。答えを待っている子をプッシュ通知で知らせ、仕事の終わった子をアーカイブする。「子を見て」「終わった子を閉じて」で起動。定期的に回すなら `/loop 30m /watch-children`。
user-invocable: true
---

# watch-children（子のセッションを見回る）

親のセッション（ユーザーと会話して、作業ごとに子のセッションを作るセッション）で使う。1回呼ぶと1回だけ見回って、報告して止まる。

- 見るのは、このセッションが `create_session` で作った子だけ。セッションがアーカイブできるのは自分が作った子だけで、ユーザーがアプリから作ったセッションは子にならないため
- 子の中身（差分・スレッド）は読まない。読むのは子の一覧と、子が終わったかを決めるのに要る GitHub の状態だけ。親が長く生きても文脈が膨らまないようにするため
- 子の代わりに答えない。子が待っている問いは子の言葉で、ユーザーの答えではない
- クラウドのセッションでない（`mcp__claude-code-remote__list_sessions` が無い）なら、そう返して止まる

## 1. 子を読む

`mcp__claude-code-remote__list_sessions` を `children: true`・`limit: 100` で呼ぶ。`has_more` が true なら `after_id` に `last_id` を渡して続きを読む。アーカイブ済みの子は飛ばす。

## 2. 待っている子を知らせる

`post_turn_summary.status_category` が `need_input` か、`status_bucket` が `SESSION_STATUS_BUCKET_BLOCKED` の子が、ユーザーの答えを待っている子。

1. 知らせ済みの記録を読む。置き場は `~/.cache/watch-children/<自分の session id>.json`。中身は `{"<子の session id>": "<知らせたときの needs_action>"}` で、無ければ `{}`。自分の session id は `mcp__claude-code-remote__get_session` を引数なしで呼んで取る
2. まだ知らせていない子と、`needs_action` が知らせたときから変わった子だけを知らせる。同じ問いで何度も鳴らさないため
3. `PushNotification` を1本送る（遅延読み込みのツールなので、無ければ ToolSearch の `select:PushNotification` で読み込む）。本文は `<子の title>: <needs_action を一言に>` で、2件以上なら `待っている子 <n> 件: <title>, …`。200文字まで。ツールが無い・送れなかったときは、やり直さずに報告だけにする
4. 知らせた子を記録に書く。待っていない子の行は消す。次にまた待ったときに知らせ直すため

## 3. 終わった子をアーカイブする

アーカイブするのは、止まっていて（`status_bucket` が `SESSION_STATUS_BUCKET_COMPLETED` か `SESSION_STATUS_BUCKET_REVIEW_READY`）、仕事が終わった子。動いている子と待っている子は、次の見回りまで待つ。

仕事が終わったかは、子の自己申告ではなく GitHub の状態で決める。子の PR は、子の発言に出た PR の URL から拾う。

- `mcp__claude-code-remote__list_events` を子の session id と `kinds: ["assistant"]`・`limit: 100` で呼び、子の発言に出た `https://github.com/<owner>/<repo>/pull/<番号>` を全部拾う
    - 1回で読めるのは新しい側の100件で、`kinds` はその中から選ぶだけ。URL が1つも無く `has_more` が true なら、`before_id` に `first_id` を渡して古い側へ遡る。遡るのは5回まで

子の種類ごとに、終わりを決める。

- **レビューの子**（title が `PR #<番号> のレビュー:` で始まる。`review-pr` が付ける形）: 拾った URL のうち、その番号の PR を見る。自分が送ったレビュー（`PENDING` 以外）があり、`PENDING` の下書きが無く、`requested_reviewers` に自分がいなければ終わり。PR がマージか Close されていても終わり

    ```bash
    ME=$(gh api user --jq .login)
    gh api 'repos/<owner>/<repo>/pulls/<番号>' --jq '{state, merged, requested: [.requested_reviewers[].login]}'
    gh api 'repos/<owner>/<repo>/pulls/<番号>/reviews?per_page=100' --jq "[.[] | select(.user.login == \"$ME\") | .state]"
    ```

- **それ以外の子**: 拾った PR が全部マージか Close されていれば終わり。`implement-to-pr` は1つの作業で PR を2本以上出すことがあるため、全部を見る

    ```bash
    gh api 'repos/<owner>/<repo>/pulls/<番号>' --jq '{state, merged}'
    ```

- PR の URL を1つも拾えない子は、終わったか決められない。アーカイブせず、報告に「PR が見つからない子」として書く。PR を出さない仕事（調べ物など）の子は、ユーザーが閉じる

終わった子は `mcp__claude-code-remote__archive_session` でアーカイブする。間違えたら `mcp__claude-code-remote__unarchive_session` で戻せる。

## 4. 報告する

止まる前に、次を書く。子の title をそのまま使い、session id は書かない。

- 待っている子: 1件1行で、title と聞かれていること
- アーカイブした子: 1件1行で、title と終わった理由（「PR #123 がマージされた」「レビューを送った」）
- PR が見つからない子: 1件1行で、title だけ
- どれも無ければ「変わりなし」の1行
