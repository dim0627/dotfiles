#!/usr/bin/env python3
# Rex のタブ名に、ユーザーの返事を待っている間だけ 🔔 を付けるフック。Rex の外では何もしない。
#   付ける: Stop（最後の返答が質問で終わった）、PermissionRequest（許可待ち）
#   外す:   UserPromptSubmit・SessionEnd。許可待ちの分は、ツールが動き終わるか断られたときにも外す
# 質問の印は、バックグラウンドの通知で起きて質問の無い返答をしても残す（返事はまだ来ていないため）。
import json
import os
import pathlib
import re
import subprocess
import sys

MARK = "🔔 "
# watch-prs.py は先頭の 👀 だけを外すので、🔔 はその後ろに置く。
WATCH_MARK = "👀 "
# UserPromptSubmit は、バックグラウンドの完了や別のセッションからの連絡で起きたときも発火する。
AUTOMATIC_PROMPTS = ("<task-notification", "<agent-message", "Another Claude session sent a message:")
STATE_DIR = pathlib.Path.home() / ".cache/claude/rex-ask"


def asks(message: str) -> bool:
    """最後の段落に疑問符があるか。URL とコードの中の ? は数えない。"""
    text = re.sub(r"```.*?```|`[^`\n]*`|https?://\S+", " ", message, flags=re.S)
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    return bool(paragraphs) and re.search(r"？|\?(?=\W|$)", paragraphs[-1]) is not None


def decide(event: dict, current: str):
    """付けておく印の種類（"question"・"permission"・""）を返す。"""
    name = event.get("hook_event_name")
    if name == "UserPromptSubmit" and (event.get("prompt") or "").lstrip().startswith(AUTOMATIC_PROMPTS):
        return current
    if name in ("UserPromptSubmit", "SessionEnd"):
        return ""
    if event.get("agent_id"):
        return current
    if name == "Stop" and asks(event.get("last_assistant_message") or ""):
        return "question"
    if name == "PermissionRequest":
        return current or "permission"
    return "" if current == "permission" else current


def relabel(label: str, on: bool) -> str:
    watch = WATCH_MARK if label.startswith(WATCH_MARK) else ""
    return watch + (MARK if on else "") + label.removeprefix(WATCH_MARK).removeprefix(MARK)


def rex(*args: str) -> str:
    return subprocess.run(["rex", *args], capture_output=True, text=True, timeout=3, check=True).stdout


def main() -> None:
    block = os.environ.get("REX_BLOCK")
    if not block:
        return
    event = json.load(sys.stdin)
    path = STATE_DIR / block.replace(":", "-")
    # 付けたタブを覚えておく。ペインが別のタブへ移っても、付けた所から外すため。
    kind, _, tab = path.read_text(encoding="utf-8").partition(" ") if path.exists() else ("", "", "")
    wanted = decide(event, kind)
    if not kind and not wanted:
        return
    tab = tab or json.loads(rex("whoami", "--json"))["window_id"]
    label = json.loads(rex("window", "inspect", tab, "--json"))["label"]
    if relabel(label, bool(wanted)) != label:
        rex("window", "rename", tab, relabel(label, bool(wanted)))
    if wanted:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{wanted} {tab}", encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    # 印が付かないだけで済むので、失敗してもセッションを止めない。
    try:
        main()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        pass
