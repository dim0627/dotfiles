---
name: create-pr
description: 現在のブランチからプルリクエストを作成する。PR を作る場面では、/create-pr と打たれていなくても常にこのスキルで作る（gh pr create を直接打つと、--body がリポジトリの PR テンプレートを黙って上書きする）。テンプレートに沿った本文・ブランチの確認・ボットのレビュー待ちまでを含む
user-invocable: true
allowed-tools: Bash(git status*), Bash(git push*), Bash(git checkout -b *), Bash(gh pr create*), Bash(git log *), Bash(git diff *), Bash(git add *), Bash(git commit *), Bash(git merge-base *), Bash(gh pr edit *), Bash(gh label list*), Bash(gh label create *), Bash(gh repo view*), Bash(gh api *)
---

クラウドのセッションは `gh api` の REST しか通さない。このスキルの `gh pr`・`gh label`・`gh repo` は、`~/.claude/skills/create-pr/references/cloud-rest.md` の REST の形で打つ。

## 現在の状態

- **未コミットの変更**:
!`git status`

- **現在のブランチ**:
!`git rev-parse --abbrev-ref HEAD`

- **デフォルトブランチ参照**:
!`git symbolic-ref refs/remotes/origin/HEAD`

## 手順

### 1. デフォルトブランチから分岐しているか確認

上記「デフォルトブランチ参照」からデフォルトブランチ名を特定する（例: `refs/remotes/origin/main` → `main`）。

現在のブランチがデフォルトブランチから直接分岐しているか確認する:
- ユーザーから明示的に別ブランチからの分岐を指示されている場合は、この手順を飛ばす
- `git merge-base --is-ancestor <デフォルトブランチ> HEAD` が成功すればOK
- 失敗したら、デフォルトブランチ起点でないと警告し、続行するか確認して終了

### 2. デフォルトブランチ上にいる場合

デフォルトブランチ上にいる場合は、適切なブランチ名を提案して `git checkout -b <ブランチ名>` で新しいブランチを作成する。

### 3. 未コミットの変更がある場合

未コミットの変更がある場合は、差分を確認して適切なメッセージでコミットを作成する。コミットメッセージはリポジトリの既存スタイルに合わせ、HEREDOC 形式で渡す。末尾の帰属表示の行は、ハーネスがその会話で指定した行をそのまま付ける。

### 4. 変更内容の分析

以下のコマンドでコミット一覧と差分を取得する:
- `git log <デフォルトブランチ>..HEAD --oneline`
- `git diff <デフォルトブランチ>...HEAD`

**完了条件**: 変更の目的と影響範囲を、PR のタイトルと本文に書ける形で言える。

### 5. リモートにプッシュ

`git push -u origin <ブランチ名>` でリモートにプッシュする。

### 6. PR作成

まずリポジトリのPRテンプレートを確認する:

```bash
ls .github/PULL_REQUEST_TEMPLATE.md .github/pull_request_template.md docs/pull_request_template.md 2>/dev/null | head -1
```

テンプレートがあれば、その構造・見出し・チェックリストを完全踏襲してPR本文を作成する。本文の型を定める他のどの指示よりも、リポジトリのテンプレートが優先する。

テンプレートが無ければ、ユーザーかリポジトリの決まり（CLAUDE.md・AGENTS.md）にある本文の形に従う。それも無ければ「概要・変更点・確認したこと」の3節で書く。

タイトルは70文字以内で簡潔に。本文は HEREDOC 形式で渡し、末尾にはハーネスがその会話で指定した PR 用の帰属表示をそのまま付ける:

```bash
gh pr create --title "タイトル" --body "$(cat <<'EOF'
<本文>

<ハーネスが指定した帰属表示>
EOF
)"
```

### 7. 動作確認が残る場合の目印

作業中に自分で実行・観測して確かめられなかったことがあれば、PR に目印を付けてユーザーに渡す。例: 画面の見た目や操作、本番・ステージングでしか起きない挙動、手元で流せず CI にも無いテスト、外部サービスとの実際の疎通。テストが通っただけで挙動を見ていないものも含める。全部確かめられたなら、この手順を飛ばす。

1. 本文に、確かめる手順を1項目1行のチェックリスト（`- [ ]`）で書く。テンプレートに動作確認の節があればそこへ、無ければ「手動での動作確認」の節を足す。リポジトリの決まりが本文の節を決めていても、この節は足す。各項目は、何をして何が見えれば OK かまで書く
2. ラベル `needs-manual-check` を付ける。目印はラベルだけにする（確認後にユーザーが外せば跡が残らない）

ラベルはリポジトリにあるときだけ付ける。自分がオーナーのリポジトリなら作ってから付ける。どちらでもなければチェックリストだけにして、ラベルを付けなかったことを報告で伝える:

