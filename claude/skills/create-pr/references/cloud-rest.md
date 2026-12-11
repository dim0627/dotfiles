# クラウドのセッションでの gh の打ち方

クラウドのセッションは `gh api` の REST だけを通し、`gh pr`・`gh run`・`gh api graphql` を断る。スキルに書かれたそれらのコマンドは、下の形に置き換えて打つ。手元（Mac）でもこの形で動く。

`O/R` は owner/repo、`N` は PR の番号。

- PR を読む（`gh pr view`）: `gh api repos/O/R/pulls/N --jq '{state, merged, draft, mergeable, mergeable_state, head_sha: .head.sha, head_ref: .head.ref, base_ref: .base.ref, title, url: .html_url}'`
  - `state` は `open` か `closed`。マージ済みは `merged` が true
  - `mergeable_state` は小文字（`clean`・`behind`・`blocked`・`dirty`・`unstable`・`has_hooks`・`unknown`）
- ブランチから PR を引く: `gh api "repos/O/R/pulls?head=O:<branch>&state=all" --jq '.[0].number'`（`O` は owner だけ）
- PR を作る（`gh pr create`）: 本文をファイルに書いてから `gh api -X POST repos/O/R/pulls -f title='<タイトル>' -f head=<branch> -f base=<base> -F draft=true -F body=@<ファイル>`
  - `-F body=@<ファイル>` はファイルの中身を送る。`-f body=...` に HEREDOC を渡すと改行や引用符が崩れることがある
- 本文を書き換える（`gh pr edit --body`）: `gh api -X PATCH repos/O/R/pulls/N -F body=@<ファイル>`。先に今の本文を `--jq .body` で取ってから書き換える
- ラベルを付ける（`gh pr edit --add-label`）: `gh api -X POST repos/O/R/issues/N/labels -f 'labels[]=<ラベル>'`
- ready にする（`gh pr ready`）: `gh api -X POST repos/O/R/pulls/N/ccr/ready_for_review`（クラウドの中継だけにある道で、メソッドは未確認。断られたら `-X PUT` で打つ。手元は `gh pr ready N`）
- CI を読む（`gh pr checks`）: `gh api "repos/O/R/commits/<head_sha>/check-runs?per_page=100" --jq '.check_runs[] | {name, status, conclusion, details_url}'` と、commit status の `gh api repos/O/R/commits/<head_sha>/status --jq '.statuses[] | {context, state}'`
  - 同じ名前のチェックが複数あれば、`started_at` が最後のものを今の結果にする
- CI を待つ（`gh pr checks --watch`）: 待つコマンドは無い。PR を購読（`subscribe_pr_activity`）してターンを終え、CI の通知で起こされたら読み直す
- 失敗したジョブのログ（`gh run view --log-failed`）: check-run の `details_url` の `/actions/runs/<run_id>/job/<job_id>` から id を取り、`gh api repos/O/R/actions/jobs/<job_id>/logs`
- 流し直した回数（`gh run view --json attempt`）: `gh api repos/O/R/actions/runs/<run_id> --jq .run_attempt`
- 失敗したジョブを流し直す（`gh run rerun --failed`）: `gh api -X POST repos/O/R/actions/runs/<run_id>/rerun-failed-jobs`
- PR 全体のコメント（`gh pr view --json comments`）: `gh api "repos/O/R/issues/N/comments?per_page=100&page=<p>"`
- 行へのコメントのスレッドと resolve の状態（GraphQL の `reviewThreads`）: `gh api repos/O/R/pulls/N/ccr/review_threads`。1件が `{resolved, outdated, path, line, comment_ids}` で、`comment_ids` の先頭がスレッドを開いたコメント
- スレッドを resolve する（GraphQL の `resolveReviewThread`）: `gh api -X POST repos/O/R/pulls/N/ccr/comments/<comment_id>/resolve`。1回で1スレッド
- マージする（`gh pr merge`）: `gh api -X PUT repos/O/R/pulls/N/merge -f merge_method=squash -f sha=<head_sha>`。`sha` を付けると、読んだ後に push があったときは断られる
- 一覧は `--paginate` が1ページ目で止まることがあるので、`per_page=100&page=<p>` で1ページずつ読み、100件未満のページで止める
