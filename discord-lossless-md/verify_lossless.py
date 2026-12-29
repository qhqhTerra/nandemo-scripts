"""lossless_md.py の出力を、元のJSONと突き合わせて検証する。

確かめること
1. ファイルごとに、JSONの発言数と、出力の発言見出し行の数が一致する。
2. すべての発言（転送された発言の本文を含む）について、出力から取り出して
   エスケープを戻した本文が、JSONの本文（改行をLFにそろえたもの）と完全に一致する。
3. 置換文字（U+FFFD）がない。ファイルサイズの一覧。

使い方
    python -X utf8 verify_lossless.py --input <JSONのフォルダ> --output <出力先フォルダ>
"""

import argparse
import json
import re
from pathlib import Path

HEADER_RX = re.compile(r"^\[\d\d/\d\d/\d\d \d\d:\d\d\] .*? ·(\d+)(?= |$)")


def unescape(lines):
    return "\n".join(ln[1:] if ln.startswith("\\") else ln for ln in lines)


def blocks(md_text):
    """発言ごとに (短縮ID, 見出し以降の行) を返す。"""
    # ファイル末尾の改行（出力時に1つだけ足したもの）を除いてから行に分ける
    lines = (md_text[:-1] if md_text.endswith("\n") else md_text).split("\n")
    cur = None
    for ln in lines:
        m = HEADER_RX.match(ln)
        if m or ln.startswith("## "):
            if cur:
                yield cur
            cur = (m.group(1), []) if m else None
            continue
        if cur is not None:
            cur[1].append(ln)
    if cur:
        yield cur


def split_block(lines):
    lines = list(lines)
    while lines and lines[-1] == "":  # 区切りの空行と、末尾の改行
        lines.pop()
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()

    total_json = total_md = mismatched = fwd_checked = 0
    problems = []
    notes = []
    rows = []

    def count_fffd(v):
        if isinstance(v, str):
            return v.count("\ufffd")
        if isinstance(v, list):
            return sum(count_fffd(x) for x in v)
        if isinstance(v, dict):
            return sum(count_fffd(x) for x in v.values())
        return 0

    for p in sorted(args.input.rglob("*.json")):
        rel = p.relative_to(args.input)
        md_path = args.output / rel.with_suffix(".md")
        data = json.loads(p.read_text(encoding="utf-8"))
        msgs = data.get("messages") or []
        md = md_path.read_text(encoding="utf-8")
        md_fffd = md.count("\ufffd")
        if md_fffd:
            src_fffd = count_fffd(data)
            if md_fffd > src_fffd:
                problems.append(f"U+FFFD(変換由来): {rel} md={md_fffd} json={src_fffd}")
            else:
                notes.append(f"U+FFFD(元JSON由来): {rel} md={md_fffd} json={src_fffd}")
        bl = list(blocks(md))
        total_json += len(msgs)
        total_md += len(bl)
        if len(bl) != len(msgs):
            problems.append(f"件数不一致: {rel} json={len(msgs)} md={len(bl)}")
            continue
        for m, (sid, lines) in zip(msgs, bl):
            if not str(m["id"]).endswith(sid):
                problems.append(f"順序/ID不一致: {rel} {m['id']} vs {sid}")
                break
            # 本文：見出しの次から、最初の「〔」行の手前まで
            body = []
            rest = []
            for i, ln in enumerate(lines):
                if ln.startswith("〔"):
                    rest = lines[i:]
                    break
                body.append(ln)
            else:
                rest = []
            # 本文が空でも区切りの空行は入るので、末尾の空行は1つだけ取る
            if not rest and body and body[-1] == "":
                body = body[:-1]
            expect = (m.get("content") or "").replace("\r\n", "\n")
            got = unescape(body) if body else ""
            if got != expect:
                mismatched += 1
                if len(problems) < 30:
                    # 本文は表示せず、ずれた位置と前後の文字コードだけを示す
                    i = next((k for k, (x, y) in enumerate(zip(got, expect)) if x != y), min(len(got), len(expect)))
                    ctx = lambda s: " ".join(f"U+{ord(c):04X}" for c in s[max(0, i - 2):i + 3])
                    problems.append(f"本文不一致: {rel.name[-40:]} id={m['id']} len(出力)={len(got)} len(JSON)={len(expect)} 位置={i} 出力[{ctx(got)}] JSON[{ctx(expect)}]")
            fwd = m.get("forwardedMessage")
            if fwd and fwd.get("content"):
                fb = []
                started = False
                for ln in rest:
                    if ln.startswith("〔転送 元:"):
                        started = True
                        continue
                    if started:
                        if ln.startswith("> ") and not ln.startswith("> 〔"):
                            fb.append(ln[2:])
                        else:
                            break
                fwd_checked += 1
                if unescape(fb) != fwd["content"].replace("\r\n", "\n"):
                    mismatched += 1
                    if len(problems) < 30:
                        problems.append(f"転送本文不一致: {rel} id={m['id']}")
        rows.append((rel.as_posix(), p.stat().st_size, md_path.stat().st_size))

    print(f"JSON発言数={total_json:,} 出力発言数={total_md:,} 本文不一致={mismatched} 転送本文の検査={fwd_checked}")
    print(f"問題 {len(problems)}件")
    for x in problems[:30]:
        print("  " + x)
    if notes:
        print(f"注記 {len(notes)}件")
        for x in notes[:30]:
            print("  " + x)
    tj = sum(r[1] for r in rows)
    tm = sum(r[2] for r in rows)
    print(f"合計: JSON {tj/1e6:,.2f}MB → MD {tm/1e6:,.2f}MB（{tj/max(tm,1):.1f}分の1）")
    print("大きい順 上位12:")
    for name, jb, mb in sorted(rows, key=lambda r: -r[2])[:12]:
        print(f"  {mb/1e3:9,.1f}KB ← {jb/1e6:6.2f}MB ({jb/mb:4.1f}倍)  {name}")


if __name__ == "__main__":
    main()
