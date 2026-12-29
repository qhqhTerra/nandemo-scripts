"""【枝】何回かに分けて取ったDiscordのログ（JSON）を、チャンネルごとに1ファイルへまとめる。

- 入力: DiscordChatExporter の既定の名前（末尾が [チャンネルID]）の *.json。サブフォルダも読む。
- 同じ発言IDは、後から書き出したもの（exportedAt が新しいもの）を残し、ID順に並べる。
- 取り直す間に消された発言も残る。取り直したログに無いからといって、外すことはしない。
- --group で、チャンネルをフォルダに振り分けられる。カテゴリ名かチャンネル名にその文字を含むものが入り、
  どれにも当たらないものは「その他」に入る。--group を使わなければ、振り分けない。
- 出力先がすでにあると止まる。--rebuild を付けると、出力先のフォルダを丸ごと消して作り直す。

使い方
    python -X utf8 roleplay_merge_json.py --src <1回目のフォルダ> --src <2回目のフォルダ> --out <出力先>
    python -X utf8 roleplay_merge_json.py --src <フォルダ> --out <出力先> --group 個人チャンネル=の部屋
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

NAME = re.compile(r"^(.*\[(\d+)\])(?: \([^)]*\))*\.json$")


def main() -> None:
    ap = argparse.ArgumentParser(description="【枝】分けて取ったDiscordのログを、チャンネルごとにまとめる")
    ap.add_argument("--src", action="append", type=Path, required=True, help="ログのフォルダ（何度でも書ける）")
    ap.add_argument("--out", required=True, type=Path, help="出力先のフォルダ")
    ap.add_argument("--group", action="append", default=[], metavar="フォルダ名=文字", help="振り分け（何度でも書ける。先に書いたものが優先）")
    ap.add_argument("--rebuild", action="store_true", help="出力先を消して作り直す")
    a = ap.parse_args()

    groups = []
    for g in a.group:
        folder, sep, word = g.partition("=")
        if not sep or not folder or not word or re.search(r'[<>:"/\\|?*]', folder) or folder in (".", ".."):
            ap.error(f"--group は「フォルダ名=文字」の形で書いてください: {g}")
        groups.append((folder, word))

    out = a.out.resolve()
    for src in a.src:
        if not src.is_dir():
            raise SystemExit(f"フォルダが見つかりません: {src}")
        s = src.resolve()
        if out == s or out in s.parents or s in out.parents:
            raise SystemExit("出力先は、入力のフォルダの外にしてください（入力を消したり、出力を読み直したりしないため）。")
    if a.out.exists() and not a.rebuild:
        raise SystemExit("出力先がすでにあります。消して作り直すときは --rebuild を付けてください。")

    files: dict[str, list] = {}
    for src in a.src:
        for p in sorted(src.rglob("*.json")):
            m = NAME.match(p.name)
            if m:
                d = json.loads(p.read_text(encoding="utf-8"))
                files.setdefault(m.group(2), []).append((d.get("exportedAt", ""), m.group(1) + ".json", d))
    if not files:  # 空の結果で上書きしない
        raise SystemExit("名前の末尾が [チャンネルID] の JSON が見つかりません。")

    if a.out.exists():
        shutil.rmtree(a.out)
    a.out.mkdir(parents=True)
    total = 0
    for items in files.values():
        items.sort(key=lambda x: x[0])  # 古い → 新しい
        msgs = {}
        for _, _, d in items:
            for m in d["messages"]:
                msgs[m["id"]] = m
        _, name, latest = items[-1]
        latest["messages"] = sorted(msgs.values(), key=lambda m: int(m["id"]))
        latest["messageCount"] = len(latest["messages"])
        total += latest["messageCount"]
        dest = a.out
        if groups:
            cat = (latest.get("channel") or {}).get("category") or ""
            dest = a.out / next((f for f, w in groups if w in cat or w in name), "その他")
            dest.mkdir(exist_ok=True)
        (dest / name).write_text(json.dumps(latest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(files)}チャンネル、{total:,}発言 → {a.out}")


if __name__ == "__main__":
    main()
