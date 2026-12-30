"""画像を、AIの判定表（merge_reviews.py の出力）に従って仕分ける。判定していないチャンネルの画像は、チャンネル別に分ける。

--base のフォルダに、DiscordChatExporter で --media を付けて取った json/ と _media/ があること。元のファイルは変えない。

使い方
    python sort_additional_images.py --base <フォルダ> --review-csv <判定表.csv> --reviewed-channel <チャンネルID> [<ID> ...] [--rebuild]
"""

import argparse
import csv
import json
import shutil
from pathlib import Path

from _common import format_timestamp, is_image, prepare_output, resolve_media_path, sanitize, sanitize_filename, unique_path

REVIEWED, OTHERS = "判定した画像", "チャンネル別"


def main():
    ap = argparse.ArgumentParser(description="画像を、AIの判定表に従って仕分ける")
    ap.add_argument("--base", type=Path, required=True, help="json/ と _media/ のあるフォルダ。出力もこの中に作る")
    ap.add_argument("--review-csv", type=Path, required=True, help="merge_reviews.py が作った判定表")
    ap.add_argument("--reviewed-channel", nargs="+", required=True, help="判定したチャンネルのID")
    ap.add_argument("--rebuild", action="store_true", help="前回の出力を消して作り直す")
    args = ap.parse_args()
    BASE_DIR, JSON_DIR, MEDIA_DIR = args.base, args.base / "json", args.base / "_media"
    if not any(JSON_DIR.glob("*.json")):
        raise SystemExit(f"JSONが見つかりません: {JSON_DIR}")

    reviews = {}
    with args.review_csv.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            reviews[str(row["msg_id"])] = row

    reviewed_root, others_root = BASE_DIR / REVIEWED, BASE_DIR / OTHERS
    prepare_output([reviewed_root, others_root], args.rebuild)

    index_rows = []
    reviewed_stats = {"PICK": 0, "CHECK": 0, "EXCLUDE": 0, "NEW_POST": 0, "MISSING": 0}
    others_summary = []

    for json_path in sorted(JSON_DIR.glob("*.json")):
        data = json.loads(json_path.read_text(encoding="utf-8"))
        ch = data.get("channel", {})
        cid = str(ch.get("id", ""))
        ch_name = sanitize((ch.get("name") or json_path.stem).lstrip("｜|┠┏ "), max_len=50)
        cat_name = sanitize((ch.get("category") or "その他").lstrip("｜|┠┏ "), max_len=40)
        is_reviewed = cid in args.reviewed_channel

        n_copied = 0
        n_missing = 0
        n_bytes = 0

        for msg in data.get("messages", []):
            atts = [a for a in msg.get("attachments", []) if is_image(a)]
            if not atts:
                continue

            mid = str(msg.get("id", ""))
            ts_str = format_timestamp(msg.get("timestamp", ""))
            author = msg.get("author", {})
            author_disp = author.get("nickname") or author.get("name") or "unknown"
            author_safe = sanitize(author_disp, max_len=24)
            content_preview = (msg.get("content") or "").replace("\r", " ").replace("\n", " ").strip()[:200]

            if is_reviewed:
                rev = reviews.get(mid)
                if rev:
                    verdict = (rev.get("verdict") or "CHECK").strip().upper()
                    rcat = sanitize(rev.get("category") or "その他", max_len=30)
                    reason = rev.get("reason") or ""
                else:
                    verdict = "NEW_POST"
                    rcat = "判定表にない投稿"
                    reason = "判定のあとに投稿されたか、判定から漏れた"

                if verdict == "PICK":
                    out_dir = reviewed_root / "picked" / rcat
                elif verdict == "EXCLUDE":
                    out_dir = reviewed_root / "excluded"
                else:
                    out_dir = reviewed_root / "check_needed"
            else:
                verdict = "NOT_REVIEWED"
                rcat = cat_name
                reason = ""
                out_dir = others_root / ch_name

            out_dir.mkdir(parents=True, exist_ok=True)
            multi = len(atts) > 1
            for idx, att in enumerate(atts, start=1):
                url = att.get("url", "")
                orig = att.get("fileName") or Path(url).name or f"image_{idx}.png"
                safe_orig = sanitize_filename(orig)
                src = resolve_media_path(url, JSON_DIR, MEDIA_DIR)
                if src is None:
                    n_missing += 1
                    if is_reviewed:
                        reviewed_stats["MISSING"] += 1
                    index_rows.append({
                        "group": REVIEWED if is_reviewed else OTHERS,
                        "channel": ch_name,
                        "verdict": verdict,
                        "category": rcat,
                        "reason": reason,
                        "timestamp": msg.get("timestamp", ""),
                        "author": author_disp,
                        "msg_id": mid,
                        "original_file": orig,
                        "saved_path": "",
                        "size_bytes": att.get("fileSizeBytes", 0),
                        "status": "missing",
                        "content_preview": content_preview,
                    })
                    continue

                prefix = f"{ts_str}_{author_safe}_{mid}"
                dst_name = f"{prefix}_{idx:02d}_{safe_orig}" if multi else f"{prefix}_{safe_orig}"
                dst = unique_path(out_dir / dst_name)
                shutil.copy2(src, dst)
                sz = dst.stat().st_size
                n_bytes += sz
                n_copied += 1
                if is_reviewed:
                    reviewed_stats[verdict] = reviewed_stats.get(verdict, 0) + 1

                index_rows.append({
                    "group": REVIEWED if is_reviewed else OTHERS,
                    "channel": ch_name,
                    "verdict": verdict,
                    "category": rcat,
                    "reason": reason,
                    "timestamp": msg.get("timestamp", ""),
                    "author": author_disp,
                    "msg_id": mid,
                    "original_file": orig,
                    "saved_path": str(dst.relative_to(BASE_DIR)),
                    "size_bytes": sz,
                    "status": "ok",
                    "content_preview": content_preview,
                })

        if not is_reviewed:
            others_summary.append({
                "channel": ch_name,
                "copied": n_copied,
                "missing": n_missing,
                "size_mb": round(n_bytes / (1024 * 1024), 2),
            })

    with (BASE_DIR / "index_all.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "group", "channel", "verdict", "category", "reason",
                "timestamp", "author", "msg_id", "original_file",
                "saved_path", "size_bytes", "status", "content_preview",
            ],
        )
        writer.writeheader()
        writer.writerows(index_rows)

    print(json.dumps({
        "reviewed_stats": reviewed_stats,
        "others_total_copied": sum(x["copied"] for x in others_summary),
        "others_total_missing": sum(x["missing"] for x in others_summary),
        "others_total_mb": round(sum(x["size_mb"] for x in others_summary), 2),
        "others": others_summary,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
