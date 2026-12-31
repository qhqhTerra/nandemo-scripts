"""文字入りの地図と、文字なしの同じ地図を比べて、文字の場所だけを切り抜いた一覧の画像を作る。

一覧の画像をAIか人が見て、書いてある番号や国名を読む。使い方は README.md を参照。

  python label_sheets.py --labeled 文字入り.png --plain 文字なし.png --out sheets
"""
import argparse
import csv
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import binary_dilation, find_objects, label

from measure_areas import color_key, hex_to_int, load_tiles

CELL_W, CELL_H, ACROSS, DOWN = 310, 200, 5, 6
CELL = 8  # 文字の場所を探すときの粗さ（ピクセル）


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--labeled", nargs="+", required=True, help="文字入りの地図。分割した画像は、左上から右へ、上の段から順に並べる")
    p.add_argument("--plain", nargs="+", required=True, help="文字のない、同じ大きさの地図")
    p.add_argument("--cols", type=int, default=1, help="分割した画像が横に何枚並ぶか")
    p.add_argument("--ignore", default="FFFFFF,000000", help="文字の下の色として書かない色（海と線）")
    p.add_argument("--min-pixels", type=int, default=30, help="これより小さい違いは文字と見ない")
    p.add_argument("--out", required=True)
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if os.path.isdir(a.out) and os.listdir(a.out):
        sys.exit(f"{a.out} は空ではありません。別のフォルダを指定してください")
    ta, h, w = load_tiles(a.labeled, a.cols)
    tb, h2, w2 = load_tiles(a.plain, a.cols)
    if (h, w) != (h2, w2):
        sys.exit("2つの地図の大きさが違います")
    A, B = np.empty((h, w, 3), np.uint8), np.empty((h, w, 3), np.uint8)
    for t, o in ((ta, A), (tb, B)):
        for y, x, v in t:
            o[y:y + v.shape[0], x:x + v.shape[1]] = v
    del ta, tb, t, v
    diff = np.zeros(((h + CELL - 1) // CELL * CELL, (w + CELL - 1) // CELL * CELL), bool)
    for y in range(0, h, 500):
        diff[y:min(y + 500, h), :w] = (A[y:y + 500] != B[y:y + 500]).any(2)
    small = diff.reshape(diff.shape[0] // CELL, CELL, diff.shape[1] // CELL, CELL).any((1, 3))
    lab, _ = label(binary_dilation(small, np.ones((3, 9), bool)), np.ones((3, 3)))
    ignore = {hex_to_int(c) for c in a.ignore.split(",")}
    found = []
    for s in find_objects(lab):
        y0, y1, x0, x1 = s[0].start * CELL, min(s[0].stop * CELL, h), s[1].start * CELL, min(s[1].stop * CELL, w)
        k = int(diff[y0:y1, x0:x1].sum())
        if k < a.min_pixels:
            continue
        u, c = np.unique(color_key(B[y0:y1, x0:x1]), return_counts=True)
        under = [f"#{u[i]:06X}:{c[i]}" for i in np.argsort(-c) if int(u[i]) not in ignore][:4]
        found.append((x0, y0, x1, y1, under))
    os.makedirs(a.out, exist_ok=True)
    font, per = ImageFont.load_default(15), ACROSS * DOWN
    for s in range(0, len(found), per):
        sheet = Image.new("RGB", (CELL_W * ACROSS, CELL_H * DOWN), (90, 90, 90))
        g = ImageDraw.Draw(sheet)
        for j, (x0, y0, x1, y1, under) in enumerate(found[s:s + per]):
            cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
            hw = max(230, (x1 - x0) // 2 + 60)
            hh = hw * 170 // 300
            crop = Image.fromarray(A[max(0, cy - hh):cy + hh, max(0, cx - hw):cx + hw])
            crop.thumbnail((300, 170), Image.LANCZOS)
            x, y = j % ACROSS * CELL_W + 4, j // ACROSS * CELL_H + 24
            sheet.paste(crop, (x, y))
            g.text((x, y - 20), f"#{s + j} " + " ".join(q.split(":")[0][1:] for q in under)[:27], fill=(255, 255, 0), font=font)
        sheet.save(os.path.join(a.out, f"sheet{s // per:02d}.png"))
    with open(os.path.join(a.out, "labels.csv"), "w", encoding="utf-8-sig", newline="") as f:
        q = csv.writer(f)
        q.writerow(["番号", "読んだ文字", "x0", "y0", "x1", "y1", "下の色（多い順。色:ピクセル数）"])
        q.writerows([i, "", *b[:4], " ".join(b[4])] for i, b in enumerate(found))
    print(f"文字の場所 {len(found)} か所、一覧の画像 {-(-len(found) // per)} 枚")


if __name__ == "__main__":
    main()
