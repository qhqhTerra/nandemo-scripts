"""DiscordChatExporter の JSON を、発言の区切りで複数のファイルに分ける（Google ドライブの10MB制限対策）。

- 文字列を作り直さず、元のバイト列を発言の境目で切り出してつなぐ。各発言・冒頭（guild/channel 等）・
  末尾（messageCount 等）の文字は原本のまま。messageCount も原本の総数のまま残す（書き換えない）。
- 分け方は2通り。
  - 既定（バイト数で均等）: <元の名前>_part1of2.json, _part2of2.json ...
  - --by-month（月ごと。2026-12-14 から）: <元の名前>_part01of13_2026-02.json ...
    1か月が --max-bytes を超える月だけ、日の境目で分ける（2つなら「前半」「後半」、3つなら「上旬」「中旬」「下旬」）。
    月の判定は発言の時刻（JSONに書かれたJST）の年月。
- 出力先は既定で元ファイルと同じフォルダ（--outdir で変えられる）。元ファイルは消さない。
- 書き出したあと、各分割ファイルを読み直して、冒頭・末尾が原本と同じで、
  発言の並びをつなぐと原本と完全に一致することを確かめる。

使い方
    python -X utf8 split_json.py <JSONファイル> [--max-bytes 9000000] [--by-month] [--outdir <フォルダ>]
"""

import argparse
import json
import math
from itertools import groupby
from pathlib import Path

LABELS = {2: ["前半", "後半"], 3: ["上旬", "中旬", "下旬"]}


def balanced_cuts(sizes, n_parts):
    """sizes を n_parts 個にほぼ均等に分ける切れ目（インデックス）"""
    total = sum(sizes)
    cuts, acc, k = [], 0, 1
    for i, sz in enumerate(sizes):
        acc += sz
        if k < n_parts and acc >= total * k / n_parts:
            cuts.append(i + 1)
            k += 1
    return cuts


def plan_by_bytes(spans_sizes, max_bytes, raw_len):
    n = math.ceil(raw_len / max_bytes)
    bounds = [0] + balanced_cuts(spans_sizes, n) + [len(spans_sizes)]
    return [(bounds[i], bounds[i + 1], None) for i in range(n)]


def plan_by_month(timestamps, sizes, max_bytes, overhead):
    plan = []
    idx = 0
    for month, grp in groupby(range(len(timestamps)), key=lambda i: timestamps[i][:7]):
        ids = list(grp)
        start, end = ids[0], ids[-1] + 1
        msize = sum(sizes[start:end]) + overhead
        if msize <= max_bytes:
            plan.append((start, end, month))
            continue
        # 日の境目でほぼ均等に分ける
        n = math.ceil(msize / max_bytes)
        days = [(d, list(g)) for d, g in groupby(range(start, end), key=lambda i: timestamps[i][:10])]
        dsizes = [sum(sizes[i] for i in g) for _, g in days]
        cuts = balanced_cuts(dsizes, n)
        dbounds = [0] + cuts + [len(days)]
        names = LABELS.get(n) or [f"{k + 1}" for k in range(n)]
        for k in range(n):
            ds = days[dbounds[k]: dbounds[k + 1]]
            plan.append((ds[0][1][0], ds[-1][1][-1] + 1, f"{month}{names[k]}"))
        idx = end
    return plan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--max-bytes", type=int, default=9_000_000)
    ap.add_argument("--by-month", action="store_true")
    ap.add_argument("--outdir", type=Path, default=None)
    args = ap.parse_args()

    raw = args.path.read_bytes()
    s = raw.decode("utf-8")
    original = json.loads(s)
    dec = json.JSONDecoder()

    key = s.index('"messages"')
    pos = s.index("[", key) + 1
    spans = []
    while True:
        while s[pos] in " \t\r\n,":
            pos += 1
        if s[pos] == "]":
            break
        _, end = dec.raw_decode(s, pos)
        spans.append((pos, end))
        pos = end
    assert len(spans) == len(original["messages"]), "発言の数が合わない"

    head = s[: spans[0][0]]
    sep = s[spans[0][1]: spans[1][0]]
    tail = s[spans[-1][1]:]
    sizes = [len(s[a:b].encode("utf-8")) for a, b in spans]

    if args.by_month:
        sep_len = len(sep.encode("utf-8"))
        overhead = len((head + tail).encode("utf-8"))
        plan = plan_by_month([m["timestamp"] for m in original["messages"]],
                             [x + sep_len for x in sizes], args.max_bytes, overhead)
    else:
        plan = plan_by_bytes(sizes, args.max_bytes, len(raw))  # 2026-12-14 以前の分割と同じ切れ目

    n_parts = len(plan)
    width = 2 if (args.by_month and n_parts >= 10) else 1
    outdir = args.outdir or args.path.parent
    outdir.mkdir(parents=True, exist_ok=True)
    stem = args.path.stem
    joined = []
    for p, (a0, b0, label) in enumerate(plan):
        chunk = spans[a0:b0]
        text = head + sep.join(s[a:b] for a, b in chunk) + tail
        name = f"{stem}_part{p + 1:0{width}d}of{n_parts}" + (f"_{label}" if label else "") + ".json"
        out = outdir / name
        out.write_bytes(text.encode("utf-8"))
        back = json.loads(out.read_text(encoding="utf-8"))
        for k2 in original:
            if k2 != "messages":
                assert back[k2] == original[k2], f"{k2} が変わった"
        joined += back["messages"]
        first, last = back["messages"][0]["timestamp"][:10], back["messages"][-1]["timestamp"][:10]
        size = out.stat().st_size
        assert size <= args.max_bytes or not args.by_month, f"{name} が上限を超えた"
        print(f"{out.name}: {len(back['messages']):,}件 {size / 1e6:.2f}MB {first}〜{last}")
    assert joined == original["messages"], "つないだ発言が原本と一致しない"
    print(f"検証OK: {n_parts}分割、計 {len(joined):,}件が原本と一致")


if __name__ == "__main__":
    main()
