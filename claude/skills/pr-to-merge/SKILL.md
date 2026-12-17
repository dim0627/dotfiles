---
name: pr-to-merge
description: Open の自分の PR 1本を、マージまで進める。CI・コンフリクト・返信していない指摘を片づけ、条件がそろえばマージし、誰かの番になったら止まる。「この PR 進めて」「マージまで持っていって」で起動。PR を作るところ（`implement-to-pr`）は扱わない。
user-invocable: true
---

# pr-to-merge（PR をマージまで進める）

Open の自分の PR 1本を、マージまで進める。1回の起動で進められるところまで進め、誰かの番（ユーザー・レビュアー・CI）になったら止まって報告する。

- 入力: PR の番号か URL。作者（`user.login`）が `gh api user --jq .login` と違えば止めて、人の PR は `review-pr` で扱うと報告する。draft なら止めて、`implement-to-pr` の関門2を先に通すよう報告する
- 出口: PR がマージされた状態。または、誰かの番で止まって報告した状態
- 起動するたびに、PR の状態を最初から読み直す。前の起動で覚えたことには頼らない（通知を受けたときに、自分の書き込みの id を照らす判定だけは例外）。同じ PR で何回起動しても、そのときの状態から続きをやるだけにする
- `gh` は `gh api` の REST で打つ。クラウドのセッションは `gh pr`・`gh run`・GraphQL を断る。下のコマンドの REST の形は `~/.claude/skills/create-pr/references/cloud-rest.md`（以下「REST の表」）
- PR の購読（`subscribe_pr_activity`）の通知で起こされたら、`~/.claude/skills/pr-to-merge/references/notifications.md` で、手順1から回すか何もせず終わるかを決める

## 1. 状態を読む

- クラウドのセッションなら、最初に `~/.claude/skills/pr-to-merge/references/cloud-session.md` の2つ（スキルの置き場を最新にする・セッションのタイトルを付ける）を済ませる。タイトルは PR を読んでから付ける
- PR: `gh api repos/{owner}/{repo}/pulls/<番号>`（`state`・`merged`・`draft`・`mergeable`・`mergeable_state`・`head.sha`・`head.ref`・`base.ref`・`title`・`body`）
- CI: REST の表の「CI を読む」で、`head.sha` の check-run と commit status
- 指摘: `python3 -I ~/.claude/skills/create-pr/scripts/pr-open-reviews.py <番号> -R <owner>/<repo>`（`-R` には実際の値を入れる。スクリプトは `{owner}` を置き換えない）
- レビュー: `gh api "repos/{owner}/{repo}/pulls/<番号>/reviews?per_page=100&page=<p>" --jq '.[] | {user: .user.login, type: .user.type, state, submitted_at}'` で、100件未満のページまで全部読み、人ごとの判定を出す
    - `type` が `Bot` のレビューは数えない。ボットの指摘は手順4の条件3で扱う
    - 人ごとに、state が `APPROVED`・`CHANGES_REQUESTED`・`DISMISSED` のうち最後のものを、その人の判定にする。`COMMENTED` は数えない（行への返信もこれになる）

- `merged` が true か `state` が `closed` なら、そう報告して終わる
- 直すことになったら、その前に PR のブランチを手元で最新にする（`git fetch origin <head.ref>` → `git checkout <head.ref>` → `git merge --ff-only FETCH_HEAD`）

**完了条件**: CI・コンフリクト（`mergeable`・`mergeable_state`）・返信していない指摘・人ごとの判定・順番の縛り（手順4の条件5）の5つそれぞれについて、今の値が分かっている。

## 2. 片づける

上から順に、当てはまるものを1つ片づけてから手順1に戻る。push で CI とボットのレビューが走り直し、状態が変わるため。

1. CI が走っている → REST の表の「CI を待つ」で待ち、起こされたら手順1から回す
    - 購読できない環境（手元の CLI）なら `gh pr checks <番号> --watch` で待つ。check-run も commit status も0件で workflow があるときも、`send_later` の代わりにこれで待つ
    - check-run も commit status も0件のときの扱いは、REST の表の「CI を読む」に従う
2. CI が赤い → 失敗したジョブのログ（REST の表の「失敗したジョブのログ」）を読み、差分のせいか CI の不調かを切り分ける
    - 差分のせいなら、直して push する
    - CI の不調なら、その run の `run_attempt` を見る。1 なら失敗したジョブを流し直し、2 以上なら流し直さずに報告して止まる。起動をまたいでも、流し直しを1回に抑えるため
3. コンフリクトがある（`mergeable_state` が `dirty`）→ base のブランチを取り込み（`git fetch origin <base.ref>` → `git merge FETCH_HEAD`。rebase と force push はしない）、解いて push する。どちらかの側の振る舞いを変えないと解けないなら、解かずに報告して止まる
    - コンフリクトがあると GitHub は PR の CI を走らせず、レビュアーも差分を読みにくいので、すぐ解く
    - `behind`（base が進んだだけでコンフリクトは無い）は、ここでは取り込まない。取り込むのは手順4でマージの直前に1回だけ。待つ間に取り込むと、push のたびに CI とボットのレビューが走り直し、レビュアーに通知が飛ぶ
