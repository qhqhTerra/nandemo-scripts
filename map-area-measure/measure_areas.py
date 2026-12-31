"""色で塗り分けた世界地図（正距円筒図法）から、国や地域の面積を出す。

使い方と前提は README.md を参照。

  python measure_areas.py --map world.png --out result
  python measure_areas.py --map 左上.png 右上.png 左下.png 右下.png --cols 2 --regions regions.csv --out result
"""
import argparse
import csv
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None
LINE, SEA, OTHER, FIRST = 0, 1, 2, 3  # ラベルの番号。FIRST から先が国や地域
RECT = ("x0", "y0", "x1", "y1")
STEP = 500  # 一度に処理する行数


def hex_to_int(s):
    s = s.strip().lstrip("#")
    if len(s) != 6:
        sys.exit(f"色コードは6桁で書いてください: {s}")
    return int(s, 16)


def chunks(height):
    return range(0, height, STEP)


def load_tiles(paths, cols):
    """左上から右へ、上の段から順に並んだ画像を読む。[(行, 列, 配列)], 高さ, 幅 を返す。"""
    if len(paths) % cols:
        sys.exit(f"画像 {len(paths)} 枚は、横 {cols} 枚では割り切れません")
    with ThreadPoolExecutor(4) as ex:
        arrays = list(ex.map(lambda p: np.asarray(Image.open(p).convert("RGB")), paths))
    h, w = arrays[0].shape[:2]
    if any(a.shape[:2] != (h, w) for a in arrays):
        sys.exit("分割した画像の大きさがそろっていません")
    tiles = [(i // cols * h, i % cols * w, a) for i, a in enumerate(arrays)]
    return tiles, len(paths) // cols * h, cols * w


def color_key(a):
    return (a[..., 0].astype(np.uint32) << 16) | (a[..., 1].astype(np.uint32) << 8) | a[..., 2]


def index_colors(tiles, height, width):
    """画像を「何番目の色か」の1枚の表にする。"""
    jobs = [(oy + y, ox, a[y:y + STEP]) for oy, ox, a in tiles for y in chunks(len(a))]
    seen = np.zeros(1 << 24, bool)

    def mark(j):
        seen[color_key(j[2]).ravel()] = True

    with ThreadPoolExecutor(4) as ex:
        list(ex.map(mark, jobs))
    colors = np.nonzero(seen)[0]
    if len(colors) > 4096:
        sys.exit(f"色が {len(colors)} 種類あります。境目をぼかした画像やJPEGは数えられません。ぼかしのないPNGを使ってください")
    lut = np.zeros(1 << 24, np.uint16)
    lut[colors] = np.arange(len(colors))
    out = np.empty((height, width), np.uint16 if len(colors) > 256 else np.uint8)

    def put(j):
        y, x, a = j
        out[y:y + a.shape[0], x:x + a.shape[1]] = lut[color_key(a)]

    with ThreadPoolExecutor(4) as ex:
        list(ex.map(put, jobs))
    return [int(c) for c in colors], out


def count_rows(m, n):
    """行ごとに、それぞれの番号のピクセル数を数える。"""
    def f(y):
        a = m[y:y + STEP]
        return np.bincount((np.arange(len(a))[:, None] * n + a).ravel(), minlength=n * len(a)).reshape(len(a), n)
    with ThreadPoolExecutor(4) as ex:
        return np.concatenate(list(ex.map(f, chunks(len(m)))))


def row_areas(height, width, a):
    """1ピクセルの面積（km2）を行ごとに返す。星は真球とする。"""
    r = a.circumference_km / (2 * math.pi)
    lat = [math.radians(a.lat_top + (a.lat_bottom - a.lat_top) * y / height) for y in range(height + 1)]
    dlon = math.radians(a.lon_span) / width
    return np.array([r * r * dlon * (math.sin(lat[y]) - math.sin(lat[y + 1])) for y in range(height)])


def read_regions(path):
    """対応表を読む。[(名前, 色, 範囲の一覧, まとまり)], まとまりの列名 を返す。"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        if not {"name", "color"} <= set(rd.fieldnames or []):
            sys.exit("対応表には name と color の列が要ります")
        groups = [c for c in rd.fieldnames if c not in ("name", "color") + RECT]
        found = {}
        for i, r in enumerate(rd, 2):
            key = (r["name"], hex_to_int(r["color"]))
            box = [(r.get(c) or "").strip() for c in RECT]
            if any(box) and not all(box) and not (box[0] and box[1] and not box[2] and not box[3]):
                sys.exit(f"対応表の {i} 行目：範囲は x0, y0, x1, y1 の4つか、x0, y0 の2つを書いてください")
            e = found.setdefault(key, ([], [r[g] for g in groups]))
            if e[1] != [r[g] for g in groups]:
                sys.exit(f"対応表の {i} 行目：同じ名前と色の行で、まとまりの値が違います")
            e[0].append(tuple(int(v) for v in box if v) or None)
    return [(n, c, b, g) for (n, c), (b, g) in found.items()], groups


def island(m, x, y):
    """点 (x, y) を含む、上下左右にひと続きの同じ番号のかたまりを探す。(左, 上, かたまりの形) を返す。"""
    from scipy.ndimage import label
    r, k = 250, m[y, x]
    while True:
        x0, y0, x1, y1 = max(0, x - r), max(0, y - r), min(m.shape[1], x + r), min(m.shape[0], y + r)
        lab, _ = label(m[y0:y1, x0:x1] == k)
        s = lab == lab[y - y0, x - x0]
        if not ((s[0].any() and y0 > 0) or (s[-1].any() and y1 < m.shape[0]) or (s[:, 0].any() and x0 > 0) or (s[:, -1].any() and x1 < m.shape[1])):
            return x0, y0, s
        r *= 2  # 窓の端に届いたので、窓を広げて探し直す


def label_map(idx, colors, entries, sea, line):
    """色の表を、国や地域の番号の表に直す。"""
    pos = {c: i for i, c in enumerate(colors)}
    for n, c, _, _ in entries:
        if c not in pos:
            sys.exit(f"対応表の色が地図にありません: {n} #{c:06X}")
    whole, boxed = {}, []
    for i, (n, c, boxes, _) in enumerate(entries):
        for b in boxes:
            if b:
                boxed.append((i, c, b))
            elif c in whole:
                sys.exit(f"#{c:06X} に、範囲のない行が2つあります")
            else:
                whole[c] = i
    n = FIRST + len(entries)
    left = {}  # 範囲を書いた行しかない色。残りが出たら止める
    lut = np.full(len(colors), OTHER, np.uint16)
    for c, i in pos.items():
        if c in whole:
            lut[i] = FIRST + whole[c]
    for _, c, _ in boxed:
        if c not in whole and c not in left:
            left[c] = n + len(left)
            lut[pos[c]] = left[c]
    if sea in pos:
        lut[pos[sea]] = SEA
    if line in pos:
        lut[pos[line]] = LINE
    out = np.empty(idx.shape, np.uint8 if n + len(left) <= 256 else np.uint16)

    def f(y):
        out[y:y + STEP] = lut[idx[y:y + STEP]]
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(f, chunks(len(idx))))
    for i, c, b in sorted(boxed, key=lambda t: len(t[2])):  # 点の指定を先に、四角の指定をあとに
        k = lut[pos[c]]
        if len(b) == 2:
            x, y = b
            if out[y, x] != k:
                sys.exit(f"{entries[i][0]} の点 x={x}, y={y} は #{c:06X} ではありません（または、ほかの行で使った場所です）")
            x0, y0, s = island(out, x, y)
            out[y0:y0 + s.shape[0], x0:x0 + s.shape[1]][s] = FIRST + i
        else:
            v = out[b[1]:b[3], b[0]:b[2]]
            v[v == k] = FIRST + i
    for c, k in left.items():
        y, x = np.nonzero(out == k)
        if len(y):
            sys.exit(f"#{c:06X} に、どの範囲にも入らない {len(y)} ピクセルがあります（例：x={x[0]}, y={y[0]}）。範囲のない行を1つ足すか、範囲を広げてください")
    return out


def offsets(radius):
    r = range(-radius, radius + 1)
    return sorted((p * p + q * q, p, q) for p in r for q in r if 0 < p * p + q * q <= radius * radius)


def look(m, y, x, dy, dx, wrap):
    """(dy, dx) だけ隣のラベルを見る。端の外は、上下は端の行、左右は（地球を一周する地図なら）反対側。"""
    x = (x + dx) % m.shape[1] if wrap else np.clip(x + dx, 0, m.shape[1] - 1)
    return m[np.clip(y + dy, 0, m.shape[0] - 1), x]


def split_borders(m, n, S, radius, wrap, color_of):
    """2つの国にはさまれた線のピクセルを、近いほうの国に分ける。国ごとの面積を返す。

    同じ色どうしの間の線は、国境と見ない（同じ国の島と島の間の海岸線であることが多いため）。
    """
    y, x = np.nonzero((m == LINE) | (m == OTHER))
    a, b = np.zeros(len(y), m.dtype), np.zeros(len(y), m.dtype)
    for _, dy, dx in offsets(radius):
        v = look(m, y, x, dy, dx, wrap)
        v[v == OTHER] = LINE
        k = (a > 0) & (b == 0) & (v > 0) & (color_of[v] != color_of[a])
        b[k] = v[k]
        k = (a == 0) & (v > 0)
        a[k] = v[k]
    k = (a >= FIRST) & (b >= FIRST)
    return np.bincount(a[k], weights=S[y[k]], minlength=n)


def landmasses(m, n, land, S, radius, wrap):
    """地続きのかたまりごとに、国や地域の面積を出す。m は書き換わる。"""
    from scipy.ndimage import find_objects, label
    fill = m >= OTHER
    extra = int((fill & ~land).sum())
    if extra:
        print(f"  ※塗ってあるのに、陸の画像では陸でないピクセル: {extra}（陸として数えます）")
    land |= fill
    line = land & ~fill
    del fill
    y, x = np.nonzero(line)
    a = np.zeros(len(y), m.dtype)
    for _, dy, dx in offsets(radius):
        k = np.nonzero(a == 0)[0]
        if not len(k):
            break
        v = look(m, y[k], x[k], dy, dx, wrap)
        v[v == SEA] = 0
        a[k] = v
    m[y, x] = a  # 近くに塗りがない線は LINE のまま残る
    del y, x, a
    lab, count = label(land)
    parent = np.arange(count + 1)

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i
    if wrap:  # 左右の端でつながる陸地を1つにする
        for i, j in {(int(i), int(j)) for i, j in zip(lab[:, 0], lab[:, -1]) if i and j}:
            i, j = root(i), root(j)
            parent[max(i, j)] = min(i, j)
    parent = np.array([root(i) for i in range(count + 1)])
    size = (count + 1) * n
    px, lpx = np.zeros(size, np.int64), np.zeros(size, np.int64)
    ar, lar = np.zeros(size), np.zeros(size)
    for y0 in range(0, len(m), 250):
        k = land[y0:y0 + 250]
        yy = np.nonzero(k)[0]
        if not len(yy):
            continue
        key = parent[lab[y0:y0 + 250][k]] * n + m[y0:y0 + 250][k]
        w, q = S[y0 + yy], line[y0:y0 + 250][k]
        px += np.bincount(key, minlength=size)
        ar += np.bincount(key, w, size)
        lpx += np.bincount(key[q], minlength=size)
        lar += np.bincount(key[q], w[q], size)
    box = {}
    for i, s in enumerate(find_objects(lab), 1):
        r = int(parent[i])
        b = (s[1].start, s[0].start, s[1].stop, s[0].stop)
        o = box.get(r, b)
        box[r] = (min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3]))
    rows = {}
    for k in np.nonzero(px)[0]:
        rows.setdefault(int(k // n), []).append((int(k % n), int(px[k] - lpx[k]), float(ar[k] - lar[k]), int(lpx[k]), float(lar[k]), float(ar[k])))
    order = sorted(rows, key=lambda r: -math.fsum(q[5] for q in rows[r]))
    return [(i, box[r], sorted(rows[r], key=lambda q: -q[5])) for i, r in enumerate(order, 1)]


def write(folder, name, head, rows):
    with open(os.path.join(folder, name), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)
    print(f"  {name}: {len(rows)}行")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--map", nargs="+", required=True, help="文字のない塗り分け地図。分割した画像は、左上から右へ、上の段から順に並べる")
    p.add_argument("--cols", type=int, default=1, help="分割した画像が横に何枚並ぶか")
    p.add_argument("--regions", help="色と名前の対応表（CSV）。なければ、色ごとに出す")
    p.add_argument("--land", nargs="+", help="陸と海だけに塗り分けた画像。並べ方は --map と同じ。あれば、地続きのかたまりごとの面積も出す")
    p.add_argument("--land-color", default="FFFFFF", help="--land の画像の、陸の色")
    p.add_argument("--sea", default="FFFFFF", help="海の色")
    p.add_argument("--line", default="000000", help="海岸線と国境線の色")
    p.add_argument("--circumference-km", type=float, default=40000.0, help="赤道の長さ")
    p.add_argument("--lat-top", type=float, default=90.0, help="画像の上の端の緯度")
    p.add_argument("--lat-bottom", type=float, default=-90.0, help="画像の下の端の緯度")
    p.add_argument("--lon-span", type=float, default=360.0, help="画像の横幅が、経度で何度分か")
    p.add_argument("--border-radius", type=int, default=6, help="線の両側の国を、何ピクセル先まで探すか。線の太さより大きくする")
    p.add_argument("--land-radius", type=int, default=12, help="--land で、線をどの国に入れるかを、何ピクセル先まで探すか")
    p.add_argument("--min-pixels", type=int, default=300, help="対応表がないとき、これより少ない色は塗り残しと見て、国に数えない")
    p.add_argument("--out", required=True, help="結果を入れるフォルダ")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    start = time.time()
    sea, line, wrap = hex_to_int(a.sea), hex_to_int(a.line), abs(a.lon_span - 360) < 1e-9
    if os.path.isdir(a.out) and os.listdir(a.out):
        sys.exit(f"{a.out} は空ではありません。別のフォルダを指定してください")

    tiles, height, width = load_tiles(a.map, a.cols)
    if abs(width / height - a.lon_span / (a.lat_top - a.lat_bottom)) > 0.01:
        print("※画像の縦横の比が、緯度と経度の範囲に合いません。縦と横で縮尺が違う地図として計算します")
    colors, idx = index_colors(tiles, height, width)
    del tiles
    S = row_areas(height, width, a)
    P = count_rows(idx, len(colors))
    cpx = P.sum(0)
    carea = [math.fsum((P[:, i] * S).tolist()) for i in range(len(colors))]
    print(f"{width}×{height}、{len(colors)}色、全体 {math.fsum(carea):.6f} km2（{time.time() - start:.0f}秒）")

    if a.regions:
        entries, groups = read_regions(a.regions)
        if any(e[1] in (sea, line) for e in entries):
            sys.exit("対応表に、海か線の色が入っています")
    else:
        entries = [(f"#{c:06X}", c, [None], []) for c, k in zip(colors, cpx) if c not in (sea, line) and k >= a.min_pixels]
        groups = []
    m = label_map(idx, colors, entries, sea, line)
    del idx
    n = FIRST + len(entries)
    P = count_rows(m, n)
    px = P.sum(0)
    area = [math.fsum((P[:, i] * S).tolist()) for i in range(n)]
    empty = [e[0] for i, e in enumerate(entries, FIRST) if not px[i]]
    if empty:
        sys.exit(f"1ピクセルもない名前があります。範囲を確かめてください: {empty}")
    half = split_borders(m, n, S, a.border_radius, wrap, np.array([-1, -2, -3] + [e[1] for e in entries]))
    print(f"国境線を分けた（{time.time() - start:.0f}秒）")

    os.makedirs(a.out, exist_ok=True)
    known = {}
    for e in entries:
        known.setdefault(e[1], []).append(e[0])
    kind = lambda c: "海" if c == sea else "線" if c == line else "・".join(known.get(c, [])) or "（対応表にない色）"
    write(a.out, "by_color.csv", ["色", "名前", "ピクセル数", "面積km2（塗りのみ）"],
          [[f"#{colors[i]:06X}", kind(colors[i]), int(cpx[i]), repr(carea[i])] for i in np.argsort(-np.array(carea))])
    HEAD = ["ピクセル数", "面積km2（塗りのみ）", "国境線の片側半分km2", "面積km2（国境線の半分を加算）"]
    write(a.out, "by_name.csv", ["名前", "色"] + groups + HEAD,
          [[e[0], f"#{e[1]:06X}"] + e[3] + [int(px[i]), repr(area[i]), repr(float(half[i])), repr(area[i] + float(half[i]))] for i, e in enumerate(entries, FIRST)])
    for g, title in enumerate(groups):
        t = {}
        for i, e in enumerate(entries, FIRST):
            t.setdefault(e[3][g], []).append(i)
        rows = []
        for k, v in t.items():
            f, b = math.fsum(area[i] for i in v), math.fsum(float(half[i]) for i in v)
            rows.append([k, "・".join(dict.fromkeys(entries[i - FIRST][0] for i in v)), int(sum(px[i] for i in v)), repr(f), repr(b), repr(f + b)])
        write(a.out, f"by_group_{g + 1}_{title}.csv", [title, "含む名前"] + HEAD, rows)
    if a.land:
        tiles, h2, w2 = load_tiles(a.land, a.cols)
        if (h2, w2) != (height, width):
            sys.exit("--land の画像の大きさが、--map と違います")
        land, target = np.empty((height, width), bool), hex_to_int(a.land_color)
        for oy, ox, t in tiles:
            for y in chunks(len(t)):
                q = t[y:y + STEP]
                land[oy + y:oy + y + len(q), ox:ox + q.shape[1]] = color_key(q) == target
        del tiles, t, q
        names = [("（塗りのない陸）", ""), ("海", ""), ("（対応表にない色）", "")] + [(e[0], f"#{e[1]:06X}") for e in entries]
        gs = [[""] * len(groups)] * FIRST + [e[3] for e in entries]
        rows = [[i, *b, names[k][0], names[k][1], *gs[k], fp, repr(fa), lp, repr(la), repr(t)]
                for i, b, v in landmasses(m, n, land, S, a.land_radius, wrap) for k, fp, fa, lp, la, t in v]
        write(a.out, "by_landmass.csv", ["かたまり"] + list(RECT) + ["名前", "色"] + groups + ["ピクセル数（塗りのみ）", "面積km2（塗りのみ）", "国境線のピクセル数", "国境線km2", "面積km2（国境線込み）"], rows)
    print(f"終わり（{time.time() - start:.0f}秒）")


if __name__ == "__main__":
    main()
