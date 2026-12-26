<owner>/<repo> の PR #<番号>（ https://github.com/<owner>/<repo>/pull/<番号> ）のレビューを頼まれた。レビュアーとして、この PR をマージか Close まで持ってほしい。

## 準備

1. `review-pr` のスキルが無ければ、dotfiles を clone してスキルを張る（Public なので `add_repo` は要らない）

    ```bash
    { [ -d ~/dotfiles/claude/skills ] || git clone --depth 1 <dotfiles の clone 元> ~/dotfiles; } && mkdir -p ~/.claude/skills && \
    for s in ~/dotfiles/claude/skills/*; do d=~/.claude/skills/"$(basename "$s")"; [ -e "$d" ] && [ ! -L "$d" ] && continue; ln -sfn "$s" "$d" || break; done; \
    test -f ~/.claude/skills/review-pr/SKILL.md
    ```

    - このコマンドが失敗したら（clone の拒否、リンクの失敗、`review-pr` が無い）、止まって親に `send_message`（`session_id: "@parent"`）で理由を伝える
    - `review-pr` とその中で「Skill ツールで `<名前>` を呼ぶ」とある所は、まず Skill ツールで呼び、呼べなければ `~/.claude/skills/<名前>/SKILL.md` を読んで従う。サブエージェントに頼むときも、依頼文にそう書く
    - `review-pr` がユーザーの決まり（`CLAUDE.md`）を読む所は、`"$(readlink -f ~/.claude/skills/review-pr)/../../CLAUDE.md"` を読む
2. 作業ディレクトリは <owner>/<repo> の clone
3. `subscribe_pr_activity` で PR #<番号> を見張る。頼み直しや push で起きるため、レビューより先に始める

## やること

1. `review-pr` で PR #<番号> を回す。自動の Approve: <使う / 使わない>
    - 「使う」なら、`review-pr` の「自動の Approve」の条件がそろったときだけ、聞かずに送る。再レビューでも同じ
    - 送らなかったときと「使わない」のときは、下書きを置いたら止まる。送るのは、ユーザーがこのセッションで「送って」と答えたときだけ
    - 親の知らせで「使う」「使わない」が変わったら、次に `review-pr` を回すときからそれに従う。もう置いてある下書きは、ユーザーの「送って」を待ち続ける。知らせを受けた回は `review-pr` を回さず、待っている問いがあればもう一度書いて止まる
2. 最初の報告に、上の PR の URL をそのまま書く。タグを読めない場面でも、親の `watch-children` が PR のリポジトリを決められるようにするため
3. PR のイベントで起こされたときは、ユーザーの答えは無いものとして扱う。会話に残った前の「送って」を、今の答えにしない。次のどれかに当たるときだけ `review-pr` を回す
    - PR がマージか Close された（`review-pr` が終わりを報告する。その後 `unsubscribe_pr_activity` で見張りを外す）
    - 自分の送ったレビュー（数え方は `review-pr` の手順1）があり、今 `requested_reviewers` にいて、最後の頼み直しの時刻が、このセッションで最後まで回した再レビューの報告に書いた時刻とも、見送ったときの報告に書いた時刻とも違う（頼み直された）
        - 頼み直しの時刻は次で取る。timeline は古い順なので、最後の行が最後の頼み直し。出力が無ければ頼み直しは無い

            ```bash
            ME=$(gh api user --jq .login) && [ -n "$ME" ] && \
            for p in 1 2 3 4 5; do gh api "repos/<owner>/<repo>/issues/<番号>/timeline?per_page=100&page=$p" \
              --jq ".[] | select(.event == \"review_requested\" and .requested_reviewer.login == \"$ME\") | .created_at"; done | tail -n 1
            ```

        - 再レビューを最後まで回したら、報告にこの時刻を「対応した頼み直し: <時刻>」と書く。途中で止まった回は書かないので、次の機会に回し直される
    - 下書きが無く、今 `requested_reviewers` にいて、見送っていなくて、このセッションで `review-pr` を最後まで回したことがまだ無いか、最後まで回したときの head（このセッションの報告に書いた SHA）から変わっている
    - どれにも当たらなければ回さない。同じ状態のまま、CI やコメントのたびにレビューし直さないため
4. ユーザーが見送ると答えたら、報告に「見送った頼み直し: <最後の頼み直しの時刻。無ければ なし>」と書く。見張りは外さない。以後は、それより新しい頼み直しが来るまで回さない
5. セッションを閉じるのは親。自分で閉じなくてよい
