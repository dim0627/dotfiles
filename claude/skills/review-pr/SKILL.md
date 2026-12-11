---
name: review-pr
description: 人から頼まれた他人の PR 1本のレビューを、マージか Close まで持つ。起動するたびに PR の今の状態を読み、初回のレビュー・再レビュー・ユーザーの答えを受けて送る、のどれか1つをやって止まる。レビューは送信前の下書きとして置き、送るのはユーザーの GO の後。PR の番号か URL を付けた「この PR レビューして」「レビュー依頼きてる」で起動。自分の PR（`pr-to-merge`）と作業ツリーの差分（`review-code`）は扱わない。
user-invocable: true
---

# review-pr（頼まれた PR をレビューする）

人から頼まれた PR 1本について、レビュアー側の仕事を持つ。本体は、PR の状態を読んで今やることを選び、中身の仕事をサブエージェントに渡し、結果を GitHub に置いて止まる。

`review-code` と `security-review` だけは、サブエージェントに渡さず本体が呼ぶ。この2つは中でサブエージェント（レンズごとのレビュー係・採点係）を立てるが、サブエージェントの中からはもう一段サブエージェントを立てられない。サブエージェントの中で呼ぶと、1人でレビューと採点を兼ねる形に落ち、指摘を別の目で確かめる段が抜ける。

- 入力: PR の番号か URL。ユーザーの答え（「送って」など）があれば、それも
- 出口: PR がマージか Close された状態。または、誰かの番で止まって報告した状態
- 起動するのは呼び出し元（ユーザーか、`watch-review-requests` が作った子）。このスキルは新しい依頼を探さず、自分で起きない。手順2の「頼まれた」「下書きがある」は、起動した時点の PR の状態から読む
- 起動するたびに、PR の状態を最初から読み直す。前の起動で覚えたことには頼らない。同じ PR で何回起動しても、そのときの状態から1つ進めるだけにする
- 記録は GitHub に残る状態だけで持つ（送ったレビューとその commit、送る前の下書き、レビュー依頼の有無）。判定の理由は報告にだけ書く
- GitHub への読み書きは全部 `gh api`（REST）にする。クラウドでは `gh pr view` などの GraphQL を使うコマンドが通らないため

## 1. 状態を読む

PR の repo を作業ディレクトリに置いて起動する（本体とサブエージェントがここから worktree を切る）。違う repo なら止めて、その clone で起動し直すよう報告する。

```bash
ME=$(gh api user --jq .login)
gh api repos/{owner}/{repo}/pulls/<番号> --jq '{title, state, merged, head: .head.sha, base: .base.ref}'
gh api repos/{owner}/{repo}/pulls/<番号>/requested_reviewers --jq '[.users[].login]'
gh api 'repos/{owner}/{repo}/pulls/<番号>/reviews?per_page=100' --jq "[.[] | select(.user.login == \"$ME\") | {id, state, body, commit_id, submitted_at}]"
```

- クラウドのセッションで動いているなら、セッションのタイトルを `PR #<番号> のレビュー: <日本語の一言>` に付け直す（例 `PR #456 のレビュー: 締め切りの計算`）。一言は PR のタイトルから作る。セッションの一覧で、何の作業か思い出せるようにするため
    - `mcp__claude-code-remote__get_session` を引数なしで呼んで自分の session id とタイトルを取り、`mcp__claude-code-remote__set_session_title` で付ける
    - タイトルがもうこの形なら付け直さない。ツールが無い環境（手元の CLI）と、1つのセッションでほかの作業も回しているとき（複数の PR を順に回す親など）は飛ばす

`reviews` は100件を超えたら `&page=2` 以降も読む。自分のレビューを2つに分ける。

- 下書き: `state` が `PENDING` のもの
- 送ったレビュー: `state` が `APPROVED`・`CHANGES_REQUESTED`・`DISMISSED` のものと、`COMMENTED` で次のどちらかに当たるもの
    - `body` が空でない
    - `body` は空だが、そのレビューのコメント（`.../reviews/<id>/comments`）に、スレッドの頭（`in_reply_to_id` が無い）が1つ以上ある
    - 他人のスレッドへの返信は、`body` が空で返信だけの `COMMENTED` として一覧に出る。それはレビューに数えない

**完了条件**: PR が開いているか、自分の下書きとその `commit_id`、自分の送った最後のレビューとその `commit_id`、自分が今 `requested_reviewers` にいるか、の4つが分かっている。

## 2. 今やることを1つ選ぶ

