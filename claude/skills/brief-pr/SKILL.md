---
name: brief-pr
description: 他人のPRのブリーフを作る。レビュー前に、要旨（何を・なぜ・どうやって）、変更の地図（コールスタック）、コードを読む前提をまとめる。「PR読み解いて」「このPRの意図は」で起動。
user-invocable: true
allowed-tools: Bash(gh api repos*), Bash(ghq list*), Bash(git fetch*), Bash(git show*), Bash(git grep*), Bash(git log*), Bash(git diff*), Bash(cp ~/.claude/skills/brief-pr/brief.css *), Read, Grep, Glob, Write, Artifact, mcp__claude-artifacts__guide, mcp__claude-artifacts__publish_files
---

# brief-pr

レビュアーがPRを読み始める前に渡す**ブリーフ**を作る。中身は**要旨**（何を・なぜ・どうやって）、変更の**地図**、コードを読む**前提**の3つ。主役は要旨で、レビュアーは要旨だけ読んでコードに入れる。地図と前提は、コードを読みながら引く資料。ブリーフを読んでからコードを読むほうが、いきなりコードを読むより速く正しく理解できれば、役目を果たしている。

ブリーフは理解の下地で、判断はレビュアーに残す。品質・性能・規約・作者の進め方（PRの分け方・マージ順）の評価はブリーフに入れない。評価が混ざると、レビュアーはまずその真偽を確かめることになり、コードより読むのが重くなる。

ブリーフの全文は**出典**か**推測**のどちらかに属する。出典は引用元（PR本文・チケット・コミット・`file:line`）を添え、推測は推測と明記する。意図が書かれていない箇所を推測で埋めて断定すると、レビュアーは作者と違う前提でコードを読むことになる。

結果は Artifact（claude.ai 上の非公開ページ）で返す。PR・チケットへの書き込みはしない。

## 入力

PRのURLか番号。無ければどのPRか聞いてから始める。

`gh` は `gh api` の REST で打つ。クラウドのセッションは `gh pr` と GraphQL を断るため。下にない REST の形は `~/.claude/skills/create-pr/references/cloud-rest.md`（以下「REST の表」）。`{owner}/{repo}` は PR のリポジトリ、`<N>` は PR の番号。一覧は `per_page=100&page=<p>` で、100件未満のページまで読む。

## 手順

### 1. 意図を集める

```bash
gh api repos/{owner}/{repo}/pulls/<N> --jq '{url: .html_url, number, head_sha: .head.sha, head_ref: .head.ref, base_ref: .base.ref, title, body, author: .user.login, changed_files}'
gh api "repos/{owner}/{repo}/pulls/<N>/commits?per_page=100&page=<p>" --jq '.[] | {sha: .sha[0:9], subject: (.commit.message | split("\n")[0])}'
gh api "repos/{owner}/{repo}/pulls/<N>/files?per_page=100&page=<p>" --jq '.[] | {filename, status, additions, deletions}'
gh api "repos/{owner}/{repo}/issues/<N>/comments?per_page=100&page=<p>"
gh api "repos/{owner}/{repo}/pulls/<N>/reviews?per_page=100&page=<p>"
```

CI の結果は、REST の表の「CI を読む」で `head_sha` の check-run と commit status を読む。

- **本文に出てくるPR番号・issue・チケットを1段たどる**（issue は `gh api repos/{owner}/{repo}/issues/<番号>`）。「Follow-up to #N」の前段PRには、今回の変更が埋めようとしている穴が書かれていることが多い。別チケットで削除や置き換えが決まっているコードも、ここで分かる
- Linear は PR に linkback コメント（author `linear`）でチケット本文を貼る。チケット上のコメント・議論まで要るときは Linear のツールで取る

**完了条件**: 本文から参照されているPR・チケットを全件読んだか、読めなかったものを理由つきで列挙できている。

### 2. PRのコードを手元に置く

呼び出し元は差分に出てこないため、リポジトリ全体を PR head の状態で読む。

