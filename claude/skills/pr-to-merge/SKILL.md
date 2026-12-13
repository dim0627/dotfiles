---
name: pr-to-merge
description: Open の自分の PR 1本を、マージまで進める。起動するたびに PR の今の状態を読み、CI・コンフリクト・返信していない指摘を片づけ、条件がそろえばマージする。誰かの番になったら止まって報告する。「この PR 進めて」「マージまで持っていって」で起動。PR を作るところ（`implement-to-pr`）は扱わない。
user-invocable: true
---

# pr-to-merge（PR をマージまで進める）

Open の自分の PR 1本を、マージまで進める。1回の起動で進められるところまで進め、誰かの番（ユーザー・レビュアー・CI）になったら止まって報告する。

- 入力: PR の番号か URL。draft なら止めて、`implement-to-pr` の関門2を先に通すよう報告する
- 出口: PR がマージされた状態。または、誰かの番で止まって報告した状態
- 起動するたびに、PR の状態を最初から読み直す。前の起動で覚えたことには頼らない（下の、自分の書き込みの id を照らす判定だけは例外）。同じ PR で何回起動しても、そのときの状態から続きをやるだけにする
- `gh` は `gh api` の REST で打つ。クラウドのセッションは `gh pr`・`gh run`・GraphQL を断る。下のコマンドの REST の形は `~/.claude/skills/create-pr/references/cloud-rest.md`（以下「REST の表」）
- PR の購読（`subscribe_pr_activity`）の通知で起こされたら、通知を起きるきっかけとしてだけ使い、手順1から回す
    - 通知の種類で回すものを選ばない。PR が閉じられた・ほかの人が push した、のような想定していない通知を捨てて止まらないため
    - 手順1に入らずに何もせず終わるのは、次の2つだけ。ほかの通知（自分が出したレビュー依頼の通知も）は回り直してよく、同じ報告が重なるのは許す
        - CI の通知（`check_run`・`check_suite`）で、`head_sha` が 今引いた PR の `head.sha` と違う。push の前の head の CI が、止められて失敗になったものなど。人のレビューやコメントは、古い head に付いたものでも回す
        - 通知のコメントの数値の `id` が、この会話の中で自分の書き込み（返信・コメント）が返した数値の `id` と同じ。書き込みは `gh api ... --jq .id` で送って id を控える。送り主の login では見分けない。ユーザー本人やほかのセッションも同じ login で書くため

## 1. 状態を読む

- クラウドのセッションなら、最初にスキルの置き場（dotfiles の clone）を最新にする（手元の dotfiles はユーザーの作業コピーなので触らない）: `d=$(readlink -f ~/.claude/skills/pr-to-merge) && [ "$(git -C "$d" branch --show-current)" = main ] && git -C "$d" pull -q --ff-only`。失敗したら（clone でない・main 以外のブランチ・ネットワーク・手元の変更）報告に1行書いて先へ進む。dotfiles 自身の PR を回すと clone が PR のブランチにいて、pull しても main のルールは届かないため
    - 長く生きるセッションは、作られたときの写しを読み続け、後で入ったルールが届かない。このスキルの本文はもう読み込まれているので、変わった分はこの起動の後で読む部品のスキル（`address-review` など）と、次の起動から効く。CLAUDE.md はセッションの開始時にしか読まれないので、変わってもこのセッションには届かない
- PR: `gh api repos/{owner}/{repo}/pulls/<番号>`（`state`・`merged`・`draft`・`mergeable`・`mergeable_state`・`head.sha`・`head.ref`・`base.ref`・`title`・`body`）
- CI: REST の表の「CI を読む」で、`head.sha` の check-run と commit status
- 指摘: `python3 -I ~/.claude/skills/create-pr/scripts/pr-open-reviews.py <番号> -R {owner}/{repo}`

- `merged` が true か `state` が `closed` なら、そう報告して終わる
- クラウドのセッションで動いているなら、セッションのタイトルを `PR #<番号> <日本語の一言>` に付け直す（例 `PR #123 招待の期限切れ`）。一言は PR のタイトルから作る。セッションの一覧で、何の作業か思い出せるようにするため
    - `mcp__claude-code-remote__get_session` を引数なしで呼んで自分の session id とタイトルを取り、`mcp__claude-code-remote__set_session_title` で付ける
    - タイトルがもうこの PR の番号でこの形なら付け直さない（別の番号の `PR #` なら付け直す）。ツールが無い環境（手元の CLI）と、1つのセッションでほかの作業も回しているとき（複数の PR を順に回す親など）は飛ばす