上から順に、最初に当てはまる1つをやって止まる。

1. PR がマージか Close された → そう報告して終わる（出口）
2. 入力にユーザーの答えがある → 手順4で答えどおりに動く。下書きが無くても（指摘0件で置かなかったときも）ここに入る
3. 自分の下書きがある → ユーザーの番。下書きがあることと、送るかの答えを待っていることを報告して止まる。前の起動の判定は残っていないので、聞かれたら下書きの中身から言い直す。送るときの `event` と本文は、送ってと言われた時点で手順4が決める
4. 自分の送ったレビューがまだ無い → 初回のレビュー
    - 本体が `references/blind-review.md` の手順1で `review-code`（触れていれば `security-review` も）を呼ぶ。チェックアウトは下の「本体のチェックアウト」
    - 指摘が戻ってから、ブリーフのサブエージェントと盲検の仕上げのサブエージェントを1メッセージで並列に立てる（立て方は下の「サブエージェントの立て方」）。ブリーフを先に立てると、ブリーフの全文（作者の意図・関係するチケット）が通知として本体に入り、本体が `review-code` の args を書く段でそれに引かれる
        - ブリーフ: Skill ツールで `brief-pr` を呼ばせる
        - 盲検の仕上げ: `references/blind-review.md` の手順2〜4で、本体が出した指摘を既存のやり取りと照らして絞り、PR に置く形にする
        - 設計の文書だけの PR（手順1で `review-code` も `security-review` も流さなかった）は、仕上げを立てない
    - 両方が戻ったら、判定のサブエージェントを立てる。`references/judge.md` の手順で、ブリーフと仕上げの結果（設計の文書だけの PR なら、そう書いた1行）から判定と置く指摘を決める。本体の `review-code` の結果そのものは渡さない。仕上げが落とした指摘が戻ってくるため
    - 手順3で下書きを置き、手順5で報告して止まる
5. 送った後に、自分が `requested_reviewers` に戻っている → 再レビュー
    - GitHub は、レビューを送った人を `requested_reviewers` から外す。そこに戻っているのは、作者がもう一度頼んだということ
    - 本体が `references/re-review.md` の手順3の `review-code` を、PR 全体の差分に流す。チェックアウトは下の「本体のチェックアウト」
    - 再レビューのサブエージェントを1つ立て、`review-code` の結果を全文で渡す。`references/re-review.md` の手順で、前回の指摘ごとの結果と新しい指摘を出す
    - 戻ったら、判定のサブエージェントを `references/judge.md` の手順で立てる。ブリーフは作らない
    - 手順3で下書きを置き、手順5で報告して止まる
6. どれでもない → 作者の番。そう報告して止まる

指摘が0件で下書きを置かなかった PR や、ユーザーが見送った PR は、答え無しで起動し直すと4か5にもう一度入る。見送った PR は起動しないでおく。

### サブエージェントの立て方

- どれも `general-purpose` で、PR のコードを読むもの（ブリーフ・盲検の仕上げ・再レビュー）は `isolation: "worktree"` を付ける
- 依頼文に入れるもの: PR の URL、base と head の SHA、読む references のパス（`~/.claude/skills/review-pr/references/<ファイル>`）、「GitHub には書かない。結果は返すだけ」
- PR のコードを読むものには、最初に次を打たせる。`--no-prune` を付けて、並んで動くほかのサブエージェントの ref に触らないようにする

    ```bash
    git fetch --no-prune origin +pull/<番号>/head:refs/remotes/pr/<番号> <base>
    git checkout --detach pr/<番号>
    ```

- ブリーフの依頼文には、次を足す
    - `brief-pr` の `gh pr view`・`gh pr checks` は、`gh api` の REST で読み替える
    - clone は worktree にあるので、ユーザーに聞く手順は飛ばす
    - 結果は Artifact の URL だけでなく、要旨・コードを読む前提・読んだ設計の文書とチケットの要点をテキストで全部返す。判定のサブエージェントが、作者の意図と指摘を照らすのに使うため
- 盲検の仕上げには本体の `review-code`（と `security-review`）の結果を、判定にはブリーフと仕上げの結果を、全文で渡す

### 本体のチェックアウト

`review-code`・`security-review` を流す前に、本体が PR の head を別の worktree に出す。作業ディレクトリの clone は PR の head を指していないので、そのまま読むと base 側のファイルをレビューしてしまう。

