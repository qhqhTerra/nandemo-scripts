"""取得済みのJSONログから、どのチャンネルに画像が何枚、何MBあるかを数える。Discordへの問い合わせはしない。

何回かに分けて取ったフォルダを一緒に渡すと、発言IDで重なりを除く。

使い方
    python stats_by_group.py <JSONのフォルダ> [<フォルダ> ...] [--groups groups.json] [--top 20]

--groups は、カテゴリ名に含まれる言葉でまとめる指定。省くと、カテゴリごとにまとめる。上から順に当てはめ、どれにも合わなければ「その他」。
    {"雑談": ["雑談", "ボイスチャット"], "会議": ["会議"]}
"""

import argparse
import json
import pathlib
from collections import defaultdict

from _common import IMAGE_EXTS


def main():
    ap = argparse.ArgumentParser(description="チャンネルごとの画像の数と大きさを数える")
    ap.add_argument("roots", type=pathlib.Path, nargs="+", help="DiscordChatExporter の JSON があるフォルダ（取得の古い順）")
    ap.add_argument("--groups", type=pathlib.Path, help="カテゴリのまとめ方を書いたJSON")
    ap.add_argument("--top", type=int, default=20, help="グループごとに表示するチャンネル数（既定: 20）")
    args = ap.parse_args()
    roots = args.roots
    rules = json.loads(args.groups.read_text(encoding="utf-8")) if args.groups else None

    channel_info = {}
    channel_msgs = defaultdict(dict)

    for root in roots:
        for p in root.rglob("*.json"):
            if p.name == "_manifest.json":
                continue
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            ch = data.get("channel", {})
            cid = str(ch.get("id", ""))
            if not cid:
                continue
            cat = ch.get("category") or ""
            name = ch.get("name") or p.stem
            channel_info[cid] = (cat, name)
            for msg in data.get("messages", []):
                mid = str(msg.get("id", ""))
                if mid:
                    channel_msgs[cid][mid] = msg

    stats = []
    for cid, msgs_dict in channel_msgs.items():
        cat, name = channel_info[cid]
        img_cnt = 0
        att_cnt = 0
        img_bytes = 0
        for msg in msgs_dict.values():
            for att in msg.get("attachments", []):
                att_cnt += 1
                fn = (att.get("fileName") or "").lower()
                ext = pathlib.Path(fn).suffix
                if ext in IMAGE_EXTS:
                    img_cnt += 1
                    img_bytes += att.get("fileSizeBytes") or 0
        if img_cnt > 0:
            stats.append({
                "cid": cid,
                "category": cat,
                "name": name,
                "msgs": len(msgs_dict),
                "img_cnt": img_cnt,
                "att_cnt": att_cnt,
                "img_mb": round(img_bytes / (1024 * 1024), 2),
            })

    def group_of(cat):
        if rules is None:
            return cat or "その他"
        return next((g for g, words in rules.items() if any(w in cat for w in words)), "その他")

    groups = defaultdict(list)
    for s in stats:
        groups[group_of(s["category"])].append(s)

    order = [*rules, "その他"] if rules is not None else sorted(groups, key=lambda g: -sum(x["img_cnt"] for x in groups[g]))
    for grp in order:
        items = sorted(groups[grp], key=lambda x: x["img_cnt"], reverse=True)
        total_imgs = sum(x["img_cnt"] for x in items)
        total_mb = round(sum(x["img_mb"] for x in items), 1)
        print(f"\n=== {grp} (channels={len(items)}, total_imgs={total_imgs}, total_img_mb={total_mb} MB) ===")
        for x in items[:args.top]:
            print(f"  imgs={x['img_cnt']:4d} ({x['img_mb']:6.1f} MB) | msgs={x['msgs']:5d} | {x['cid']} | {x['category']} / {x['name']}")


if __name__ == "__main__":
    main()