4. 返信していない指摘がある → `address-review` の手順1〜7で、指摘を分類して直す
    - 手順7の「対応を実行するか」「コミット・プッシュするか」の確認はしない。このスキルの起動を、直して push することの承認とみなす
    - 直しが設計の変更を含む（外から見える振る舞いが変わる・2通り以上に直せて結果が変わる）ときは、直さずに報告して止まる。設計を決めるのはこのスキルの仕事ではない
    - 分類し終えたら、上の設計の変更に当たるものが1件でもあれば、返信せずにここで止まる。無ければ、直したものは push してから、直さないものはそのまま、`address-review` の手順8で返信する。push したなら、ボットのレビューを `create-pr` の手順8の「頼み直して待つ」で待つ。ここまで済ませてから手順1に戻る
    - 1回の起動で直して push するのは2回まで。3回目が要るなら、報告して止まる。ボットが直しのたびに新しい指摘を付けると、止まらずに回り続けるため
    - 手順8で人宛ての返信の下書きが出たら、手順1に戻らずに止まる

**完了条件**: 4つのどれにも当てはまらない。または、誰かの番になって止まる理由がある。

## 3. レビューを頼み直す

マージの判定より先に、人のレビュアーにレビューを頼み直す。レビューが必須のリポジトリでは、Approve が足りないと `mergeable_state` が `blocked` になり、手順4の条件2で止まるため。

- 頼み直す相手は、人のレビュアーのうち次のどちらかに当たる人（判定は手順1で出したもの）
    - 判定が `DISMISSED` の人
    - 判定が `CHANGES_REQUESTED` で、その人の指摘の全部に直したか直さない理由の返信が付いている人
- リポジトリかユーザーの決まり（AGENTS.md・CLAUDE.md）が、そのリポジトリのマージに Approve を要らないとしていれば、`DISMISSED` の人には頼み直さない
- 相手ごとに、REST の表の「レビューを頼み直す」で頼んでよいかを見て、よければ聞かずに頼む。相手はもうこの PR をレビューしているので、頼み直しの通知で驚かない

**完了条件**: 相手の全員について、頼んだか、前の頼みの後にその人のレビューがまだ無いので頼まなかったかが決まっている。

## 4. マージの判定

次の5つが全部そろったときだけ、マージに進む。1つでも欠けたら、欠けたものを報告して止まる。

1. CI のチェックが全部終わり（App と名前の組ごとの最新で数える。0件なら、REST の表の「CI を読む」で CI が無いと決まったときだけ）、check-run の `conclusion` が `success`・`skipped`・`neutral` のどれかで、commit status が全部 `success`
2. コンフリクトが無く、`mergeable_state` が `clean` か `has_hooks`。`behind` は、ほかの4つがそろっていればここでそろったとみなし、下の「そろったら」の最初で取り込む。`mergeable` が null（push の直後で GitHub が計算中）なら、少しおいて1回だけ読み直す。`blocked`・`unstable`・`dirty` なら、何が足りないか（必須のレビュー・チェック・コンフリクト）を報告して止まる
3. 人とボットの指摘の全部に、直したか直さない理由の返信が付いている。`python3 -I ~/.claude/skills/create-pr/scripts/pr-open-reviews.py <番号> -R <owner>/<repo> --wait` が終了コード 0（Bash の timeout は 600000）。終了コード 3（ボットのレビューが skipped）などほかの結果は、`create-pr` の手順8の読み方に従う
4. Approve があり、Changes requested が残っていない
    - Approve は、手順1の判定が `APPROVED` の人を数える。Approve の後に push があっても数える。push で Approve を外すかはリポジトリの GitHub の設定に任せる（外す設定なら判定が `DISMISSED` になる）
    - 判定が `CHANGES_REQUESTED` の人が1人でもいたら、そろっていない
    - リポジトリかユーザーの決まり（AGENTS.md・CLAUDE.md）が、そのリポジトリのマージに Approve を要らないとしていれば、`CHANGES_REQUESTED` の人がいないことだけで条件4はそろう
5. 順番の縛りが無い。PR 本文のデプロイ順や「〜の後にマージ」に書かれたほかの PR・リリース・設定の変更が、もう済んでいる

そろったら、マージする。

- `mergeable_state` が `behind` なら、先に base を取り込んで（手順2の3と同じコマンド）push し、手順1から回す。新しい head の CI が条件1を満たすまでマージしない
    - 取り込みは1回の起動で1回まで。CI を待つ間に base がまた進んで `behind` に戻ったら、この起動ではマージせず、「base が進んだので次の起動で取り込む」と報告して止まる
- リポジトリかユーザーの決まり（AGENTS.md・CLAUDE.md、または依頼文に貼られたその決まり）が聞かずにマージしてよいとしていれば、決まりに書かれた除外に当たらないのを確かめて、そのままマージする。決まりが無いか、依頼文に「マージしてよい」とだけあって除外の条件が分からなければ、5つの結果を並べて見せ、ユーザーの GO を待つ
- マージの方法（squash など）は決まりに従い、無ければ squash
- マージは REST の表の「マージする」で、`sha` を付けて直接する（自動マージを使わない理由も表にある）
- マージできたら、`ticket-order-diagram` スキルを PR の URL で呼ぶ。PR のチケットの親に順番の図があれば、その箱を Done にする。図が無ければ何もせずに戻ってくる
- マージが断られたら、出たエラーを添えて報告して止まる。`sha` が違うと断られたら、読んだ後に push があったので手順1から回す

## 5. 報告

止まったとき・マージしたときに、次を書く:

- やったこと（直した・返信した・流し直した件数と、push した SHA。手順3で頼み直した相手。マージの後に図を直したか、直せないと返ったなら、その1行）
- 今だれの番か（ユーザー・レビュアー・CI）と、その理由
- ユーザーにやってほしいこと（承認を待つ返信の下書き・マージの GO など）。下書きはそのまま貼れる形で添える