```bash
gh label list --search needs-manual-check --json name --jq '.[].name'
gh repo view --json owner --jq '.owner.login'   # gh api user --jq .login と同じなら自分のリポジトリ
gh label create needs-manual-check --color FBCA04 --description "Needs a manual check before merge"
gh pr edit <番号> --add-label needs-manual-check
```

### 8. 自動レビューを待って読む

レビューボットがあるリポジトリでは、PR を作ってから1〜2分後にボットの指摘が付く。作ったら次の作業に移るので、ここで待たないと誰も読まない。draft でも同じ。

```bash
python3 -I ~/.claude/skills/create-pr/scripts/pr-open-reviews.py <番号> --wait
```

レビューのチェックが終わるまで（最長5分）待ち、作者がまだ対応していない指摘を出す（何を数えるかはスクリプト冒頭のコメント）。待つので、Bash の timeout は 600000 にする。ボットへの返信は、直さないものも含めてそのまま投稿する（返信の無いスレッドは残りに数えられる）。人への返信は下書きを見せて止める。

結果は、1行目を見てから終了コードで決める（`gave up` の行は終了コード 0・1・2 と一緒に出る）:

- 1行目が `gave up waiting for: a review check to start`（`--since` 付きのときだけ出る）→ 頼み直しても新しいチェックが始まらなかった。待ち直さずに、`--wait` を付けずに流してその終了コードで決める。ラベル等で頼み直した後なら、「ボットのレビューは走らなかった」と PR 本文と報告に書く。push の後なら、ボットが最後に見たのは前の版だと報告に書く
- 1行目がそれ以外の `gave up waiting` → ボットのレビューが上限までに終わっていない。指摘の一覧が出ていても応えずに、同じ引数（`--since` を付けていたら同じ時刻）で1回だけ待ち直す。また同じなら報告して止まる
- 終了コード 0 → 残りは無い。1行目が `no review check` なら、このリポジトリにはレビューのボットがいない
- 終了コード 1 → 残りがある。1件ずつ直すか返信してから、もう一度流して 0 件を確かめる。直して push したなら、下の「頼み直して待つ」に従う
- 終了コード 3 → レビューのチェックが全部 skipped か neutral（CodeRabbit の rate limit など）で、ボットはこの PR を見ていない。「指摘0件」と報告しない。レビューを頼む方法がリポジトリにあれば（ラベル等）それで頼み、下の形で待ち直す。頼む方法が無いか、頼み直してもまた 3 なら、`--wait` を付けずに流してその終了コードで決め、「ボットのレビューは走らなかった」と PR 本文と報告に書く
- 終了コード 2 → stderr を読む。引数の誤りなら直して流す。`out of time` が入っていれば、待ちを使い切っているので流し直さずに報告して止まる。それ以外の `lookup failed` なら1回だけ流し直し、また 2 なら報告して止まる

#### 頼み直して待つ

頼み直して待つとき（ラベルを付け直す・直して push した後）は、頼む直前の時刻を `--since` に渡す。`--since` が無いと、新しい実行が登録されるまでの間、前の実行の終わったチェックを読んで「終わった」と返す。次の3行は1回の Bash の呼び出しで流す（変数は次の呼び出しに残らない）。時刻を `echo` で出しておくのは、待ち直すときに同じ時刻を書くため。

```bash
SINCE=$(date -u +%Y-%m-%dT%H:%M:%SZ); echo "$SINCE"
# ここでレビューを頼み直す（例: gh pr edit <番号> --add-label claude-review）
python3 -I ~/.claude/skills/create-pr/scripts/pr-open-reviews.py <番号> --wait --since "$SINCE"
```

push の後は、push を待ちと同じ呼び出しに入れない（push のフックが長いと、待ちが Bash の timeout を超える）。push の呼び出しで直前の時刻を出しておき（`SINCE=$(date -u +%Y-%m-%dT%H:%M:%SZ); echo "$SINCE"; git push`）、push が通ったのを確かめてから、出た時刻を `--since` に文字で書いて待つ。

最初の待ちが `no review check` だったリポジトリにはボットがいないので、頼み直さず、`--wait` を付けずに流す。

**完了条件**: `pr-open-reviews.py` の1行目が `gave up waiting` でなく終了コードが 0 だったか、上の分岐のどれかで止まった（止まった理由は手順10の報告に書く）。

### 9. 順番の図を更新する

`ticket-order-diagram` スキルを、作った PR の URL で呼ぶ。PR のチケットの親に順番の図があれば、その図に PR を載せる。図が無ければ何もせずに戻ってくる。

### 10. 結果報告

作成したPRのURLを報告する。手順9が図を直したか、直せないと返したなら、その1行を添える。手順8の結果（0件だった、または直した・返信した件数）を1行添える。動作確認の目印を付けたなら、確かめてほしい項目を1行ずつ添える。
