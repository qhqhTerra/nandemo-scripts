"""DiscordChatExporter の JSON を、全件を残した軽いMarkdownに変換する（ロスレス最小Markdown）。

方針
- 入力のJSONは読むだけ。標準ライブラリだけで動く。
- 1つのJSON（チャンネル・スレッド）から1つのMarkdownを作る。フォルダ構成は入力と同じにする。
  月ごとに分けたJSON（split_json.py --by-month）は、分割ファイルごとに1本ずつ作る。
- 発言は1件も落とさない。Bot・システム通知・スラッシュコマンドも残し、種別を印で示す。
- 本文は原文のまま書く。変えるのは次の2点だけ:
  1. 改行コード CRLF を LF にそろえる。
  2. 本文の行が構造の記号と紛れる場合に、行頭へ「\\」を1文字だけ足す（下の ESCAPE_RX）。
     出力の本文で行頭が「\\」の行は、必ずこの処理で1文字足したものなので、
     行頭の「\\」を1文字取れば原文に戻る。
- 落とすのは、ロール・アイコンURL・色・識別子の繰り返しなど、発言の中身でないメタデータだけ。

使い方
    python -X utf8 lossless_md.py --input <JSONのフォルダ> --output <出力先フォルダ>
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

FORMAT_VERSION = "1.1"  # 1.1: 月ごとに分けたJSONは分割ファイルごとに出力（2026-12-14）

# 発言の見出し行: [YY/MM/DD HH:MM] ユーザー名 ·短縮ID ...
HEADER_RX = re.compile(r"^\[\d\d/\d\d/\d\d \d\d:\d\d\] ")
# 本文の行で、構造と紛れるもの（行頭に「\」を足す）
ESCAPE_RX = re.compile(
    r"^(?:"
    r"\\"                                  # もともと「\」で始まる行（戻すときの曖昧さをなくす）
    r"|[ \t]*#"                            # 見出し記号
    r"|[ \t]*```"                          # コードの囲み
    r"|[ \t]*([-*_=])(?:[ \t]*\1){2,}[ \t]*$"  # 区切り線
    r"|\[\d\d/\d\d/\d\d \d\d:\d\d\]"       # 発言の見出しに似た行
    r"|〔"                                 # 付帯情報の行に似た行
    r")"
)
RE_DISCORD_URL = re.compile(r"https?://(?:\w+\.)?discord(?:app)?\.com/channels/\d+/(\d+)(?:/(\d+))?")

# 発言以外の種別（数字は Discord のメッセージ種別番号）
TYPE_LABELS = {
    "Default": "", "Reply": "",
    "ThreadCreated": "スレッド作成", "ChannelPinnedMessage": "ピン留め通知",
    "PollResult": "投票結果", "GuildMemberJoin": "参加通知", "ChannelNameChange": "チャンネル名変更",
    "20": "スラッシュコマンド", "23": "コンテキストメニュー", "8": "ブースト", "9": "ブースト",
    "11": "ブースト", "RecipientAdd": "追加通知", "RecipientRemove": "削除通知", "Call": "通話",
}


def short_ts(ts: str) -> str:
    """'2026-02-23T22:01:33.123+09:00' → '26/02/23 22:01'（JSONの時刻をそのまま切り出す）"""
    return f"{ts[2:4]}/{ts[5:7]}/{ts[8:10]} {ts[11:16]}" if ts else "??/??/?? ??:??"


def escape_body(text: str) -> list[str]:
    lines = text.replace("\r\n", "\n").split("\n")
    return ["\\" + ln if ESCAPE_RX.match(ln) else ln for ln in lines]


def unescape_body(lines: list[str]) -> str:
    return "\n".join(ln[1:] if ln.startswith("\\") else ln for ln in lines)


def emoji_label(e: dict) -> str:
    name = e.get("name") or "?"
    return f":{name}:" if e.get("id") else name


def short_ids(ids: list[str]) -> dict[str, str]:
    """ファイル内で重ならない最短の末尾桁（6桁以上）を決める。"""
    n = 6
    while True:
        tails = Counter(i[-n:] for i in ids)
        if all(c == 1 for c in tails.values()) or n >= 20:
            return {i: i[-n:] for i in ids}
        n += 1


# 分割ファイルの名前: <元の名前>_partNofM（バイト数で分けたもの）
#                    <元の名前>_partNNofM_<期間>（月ごとに分けたもの。2026-12-14 から）
PART_RX = re.compile(r"^(.*)_part(\d+)of(\d+)(?:_(.+))?$")


def load_files(files: list[Path]) -> list[tuple[Path, dict]]:
    """JSONを読む。split_json.py で分けたファイルは、発言をつないで1つに戻す。
    戻したものの path は、分ける前の名前にする（出力の名前と「元JSON」の表示がそろう）。
    月ごとに分けたもの（名前に期間が付く）は、data["_split"] に各分割ファイルの名前・期間・発言の範囲を持たせ、
    出力も分割ファイルごとに1本ずつ作る（main を参照）。"""
    whole, parts = [], {}
    for p in files:
        m = PART_RX.match(p.stem)
        if m:
            parts.setdefault(p.with_name(m.group(1) + p.suffix), []).append(
                (int(m.group(2)), int(m.group(3)), m.group(4), p))
        else:
            whole.append((p, json.loads(p.read_text(encoding="utf-8"))))
    for base, items in parts.items():
        items.sort(key=lambda x: x[0])
        if [i for i, _, _, _ in items] != list(range(1, items[0][1] + 1)):
            raise SystemExit(f"分割ファイルがそろっていません: {base.name}")
        data = None
        split = []
        for _, _, label, p in items:
            d = json.loads(p.read_text(encoding="utf-8"))
            start = len(data["messages"]) if data else 0
            if data is None:
                data = d
            else:
                data["messages"] += d["messages"]
            split.append({"path": p, "label": label, "start": start, "end": len(data["messages"])})
        data["_parts"] = [x["path"].name for x in split]  # 出力の冒頭に書くためだけの印（JSONには書き戻さない）
        if any(x["label"] for x in split):
            data["_split"] = split
        whole.append((base, data))
    return sorted(whole, key=lambda x: str(x[0]))


class Corpus:
    def __init__(self, files: list[Path], root: Path):
        self.root = root
        self.files = load_files(files)  # (path, data)
        self.channel_names: dict[str, str] = {}
        self.msg_index: dict[str, dict] = {}
        for p, data in self.files:
            ch = data.get("channel") or {}
            self.channel_names[str(ch.get("id"))] = ch.get("name") or p.stem
        for p, data in self.files:
            ch = data.get("channel") or {}
            msgs = data.get("messages") or []
            sids = short_ids([str(m["id"]) for m in msgs])
            for m in msgs:
                content = (m.get("content") or "").replace("\n", " ")
                if not content:
                    if m.get("attachments"):
                        content = "[添付]"
                    elif m.get("embeds"):
                        content = "[埋込]"
                    elif m.get("forwardedMessage"):
                        content = "[転送]"
                self.msg_index[str(m["id"])] = {
                    "channel_id": str(ch.get("id")),
                    "ts": short_ts(m.get("timestamp") or ""),
                    "name": (m.get("author") or {}).get("name") or "?",
                    "sid": sids[str(m["id"])],
                    "snip": content[:20] + ("…" if len(content) > 20 else ""),
                }

    def ch_label(self, cid: str) -> str:
        name = self.channel_names.get(str(cid))
        return f"#{name}" if name else f"#未取得チャンネル({cid})"

    def ref_label(self, mid: str, here_cid: str) -> str | None:
        t = self.msg_index.get(str(mid))
        if not t:
            return None
        where = "" if t["channel_id"] == here_cid else f"{self.ch_label(t['channel_id'])} "
        return f"{where}{t['ts']} {t['name']} ·{t['sid']}「{t['snip']}」"


def render_extras(m: dict, corpus: Corpus, cid: str, prefix: str = "") -> list[str]:
    """付帯情報（添付・スタンプ・埋め込み・リンク先）の行。本文の後ろに置く。"""
    out = []
    for a in m.get("attachments") or []:
        kb = (a.get("fileSizeBytes") or 0) / 1024
        out.append(f"{prefix}〔添付: {a.get('fileName')} ({kb:,.0f}KB)〕")
    for s in m.get("stickers") or []:
        out.append(f"{prefix}〔スタンプ: {s.get('name')}〕")
    for e in m.get("embeds") or []:
        head = " | ".join(x for x in (e.get("title"), e.get("url")) if x)
        out.append(f"{prefix}〔埋込: {head}〕" if head else f"{prefix}〔埋込〕")
        lines = []
        if (e.get("author") or {}).get("name"):
            lines.append(f"作者: {e['author']['name']}")
        if e.get("description"):
            lines.append(e["description"])
        for f in e.get("fields") or []:
            lines.append(f"{f.get('name') or ''}: {f.get('value') or ''}")
        if (e.get("footer") or {}).get("text"):
            lines.append(f"フッター: {e['footer']['text']}")
        for ln in "\n".join(lines).replace("\r\n", "\n").split("\n"):
            if ln:
                out.append(f"{prefix}  {ln}")
    for ch_id, msg_id in RE_DISCORD_URL.findall(m.get("content") or ""):
        if msg_id:
            lab = corpus.ref_label(msg_id, cid)
            out.append(f"{prefix}〔リンク先: {lab or corpus.ch_label(ch_id) + ' 発言 ' + msg_id + '（未取得）'}〕")
        else:
            out.append(f"{prefix}〔リンク先: {corpus.ch_label(ch_id)}〕")
    return out


def render_file(path: Path, data: dict, corpus: Corpus, rel: Path) -> tuple[str, dict]:
    guild = data.get("guild") or {}
    ch = data.get("channel") or {}
    cid = str(ch.get("id"))
    msgs = data.get("messages") or []
    sids = {str(m["id"]): corpus.msg_index[str(m["id"])]["sid"] for m in msgs}

    people: dict[str, dict] = {}
    types = Counter()
    for m in msgs:
        a = m.get("author") or {}
        p = people.setdefault(str(a.get("id")), {"name": a.get("name"), "nicks": [], "bot": a.get("isBot"), "n": 0})
        p["n"] += 1
        nick = a.get("nickname")
        if nick and nick != a.get("name") and nick not in p["nicks"]:
            p["nicks"].append(nick)
        types[str(m.get("type"))] += 1

    part = data.get("_part")  # 月ごとに分けたファイルの1本（main で作る）
    out = [f"# {ch.get('name')}" + (f"（{part['label']}）" if part else ""), ""]
    if part:
        out.append(f"- 元JSON: `{rel.as_posix()}`（月ごとに分けた{part['total']}本のうち{part['no']}本目。"
                   f"前: {('`' + part['prev'] + '`') if part['prev'] else 'なし'} / 次: {('`' + part['next'] + '`') if part['next'] else 'なし'}）")
    else:
        out.append(f"- 元JSON: `{rel.as_posix()}`" + (
            "（10MB制限のため " + "・".join(f"`{x}`" for x in data["_parts"]) + " に分割して保管）" if data.get("_parts") else ""))
    out.append(f"- サーバー: {guild.get('name')} / カテゴリ: {ch.get('category')} / 種類: {ch.get('type')} / チャンネルID: {cid}")
    if ch.get("topic"):
        out.append("- トピック: " + " ⏎ ".join((ch.get("topic") or "").replace("\r\n", "\n").split("\n")))
    if msgs:
        out.append(f"- 期間: {short_ts(msgs[0].get('timestamp'))} 〜 {short_ts(msgs[-1].get('timestamp'))}（JST）/ 書き出し: {str(data.get('exportedAt'))[:16]}")
    count_labels = {**TYPE_LABELS, "Default": "通常", "Reply": "返信"}
    tlist = " / ".join(f"{count_labels.get(t, t)} {n}" for t, n in types.most_common())
    empty = sum(1 for m in msgs if not any(m.get(k) for k in ("content", "attachments", "embeds", "stickers", "forwardedMessage")))
    out.append(f"- 発言数: {len(msgs):,}件（{tlist}）" + (f"。うち本文・添付ともにないもの {empty}件（投票の作成など、JSONに中身が書き出されていない発言）" if empty else ""))
    out.append("- 記法: 発言は `[YY/MM/DD HH:MM] ユーザー名 ·発言ID末尾`。(編 日時)=編集済み、(ピン)=ピン留め、↳=返信先、〔〕=付帯情報、行頭の `\\` は構造保護のために足した1文字（取れば原文）。")
    out.append("")
    out.append("| ユーザー名 | 表示名 | 発言数 | ユーザーID |")
    out.append("|---|---|---:|---|")
    for uid, p in sorted(people.items(), key=lambda kv: -kv[1]["n"]):
        nicks = "、".join(p["nicks"]).replace("|", "｜")
        out.append(f"| {p['name']}{'（Bot）' if p['bot'] else ''} | {nicks} | {p['n']:,} | {uid} |")
    out.append("")

    prev_day = None
    for m in msgs:
        mid = str(m["id"])
        ts = m.get("timestamp") or ""
        day = ts[:10]
        if day != prev_day:
            out += [f"## {day}", ""]
            prev_day = day
        a = m.get("author") or {}
        head = f"[{short_ts(ts)}] {a.get('name')} ·{sids[mid]}"
        mtype = str(m.get("type"))
        label = TYPE_LABELS.get(mtype, mtype)
        if label:
            head += f" 〈{label}〉"
        if m.get("timestampEdited"):
            head += f" (編 {short_ts(m['timestampEdited'])})"
        if m.get("isPinned"):
            head += " (ピン)"
        ref = m.get("reference") or {}
        if ref.get("messageId") and not m.get("forwardedMessage") and mtype != "ThreadCreated":
            lab = corpus.ref_label(ref["messageId"], cid)
            head += f" ↳{lab}" if lab else f" ↳{corpus.ch_label(ref.get('channelId'))} 発言 {ref['messageId']}（未取得）"
        out.append(head)

        if m.get("content"):
            out += escape_body(m["content"])
        extras = render_extras(m, corpus, cid)
        if mtype == "ThreadCreated" and ref.get("channelId"):
            got = "取得済み" if str(ref["channelId"]) in corpus.channel_names else "未取得"
            extras.append(f"〔スレッド: {ref['channelId']}（{got}）〕")
        it = m.get("interaction")
        if it:
            extras.append(f"〔コマンド: /{it.get('name')} 実行者 {(it.get('user') or {}).get('name')}〕")
        fwd = m.get("forwardedMessage")
        if fwd:
            src = corpus.ch_label(ref.get("channelId")) if ref.get("channelId") else "?"
            extras.append(f"〔転送 元: {src} {short_ts(fwd.get('timestamp') or '')}〕")
            if fwd.get("content"):
                extras += ["> " + ln for ln in escape_body(fwd["content"])]
            extras += render_extras(fwd, corpus, cid, prefix="> ")
        reacts = []
        for r in m.get("reactions") or []:
            users = ",".join(u.get("name") or "?" for u in r.get("users") or [])
            reacts.append(f"{emoji_label(r.get('emoji') or {})}{r.get('count')}" + (f"({users})" if users else ""))
        if reacts:
            extras.append("〔リアクション: " + " ".join(reacts) + "〕")
        out += extras
        out.append("")

    stats = {"messages": len(msgs), "types": dict(types)}
    return "\n".join(out) + "\n", stats


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()

    files = sorted(args.input.rglob("*.json"))
    corpus = Corpus(files, args.input)
    report = []
    for p, data in corpus.files:
        if data.get("_split"):
            # 月ごとに分けたものは、分割ファイルごとに1本ずつ出力する（発言IDの末尾はチャンネル全体で決めたもの）
            split = data["_split"]
            jobs = []
            for k, x in enumerate(split):
                sub = {kk: vv for kk, vv in data.items() if kk not in ("messages", "_split", "_parts")}
                sub["messages"] = data["messages"][x["start"]:x["end"]]
                sub["_part"] = {"label": x["label"], "no": k + 1, "total": len(split),
                                "prev": split[k - 1]["path"].stem + ".md" if k else None,
                                "next": split[k + 1]["path"].stem + ".md" if k + 1 < len(split) else None}
                jobs.append((x["path"], sub))
        else:
            jobs = [(p, data)]
        for jp, jd in jobs:
            rel = jp.relative_to(args.input)
            text, stats = render_file(jp, jd, corpus, rel)
            dest = args.output / rel.with_suffix(".md")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8", newline="\n")
            json_bytes = jp.stat().st_size if jp.exists() else sum(
                q.stat().st_size for q in jp.parent.glob(jp.stem + "_part*of*" + jp.suffix))
            report.append({"file": rel.as_posix(), "json_bytes": json_bytes,
                           "md_bytes": dest.stat().st_size, **stats})
    (args.output / "_変換レポート.json").write_text(
        json.dumps({"format_version": FORMAT_VERSION, "files": report}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    print(f"files={len(report)} messages={sum(r['messages'] for r in report)}")


if __name__ == "__main__":
    main()