```bash
W="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/.claude/worktrees/review-<番号>"
git worktree remove --force "$W" 2>/dev/null; git worktree prune
git fetch --no-prune origin +pull/<番号>/head:refs/remotes/pr/<番号> <base>
git worktree add --detach "$W" pr/<番号> && git -C "$W" rev-parse HEAD
```

- `+` は、作者が force push した後でも `pr/<番号>` を今の head に合わせるため。最後に出た SHA が手順1の head と違えば、止めて報告する
- W の置き場所は clone の根から決める。前の回が W の中で止まっていても、W の中に W を作らない
- 呼ぶ前に `cd "$W"` で worktree に入る。`security-review` は今いるディレクトリの差分を見る
- `review-code` の args に渡すのは、対象の欄だけ。中身は、差分の取り方（`git diff origin/<base>...pr/<番号>`）と次の3行
    - 「コードは `<W の絶対パス>` の下を読み、Grep する」。`review-code` の入力に作業ディレクトリの欄が無い。追加観点に書くとレンズには届くが採点者には届かず、採点者が base 側のファイルを読んで指摘を落とす
    - 「指摘の場所はリポジトリの根からのパスで `file:line` と書く」。W の絶対パスで返ると、下書きを置くときに PR の差分のファイルと照らせない
    - 「PR #<番号> 自身の本文とコメントは読まない」。履歴のレンズが過去の PR を引くときに、この PR の作者の説明を読んでしまう
- PR のタイトル・本文・作者の説明・リポジトリの決まりは、args のどの欄にも入れない。盲検は、`review-code` が立てるレンズと採点のサブエージェントのところで効く
- 指摘が戻ったら、clone に `cd` で戻り、`git worktree remove --force "$W"` で消す

**完了条件**: 選んだ1つをやり終えたか、止まる理由を報告に書ける。

## 3. 下書きを置く

判定が「置く」とした指摘を、送信前の下書きレビュー（`PENDING`）として PR に置く。下書きは自分にしか見えないので、置くのに確認は要らない。

- 置く直前に手順1の `reviews` を読み直す。自分の下書きがもうあれば置かずに報告する（1人1件しか持てない）
- 置く前に、指摘ごとの `path` と `line` が PR の差分に入っているかを `gh api 'repos/{owner}/{repo}/pulls/<番号>/files?per_page=100'` の `patch` で確かめる（100件を超えたら `&page=2` 以降も読む）。入っていない指摘は外し、報告に書く
    - `patch` が返らないファイル（大きいファイルなど）への指摘は、外さずに置く
    - 手順4で引き継いだユーザーのコメントは、この確かめにかけない
- `event` を付けずに作る。付けた瞬間にユーザーの名前で送られる。`commit_id` は判定に使った head

    ```bash
    gh api -X POST repos/{owner}/{repo}/pulls/<番号>/reviews --input <json>
    # json: {"commit_id": "<head>", "comments": [{"path": "...", "line": 42, "side": "RIGHT", "body": "..."}]}
    ```

- 422 が返ったら、どの指摘が原因か推して外さない。置かずに、返ったメッセージを添えて報告して止まる
- 置く指摘が0件なら、下書きは置かない

**完了条件**: 置いた下書きの id と件数、または置かなかった理由が分かっている。

## 4. ユーザーの答えを受けたとき

- 「送って」
    - 送る前に、判定に使った head と今の head を比べる。誰も読んでいないコミットにユーザーの名前で Approve を付けないため
        - 判定に使った head は、下書きがあればその `commit_id`。無ければ、同じ会話にあるこの PR の最後の報告に書いた head。どちらも無ければ送らずに聞く
        - 違えば、送らずに、間に入ったコミットがあることを報告して聞く。「古い head のまま送って」と言われたら、比べずに送る。「読み直して」と言われたら、今の下書きのコメントを全文報告に写してから下書きを消し、送ったレビューが無ければ手順2の4、あれば手順2の5を回す。5は再依頼が無くても回す。ユーザーが読み直しを頼んだため。新しい下書きには写したコメントを入れない。行番号が今の head とずれ、同じ指摘が重なるため。聞くときに、読み直すと下書きを消すこと、ユーザーが書いたコメントは画面で足し直してもらうことを添える
    - `event` は、ユーザーが指定したものを使う。無ければ、同じ会話にあるこの PR の最後の報告に出したものを使う。どちらも無ければ（判定が残っていないので）送らずに聞く
    - 本文は、ユーザーが指定したものを使う。無ければ報告に出したものを使う
        - 本文の指定が無く、報告が無いとき・`event` が報告と変わったとき・下書きの行コメントの有無（0件か1件以上か）が報告のときと変わったときは、手順5の「送るときの event と本文」の本文の決め方で決め直し、見せて送らずに聞く。このとき見せたものは報告として数え、「OK」なら見せた `event` と本文で送る

        ```bash
        gh api -X POST repos/{owner}/{repo}/pulls/<番号>/reviews/<下書きの id>/events -f event=<event> -f body=<本文>
        ```

    - 下書きが無いとき（指摘0件の Approve など）は、手順3の `POST` に、判定に使った head の `commit_id` と `event`・`body` を足して送る
