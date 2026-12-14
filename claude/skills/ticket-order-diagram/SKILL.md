---
name: ticket-order-diagram
description: Linear の親チケットの本文に、子チケットの出す順番・状態・担当・PR を箱と矢印で描いた図（PNG）を置き、最新に保つ。「順番の図を最新にして」「チケットの図を作って」で起動。update-ticket が本文に `*-order-v<N>.png` の図があるチケットを更新したとき、create-pr が PR を作ったとき、pr-to-merge が PR をマージしたときにも呼ぶ。
user-invocable: true
---

# ticket-order-diagram

親チケットの子が増えると、どれが何を待っていて、誰の番で、どこまで出たかが本文の箇条だけでは追えなくなる。図は HTML（SVG）で描き、撮った PNG を本文に貼る。HTML がデータの正本で、直すのはいつも HTML のデータだけ。

対象は Linear の本文だけ。撮るのに `agent-browser` を使う。無い環境なら、そう1行返して終える。

## 引数

- 親チケットの ID か URL、または PR の URL（必須）

### PR の URL で呼ばれたとき

create-pr と pr-to-merge は、PR の URL を渡して呼ぶ。この道では、ユーザーに何も聞かずに最後まで進める。直せないと分かった時点で、何もしないか1行返して終える（呼び出し元はその先を続ける）。

a. shu・Linear MCP・`agent-browser` のどれかが無い環境なら、何もせずに終える
b. チケットの ID を取る。PR のタイトルにある `<英字>-<数字>:` の形（例: `ABC-123:`。ID の直後にコロン）、無ければブランチ名の先頭の `<英字>-<数字>` の形（例: `abc-123`）を、大文字にして使う。どちらにも無いか、`get_issue` で見つからなければ、何もせずに終える
c. そのチケットの `get_issue` の `parentId` をたどり、2段上まで親の本文を読む。本文に `*-order-v<N>.png` の画像がある最初の親を、この回の親にする
d. 2段上までに図が無ければ、何もせずに終える。図を新しく作るのは、ユーザーが親を名指しして頼んだときだけ
e. 下の手順1に入る前に、下の手順2の探し方で前回の HTML があるかを見る。無ければ、図は直さずに、そう1行返して終える

呼び出し元の PR は、Linear の attachments にまだ出ていなくても（作った直後は連携が遅れる）、b のチケットの PR として図に載せる。

`<name>` は図の名前。本文の今の図のファイル名 `<name>-order-v<N>.png` から取る（例: `user-settings`）。本文に図が無い初回は、親チケットの題から短い英語の kebab-case で決める。`<name>` は Linear に上げる画像の名前にだけ使う。手元と shu の HTML・PNG は、前回のファイル名をそのまま使う（初回は `<name>-order.html`）。

## 1. 今の状態を集める

- 親の本文を `get_issue(<親>)` で読む。本文に図が無い初回は、どの見出しの下に図を置くかを、ここでユーザーに聞く（推しの見出しを添える）。shu が無い環境なら、図の元の HTML の置き場所も同じ問いで聞く（手順6で使う）
- 親の子を `list_issues(parentId: <親>)` で引く。孫は子ごとにもう一度引く（`get_issue` には子が出ない）
- 子と孫ごとに `get_issue(<ID>, includeRelations: true)` で attachments と blocks / blockedBy を読む
- PR は、本文の箇条に出てくるものと、子と孫の attachments にある GitHub の PR を全部見る。状態は PR の URL の owner/repo で `gh api repos/<owner>/<repo>/pulls/<番号> --jq '{state,draft,merged_at}'` を引く（クラウドのセッションは `gh pr view` が通らない）
- 本文の箇条に無い子は、手順5で本文に箇条を足す。図に無い子は、手順3で前回の `N` と比べて箱を足す

箱の種類は Linear の状態で決める。

- Done → `done`、In Review → `review`、それ以外の未完了（Backlog・Todo・In Progress）→ `todo`
- PR がマージ済みの子は、Linear の状態が Done に動く前でも `done` にする（マージの直後は、GitHub との連携が状態を動かすまでの間がある）
- Canceled と Duplicate は載せない
- PR の行は、PR の状態を open →「レビュー中」、draft →「下書き」、merged →「マージ済み」と書く（例: `#123 マージ済み`）
- 子が自分では PR を持たず、その孫の2枚以上がそれぞれ PR を持つとき（例: アプリの子の下に KMM・Android・iOS の孫）は、子の箱を置かず、その子の孫を全部（PR の無い孫も）1枚ずつ箱にする。1箱にまとめると、孫どうしの待つ関係が図から消える
  - 子が待つ相手からの矢印は、ほかの孫を待たない孫へ引く。子を待つ箱への矢印は、ほかの孫に待たれない孫から引く
  - 前回の `N` にその子の箱があれば消し、その箱に付いていた矢印を上のとおり孫に付け替える
- それ以外の孫は箱にしない。親の箱の PR の行に「子 <孫の ID> の #<PR> <上の書き方の状態>」の形で書く（例: `子 ABC-12 の #34 下書き`）

