---
name: design-to-merge
description: 設計1件を、設計のレビューから PR のマージまで1つのセッションで運ぶ。review-design → implement-to-pr → pr-to-merge を順に呼び、レビュー待ちは gh event listen で待つ。PR がまだ無い設計かチケットを渡されて「マージまで全部やって」「設計からマージまで進めて」と頼まれたときに起動。PR が既にあるなら pr-to-merge。
user-invocable: true
---

# design-to-merge（設計からマージまで運ぶ）

3つのスキルを順に呼ぶだけの運び役。何をどう判定するかは、呼ぶ先のスキルが持つ。

- 入力: 設計か、設計の元になる依頼（チケット・Issue・Markdown のどれか）
- 出口: 設計が決めた PR の全部がマージされた状態。または、ユーザーの番になって止まり、報告した状態
- ユーザーの番で止まるのは、ユーザーの答えを待つとき: 呼んだ先のスキルの問い（`write-design` の書かない提案と spec の確かめ、`review-design` の問い、`implement-to-pr` の差し戻し、`pr-to-merge` の返信の下書き・マージの GO）と、CLAUDE.md が毎回聞くと決めているもの。答えが来たら、止まった段から続ける
    - 段の終わりの報告（`write-design` の手順6の「渡す」など）では止まらずに、次の段に渡す。Open questions は `review-design` が問いとして出し直す
- 手元の CLI のセッションで回す。待つのは Bash の `run_in_background` で、終わればハーネスがこのセッションを起こす

## 1. 設計を通す

- 設計が無ければ、依頼を入力に `write-design` で書く
- 設計に `review-design` の通過の記録の1行があれば、手順2へ。今の本文と一致するかは `implement-to-pr` の関門1が確かめ、合わなければ `review-design` に戻すよう返してくる
- 記録が無ければ `review-design` を回す

**完了条件**: 設計に通過の記録がある。

## 2. PR を Open にする

`implement-to-pr` を、通った設計で回す。

**完了条件**: 設計が決めた PR の全部が Open で、レビュアーが付いている（リポジトリかユーザーの決まりが、マージに Approve を要らないとしていれば、レビュアーは要らない）。

## 3. マージまで運ぶ

PR を設計のマージ順に取り、`pr-to-merge` を回す。止まった理由で次を決める。

- マージした → 次の PR へ
- レビュアー・ボット・CI の番 → 下の「待つ」で待ちながら、次の PR へ
- ユーザーの番 → その PR は置いて、次の PR へ。ユーザーの番の PR は手順4でまとめて報告する
- 設計が順番の縛りを決めた PR は、前の PR がマージされるまで `pr-to-merge` を回さない（`pr-to-merge` の条件5）

どの PR も待つかユーザーの番になったら、手順4で報告する。待っている PR は、報告の後も待ち続ける。

### 待つ

`gh event listen` で、PR に出来事が起きるまで待つ。待つ PR ごとに1つ流す。出来事の種類は選ばない。読み直すのは `pr-to-merge` の仕事。

```bash
gh event listen --resource <PR の URL> --timeout 23h \
  --event com.github.pull_request.review.submitted.v1,com.github.pull_request.state.changed.v1,com.github.pull_request.head.changed.v1,com.github.pull_request.merge_conflict.v1,com.github.pull_request.check_suite.status.changed.v1
```

- Bash の `run_in_background: true` で流す。購読は24時間で切れるので `--timeout 23h` にする
- 流し始める前の出来事は届かない。流すたびに、出力のファイルに `Listening for events.` の行が出るのを Monitor で待ち、出たら `pr-to-merge` を1回回す。またレビュアー・ボット・CI の番で止まったら、listen はそのまま待たせる。それ以外で止まったら、listen を TaskStop で止める
- 終わったときの終了コードで決める
    - 0（出来事が来た）・8（時間切れ）→ 同じコマンドで流し直す。流し直した後の `pr-to-merge` が、出来事も、出来事に含まれない PR 全体へのコメント（行に付かないもの）も拾う
    - それ以外 → 出力を添えて報告して止まる
- 自分の push でも listen は終わる。`pr-to-merge` を回している間に終わったら、回し終えてから流し直す
- ユーザーの番で止まっていた PR は、答えが来たら次のようにしてから `pr-to-merge` を回す
    - 返信の下書きに OK → OK をもらった文面のまま投稿する
    - マージの GO → その起動では GO を受けたものとしてマージする。見せたときから `head.sha` が変わっていたら、GO を聞き直す

**完了条件**: 全部の PR がマージされた。または、ユーザーの番で止まる理由がある。

## 4. 報告

- PR ごとに、URL・状態（マージ済み・レビュー待ち・ユーザーの番）・止まった段と理由
- ユーザーの番なら、何を決めてほしいか。呼んだ先のスキルが出した下書きと問いを、そのまま貼れる形で添える
