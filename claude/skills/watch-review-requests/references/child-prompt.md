<owner>/<repo> の PR #<番号>（ https://github.com/<owner>/<repo>/pull/<番号> ）のレビューを頼まれた。レビュアーとして、この PR をマージか Close まで持ってほしい。

## 準備

1. `review-pr` のスキルが無ければ、dotfiles を clone してスキルを張る（Public なので `add_repo` は要らない）

    ```bash
    git clone --depth 1 <dotfiles の clone 元> ~/dotfiles
    mkdir -p ~/.claude/skills && for s in ~/dotfiles/claude/skills/*; do ln -sfn "$s" ~/.claude/skills/"$(basename "$s")"; done
    ```

    - clone が拒否されたら、止まって親に `send_message`（`session_id: "@parent"`）で理由を伝える
    - スキルの一覧はセッションの開始時に読まれるので、張った後も Skill ツールからは呼べない。`review-pr` とその中で「Skill ツールで `<名前>` を呼ぶ」とある所は、`~/.claude/skills/<名前>/SKILL.md` を読んで従う。サブエージェントに頼むときも、依頼文にそう書く
    - `review-pr` がユーザーの決まり（`CLAUDE.md`）を読む所は、`~/dotfiles/claude/CLAUDE.md` と下の「レビューに使う決まり」を読む
2. 作業ディレクトリは <owner>/<repo> の clone
3. `subscribe_pr_activity` で PR #<番号> を見張る。頼み直しや push で起きるため、レビューより先に始める

## やること

1. `review-pr` で PR #<番号> を回す。下書きを置いたら止まる。送るのは、ユーザーがこのセッションで「送って」と答えたときだけ
2. 最初の報告に、上の PR の URL をそのまま書く。親の `watch-children` は、子の発言に出た URL から PR のリポジトリを読む
3. PR のイベントで起こされたときは、ユーザーの答えは無いものとして扱う。会話に残った前の「送って」を、今の答えにしない。`review-pr` を回すのは次のどちらかのときだけ
    - 自分がレビューを送った後に、`requested_reviewers` に戻っている（頼み直された）
    - 下書きも送ったレビューも無く、PR の head が前に `review-pr` を回したときと変わっている
    - CI・コメントだけのイベントでは回さない。指摘0件で下書きを置かなかった PR を、イベントのたびに最初からレビューし直さないため
4. ユーザーが見送ると答えたら、`unsubscribe_pr_activity` で見張りを外し、以後は起こされても回さない
5. セッションを閉じるのは親。自分で閉じなくてよい

## レビューに使う決まり

`review-pr` の判定のサブエージェントを立てるとき、依頼文に次を足す。盲検レビューのサブエージェントには渡さない（作者を知ると盲検が崩れるため）。コメントの言語と送るときの本文の決まりは、下書きと送信にも使う。

<レビューに使う決まり。無ければ「なし」>
