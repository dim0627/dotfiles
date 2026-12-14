---
name: pr-to-merge
description: Open の自分の PR 1本を、マージまで進める。起動するたびに PR の今の状態を読み、CI・コンフリクト・返信していない指摘を片づけ、条件がそろえばマージする。誰かの番になったら止まって報告する。「この PR 進めて」「マージまで持っていって」で起動。PR を作るところ（`implement-to-pr`）は扱わない。
user-invocable: true
---

# pr-to-merge（PR をマージまで進める）

Open の自分の PR 1本を、マージまで進める。1回の起動で進められるところまで進め、誰かの番（ユーザー・レビュアー・CI）になったら止まって報告する。

- 入力: PR の番号か URL。draft なら止めて、`implement-to-pr` の関門2を先に通すよう報告する
- 出口: PR がマージされた状態。または、誰かの番で止まって報告した状態
- 起動するたびに、PR の状態を最初から読み直す。前の起動で覚えたことには頼らない（下の、自分の書き込みの id を照らす判定と、手順3の条件4で古いコミットへの Approve を数えるとユーザーが決めたことだけは例外）。同じ PR で何回起動しても、そのときの状態から続きをやるだけにする
- PR の購読（`subscribe_pr_activity`）の通知で起こされたら、通知を起きるきっかけとしてだけ使い、手順1から回す
    - 通知の種類で回すものを選ばない。PR が閉じられた・ほかの人が push した、のような想定していない通知を捨てて止まらないため
    - 手順1に入らずに何もせず終わるのは、次の2つだけ。ほかの通知（自分が出したレビュー依頼の通知も）は回り直してよく、同じ報告が重なるのは許す
        - CI の通知（`check_run`・`check_suite`）で、`head_sha` が `gh pr view <番号> --json headRefOid` で今引いた head と違う。push の前の head の CI が、止められて失敗になったものなど。人のレビューやコメントは、古い head に付いたものでも回す
        - 通知のコメントの数値の `id` が、この会話の中で自分の書き込み（返信・コメント）が返した数値の `id` と同じ。書き込みは `gh api ... --jq .id` で送って id を控える。送り主の login では見分けない。ユーザー本人やほかのセッションも同じ login で書くため

## 1. 状態を読む

```bash
gh pr view <番号> --json number,url,state,isDraft,mergeable,mergeStateStatus,headRefOid,headRefName,baseRefName,title,body
gh pr checks <番号>
python3 -I ~/.claude/skills/create-pr/scripts/pr-open-reviews.py <番号>
```

- `state` が MERGED か CLOSED なら、そう報告して終わる
- クラウドのセッションで動いているなら、セッションのタイトルを `PR #<番号> <日本語の一言>` に付け直す（例 `PR #123 招待の期限切れ`）。一言は PR のタイトルから作る。セッションの一覧で、何の作業か思い出せるようにするため
    - `mcp__claude-code-remote__get_session` を引数なしで呼んで自分の session id とタイトルを取り、`mcp__claude-code-remote__set_session_title` で付ける
    - タイトルがもうこの PR の番号でこの形なら付け直さない（別の番号の `PR #` なら付け直す）。ツールが無い環境（手元の CLI）と、1つのセッションでほかの作業も回しているとき（複数の PR を順に回す親など）は飛ばす
- 直すことになったら、その前に PR のブランチを手元で最新にする（`gh pr checkout <番号>` → `git pull`）

**完了条件**: CI・コンフリクト（`mergeable`・`mergeStateStatus`）・返信していない指摘・Approve・順番の縛り（手順3の条件5）の5つそれぞれについて、今の値が分かっている。

## 2. 片づける

上から順に、当てはまるものを1つ片づけてから手順1に戻る。push で CI とボットのレビューが走り直し、状態が変わるため。

1. CI が走っている → `gh pr checks <番号> --watch` で終わりまで待つ
2. CI が赤い → 失敗したジョブのログ（`gh run view <run id> --log-failed`）を読み、差分のせいか CI の不調かを切り分ける
    - 差分のせいなら、直して push する
    - CI の不調なら、`gh run view <run id> --json attempt` を見る。`attempt` が 1 なら失敗したジョブを流し直し（`gh run rerun <run id> --failed`）、2 以上なら流し直さずに報告して止まる。起動をまたいでも、流し直しを1回に抑えるため
3. コンフリクトがある、または `mergeStateStatus` が `BEHIND` → base のブランチを取り込み（merge。rebase と force push はしない）、解いて push する。どちらかの側の振る舞いを変えないと解けないなら、解かずに報告して止まる
4. 返信していない指摘がある → `address-review` の手順1〜7で、指摘を分類して直す
    - 手順7の「対応を実行するか」「コミット・プッシュするか」の確認はしない。このスキルの起動を、直して push することの承認とみなす
    - 直しが設計の変更を含む（外から見える振る舞いが変わる・2通り以上に直せて結果が変わる）ときは、直さずに報告して止まる。設計を決めるのはこのスキルの仕事ではない
    - 分類し終えたら、上の設計の変更に当たるものが1件でもあれば、返信せずにここで止まる。無ければ、直したものは push してから、直さないものはそのまま、`address-review` の手順8で返信する。push したなら、ボットのレビューを `create-pr` の手順8の「頼み直して待つ」で待つ。ここまで済ませてから手順1に戻る
    - 1回の起動で直して push するのは2回まで。3回目が要るなら、報告して止まる。ボットが直しのたびに新しい指摘を付けると、止まらずに回り続けるため
    - 手順8で人宛ての返信の下書きが出たら、手順1に戻らずに止まる