完了: 載せる全チケットについて、種類・担当・PR の番号と状態・待っている相手が手元にある。

## 2. 図の元の HTML を用意する

- 前回の HTML を探す。shu があれば `shu find --ref linear:<親>` でタスクを引き、`shu path <task>` の下の artifacts にある `*-order.html` を、同じファイル名のまま scratchpad にコピーする
- 見つからなければ [references/template.html](references/template.html) を `<name>-order.html` として scratchpad にコピーする
- 前回の HTML の変数が template と違えば（`HEAD` が無いなど）、template に移さず前回の書き方のまま直す。図を広げるときは、その HTML に書いてある幅・高さの数字を上げる

完了: scratchpad に HTML がある。

## 3. データを直す

HTML の `<script>` の先頭にあるデータを直す。

- `UPDATED`: 今日の日付（`YYYY-MM-DD`）。図の右上と凡例の「〜時点」の両方がこれを読む
- `N`: 箱。1つが `[x, y, ID, 題, 説明1, 説明2, PR の行, 担当, 種類]`
  - 種類は手順1で決めたもの。他チームのチケットを参考に出すなら `app`（点線）
  - 担当が決まっていなければ `未定`
  - 座標は手で置く。待つ側を、待たれる側より右の列に置く。誰も待たず誰にも待たれない箱は「他を待たずに進められるもの」の列に置く
- `E`: 矢印。`["待たれる箱のキー", "待つ箱のキー"]`。待つ関係は、Linear の blocks / blockedBy と、本文の「〜の後」の記述から取る。待たれる側が Done になっても矢印は残す（出した順番の記録になる）
- `OAS`: API の形（リクエスト・レスポンスの項目や入口）が変わるチケットの ID。青い印が付く。無ければ空の `Set`
- `HEAD`・`SIZE`・`SPLIT`・`LEGEND`: 見出しと図の大きさ。箱を足して凡例や下端にかかったら動かす

完了: 手順1で集めた全チケットが `N` に入り、待つ関係が全部 `E` にあり、`UPDATED` が今日。

## 4. 撮って確かめる

```bash
agent-browser set viewport 1400 1000
# sleep は Web フォント（Noto Sans JP）の読み込みを待つ
agent-browser open "file://<scratchpad>/<html>" && sleep 2 && agent-browser screenshot "#fig" <scratchpad>/<html の拡張子を .png にした名前>
agent-browser close
```

- ビューポートが小さいと図の下が切れる。図を縦に伸ばしたら、`viewport` の高さも上げる
- 撮った PNG を Read で開き、文字の重なり、箱のはみ出し、矢印が箱を突き抜けていないか、字が Noto Sans JP でない代わりのフォントになっていないかを見る。崩れていたら直して撮り直す

完了: 最後に撮った PNG に全部の箱と凡例が切れずに入り、重なりが無い。

## 5. Linear に上げて本文を差し替える

1. PNG の大きさを撮った後に `wc -c < <png>` で測る。撮り直したら測り直す（`prepare_file_upload` に渡すサイズが1バイトでも違うと、アップロードは 400 `EntityTooLarge` で落ちる）
2. Linear MCP の `prepare_file_upload` を呼ぶ。ファイル名は `<name>-order-v<N>.png`。`N` は本文の今の図の番号に1を足したもの（初回は1）。update-ticket はこの名前で図を見つける
3. すぐに `curl -sS -o /dev/null -w "%{http_code}\n" -X PUT --data-binary @<png>` に、返ってきた headers を全部そのまま `-H` で付けて送る。署名付きの URL は60秒で切れる。`ax` はバイナリを送れない
4. 200 が返ったら、`save_issue` の `patch` 1回で本文を直す
   - 画像の差し替えは `replace_range`。`from` は今の図のタグの書き出し `<linear-image>{"type":"image","attrs":{"src":"https://uploads.linear.app/…` を、src の `?` の手前まで（ほかの画像と区別するため）。`to` は画像の次の段落の書き出し。`new_string` は返ってきた markdown と空行
   - 初回は、手順1で聞いた見出しの直後に `insert_after` で置く
   - 本文に「〜時点」の日付や、各チケットの状態（レビュー中・マージ済み）を書いた箇条があれば、図に合わせる
   - 本文の箇条に無かった子には、待つ相手と同じ節に、隣の箇条と同じ形で箇条を1つ足す

完了: 保存の結果の本文で、画像の alt が新しいファイル名になり、箇条の状態が図と一致し、触っていない節が残っている。

## 6. 元の HTML を残す

shu があれば、HTML と PNG を手順2・4のファイル名のまま `shu artifact <task> <file> --force` で保存し（前回と同じ名前なので上書きになる）、`shu log` に何を変えたかを1行書く。shu が無い環境（クラウドのセッション）では、手順1で聞いた場所に HTML と PNG を置いて終える。HTML が残らないと、次の回は手順2で template から作り直すことになる。
