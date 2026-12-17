# クラウドのセッションでの gh の打ち方

クラウドのセッションは `gh api` の REST だけを通し、`gh pr`・`gh run`・`gh label`・`gh repo`・`gh api graphql` を断る。スキルに書かれたそれらのコマンドは、下の形に置き換えて打つ。`ccr/` で始まる道はクラウドの中継だけにあり、手元（Mac）では 404 になる。手元では、その行の括弧に書いた形を使う。ほかの行は手元でも動く。

`O/R` は owner/repo、`N` は PR の番号。

## PR

- PR を読む（`gh pr view`）: `gh api repos/O/R/pulls/N --jq '{state, merged, draft, mergeable, mergeable_state, head_sha: .head.sha, head_ref: .head.ref, base_ref: .base.ref, title, url: .html_url}'`
  - `state` は `open` か `closed`。マージ済みは `merged` が true
  - `mergeable_state` は小文字（`clean`・`behind`・`blocked`・`dirty`・`unstable`・`has_hooks`・`unknown`）。`mergeable` が null なら GitHub が計算中
- 今のブランチの PR を引く: `gh api "repos/O/R/pulls?head=O:<branch>&state=all" --jq '.[0].number'`（`head=` の `O` は owner だけ）
  - ブランチ名が空（ブランチに乗っていない）なら打たない。`head=O:` は絞り込みが無視され、ほかの PR が返る
  - 何も出なければ、そのブランチの PR は無い
- PR のコミット（`gh pr view --json commits`）: `gh api "repos/O/R/pulls/N/commits?per_page=100&page=<p>" --jq '.[] | {sha: .sha[0:9], subject: (.commit.message | split("\n")[0])}'`。250件までしか返らない
- PR のファイル（`gh pr view --json files`）: `gh api "repos/O/R/pulls/N/files?per_page=100&page=<p>" --jq '.[] | {filename, status, additions, deletions}'`
- PR の差分（`gh pr diff`）: `gh api repos/O/R/pulls/N -H 'Accept: application/vnd.github.diff'`。大きすぎて断られたら、`git fetch` してから `git diff origin/<base>...origin/<head>`
- issue を読む（`gh issue view`）: `gh api repos/O/R/issues/N --jq '{title, state, body}'`
- PR を作る（`gh pr create`）: 本文をファイルに書いてから `gh api -X POST repos/O/R/pulls -f title='<タイトル>' -f head=<branch> -f base=<base> -F body=@<ファイル>`。draft にするときだけ `-F draft=true` を足す
  - `-F body=@<ファイル>` はファイルの中身を送る
- 本文を書き換える（`gh pr edit --body`）: `gh api -X PATCH repos/O/R/pulls/N -F body=@<ファイル>`。先に今の本文を `--jq .body` で取ってから書き換える
- ready にする（`gh pr ready`）: `gh api -X POST repos/O/R/pulls/N/ccr/ready_for_review`（手元は `gh pr ready N`）
  - 手元で返信していないスレッドを止めるフックは `gh pr ready` だけを見るので、この道では働かない。打つ前に `pr-open-reviews.py` が終了コード 0 なのを確かめる
- マージする（`gh pr merge`）: `gh api -X PUT repos/O/R/pulls/N/merge -f merge_method=squash -f sha=<head_sha>`。`sha` を付けると、読んだ後に push があったときは断られる
  - 自動マージ（`ccr/auto_merge`）は、PR がもうマージできる状態だと 422（`clean status`）で断られる。条件がそろってから直接マージする

## ラベル・owner

- ラベルを付ける（`gh pr edit --add-label`）: `gh api -X POST repos/O/R/issues/N/labels -f 'labels[]=<ラベル>'`
- ラベルがあるか（`gh label list --search`）: `gh api repos/O/R/labels/<ラベル> --jq .name` の終了コードが 0 ならある。無いと 1 で、404 の JSON が出力に混ざる
- ラベルを作る（`gh label create`）: `gh api -X POST repos/O/R/labels -f name=<ラベル> -f color=FBCA04 -f description='<説明>'`
- リポジトリの owner（`gh repo view --json owner`）: `gh api repos/O/R --jq .owner.login`

## CI