1. ローカル clone を探す（カレントリポジトリ、または `ghq list -p | grep <repo>`）。無ければ clone してよいかユーザーに聞く。断られたら差分だけで進め、地図に「呼び出し元は未確認」と書く
2. 作業ツリーを動かさずに head を取る:
   ```bash
   git fetch origin pull/<N>/head:refs/remotes/pr/<N> <base>
   ```
3. 以降は `git show pr/<N>:<path>` と `git grep <pattern> pr/<N> -- <dir>` で PR 時点のコードを読む

**完了条件**: `pr/<N>` の ref からファイルを読めて、grep も通る。

### 3. 地図を描き、前提を拾う

変更されたシンボルごとに、**入口（ルート・ハンドラ・公開API・ジョブ等）から変更箇所までの呼び出し経路**をたどる。上方向は `git grep` で呼び出し元を、下方向は変更箇所が呼んでいる先を読む。

- 経路をツリーで書き、変更ノードに印を付ける（変更前→変更後の振る舞いを一言添える）
- コメント・JSDoc だけの変更、リネーム、生成物、フォーマット、テストは付随的な変更として分けておく

地図を描きながら、**前提**を拾う。前提とは、知らずに読むとコードを読み違える事実のこと。例えば:

- 値の出どころが見た目と違う（「ランクは参加中の行でなく、精算の記録から読む」）
- 変更箇所が差分の外の振る舞いに依存している（「精算は参加者ゼロの日に行を書かない」）
- 近く消える予定のコード（別チケットで削除が決まっている等）。軽く読めば十分だと添える

本文の説明は、コードと合っているのを確かめてから前提として使う。合っていなくて読み違いにつながるものは、コードの実際のほうを前提として書く。

**完了条件**: 変更ファイルが全部、どれかの経路に載っているか付随的な変更に分類されている。拾った前提がそれぞれ出典か `file:line` を持っている。

### 4. ブリーフを Artifact で返す

見た目はこのスキルに同梱の `brief.css` で決まっている。色のトークンもダークモードも入っているので、artifact-design は読まずに中身だけを書く（公開の道の案内は読む: `Artifact` ツールなら quickstart、claude-artifacts の MCP なら `guide` の pages の節。読まないのは artifact-design だけ）。

1. `brief.css` をスクラッチパッドにコピーする: `cp ~/.claude/skills/brief-pr/brief.css <scratchpad>/brief.css`
2. 下の骨組みに沿って、スクラッチパッドの `brief-pr-<repo>-<N>.html` を書く。`<style>` は書かない
3. 公開する。同じセッションで同じPRを作り直すときは同じ Artifact に再公開し、URL を保つ
    - `Artifact` ツールがあれば、`files: {"brief.css": "<scratchpad>/brief.css"}` を付けて公開する。再公開は同じパスで
    - 無ければ claude-artifacts の MCP で公開する。初回は `guide` の pages の節を読んでから `publish_files` に `{"as": "index.html", "path": "<scratchpad>/brief-pr-<repo>-<N>.html"}` と `{"as": "brief.css", "path": "<scratchpad>/brief.css"}` を渡す。再公開は返った `slug` と `version` を `slug`・`base_version` に渡す
    - どちらも無ければ公開せずに、HTML のパスを会話に返す

```html
<title>PR <N> ブリーフ</title>
<link rel="stylesheet" href="brief.css">
<main>
  <header>
    <p class="kicker"><owner>/<repo> · レビュー前のブリーフ</p>
    <h1><a href="<PR URL>">#<N></a> <PRタイトル></h1>
  </header>
  <section>
    <h2>要旨</h2>
    <div class="gist">
      <div><h3>何を</h3><p>…</p></div>
      <div><h3>なぜ</h3><p>…</p></div>
      <div><h3>どうやって</h3><p>…</p></div>
      <p class="source">出典：…</p>
    </div>
  </section>
  <section>
    <h2>変更の地図</h2>
    <div class="tree"><pre>入口
└─ <mark>変更ノード</mark>  <a href="…">file:line</a>  <span class="note">前: … → 後: …</span></pre></div>
    <p>付随的な変更：</p><ul><li>…</li></ul>
  </section>
  <section>
    <h2>読む前に知っておくこと</h2>
    <div class="premise"><strong>見出し1文</strong><ul><li>…</li></ul></div>
  </section>
  <section><h2>聞くこと</h2><ul><li>…</li></ul></section>
  <section>
    <h2>PRの情報</h2>
    <dl><dt>作者</dt><dd>…</dd><dt>ブランチ</dt><dd>base ← head</dd><dt>規模</dt><dd>…</dd><dt>CI</dt><dd>…</dd><dt>head</dt><dd><code>…</code></dd></dl>
  </section>
</main>
```

