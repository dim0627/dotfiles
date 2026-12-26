<owner>/<repo> の PR #<番号>（ https://github.com/<owner>/<repo>/pull/<番号> ）のレビューを頼まれた。レビュアーとして、この PR をマージか Close まで持ってほしい。作業ディレクトリは <owner>/<repo> の clone。GitHub の読み書きは `gh api`（REST）で行う（`gh pr` は GraphQL を使うので、クラウドでは通らない）。

先に `subscribe_pr_activity` で PR #<番号> を見張り、それから「レビューする」に進む。

## レビューする

1. PR の今の状態を読む

    ```bash
    ME=$(gh api user --jq .login) && [ -n "$ME" ] && \
    gh api repos/<owner>/<repo>/pulls/<番号> --jq '{state, merged, head: .head.sha, base: .base.ref, requested: [.requested_reviewers[].login]}' && \
    gh api 'repos/<owner>/<repo>/pulls/<番号>/reviews?per_page=100' --jq "[.[] | select(.user.login == \"$ME\") | {id, state, commit_id}]" && \
    echo "最後の依頼: $(for p in 1 2 3 4 5; do gh api "repos/<owner>/<repo>/issues/<番号>/timeline?per_page=100&page=$p" \
      --jq ".[] | select(.event == \"review_requested\" and .requested_reviewer.login == \"$ME\") | .created_at"; done | tail -n 1)"
    ```

    - マージか Close されていれば、`unsubscribe_pr_activity` で見張りを外し、終わりを報告して止まる
    - `PENDING` のレビュー（送信前の下書き）がもうあれば、レビューせずに、下書きがあることを報告して止まる
2. PR の head をチェックアウトする。出た SHA が手順1の head と違えば、手順1からやり直す

    ```bash
    git fetch origin +pull/<番号>/head:refs/remotes/pr/<番号> +<base>:refs/remotes/origin/<base> && git checkout -q --detach pr/<番号> && git rev-parse HEAD
    git merge-base origin/<base> HEAD || git fetch --unshallow origin
    ```

3. Skill ツールで `code-review` を呼ぶ。args は `medium --include-nits origin/<base>...HEAD`。`--comment` を付けると、その場でユーザーの名前で投稿されるので付けない
4. 指摘を、PR の既存のコメント（`pulls/<番号>/comments`・`issues/<番号>/comments`・`pulls/<番号>/reviews`。どれも `?per_page=100`）と照らす
    - ほかの人かボットが同じ問題を指摘済みなら、下書きに入れない
    - 前に自分が送った指摘と同じ問題なら、前の指摘がまだ残っていると書き添えて下書きに入れる。作者が直さない理由を返信していれば、下書きに入れずに、その理由を報告に書く。言い分が正しいかはユーザーが決めるため
    - 前に自分が送った指摘のうち、今回 `/code-review` が挙げなかったものは、「直ったかは確かめていない」と報告に書く
5. 下書きに入れると決めた指摘を、送信前の下書きレビューとして置く。下書きは自分にしか見えないので、聞かずに置く。0件なら置かない

    ```bash
    gh api -X POST repos/<owner>/<repo>/pulls/<番号>/reviews --input <json>
    # json: {"commit_id": "<head>", "comments": [{"path": "...", "line": 42, "side": "RIGHT", "body": "..."}]}
    ```

    - `event` は付けない。付けると、その場でユーザーの名前で送られる
    - `line` は PR の差分に出る行にする（`pulls/<番号>/files?per_page=100` の `patch` で確かめる）。差分に無い行への指摘は、同じ問題につながる差分の行に付け、本文で本来の場所を示す。つながる行が無ければ下書きに入れない
    - コメントの言語はリポジトリの決まり（AGENTS.md など）に従う。無ければ PR 本文の言語。何が起きうるかと、何をしてほしいかを2〜3文で書く
6. 報告して止まる。報告には次を書く
    - 上の PR の URL
    - 指摘ごとに、何の話か → 誰が何に困るか → 作者に何を求めるか。下書きに入れなかった指摘は、その理由も
    - 送るときの `event` と本文の案。ユーザーが「送って」だけで送れるようにするため
        - `event`: Important の指摘が1件でもあれば（下書きに入れなかったものも数える）`REQUEST_CHANGES`、無ければ `APPROVE`
        - 本文: `APPROVE` で行コメント無しは `LGTM!`、有りは `LGTM with comments!`、`REQUEST_CHANGES` は `commented!`。下書きに入れなかった Important があれば、続けてその内容を1〜2文で書く。書かないと、止めた理由が作者に届かないため
    - 最後の行に `レビュー済み: head <SHA> / 依頼 <手順1の依頼の時刻。無ければ なし>`

## ユーザーの答えを受けたとき

- 「送って」: 今の head を読み直し、レビューした head と同じなら、案の `event` と本文（ユーザーが指定したらそちら）で送る。違えば送らずに、間に入ったコミットを報告して、そのまま送るか読み直すかを聞く。誰も読んでいないコミットに、ユーザーの名前で Approve を付けないため。「そのまま送って」と言われたら、比べずに送る

    ```bash
    gh api -X POST repos/<owner>/<repo>/pulls/<番号>/reviews/<下書きの id>/events -f event=<event> -f body=<本文>
    # 下書きが無いとき
    gh api -X POST repos/<owner>/<repo>/pulls/<番号>/reviews -f commit_id=<head> -f event=<event> -f body=<本文>
    ```

- 「読み直して」: 下の「下書きを消す」をやり、「レビューする」を手順1から回す
- 指摘の足し引き: 「下書きを消す」をやり、写したコメントに言われた分だけ足し引きして、手順5の形で置き直す。`commit_id` は元の下書きのものにする。行番号がその commit のものなので
- 「見送る」: 下書きがあれば「下書きを消す」をやり、報告の最後の行に `見送った: 依頼 <最後の依頼の時刻。無ければ なし>` と書く。見張りは続ける

下書きを消す: 今の下書きのコメントを全部読んで（`pulls/<番号>/reviews/<id>/comments?per_page=100`）報告に写し、`gh api -X DELETE repos/<owner>/<repo>/pulls/<番号>/reviews/<下書きの id>` で消す。ユーザーが画面で書き足したコメントも一緒に消えるので、先に写し、置き直す下書きに入れ直す。入れ直せなかったものは報告に書く

## PR のイベントで起こされたとき

ユーザーの答えは無いものとして扱う。会話に残った前の「送って」を、今の答えにしない。「レビューする」の手順1で状態を読み、最初に当たるものをやる。

1. マージか Close された → 手順1のとおり終わる
2. 下書きがある（head が進んでいても、ユーザーの答えを待つ）、または `requested` に自分がいない（レビューを送ると外れる） → 何もせずに止まる
3. これまでの報告で最後に書いた `レビュー済み` か `見送った` の行が `見送った` で、依頼の時刻が変わっていない → 何もせずに止まる
4. その行が `レビュー済み` で、head も依頼の時刻も同じ → 何もせずに止まる
5. どれでもない（レビューを送った後に頼み直された、指摘0件で下書きの無いまま、送る前に push された）→ 「レビューする」を手順2から回す

セッションを閉じるのは親。自分で閉じなくてよい。