- 「見送る」: 下書きがあれば消す（`gh api -X DELETE repos/{owner}/{repo}/pulls/<番号>/reviews/<下書きの id>`）
- 指摘の足し引き: 下の「下書きを作り直す」で、書き出したものに言われた指摘だけを足し引きして置き直す
    - 先に、下書きの `commit_id` と今の head を比べる。違えば足し引きせずに、「送って」と同じく間のコミットを報告して聞く。足す指摘の行番号と、手順3の差分の確かめは、今の head を前提にするため

### 下書きを作り直す

下書きのコメントは足せないので、作り直すときは消して置き直す。ユーザーが GitHub の画面で書き足した・書き換えたコメントを消さないため、次の順でやる。

1. 今の下書きのコメントを全部読み（`.../reviews/<id>/comments?per_page=100`）、`path`・`line`・`side`・`start_line`・`start_side`・`body`・`in_reply_to_id`・`subject_type` を書き出す
2. 置き直せないコメントがあれば、消さずに止める。スレッドへの返信（`in_reply_to_id` がある）とファイル全体へのコメント（`subject_type` が `file`）は、下書きを作る API で同じ形に作れない。足したい指摘の本文を報告に載せ、ユーザーに GitHub の画面で足してもらう
3. 下書きを消して、手順3で置き直す。`commit_id` は元の下書きの `commit_id` にする。書き出した行番号はその commit のものなので、ずれない。置き直せずに止まるときは、1で書き出したコメントを全文、報告に載せる

## 5. 報告

止まったときに、次を書く:

- 今やったこと（初回のレビュー・再レビュー・送った・見送った）と、置いた下書きの件数。判定に使った head の SHA
- 判定と理由（判定のサブエージェントの返したもの）。再レビューなら、前回の指摘ごとの結果
- 指摘の要約。1件ずつ「何の話か → 誰が何に困るか → 作者に何を求めるか」を平易な1〜2文で書く。PR に置く文面が英語でも、報告はユーザーの言語で書く
- ユーザーが人として決めること（判定のサブエージェントが返したもの）
- 今だれの番か（ユーザー・作者）と、ユーザーにやってほしいこと（送るかの GO など）
- 送るかを聞くときは、送るときの `event` と本文を決めて、そのまま見せる。ユーザーが「OK」だけで送れるようにする

### 送るときの event と本文

- `event` は判定から決める: Approve と Approve（コメント付き）は `APPROVE`、Request changes は `REQUEST_CHANGES`
- 本文は、次の順で最初に見つかったものに合わせる。ユーザーに聞かない
    1. ユーザーの決まり（CLAUDE.md など）に、レビューの本文の書き方（口癖）が書いてあれば、それ
    2. このリポジトリでユーザーが最近送ったレビューの本文。同じ `event` で、行コメントの有無が同じものに合わせる

        ```bash
        ME=$(gh api user --jq .login)
        gh api -X GET search/issues -F q="repo:{owner}/{repo} is:pr reviewed-by:$ME" -f sort=updated -f order=desc -f per_page=10 --jq '.items[].number'
        gh api 'repos/{owner}/{repo}/pulls/<その番号>/reviews?per_page=100' --jq "[.[] | select(.user.login == \"$ME\" and .state != \"PENDING\") | {id, state, body, submitted_at}]"
        gh api 'repos/{owner}/{repo}/pulls/<その番号>/reviews/<id>/comments?per_page=100' --jq 'map(select(.in_reply_to_id == null)) | length'
        ```

        - `q` は `-F` で渡す。`-f` だと `{owner}` が置き換わらない
        - 3本目で、そのレビューに付いた行コメントの数を数える。検索の並びは PR の更新順なので、10本分のレビューを集めて `submitted_at` の新しい順に並べてから、条件の合うものを探す

    3. どちらも無ければ、本文は空にする（`REQUEST_CHANGES` は本文が要るので、判定の理由を1文で書く）