ページの節は次の順。

- **タイトル**: PR番号・タイトル（PRへのリンク）
- **要旨**: 下の「要旨の書き方」に従う
- **変更の地図**: 入口→変更ノードのツリー。変更ノードを強調し、変更前→変更後の振る舞いを一言添える。付随的な変更は末尾にまとめる
- **読む前に知っておくこと**: 手順3で拾った前提。下の「前提の書き方」に従う
- **聞くこと**: コードと出典を読んでも意図が分からず、作者に確かめないと理解が進まない箇所。無ければ節ごと省く
- **PRの情報**: 作者・base ← head・CI の結果・規模

地図から下の分量は前提の数で決まる。差分より短く読めるページにする。短くするときは地図のノードと前提の項目の数を減らし、残した項目は書き切る。

#### 要旨の書き方

要旨は3つの小見出しで書く。

- **何を**: 何が変わるか。変更の種類を最初に言い切る（「APIを1本足すだけ」「挙動を変えないコードの移動」「表を2つ足す」）。このPRに入っていないものも言う（「画面は別のPR」「書き込みは無い」）。
- **なぜ**: 今だれが何に困っていて、このPRで何ができるようになるか。背景を起きた順に書く。
- **どうやって**: 実装の方針。変更の種類に合わせて書く。新しい処理なら、データをどこから取り、どう加工して、どこへ返すか。コードの移動なら、何をどこへ移し、何を元の場所に残したか。既存の何を使い回したかと、作者が選んだやり方の理由（本文にあれば）も書く。

文の作り:

- 1文に言うことは1つ。背景が3段あれば3文に切る。
- 平易な言葉で言ってから、識別子（表・関数・パス・チケット番号）を括弧で添える。識別子は1文に1つまで。
  - 例:「配った記録の表（`account_league_bonus_grant`）から、シーズンごとの結果を読む。」
- 出典は要旨の最後に1行でまとめる。推測が混ざる文にだけ、その文に（推測）と付ける。

**完了条件**: 要旨だけを読んだ人が、何のためのPRで、何を足して、どう作ったかを自分の言葉で言える。このリポジトリの表や関数の名前を知らない人でも読める。

#### 前提の書き方

1項目は太字の見出し1文。それで言い切れない項目は、下に箇条書きを足す。長さは内容で決める。文の作りは要旨と同じ。

- **比べる言葉には相手を書く**。「今までの」「新しい」「同じ」「別の」を使うときは、比べる相手を名前か、具体的な日付・値で書く。
  - 例:「今までのレポート」→「このPRより前のシーズンレポート（`fetchLeagueSeasonReport`）」。「もっと新しい日」→「10/16 以降の日」
- **違いを言う項目には、答えが分かれる場面を1つ書く**。どんな入力で結果がどう分かれ、利用者に何が見えるかまで書く。
  - 例:「10/15 の集計が飛ばされ、10/16 の集計だけ完了した場合。レポートの判定は『済み』、ワーカーの判定は『まだ』のままで、そのシーズンは全員が計測中になる。」

**完了条件**: このPRのコードを読んでいない人が各項目を読んで、文中の言葉が何を指すかを全部言える。

#### ページで守ること

- `file:line` は PR head のコミットに固定した GitHub リンクにする（`<repo URL>/blob/<head_sha>/<path>#L<line>`）。ブランチ名で張ると、後の push で行がずれる
- 推測は出典つきの記述と見た目で区別する（`<span class="guess">推測</span>` を付ける）

**完了条件**: Artifact の公開の結果にリンクが返っている。公開の道が無かったときは、HTML のパスを返した。

会話には、Artifact のリンク、要旨の全文、聞くことの件数を返す。