**完了条件**: 4つのどれにも当てはまらない。または、誰かの番になって止まる理由がある。

## 3. マージの判定

次の5つが全部そろったときだけ、マージに進む。1つでも欠けたら、欠けたものを報告して止まる。

1. CI のチェックが全部、`gh pr checks <番号> --json name,bucket` の `bucket` で `pass` か `skipping`
2. コンフリクトが無く、`mergeStateStatus` が `CLEAN` か `HAS_HOOKS`。`mergeable` が `UNKNOWN`（push の直後で GitHub が計算中）なら、30秒おいて1回だけ読み直す。`BLOCKED`・`UNSTABLE`・`DIRTY` なら、何が足りないか（必須のレビュー・チェック・コンフリクト）を報告して止まる
3. 人とボットの指摘の全部に、直したか直さない理由の返信が付いている。`pr-open-reviews.py <番号> --wait` が終了コード 0。終了コード 3（ボットのレビューが skipped）などほかの結果は、`create-pr` の手順8の読み方に従う
4. 最後のコミットに対する Approve があり、Changes requested が残っていない
    - `gh api --paginate repos/{owner}/{repo}/pulls/<番号>/reviews --jq '.[] | {user: .user.login, type: .user.type, state, commit_id, submitted_at}'` で読む
    - `type` が `Bot` のレビューは数えない。ボットの指摘は条件3で扱う
    - 人ごとに、state が `APPROVED`・`CHANGES_REQUESTED`・`DISMISSED` のうち最後のものを、その人の判定にする。`COMMENTED` は数えない（行への返信もこれになる）
    - Approve は、判定が `APPROVED` で、`commit_id` が `headRefOid` と同じものだけを数える。Approve の後に push した差分は、Approve した人が見ていないため
    - ただし、Approve の後のコミットが base の取り込みだけで、PR 自身の差分が変わっていないなら、その Approve も数える。`bash ~/.claude/skills/pr-to-merge/scripts/approval-still-covers.sh <baseRefName> <Approve の commit_id> <headRefOid>` が終了コード 0 なら変わっていない。1 なら数えない（確かめられなかったときも 1 になる）
    - 判定が `CHANGES_REQUESTED` の人が1人でもいたら、そろっていない
    - `APPROVED` が最後のコミットに届かず数えられないときは、誰がどのコミットに Approve したかと、その後に PR 自身の差分で何が変わったかを報告して、ユーザーに次の2つのどちらにするかを聞く。GitHub の画面では Approve 済みに見えるので、Approve の件数だけを書くと食い違って見えるため
        - 変わったものは `git log --no-merges -p <Approve の commit_id>..<headRefOid>` で読み、コミットごとに1行で書く（例: 「指摘の nit に応えたコメント2行だけ。動きは変わらない」）
        - 数える: ユーザーが、その変化は Approve し直してもらうまでもないと判断したら、その Approve を、そのとき見せた最後のコミットへのものとして数える。以後の `approval-still-covers.sh` には、Approve の commit_id の代わりにそのコミットを渡す。後でまた PR 自身の差分が変われば、もう一度聞く
        - 再レビューを頼む: `gh api repos/{owner}/{repo}/pulls/<番号>/requested_reviewers --jq '.users[].login'` にその人がもういれば、頼まずにレビュアーの番として止まる。いなければ `gh api -X POST repos/{owner}/{repo}/pulls/<番号>/requested_reviewers -f 'reviewers[]=<login>'` で依頼し、レビュアーの番として止まる。依頼すると相手に通知が飛ぶので、このほうを選ぶ返事を GO とする
5. 順番の縛りが無い。PR 本文のデプロイ順や「〜の後にマージ」に書かれたほかの PR・リリース・設定の変更が、もう済んでいる

そろったら、5つの結果を並べて見せ、ユーザーの GO を待ってからマージする。マージの方法（squash など）はリポジトリの決まり（AGENTS.md・CLAUDE.md）に従い、決まりが無ければ聞く。`gh pr merge` が失敗したら、出たエラーを添えて報告して止まる。

## 4. 報告

止まったとき・マージしたときに、次を書く:

- やったこと（直した・返信した・流し直した件数と、push した SHA）
- 今だれの番か（ユーザー・レビュアー・CI）と、その理由
- ユーザーにやってほしいこと（承認を待つ返信の下書き・マージの GO など）。下書きはそのまま貼れる形で添える
