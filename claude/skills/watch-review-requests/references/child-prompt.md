<owner>/<repo> の PR #<番号> のレビューを頼まれた。レビュアーとして、この PR をマージか Close まで持ってほしい。

## 準備

- `review-pr` のスキルが無ければ、dotfiles を clone して、その SKILL.md を読んで手順に従う（`add_repo` は使わない。Public なので clone で足りる）
    - `git clone --depth 1 <dotfiles の clone 元> ~/dotfiles` → `~/dotfiles/claude/skills/review-pr/SKILL.md`。references も同じフォルダにある
    - clone が拒否されたら、止まって親に `send_message`（`session_id: "@parent"`）で理由を伝える
- 作業ディレクトリは <owner>/<repo> の clone

## やること

1. `review-pr` で PR #<番号> を回す。下書きを置いたら止まる。送るのは、ユーザーがこのセッションで「送って」と答えたときだけ
2. `subscribe_pr_activity` で PR #<番号> を見張る
3. イベントで起こされたら、`review-pr` をもう一度回す
4. セッションを閉じるのは親。自分で閉じなくてよい

## 判定の係に渡す文脈

`review-pr` の判定の係を立てるとき、依頼文に次を足す。盲検レビューの係には渡さない（作者を知ると盲検が崩れるため）。

<判定の係に渡す文脈。無ければ「なし」>