- 直すことになったら、その前に PR のブランチを手元で最新にする（`git fetch origin <head.ref>` → `git checkout <head.ref>` → `git merge --ff-only FETCH_HEAD`）

**完了条件**: CI・コンフリクト（`mergeable`・`mergeable_state`）・返信していない指摘・Approve・順番の縛り（手順3の条件5）の5つそれぞれについて、今の値が分かっている。

## 2. 片づける

上から順に、当てはまるものを1つ片づけてから手順1に戻る。push で CI とボットのレビューが走り直し、状態が変わるため。

1. CI が走っている → REST の表の「CI を待つ」で待ち、起こされたら手順1から回す
    - 購読できない環境（手元の CLI）なら `gh pr checks <番号> --watch` で待つ
    - check-run も commit status も0件のときの扱いは、REST の表の「CI を読む」に従う
2. CI が赤い → 失敗したジョブのログ（REST の表の「失敗したジョブのログ」）を読み、差分のせいか CI の不調かを切り分ける
    - 差分のせいなら、直して push する
    - CI の不調なら、その run の `run_attempt` を見る。1 なら失敗したジョブを流し直し、2 以上なら流し直さずに報告して止まる。起動をまたいでも、流し直しを1回に抑えるため
3. コンフリクトがある（`mergeable_state` が `dirty`）→ base のブランチを取り込み（`git fetch origin <base.ref>` → `git merge FETCH_HEAD`。rebase と force push はしない）、解いて push する。どちらかの側の振る舞いを変えないと解けないなら、解かずに報告して止まる
    - コンフリクトがあると GitHub は PR の CI を走らせず、レビュアーも差分を読みにくいので、すぐ解く
    - `behind`（base が進んだだけでコンフリクトは無い）は、ここでは取り込まない。取り込むのは手順3でマージの直前に1回だけ。待つ間に取り込むと、push のたびに CI とボットのレビューが走り直し、レビュアーに通知が飛ぶ
4. 返信していない指摘がある → `address-review` の手順1〜7で、指摘を分類して直す
    - 手順7の「対応を実行するか」「コミット・プッシュするか」の確認はしない。このスキルの起動を、直して push することの承認とみなす
    - 直しが設計の変更を含む（外から見える振る舞いが変わる・2通り以上に直せて結果が変わる）ときは、直さずに報告して止まる。設計を決めるのはこのスキルの仕事ではない
    - 分類し終えたら、上の設計の変更に当たるものが1件でもあれば、返信せずにここで止まる。無ければ、直したものは push してから、直さないものはそのまま、`address-review` の手順8で返信する。push したなら、ボットのレビューを `create-pr` の手順8の「頼み直して待つ」で待つ。ここまで済ませてから手順1に戻る
    - 1回の起動で直して push するのは2回まで。3回目が要るなら、報告して止まる。ボットが直しのたびに新しい指摘を付けると、止まらずに回り続けるため
    - 手順8で人宛ての返信の下書きが出たら、手順1に戻らずに止まる

**完了条件**: 4つのどれにも当てはまらない。または、誰かの番になって止まる理由がある。

## 3. マージの判定

次の5つが全部そろったときだけ、マージに進む。1つでも欠けたら、欠けたものを報告して止まる。

