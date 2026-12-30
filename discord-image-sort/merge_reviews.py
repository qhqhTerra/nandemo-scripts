"""AIの判定（JSON）を、extract_contexts.py が抜き出した発言と突き合わせて、1つの判定表（CSV）にまとめる。

判定のない発言は CHECK（要確認）にして、漏れが分かるようにする。

使い方
    python merge_reviews.py --contexts <extract_contexts.py の出力先> --reviews <判定のJSONのフォルダ> --output <判定表.csv>
"""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description="AIの判定を1つの表にまとめる")
    ap.add_argument("--contexts", type=Path, required=True)
    ap.add_argument("--reviews", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()

    reviews = {}
    for rf in sorted(args.reviews.glob("*.json")):
        for item in json.loads(rf.read_text(encoding="utf-8")):
            reviews[str(item["msg_id"])] = item

    rows = []
    summary = {}
    for cf in sorted(args.contexts.glob("*.json")):
        ch_label = cf.stem
        recs = json.loads(cf.read_text(encoding="utf-8"))
        v_msg = Counter()
        v_img = Counter()
        cat_pick = Counter()
        cat_excl = Counter()
        missing_reviews = 0
        for r in recs:
            mid = str(r["msg_id"])
            rev = reviews.get(mid)
            if rev is None:
                missing_reviews += 1
                verdict, cat, reason = "CHECK", "未分類", "判定漏れ"
            else:
                verdict = str(rev.get("verdict") or "CHECK").strip().upper()
                cat = str(rev.get("category") or "未分類")
                reason = str(rev.get("reason") or "")
            n_img = len(r["files"])
            v_msg[verdict] += 1
            v_img[verdict] += n_img
            if verdict == "PICK":
                cat_pick[cat] += n_img
            elif verdict == "EXCLUDE":
                cat_excl[cat] += n_img
            rows.append({
                "channel": ch_label,
                "msg_id": mid,
                "timestamp": r["timestamp"],
                "author": r["author"],
                "verdict": verdict,
                "category": cat,
                "reason": reason,
                "image_count": n_img,
                "files": "; ".join(f["name"] for f in r["files"]),
                "post_content": r["content"],
            })
        summary[ch_label] = {
            "messages": len(recs),
            "images": sum(v_img.values()),
            "missing_reviews": missing_reviews,
            "verdict_msgs": dict(v_msg),
            "verdict_imgs": dict(v_img),
            "pick_categories_imgs": dict(cat_pick.most_common()),
            "exclude_categories_imgs": dict(cat_excl.most_common()),
        }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "channel", "msg_id", "timestamp", "author", "verdict",
                "category", "reason", "image_count", "files", "post_content"
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
