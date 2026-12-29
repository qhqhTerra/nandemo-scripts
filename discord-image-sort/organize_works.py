"""添付ファイルだけを「カテゴリ/チャンネル」のフォルダへ写し、対応表 index.csv を作る。

--base のフォルダに、DiscordChatExporter で --media を付けて取った json/ と _media/ があること。元のファイルは変えない。

使い方
    python organize_works.py --base <フォルダ> [--rebuild]
"""

import argparse
import csv
import json
import shutil
from pathlib import Path

from _common import format_timestamp, prepare_output, resolve_media_path, sanitize, sanitize_filename, unique_path


def main():
    ap = argparse.ArgumentParser(description="添付ファイルだけを、カテゴリ/チャンネルのフォルダへ写す")
    ap.add_argument("--base", type=Path, required=True, help="json/ と _media/ のあるフォルダ。works/ をこの中に作る")
    ap.add_argument("--rebuild", action="store_true", help="前回の works/ を消して作り直す")
    args = ap.parse_args()
    BASE_DIR, JSON_DIR, MEDIA_DIR, WORKS_DIR = args.base, args.base / "json", args.base / "_media", args.base / "works"
    if not any(JSON_DIR.glob("*.json")):
        raise SystemExit(f"JSONが見つかりません: {JSON_DIR}")
    prepare_output([WORKS_DIR], args.rebuild)
    WORKS_DIR.mkdir(parents=True, exist_ok=True)

    index_rows = []
    summary = []

    for json_path in sorted(JSON_DIR.glob("*.json")):
        with json_path.open("r", encoding="utf-8") as f:
            data = json.load(f)

        ch = data.get("channel", {})
        cat_raw = (ch.get("category") or "その他").lstrip("｜|┠┏ ")
        ch_raw = (ch.get("name") or json_path.stem).lstrip("｜|┠┏ ")
        cat_folder = sanitize(cat_raw, max_len=40)
        ch_folder = sanitize(ch_raw, max_len=50)

        messages = data.get("messages", [])
        copied = 0
        missing = 0
        total_bytes = 0

        ch_out_dir = WORKS_DIR / cat_folder / ch_folder

        for msg in messages:
            attachments = msg.get("attachments", [])
            if not attachments:
                continue

            ch_out_dir.mkdir(parents=True, exist_ok=True)
            msg_id = str(msg.get("id", ""))
            ts_str = format_timestamp(msg.get("timestamp", ""))
            author = msg.get("author", {})
            author_name = sanitize(author.get("nickname") or author.get("name") or "unknown", max_len=24)
            content_preview = (msg.get("content") or "").replace("\r", " ").replace("\n", " ").strip()[:200]

            multi = len(attachments) > 1
            for idx, att in enumerate(attachments, start=1):
                url = att.get("url", "")
                orig_name = att.get("fileName") or Path(url).name or f"attachment_{idx}"
                safe_orig = sanitize_filename(orig_name)
                src = resolve_media_path(url, JSON_DIR, MEDIA_DIR)

                if src is None:
                    missing += 1
                    index_rows.append({
                        "category": cat_folder,
                        "channel": ch_folder,
                        "timestamp": msg.get("timestamp", ""),
                        "author": author.get("nickname") or author.get("name") or "",
                        "message_id": msg_id,
                        "original_file": orig_name,
                        "saved_path": "",
                        "size_bytes": att.get("fileSizeBytes", 0),
                        "status": "missing_or_remote",
                        "content_preview": content_preview,
                    })
                    continue

                if multi:
                    dst_name = f"{ts_str}_{author_name}_{msg_id}_{idx:02d}_{safe_orig}"
                else:
                    dst_name = f"{ts_str}_{author_name}_{msg_id}_{safe_orig}"

                dst = unique_path(ch_out_dir / dst_name)
                shutil.copy2(src, dst)
                size = dst.stat().st_size
                total_bytes += size
                copied += 1

                index_rows.append({
                    "category": cat_folder,
                    "channel": ch_folder,
                    "timestamp": msg.get("timestamp", ""),
                    "author": author.get("nickname") or author.get("name") or "",
                    "message_id": msg_id,
                    "original_file": orig_name,
                    "saved_path": str(dst.relative_to(BASE_DIR)),
                    "size_bytes": size,
                    "status": "ok",
                    "content_preview": content_preview,
                })

        summary.append({
            "category": cat_folder,
            "channel": ch_folder,
            "messages": len(messages),
            "copied": copied,
            "missing": missing,
            "size_mb": round(total_bytes / (1024 * 1024), 2),
        })

    index_path = WORKS_DIR / "index.csv"
    with index_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "category",
                "channel",
                "timestamp",
                "author",
                "message_id",
                "original_file",
                "saved_path",
                "size_bytes",
                "status",
                "content_preview",
            ],
        )
        writer.writeheader()
        writer.writerows(index_rows)

    media_files = list(MEDIA_DIR.glob("*"))
    media_mb = round(sum(p.stat().st_size for p in media_files if p.is_file()) / (1024 * 1024), 2)
    json_files = list(JSON_DIR.glob("*.json"))
    json_mb = round(sum(p.stat().st_size for p in json_files) / (1024 * 1024), 2)

    print(json.dumps({
        "json_count": len(json_files),
        "json_mb": json_mb,
        "media_count": len(media_files),
        "media_mb": media_mb,
        "total_works": sum(x["copied"] for x in summary),
        "total_missing": sum(x["missing"] for x in summary),
        "total_works_mb": round(sum(x["size_mb"] for x in summary), 2),
        "channels": summary,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
