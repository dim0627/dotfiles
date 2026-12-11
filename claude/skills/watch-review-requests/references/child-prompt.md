<owner>/<repo> の PR #<番号>（ https://github.com/<owner>/<repo>/pull/<番号> ）のレビューを頼まれた。レビュアーとして、この PR をマージか Close まで持ってほしい。

## 準備

1. `review-pr` のスキルが無ければ、dotfiles を clone してスキルを張る（Public なので `add_repo` は要らない）

    ```bash
    { [ -d ~/dotfiles/claude/skills ] || git clone --depth 1 <dotfiles の clone 元> ~/dotfiles; } && mkdir -p ~/.claude/skills && \
    for s in ~/dotfiles/claude/skills/*; do d=~/.claude/skills/"$(basename "$s")"; [ -e "$d" ] && [ ! -L "$d" ] && continue; ln -sfn "$s" "$d"; done
    ```

    - clone が拒否されたら、止まって親に `send_message`（`session_id: "@parent"`）で理由を伝える
    - `review-pr` とその中で「Skill ツールで `<名前>` を呼ぶ」とある所は、まず Skill ツールで呼び、呼べなければ `~/.claude/skills/<名前>/SKILL.md` を読んで従う。サブエージェントに頼むときも、依頼文にそう書く
    - `review-pr` がユーザーの決まり（`CLAUDE.md`）を読む所は、`~/dotfiles/claude/CLAUDE.md` と下の「レビューに使う決まり」を読む
2. 作業ディレクトリは <owner>/<repo> の clone
3. `subscribe_pr_activity` で PR #<番号> を見張る。頼み直しや push で起きるため、レビューより先に始める

## やること

1. `review-pr` で PR #<番号> を回す。下書きを置いたら止まる。送るのは、ユーザーがこのセッションで「送って」と答えたときだけ
2. 最初の報告に、上の PR の URL をそのまま書く。タグを読めない場面でも、親の `watch-children` が PR のリポジトリを決められるようにするため
3. PR のイベントで起こされたときは、ユーザーの答えは無いものとして扱う。会話に残った前の「送って」を、今の答えにしない。次のどれかに当たるときだけ `review-pr` を回す
    - PR がマージか Close された（`review-pr` が終わりを報告する。その後 `unsubscribe_pr_activity` で見張りを外す）
    - 自分の送ったレビュー（数え方は `review-pr` の手順1）があり、今 `requested_reviewers` にいて、その頼み直しの時刻より後に、このセッションでまだ `review-pr` を回していない（頼み直された）
        - 頼み直しの時刻は、`gh api 'repos/<owner>/<repo>/issues/<番号>/timeline?per_page=100'` の `event` が `review_requested` で `requested_reviewer.login` が自分のもののうち、最後の `created_at`（100件を超えたら `&page=2` 以降も読む）
    - 下書きも送ったレビューも無く、このセッションで `review-pr` を最後まで回したことがまだ無いか、最後まで回したときから head が変わっている
    - どれにも当たらなければ回さない。同じ状態のまま、CI やコメントのたびにレビューし直さないため
4. ユーザーが見送ると答えたら、`unsubscribe_pr_activity` で見張りを外し、以後は起こされても回さない
5. セッションを閉じるのは親。自分で閉じなくてよい

## レビューに使う決まり

`review-pr` の判定のサブエージェントを立てるとき、依頼文に次を全部足す。盲検レビューと再レビューのサブエージェントには「コメントの言語」の見出しの中身だけを渡す（作者を知ると盲検が崩れるため）。「送るときの本文」は送信に使う。

<レビューに使う決まり。無ければ「なし」>
