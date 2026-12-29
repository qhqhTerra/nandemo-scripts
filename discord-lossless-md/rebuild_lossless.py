r"""取得回ごとの生JSONをすべて合流し、ロスレスMarkdownと索引を作り直す。

何をするか
  1. <root> の下の「YYYY-MM-DD 生JSON」フォルダをすべて読む（読むだけで、書き換えない）。
  2. チャンネルIDごとに発言を合わせ、発言IDで重なりを除く。同じ発言は、後から書き出したほうを採る（編集が反映される）。
     前の取得にあって後の取得にない発言（あとで消されたものなど）は残す。
  3. lossless_md.py で変換し、verify_lossless.py で照合する。ここまでは一時フォルダで行う。
  4. --apply を付けたときだけ、<root>/ロスレスMarkdown を更新する。中身が変わったファイルだけを書く。
     _index.md（索引）・_変換レポート.json・_検証結果.txt も作り直す。

記録ファイルは持たない。置き場所（サブフォルダ）は、今ある ロスレスMarkdown の中の場所をチャンネルIDで引いて決める。
サーバー上でカテゴリや名前が変わっても、置き場所は変えず、ファイル名だけを新しい名前にする（旧名は索引に残る）。
初めて出てきたチャンネルの置き場所は --place で渡す。渡し忘れると、一覧を出して止まる。

使い方
  python -X utf8 rebuild_lossless.py --root "<ログの親フォルダ>" --place <チャンネルID>=<サブフォルダ> ...
  （結果を見て問題がなければ、同じ指定に --apply を足してもう一度）
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from lossless_md import load_files  # noqa: E402

RAW_RX = re.compile(r"^(\d{4}-\d\d-\d\d) 生JSON")
CID_RX = re.compile(r"\[(\d{15,})\]")
MD_NAME = "ロスレスMarkdown"


def cid_of(name):
    m = CID_RX.findall(name)
    return m[-1] if m else None


def clean(stem):
    """「 (after 2026-12-08)」などの期間の付け足しを除いた名前"""
    return re.sub(r"(?: \((?:after|before|between) [^)]*\))+$", "", stem)


def load_raw(folders):
    """チャンネルIDごとに [(取得フォルダ名, 書き出し日時, 名前, データ)] を、書き出しの古い順に返す。"""
    src = defaultdict(list)
    for f in folders:
        files = sorted(p for p in f.rglob("*.json") if not p.name.startswith("_"))
        for path, data in load_files(files):
            src[str(data["channel"]["id"])].append((f.name, data["exportedAt"], clean(path.stem), data))
    for items in src.values():
        items.sort(key=lambda x: x[1])
    return src


def merge(items):
    msgs = {}
    for _, _, _, d in items:
        for m in d["messages"]:
            msgs[str(m["id"])] = m
    return sorted(msgs.values(), key=lambda m: int(m["id"]))


def month_parts(items, msgs):
    """月ごとに分けて保管しているチャンネルなら、[(期間, 発言)] を返す。既存の分け目は変えない。"""
    label = {}
    labels = []
    for _, _, _, d in items:
        for part in d.get("_split") or []:
            if part["label"]:
                labels.append(part["label"])
                for m in d["messages"][part["start"]:part["end"]]:
                    label[str(m["id"])] = part["label"]
    if not labels:
        return None
    out = []
    for m in msgs:
        month = m["timestamp"][:7]
        name = label.get(str(m["id"])) or (out[-1][0] if out and out[-1][0].startswith(month) else month)
        if not out or out[-1][0] != name:
            out.append((name, []))
        out[-1][1].append(m)
    assert len({n for n, _ in out}) == len(out), "月ごとの分け目が前後している"
    return out


def run(script, *args):
    r = subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / script), *map(str, args)],
                       capture_output=True, encoding="utf-8")
    if r.returncode:
        raise SystemExit(f"{script} が失敗しました。\n{r.stderr[-2000:]}")
    return r.stdout


def cell(s):
    return str(s).replace("|", "｜").replace("\n", " ")


def make_index(raws, src, merged, place, today):
    jst = lambda ts: ts[:16].replace("T", " ")
    newest = raws[-1].name
    fetch = {f.name: {"ch": 0, "n": 0, "add": 0, "t": []} for f in raws}
    added = {}
    for c, items in src.items():
        seen = set()
        for name in fetch:
            ids = {str(m["id"]) for f, _, _, d in items if f == name for m in d["messages"]}
            here = [t for f, t, _, _ in items if f == name]
            if here:
                fetch[name]["ch"] += 1
                fetch[name]["n"] += len(ids)
                fetch[name]["add"] += len(ids - seen)
                fetch[name]["t"] += here
            if name == newest:
                added[c] = len(ids - seen)
            seen |= ids
    first = datetime.fromisoformat(min(fetch[newest]["t"])[:19])
    out = ["# ロスレスMarkdown 索引", "",
           f"- **作り直した日**：{today}",
           f"- **収録**：{len(merged)}チャンネル・{sum(map(len, merged.values())):,}件の発言",
           f"- **次の追加取得の開始日時**：`{first - timedelta(hours=1):%Y-%m-%d %H:%M}`"
           "（最新の取得で最初に書き出した時刻の1時間前）",
           "- このファイルは `rebuild_lossless.py` が作る。手で直しても、次の作り直しで消える。", "",
           "## 取得の一覧", "",
           "「新しい発言」は、それより前の取得にない発言の数。", "",
           "| 生JSONのフォルダ | 書き出した時刻 | チャンネル | 発言 | 新しい発言 |", "| :--- | :--- | ---: | ---: | ---: |"]
    for name, x in fetch.items():
        out.append(f"| `{name}/` | {jst(min(x['t']))} 〜 {jst(max(x['t']))} | {x['ch']} | {x['n']:,} | {x['add']:,} |")

    def rows(ids):
        for c in sorted(ids, key=lambda c: (str(place[c]), src[c][-1][2])):
            ch, ms = src[c][-1][3]["channel"], merged[c]
            names = [n.split(" - ", 1)[-1] for _, _, n, _ in src[c]]
            old = [n for n in dict.fromkeys(names) if n != names[-1]]
            yield c, ch, ms, "旧名: " + cell("、".join(re.sub(r" \[\d+\]$", "", n) for n in old)) if old else ""

    out += ["", f"## 最新の取得（`{newest}`）で発言が増えたチャンネル", "",
            "| 置き場所 | サーバー上のカテゴリ / 名前 | チャンネルID | 増えた発言 |", "| :--- | :--- | :--- | ---: |"]
    out += [f"| {place[c]} | {cell(ch.get('category'))} / {cell(ch['name'])} | {c} | {added[c]:,} |"
            for c, ch, _, _ in rows([c for c in src if added[c]])]
    out += ["", "## 全チャンネル", "",
            "「最後の書き出し」より後に更新がなければ、その後の取得には現れない。", ""]
    for folder in sorted({str(p) for p in place.values()}):
        ids = [c for c in src if str(place[c]) == folder]
        out += [f"### {folder}（{len(ids)}）", "",
                "| サーバー上のカテゴリ / 名前 | チャンネルID | 発言 | 期間 | 最後の書き出し | 備考 |", "| :--- | :--- | ---: | :--- | :--- | :--- |"]
        for c, ch, ms, note in rows(ids):
            span = f"{ms[0]['timestamp'][:10]} 〜 {ms[-1]['timestamp'][:10]}" if ms else "—"
            out.append(f"| {cell(ch.get('category'))} / {cell(ch['name'])} | {c} | {len(ms):,} | {span} | {jst(src[c][-1][1])} | {note} |")
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, required=True, help="「YYYY-MM-DD 生JSON」と「ロスレスMarkdown」のある親フォルダ")
    ap.add_argument("--place", nargs="*", default=[], help="初めて出てきたチャンネルの置き場所（チャンネルID=サブフォルダ）")
    ap.add_argument("--apply", action="store_true", help="ロスレスMarkdown を実際に更新する")
    a = ap.parse_args()

    raws = sorted((p for p in a.root.iterdir() if p.is_dir() and RAW_RX.match(p.name)), key=lambda p: p.name)
    dest = a.root / MD_NAME
    if not raws or not dest.is_dir():
        raise SystemExit(f"「YYYY-MM-DD 生JSON」か「{MD_NAME}」が見つかりません: {a.root}")
    current = defaultdict(list)
    for p in dest.rglob("*.md"):
        if cid_of(p.name):
            current[cid_of(p.name)].append(p)
    src = load_raw(raws)

    place = {c: ps[0].parent.relative_to(dest) for c, ps in current.items()}
    folders = {str(p) for p in place.values()}
    for x in a.place:
        c, _, folder = x.partition("=")
        if c in place and str(place[c]) != folder:
            raise SystemExit(f"{c} はすでに {place[c]} にあります。")
        if folder not in folders:
            print(f"注意: 新しいサブフォルダを作ります: {folder}")
        place[c] = Path(folder)
    unknown = [c for c in src if c not in place]
    if unknown:
        print("置き場所の決まっていないチャンネルがあります。--place で渡してください。")
        for c in unknown:
            print(f"  {c}  {src[c][-1][2]}")
        raise SystemExit(1)
    lost = [str(p) for c, ps in current.items() if c not in src for p in ps]
    if lost:
        raise SystemExit("元の生JSONが見つからないMarkdownがあります。生JSONのフォルダがそろっているか確かめてください。\n" + "\n".join(lost))

    merged = {c: merge(items) for c, items in src.items()}
    for c, items in src.items():  # 合流で1件も落としていないこと
        assert {str(m["id"]) for _, _, _, d in items for m in d["messages"]} == {str(m["id"]) for m in merged[c]}

    with tempfile.TemporaryDirectory() as tmp:
        stage, out = Path(tmp) / "in", Path(tmp) / "out"
        for c, items in src.items():
            _, _, name, latest = items[-1]
            data = {k: v for k, v in latest.items() if not k.startswith("_")}
            folder = stage / place[c]
            folder.mkdir(parents=True, exist_ok=True)
            parts = month_parts(items, merged[c])
            jobs = [(name, merged[c])] if parts is None else [
                (f"{name}_part{i:0{2 if len(parts) >= 10 else 1}d}of{len(parts)}_{label}", ms)
                for i, (label, ms) in enumerate(parts, 1)]
            for stem, ms in jobs:
                (folder / (stem + ".json")).write_text(
                    json.dumps({**data, "messages": ms, "messageCount": len(merged[c])}, ensure_ascii=False, indent=2), encoding="utf-8")
        print("変換:", run("lossless_md.py", "--input", stage, "--output", out).strip())
        check = run("verify_lossless.py", "--input", stage, "--output", out)
        print("照合:", " / ".join(check.split("\n")[:2]))
        if "問題 0件" not in check or "本文不一致=0 " not in check:
            raise SystemExit("照合で問題が見つかったので、更新せずに止めます。\n" + check)
        (out / "_検証結果.txt").write_text(check, encoding="utf-8", newline="\n")
        (out / "_index.md").write_text(make_index(raws, src, merged, place, f"{datetime.now():%Y-%m-%d}"), encoding="utf-8", newline="\n")

        new = {p.relative_to(out): p.read_bytes() for p in out.rglob("*") if p.is_file()}
        gone = [p for ps in current.values() for p in ps if p.relative_to(dest) not in new]
        fresh = [r for r in new if not (dest / r).exists()]
        moves = {}  # 名前だけが変わったもの（1本ずつ対応するとき）は改名にして、Drive のファイルIDを保つ
        for p in gone:
            tail = re.sub(r"^.*_part\d+of\d+", "", p.stem) if "_part" in p.stem else ""
            hit = [r for r in fresh if cid_of(r.name) == cid_of(p.name) and (r.stem.endswith(tail) if tail else True)]
            if len(hit) == 1 and hit[0] not in moves.values():
                moves[p] = hit[0]
        changed = [r for r in new if (dest / r).exists() and (dest / r).read_bytes() != new[r]]
        print(f"同じ {len(new) - len(fresh) - len(changed)} / 中身が変わる {len(changed)} / 新しい {len(fresh) - len(moves)} / 改名 {len(moves)} / 不要になる {len(gone) - len(moves)}")
        for p, r in moves.items():
            print(f"  改名: {p.name} → {r.name}")
        if not a.apply:
            print("確認だけです。更新するには --apply を付けてください。")
            return
        for p, r in moves.items():
            p.rename(dest / r)
        for r, body in new.items():
            q = dest / r
            if not q.exists() or q.read_bytes() != body:
                q.parent.mkdir(parents=True, exist_ok=True)
                q.write_bytes(body)
        for p in gone:
            if p not in moves:
                p.unlink()
        bad = [str(r) for r, body in new.items() if (dest / r).read_bytes() != body]
        if bad:
            raise SystemExit("書き込みを確かめられなかったファイル:\n" + "\n".join(bad))
        print(f"更新しました: {dest}")


if __name__ == "__main__":
    main()
