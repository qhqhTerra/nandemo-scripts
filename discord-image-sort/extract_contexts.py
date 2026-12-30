"""画像の付いた発言を、前後の会話と一緒に抜き出す。AIに「どの画像を拾うか」を判定させるための下ごしらえ。

出力：<ラベル>.json（merge_reviews.py が使う）と、AIに読ませる <ラベル>_part1.txt、_part2.txt …

使い方
    python extract_contexts.py --input <JSONのフォルダ> [<フォルダ> ...] --channel <チャンネルID>=<ラベル> [...] --output <出力先>
"""

import argparse
import json
import pathlib

from _common import is_image


def main():
    ap = argparse.ArgumentParser(description="画像の付いた発言を、前後の会話と一緒に抜き出す")
    ap.add_argument("--input", type=pathlib.Path, nargs="+", required=True, help="DiscordChatExporter の JSON があるフォルダ（取得の古い順）")
    ap.add_argument("--channel", nargs="+", required=True, help="対象のチャンネル（チャンネルID=ラベル。ラベルは出力のファイル名になる）")
    ap.add_argument("--output", type=pathlib.Path, required=True)
    ap.add_argument("--context", type=int, default=3, help="前後に付ける発言の数（既定: 3）")
    ap.add_argument("--chunk", type=int, default=60, help="1つのテキストに入れる発言の数（既定: 60）")
    args = ap.parse_args()
    roots, out_dir = args.input, args.output
    targets = {}
    for x in args.channel:
        cid, _, label = x.partition("=")
        targets[cid] = label or cid
    out_dir.mkdir(parents=True, exist_ok=True)

    channel_msgs = {cid: {} for cid in targets}

    for root in roots:
        for p in root.rglob("*.json"):
            if p.name == "_manifest.json":
                continue
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            cid = str(data.get("channel", {}).get("id", ""))
            if cid in targets:
                for m in data.get("messages", []):
                    channel_msgs[cid][str(m["id"])] = m

    for cid, label in targets.items():
        msgs = sorted(channel_msgs[cid].values(), key=lambda m: (m.get("timestamp", ""), int(m["id"])))
        records = []
        for i, m in enumerate(msgs):
            img_atts = [a for a in m.get("attachments", []) if is_image(a)]
            if not img_atts:
                continue

            prev_ctx = []
            for j in range(max(0, i - args.context), i):
                pm = msgs[j]
                pa = pm.get("author", {}).get("nickname") or pm.get("author", {}).get("name") or "?"
                pc = (pm.get("content") or "").replace("\n", " ").strip()[:180]
                if pc:
                    prev_ctx.append(f"{pa}: {pc}")

            next_ctx = []
            for j in range(i + 1, min(len(msgs), i + 1 + args.context)):
                nm = msgs[j]
                na = nm.get("author", {}).get("nickname") or nm.get("author", {}).get("name") or "?"
                nc = (nm.get("content") or "").replace("\n", " ").strip()[:180]
                if nc:
                    next_ctx.append(f"{na}: {nc}")

            author = m.get("author", {}).get("nickname") or m.get("author", {}).get("name") or "?"
            content = (m.get("content") or "").replace("\n", " ").strip()[:300]
            records.append({
                "msg_id": str(m["id"]),
                "timestamp": m.get("timestamp", "")[:19],
                "author": author,
                "content": content,
                "files": [
                    {
                        "name": a.get("fileName", ""),
                        "size_kb": round((a.get("fileSizeBytes") or 0) / 1024, 1),
                    }
                    for a in img_atts
                ],
                "prev": prev_ctx,
                "next": next_ctx,
            })

        (out_dir / f"{label}.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

        chunk_size = args.chunk
        for cidx in range(0, len(records), chunk_size):
            chunk = records[cidx:cidx + chunk_size]
            lines = []
            for idx, r in enumerate(chunk, start=cidx + 1):
                fdesc = ", ".join(f"{f['name']}({f['size_kb']}KB)" for f in r["files"])
                lines.append(f"### [{idx}] msg_id={r['msg_id']} | {r['timestamp']} | {r['author']} | files: {fdesc}")
                if r["prev"]:
                    lines.append("  PREV: " + " // ".join(r["prev"]))
                lines.append(f"  POST: {r['content'] or '(本文なし)'}")
                if r["next"]:
                    lines.append("  NEXT: " + " // ".join(r["next"]))
            (out_dir / f"{label}_part{cidx // chunk_size + 1}.txt").write_text("\n".join(lines), encoding="utf-8")

        print(f"{label}: {len(records)} image messages, {sum(len(r['files']) for r in records)} images, {(len(records) + chunk_size - 1) // chunk_size} chunks")


if __name__ == "__main__":
    main()
