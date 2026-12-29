"""【枝】Discordのログ（JSON）から、参加者の対照表「ユーザー識別対照表」（CSV と Markdown）を作り、更新する。

表の中身
  1. Discord ID（変わらない番号。照合の鍵）
  2. 最新サーバーニックネーム（ログを取った時点の表示名。毎回更新する）
  3. 識別用ニックネーム（人が決める、短くて変わらない呼び名。初回だけ仮に入れ、人が直したものは残す）
  ほかに、ユーザー名(handle)、発言数、本人の名前が付いたチャンネル、メモ。

botとなりきりbotは表に入れない。すでに表があれば、「識別用ニックネーム」と「メモ」は上書きしない。

使い方
    python -X utf8 roleplay_user_map.py --input <JSONのフォルダ> --output-dir <出力先>
    「〇〇の部屋」のような個人名のチャンネルがあるとき:  --personal-channel "^(.+?)の部屋$"
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

DELETED_USER_ID = "456226577798135808"


def is_webhook_tupper(author: dict) -> bool:
    return bool(author.get("isBot")) and str(author.get("discriminator") or "") == "0000"


def load_existing_csv(csv_path: Path) -> dict[str, dict[str, str]]:
    existing: dict[str, dict[str, str]] = {}
    if not csv_path.exists():
        return existing
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            uid = (row.get("Discord ID") or "").strip()
            if uid:
                existing[uid] = row
    return existing


def clean_auto_alias(nick: str, handle: str, memo_owner_names: list[str], uid: str) -> str:
    """初回のみ、個人名のチャンネル名やサーバーニックネームから識別用ニックネームの仮案を作る。"""
    if uid == DELETED_USER_ID:
        return "Deleted User（退会済み共通ID）"
    if memo_owner_names:
        # 最も発言の多い個人名のチャンネルの名前を優先
        return memo_owner_names[0]
    base = (nick or handle or uid).strip()
    # 長い肩書き（/ や ＠ 区切り）や装飾がある場合の軽い整形（人間が後で自由に上書き可）
    if "旧" in base:
        return base
    if "@" in base and len(base.split("@")[0].strip()) >= 2:
        return base.split("@")[0].strip()
    return base


def main() -> None:
    ap = argparse.ArgumentParser(description="【枝】ユーザー識別対照表の作成と更新")
    ap.add_argument("--input", type=Path, required=True, help="DiscordChatExporter JSONフォルダ")
    ap.add_argument("--output-dir", type=Path, required=True, help="出力先フォルダ")
    ap.add_argument("--skip-errors", action="store_true", help="ロック中・0バイトJSONをスキップして続行")
    ap.add_argument("--personal-channel", default="", help="個人名のチャンネル名の正規表現。1つ目の () が名前になる")
    args = ap.parse_args()
    re_personal = re.compile(args.personal_channel) if args.personal_channel else None
    if re_personal and re_personal.groups < 1:
        ap.error("--personal-channel には、名前にあたる部分を () で囲んで書いてください")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = args.output_dir / "ユーザー識別対照表.csv"
    md_path = args.output_dir / "ユーザー識別対照表.md"
    existing = load_existing_csv(csv_path)

    users: dict[str, dict] = {}
    memo_channel_speakers: dict[str, Counter[str]] = defaultdict(Counter)
    skipped = 0

    for fp in sorted(args.input.rglob("*.json")):
        try:
            if fp.stat().st_size == 0:
                raise ValueError("0-byte file")
            data = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            if args.skip_errors:
                skipped += 1
                continue
            raise

        ch = data.get("channel") or {}
        cname = ch.get("name") or ""
        ctype = ch.get("type") or ""
        is_edit_memo = bool(re_personal and ctype == "GuildTextChat" and re_personal.match(cname))
        exported_at = str(data.get("exportedAt") or "")

        for m in data.get("messages") or []:
            a = m.get("author") or {}
            if a.get("isBot"):
                # Botアプリ・Tupperbox Webhook は人間対照表から除外（Tupperboxは別表）
                continue
            uid = str(a.get("id") or "").strip()
            if not uid:
                continue
            handle = (a.get("name") or "").strip()
            nick = (a.get("nickname") or handle).strip()
            ts = str(m.get("timestamp") or "")

            u = users.setdefault(
                uid,
                {
                    "uid": uid,
                    "handle": handle,
                    "nick": nick,
                    "latest_export": "",
                    "latest_ts": "",
                    "msg_count": 0,
                },
            )
            u["msg_count"] += 1
            # より新しい書き出しファイル（同点なら新しい発言時刻）の公式ニックネームを採用
            if (exported_at, ts) >= (u["latest_export"], u["latest_ts"]):
                u["latest_export"] = exported_at
                u["latest_ts"] = ts
                u["nick"] = nick
                u["handle"] = handle

            if is_edit_memo:
                memo_channel_speakers[cname][uid] += 1

    # 個人名のチャンネルを、そこで最も多く発言した人に結び付ける
    user_memos: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
    for cname, counter in memo_channel_speakers.items():
        if not counter:
            continue
        top_uid, top_cnt = counter.most_common(1)[0]
        m = re_personal.match(cname)
        if m:
            user_memos[top_uid].append((top_cnt, m.group(1), cname))

    rows: list[dict[str, str]] = []
    all_uids = set(users.keys()) | set(existing.keys())

    for uid in all_uids:
        u = users.get(uid)
        ex = existing.get(uid, {})
        memo_list = sorted(user_memos.get(uid, []), reverse=True)
        memo_short_names = [x[1] for x in memo_list]
        memo_ch_names = "、".join(x[2] for x in memo_list)

        handle = u["handle"] if u else ex.get("ユーザー名(handle)", "")
        latest_nick = u["nick"] if u else ex.get("最新サーバーニックネーム", "")
        msg_count = u["msg_count"] if u else int(ex.get("総発言数") or 0)

        # 人間が編集済みの識別用ニックネーム・メモがあれば保持
        prev_alias = (ex.get("識別用ニックネーム") or "").strip()
        alias = prev_alias if prev_alias else clean_auto_alias(latest_nick, handle, memo_short_names, uid)

        prev_memo = (ex.get("メモ") or "").strip()
        if prev_memo:
            memo = prev_memo
        elif uid == DELETED_USER_ID:
            memo = "Discord仕様上の退会済みユーザー共通ID（複数人が合算される可能性あり・同一人物と断定しないこと）"
        else:
            memo = ""

        rows.append(
            {
                "Discord ID": uid,
                "最新サーバーニックネーム": latest_nick,
                "識別用ニックネーム": alias,
                "ユーザー名(handle)": handle,
                "総発言数": str(msg_count),
                "個人チャンネル": memo_ch_names or ex.get("個人チャンネル", ""),
                "メモ": memo,
            }
        )

    rows.sort(key=lambda r: (-int(r["総発言数"] or 0), r["Discord ID"]))

    fieldnames = [
        "Discord ID",
        "最新サーバーニックネーム",
        "識別用ニックネーム",
        "ユーザー名(handle)",
        "総発言数",
        "個人チャンネル",
        "メモ",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    md_lines = [
        "# ユーザー識別対照表",
        "",
        "- **役割**：変換したDiscordログと、なりきりbotの操作者の対応表で、参加者を見分けるための表です。",
        "- **3層の定義**：",
        "  1. **`Discord ID`**：アカウント不変の18〜19桁数値ID（機械照合の絶対キー）",
        "  2. **`最新サーバーニックネーム`**：ログ書き出し時点のDiscord公式サーバーニックネーム（ログ再変換時に自動更新）",
        "  3. **`識別用ニックネーム`**：相手を識別する意味での安定した短い呼称（初期値は自動仮入れ。人間が `.csv` で自由に修正・確定でき、次回以降の再変換でも保持されます）",
        f"- **収録ユーザー数**：{len(rows)} 名（Botアプリ・Tupperbox Webhook を除く人間アカウント）",
        "- **注意**：`456226577798135808`（`Deleted User`）はDiscord仕様上の退会済みユーザー共通IDのため、複数人が合算されている可能性があります。",
        "",
        "| Discord ID | 識別用ニックネーム | 最新サーバーニックネーム | ユーザー名(handle) | 総発言数 | 個人チャンネル | メモ |",
        "| :--- | :--- | :--- | :--- | ---: | :--- | :--- |",
    ]
    for r in rows:
        esc = lambda s: s.replace("|", "｜")
        md_lines.append(
            f"| `{r['Discord ID']}` | {esc(r['識別用ニックネーム'])} | {esc(r['最新サーバーニックネーム'])} | "
            f"`{esc(r['ユーザー名(handle)'])}` | {int(r['総発言数']):,} | {esc(r['個人チャンネル'])} | {esc(r['メモ'])} |"
        )
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8", newline="\n")

    print(f"User map built: {len(rows)} users (skipped_json={skipped}) -> {csv_path}")


if __name__ == "__main__":
    main()