1. CI のチェックが全部終わり（App と名前の組ごとの最新で数える。0件なら、REST の表の「CI を読む」で CI が無いと決まったときだけ）、check-run の `conclusion` が `success`・`skipped`・`neutral` のどれかで、commit status が全部 `success`
2. コンフリクトが無く、`mergeable_state` が `clean` か `has_hooks`。`behind` は、ほかの4つがそろっていればここでそろったとみなし、下の「そろったら」の最初で取り込む。`mergeable` が null（push の直後で GitHub が計算中）なら、少しおいて1回だけ読み直す。`blocked`・`unstable`・`dirty` なら、何が足りないか（必須のレビュー・チェック・コンフリクト）を報告して止まる
3. 人とボットの指摘の全部に、直したか直さない理由の返信が付いている。`python3 -I ~/.claude/skills/create-pr/scripts/pr-open-reviews.py <番号> -R {owner}/{repo} --wait` が終了コード 0（Bash の timeout は 600000）。終了コード 3（ボットのレビューが skipped）などほかの結果は、`create-pr` の手順8の読み方に従う
4. 最後のコミットに対する Approve があり、Changes requested が残っていない
    - `gh api "repos/{owner}/{repo}/pulls/<番号>/reviews?per_page=100&page=<p>" --jq '.[] | {user: .user.login, type: .user.type, state, commit_id, submitted_at}'` で、100件未満のページまで全部読む
    - `type` が `Bot` のレビューは数えない。ボットの指摘は条件3で扱う
    - 人ごとに、state が `APPROVED`・`CHANGES_REQUESTED`・`DISMISSED` のうち最後のものを、その人の判定にする。`COMMENTED` は数えない（行への返信もこれになる）
    - Approve は、判定が `APPROVED` で、`commit_id` が `head.sha` と同じものだけを数える。Approve の後に push した差分は、Approve した人が見ていないため
    - ただし、Approve の後のコミットが base を取り込むマージだけで、コンフリクトを手で解いていないなら、その Approve も数える。`origin` が PR の base のリポジトリを指す clone の中で `bash ~/.claude/skills/pr-to-merge/scripts/approval-still-covers.sh <base.ref> <Approve の commit_id> <head.sha>` が終了コード 0 なら取り込みだけ。1 なら数えない（確かめられなかったときも 1 になる。git 2.38 以上が要り、浅い clone では取り込みだけでも 1 になることがある）。スクリプトを直したら `scripts/test-approval-still-covers.sh` を流す
    - 判定が `CHANGES_REQUESTED` の人が1人でもいたら、そろっていない
    - `APPROVED` が最後のコミットに届かず数えられないときは、その人（人のレビュアー）への再レビューの依頼を次の順で扱う
        - `gh api repos/{owner}/{repo}/pulls/<番号>/requested_reviewers --jq '.users[].login'` にその人がもういれば、聞かずにレビュアーの番として止まる
        - いなければ、聞かずに `gh api -X POST repos/{owner}/{repo}/pulls/<番号>/requested_reviewers -f 'reviewers[]=<login>'` で依頼し、レビュアーの番として止まる。その人はもうこの PR をレビューしているので、頼み直しの通知で驚かない
5. 順番の縛りが無い。PR 本文のデプロイ順や「〜の後にマージ」に書かれたほかの PR・リリース・設定の変更が、もう済んでいる

そろったら、マージする。

- `mergeable_state` が `behind` なら、先に base を取り込んで（手順2の3と同じコマンド）push し、手順1から回す。新しい head の CI が条件1を満たすまでマージしない。Approve は、取り込みだけなら条件4の `approval-still-covers.sh` で数えたまま残る
    - 取り込みは1回の起動で1回まで。CI を待つ間に base がまた進んで `behind` に戻ったら、この起動ではマージせず、「base が進んだので次の起動で取り込む」と報告して止まる
- リポジトリかユーザーの決まり（AGENTS.md・CLAUDE.md、または依頼文に貼られたその決まり）が聞かずにマージしてよいとしていれば、決まりに書かれた除外に当たらないのを確かめて、そのままマージする。決まりが無いか、依頼文に「マージしてよい」とだけあって除外の条件が分からなければ、5つの結果を並べて見せ、ユーザーの GO を待つ
- マージの方法（squash など）は決まりに従い、無ければ聞く
- マージは REST の表の「マージする」で、`sha` を付けて直接する（自動マージを使わない理由も表にある）
- マージが断られたら、出たエラーを添えて報告して止まる。`sha` が違うと断られたら、読んだ後に push があったので手順1から回す

## 4. 報告

止まったとき・マージしたときに、次を書く:

- やったこと（直した・返信した・流し直した件数と、push した SHA）
- 今だれの番か（ユーザー・レビュアー・CI）と、その理由
- ユーザーにやってほしいこと（承認を待つ返信の下書き・マージの GO など）。下書きはそのまま貼れる形で添える