- CI を読む（`gh pr checks`）: check-run の `gh api "repos/O/R/commits/<head_sha>/check-runs?per_page=100" --jq '.check_runs[] | {app: .app.slug, name, status, conclusion, started_at, details_url}'` と、commit status の `gh api repos/O/R/commits/<head_sha>/status --jq '.statuses[] | {context, state}'`
  - check-run は App と名前の組ごとに、`started_at` が最後のものを今の結果にする。名前だけでまとめると、別の App の失敗が隠れる
  - commit status は、この道が文脈ごとの最新だけを返す
  - 両方とも0件なら、`gh api repos/O/R/actions/workflows --jq .total_count` を見る
    - 0 なら、この PR に CI は無い。先に進む
    - 1 以上なら、CI がまだ登録されていないかもしれない。`send_later` で10分後に自分を起こしてターンを終え、起きてもまだ0件なら、CI が走らない理由（paths の絞り込み・Actions の遅れ）を確かめられないので、報告して止まる
- CI を待つ（`gh pr checks --watch`）: 待つコマンドは無い。PR を購読（`subscribe_pr_activity`）してから、CI をもう一度だけ読む。まだ走っていればターンを終え、CI の通知で起こされたら読み直す
  - 購読の前に CI が終わっていると、通知は来ない。読み直すのはそのため
  - 走っているのが commit status だけなら、通知が来るかは確かめていない。`send_later` で10分後に自分を起こしてからターンを終える
- 失敗したジョブのログ（`gh run view --log-failed`）: check-run の `details_url` の `/actions/runs/<run_id>/job/<job_id>` から id を取り、`gh api repos/O/R/actions/jobs/<job_id>/logs`
- 流し直した回数（`gh run view --json attempt`）: `gh api repos/O/R/actions/runs/<run_id> --jq .run_attempt`
- 失敗したジョブを流し直す（`gh run rerun --failed`）: `gh api -X POST repos/O/R/actions/runs/<run_id>/rerun-failed-jobs`

## コメント・レビュー

- 一覧（コメント・レビュー・check-run）は、`per_page=100&page=<p>` で1ページずつ読み、100件未満のページで止める。`--paginate` は1ページ目で止まることがある
- PR 全体のコメント（`gh pr view --json comments`）: `gh api "repos/O/R/issues/N/comments?per_page=100&page=<p>"`
- レビュー: `gh api "repos/O/R/pulls/N/reviews?per_page=100&page=<p>"`。古い順に返り、行への返信も1件ずつ `COMMENTED` のレビューとして入る
- 行へのコメントのスレッドと resolve の状態: `gh api repos/O/R/pulls/N/ccr/review_threads`。1件が `{resolved, outdated, path, line, comment_ids}` で、`comment_ids` の先頭がスレッドを開いたコメント
  - 手元は GraphQL の `reviewThreads(first: 100) { nodes { id isResolved path line comments(first:1) { nodes { databaseId } } } }`。`databaseId` が `comment_ids` の先頭に当たる
- レビューを頼み直す（`gh pr edit --add-reviewer`）: 相手が一度も頼まれていないか、その人への最後の頼みの後にその人のレビューがあるときだけ頼む。レビューを送ると `requested_reviewers` から外れるので、そこにいないことだけで頼むと、相手が読む前に同じ人へ何度も頼むことになる
  - 見方: `gh api "repos/O/R/issues/N/timeline?per_page=100&page=<p>" --jq '.[] | select((.event == "review_requested" and .requested_reviewer.login == "<login>") or (.event == "reviewed" and .user.login == "<login>")) | .event'` を全ページ読む。timeline は古い順なので、全ページを通した最後の行が `review_requested` なら頼まない。`reviewed` か、出力が無ければ頼む
  - 頼む: `gh api -X POST repos/O/R/pulls/N/requested_reviewers -f 'reviewers[]=<login>'`
- スレッドを resolve する: `gh api -X POST repos/O/R/pulls/N/ccr/comments/<スレッドの先頭の comment_id>/resolve`。1回で1スレッド
  - 手元は GraphQL の `mutation { resolveReviewThread(input: {threadId: "<reviewThreads の id>"}) { thread { isResolved } } }`
