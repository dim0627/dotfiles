# 1時間ごとの見回りの予定

見回りのスキル（`watch-children`・`watch-review-requests`・`watch-my-prs`）を定期的に回すときの、予定の作り方。`<スキル名>` は呼び出し元のスキルの名前、prompt は呼び出し元の SKILL.md に書かれたもの。

- `mcp__claude-code-remote__create_trigger` でこのセッションに向けた予定を作る（`cron_expression: "CRON_TZ=Asia/Tokyo 0 7-20 * * 1-5"`、`persistent_session_id` と `create_new_session_on_fire` は渡さない）
    - 平日の7:00〜20:00（日本時間）に毎時1回起きる。夜と週末は、起きても変化が無いのを確かめるだけになるため。ほかの時間帯を頼まれたら、それに合わせる
- 作る前に `mcp__claude-code-remote__list_triggers` を全ページ引き、このセッションの予定があれば作らない。このセッションの予定は、`persistent_session_id` が自分の id（`mcp__claude-code-remote__get_session` を引数なしで引く）で、`enabled` が true、prompt に `<スキル名>` を含むもの。二重に作ると1時間に2回見回る
    - 引数付きで起動されて、予定の prompt がその引数と違えば、`mcp__claude-code-remote__update_trigger` で書き換える
- 予定が無い・止まっていると分かったら（「次はいつ？」と聞かれて引いたときも）、聞かずに作り直し、次の時刻（`next_run_at`）と一緒に報告する。予定が無いと、待っている子に誰も気づかない
- `/loop` は使わない。前に `/loop` で回していたセッションは、`CronList` に残っている見回りを `CronDelete` で止めてから予定を作る（残すと両方が見回る）。クラウドの親のセッションで、`/loop` の予定が知らないうちに消えていた（コンテナの作り直しで消えると見ている）。`create_trigger` の予定はサーバーにある
- 間隔の下限は1時間（それより短い cron は断られる）。もっと短く頼まれても、聞かずに1時間で作り、そう報告する
