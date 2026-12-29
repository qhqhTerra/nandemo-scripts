"""【枝】なりきりbot（Tupperbox など）の発言が多いサーバー向けの、ロスレスMarkdown変換。
ふつうのサーバーには、2つ上のフォルダの lossless_md.py（本線）を使う。

本線との違い
- なりきりbotの発言（Webhook。isBot が true で discriminator が "0000"）に [Tupper] の印を付ける。
- 同じ Webhook ID を共有する複数のキャラを、(ID, 名前) ごとに分けて数える。本線では1人にまとまってしまう。
- 参加者の対照表（roleplay_user_map.py が作るCSV）を読み、発言ごとに「識別用ニックネーム (Discord ID)」を書く。
- 読めないJSONがあっても、--skip-errors で飛ばして続けられる（飛ばしたものはレポートに残る）。

入力のJSONは書き換えない。発言は落とさず、本文は原文のまま残す（行頭に \\ を足すことだけある）。

使い方
    python -X utf8 roleplay_lossless_md.py --input <JSONのフォルダ> --output <出力先> --user-map <ユーザー識別対照表.csv>
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

FORMAT_VERSION = "1.1-roleplay"

ESCAPE_RX = re.compile(
    r"^(?:"
    r"\\"
    r"|[ \t]*#"
    r"|[ \t]*```"
    r"|[ \t]*([-*_=])(?:[ \t]*\1){2,}[ \t]*$"
    r"|\[\d\d/\d\d/\d\d \d\d:\d\d\]"
    r"|〔"
    r")"
)
RE_DISCORD_URL = re.compile(r"https?://(?:\w+\.)?discord(?:app)?\.com/channels/(?:\d+|@me)/(\d+)(?:/(\d+))?")
PART_RX = re.compile(r"^(.*)_part(\d+)of(\d+)(?:_(.+))?$")

TYPE_LABELS = {
    "Default": "",
    "Reply": "",
    "ThreadCreated": "スレッド作成",
    "ChannelPinnedMessage": "ピン留め通知",
    "PollResult": "投票結果",
    "GuildMemberJoin": "参加通知",
    "ChannelNameChange": "チャンネル名変更",
    "20": "スラッシュコマンド",
    "23": "コンテキストメニュー",
    "8": "ブースト",
    "9": "ブースト",
    "11": "ブースト",
    "RecipientAdd": "追加通知",
    "RecipientRemove": "削除通知",
    "Call": "通話",
}


def is_webhook_tupper(author: dict) -> bool:
    return bool(author.get("isBot")) and str(author.get("discriminator") or "") == "0000"


def load_user_map(path: Path | None) -> dict[str, dict[str, str]]:
    umap: dict[str, dict[str, str]] = {}
    if not path or not path.exists():
        return umap
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            uid = (row.get("Discord ID") or "").strip()
            if uid:
                umap[uid] = {
                    "alias": (row.get("識別用ニックネーム") or "").strip(),
                    "nick": (row.get("最新サーバーニックネーム") or "").strip(),
                    "handle": (row.get("ユーザー名(handle)") or "").strip(),
                }
    return umap


def short_ts(ts: str) -> str:
    return f"{ts[2:4]}/{ts[5:7]}/{ts[8:10]} {ts[11:16]}" if ts else "??/??/?? ??:??"


def escape_body(text: str) -> list[str]:
    lines = text.replace("\r\n", "\n").split("\n")
    return ["\\" + ln if ESCAPE_RX.match(ln) else ln for ln in lines]


def emoji_label(e: dict) -> str:
    name = e.get("name") or "?"
    return f":{name}:" if e.get("id") else name


def short_ids(ids: list[str]) -> dict[str, str]:
    n = 6
    while True:
        tails = Counter(i[-n:] for i in ids)
        if all(c == 1 for c in tails.values()) or n >= 20:
            return {i: i[-n:] for i in ids}
        n += 1


def load_files(files: list[Path], skip_errors: bool) -> tuple[list[tuple[Path, dict]], list[dict]]:
    whole: list[tuple[Path, dict]] = []
    parts: dict[Path, list] = {}
    skipped: list[dict] = []

    for p in files:
        try:
            if p.stat().st_size == 0:
                raise ValueError("0-byte file")
            raw_data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            if skip_errors:
                skipped.append({"file": p.name, "error": str(e)})
                continue
            raise

        m = PART_RX.match(p.stem)
        if m:
            parts.setdefault(p.with_name(m.group(1) + p.suffix), []).append(
                (int(m.group(2)), int(m.group(3)), m.group(4), p, raw_data)
            )
        else:
            whole.append((p, raw_data))

    for base, items in parts.items():
        items.sort(key=lambda x: x[0])
        if [i for i, _, _, _, _ in items] != list(range(1, items[0][1] + 1)):
            raise SystemExit(f"分割ファイルがそろっていません: {base.name}")
        data = None
        split = []
        for _, _, label, p, d in items:
            start = len(data["messages"]) if data else 0
            if data is None:
                data = d
            else:
                data["messages"] += d["messages"]
            split.append({"path": p, "label": label, "start": start, "end": len(data["messages"])})
        data["_parts"] = [x["path"].name for x in split]
        if any(x["label"] for x in split):
            data["_split"] = split
        whole.append((base, data))

    return sorted(whole, key=lambda x: str(x[0])), skipped


def resolve_alias(author: dict, umap: dict[str, dict[str, str]]) -> str:
    uid = str(author.get("id") or "")
    if not author.get("isBot") and uid in umap and umap[uid]["alias"]:
        return umap[uid]["alias"]
    return (author.get("name") or "?").strip()


class Corpus:
    def __init__(self, files: list[Path], root: Path, skip_errors: bool, umap: dict[str, dict[str, str]]):
        self.root = root
        self.umap = umap
        self.files, self.skipped = load_files(files, skip_errors=skip_errors)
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
                a = m.get("author") or {}
                self.msg_index[str(m["id"])] = {
                    "channel_id": str(ch.get("id")),
                    "ts": short_ts(m.get("timestamp") or ""),
                    "name": resolve_alias(a, umap),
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
    umap = corpus.umap

    humans_and_bots: dict[tuple[str, str], dict] = {}
    tuppers: dict[tuple[str, str], dict] = {}
    types = Counter()
    tupper_count = 0

    for m in msgs:
        a = m.get("author") or {}
        uid = str(a.get("id") or "")
        aname = (a.get("name") or "?").strip()
        nick = (a.get("nickname") or aname).strip()
        types[str(m.get("type"))] += 1

        if is_webhook_tupper(a):
            tupper_count += 1
            key = (uid, aname)
            p = tuppers.setdefault(key, {"name": aname, "uid": uid, "n": 0})
            p["n"] += 1
        else:
            key = (uid, "")
            is_bot = bool(a.get("isBot"))
            alias = resolve_alias(a, umap)
            latest_nick = umap[uid]["nick"] if (not is_bot and uid in umap and umap[uid]["nick"]) else nick
            p = humans_and_bots.setdefault(
                key,
                {
                    "handle": aname,
                    "alias": alias,
                    "latest_nick": latest_nick,
                    "bot": is_bot,
                    "uid": uid,
                    "n": 0,
                },
            )
            p["n"] += 1

    part = data.get("_part")
    out = [f"# {ch.get('name')}" + (f"（{part['label']}）" if part else ""), ""]
    if part:
        out.append(
            f"- 元JSON: `{rel.as_posix()}`（月別分割 {part['total']}本中 {part['no']}本目。"
            f"前: {('`' + part['prev'] + '`') if part['prev'] else 'なし'} / "
            f"次: {('`' + part['next'] + '`') if part['next'] else 'なし'}）"
        )
    else:
        out.append(f"- 元JSON: `{rel.as_posix()}`")
    out.append(f"- サーバー: {guild.get('name')} / カテゴリ: {ch.get('category')} / 種類: {ch.get('type')} / チャンネルID: {cid}")
    if ch.get("topic"):
        out.append("- トピック: " + " ⏎ ".join((ch.get("topic") or "").replace("\r\n", "\n").split("\n")))
    if msgs:
        out.append(
            f"- 期間: {short_ts(msgs[0].get('timestamp'))} 〜 {short_ts(msgs[-1].get('timestamp'))}（JST）"
            f"/ 書き出し: {str(data.get('exportedAt'))[:16]}"
        )
    count_labels = {**TYPE_LABELS, "Default": "通常", "Reply": "返信"}
    tlist = " / ".join(f"{count_labels.get(t, t)} {n}" for t, n in types.most_common())
    empty = sum(
        1 for m in msgs if not any(m.get(k) for k in ("content", "attachments", "embeds", "stickers", "forwardedMessage"))
    )
    out.append(
        f"- 発言数: {len(msgs):,}件（{tlist} / うちTupperbox等Webhook {tupper_count:,}件）"
        + (f"。本文・添付なし {empty}件" if empty else "")
    )
    out.append(
        "- 記法: `[YY/MM/DD HH:MM] 識別名 (DiscordID) ·発言ID末尾`。`[Tupper]`=Webhookなりきり発言、`[Bot]`=Botアプリ発言、"
        "(編 日時)=編集済み、(ピン)=ピン留め、↳=返信先、〔〕=付帯情報、行頭 `\\` は構造保護エスケープ（1文字取れば原文）。"
    )
    out.append("")
    out.append("| Discord ID | 識別用ニックネーム | 最新サーバーニックネーム | ユーザー名(handle) | 発言数 |")
    out.append("| :--- | :--- | :--- | :--- | ---: |")
    for _, p in sorted(humans_and_bots.items(), key=lambda kv: -kv[1]["n"]):
        esc = lambda s: s.replace("|", "｜")
        bot_mark = "（Bot）" if p["bot"] else ""
        out.append(
            f"| `{p['uid']}` | {esc(p['alias'])}{bot_mark} | {esc(p['latest_nick'])} | `{esc(p['handle'])}` | {p['n']:,} |"
        )
    out.append("")

    if tuppers:
        out.append(f"### Tupperbox等 Webhook 発言者一覧（全{len(tuppers)}名義・計{tupper_count:,}件）")
        out.append("")
        out.append("| キャラの名義 | 発言数 | Webhook ID |")
        out.append("| :--- | ---: | :--- |")
        for _, p in sorted(tuppers.items(), key=lambda kv: (-kv[1]["n"], kv[1]["name"])):
            cname = p["name"].replace("|", "｜")
            out.append(f"| {cname} | {p['n']:,} | `{p['uid']}` |")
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
        uid = str(a.get("id") or "")
        if is_webhook_tupper(a):
            head = f"[{short_ts(ts)}] [Tupper] {a.get('name')} ·{sids[mid]}"
        elif a.get("isBot"):
            head = f"[{short_ts(ts)}] [Bot] {a.get('name')} ({uid}) ·{sids[mid]}"
        else:
            alias = resolve_alias(a, umap)
            head = f"[{short_ts(ts)}] {alias} ({uid}) ·{sids[mid]}"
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

    stats = {
        "category": ch.get("category") or "",
        "channel": ch.get("name") or "",
        "channel_type": ch.get("type") or "",
        "messages": len(msgs),
        "tupper_messages": tupper_count,
        "tupper_unique_names": len(tuppers),
        "types": dict(types),
    }
    return "\n".join(out) + "\n", stats


def main() -> None:
    ap = argparse.ArgumentParser(description="【枝】なりきりbotの多いサーバー向け：Discordログ → ロスレスMarkdown変換")
    ap.add_argument("--input", type=Path, required=True, help="DiscordChatExporter JSONフォルダ")
    ap.add_argument("--output", type=Path, required=True, help="ロスレスMarkdown出力先フォルダ")
    ap.add_argument("--user-map", type=Path, default=None, help="3層ユーザー識別対照表CSV（任意）")
    ap.add_argument(
        "--report-out",
        type=Path,
        default=None,
        help="変換レポートJSONの出力先（既定: 出力フォルダの親/_Discord変換レポート.json）",
    )
    ap.add_argument("--skip-errors", action="store_true", help="ロック中・0バイトのJSONをスキップして続行")
    args = ap.parse_args()

    umap = load_user_map(args.user_map)
    files = sorted(args.input.rglob("*.json"))
    corpus = Corpus(files, args.input, skip_errors=args.skip_errors, umap=umap)
    args.output.mkdir(parents=True, exist_ok=True)

    report = []
    for p, data in corpus.files:
        if data.get("_split"):
            split = data["_split"]
            jobs = []
            for k, x in enumerate(split):
                sub = {kk: vv for kk, vv in data.items() if kk not in ("messages", "_split", "_parts")}
                sub["messages"] = data["messages"][x["start"]:x["end"]]
                sub["_part"] = {
                    "label": x["label"],
                    "no": k + 1,
                    "total": len(split),
                    "prev": split[k - 1]["path"].stem + ".md" if k else None,
                    "next": split[k + 1]["path"].stem + ".md" if k + 1 < len(split) else None,
                }
                jobs.append((x["path"], sub))
        else:
            jobs = [(p, data)]

        for jp, jd in jobs:
            rel = jp.relative_to(args.input)
            text, stats = render_file(jp, jd, corpus, rel)
            dest = args.output / rel.with_suffix(".md")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8", newline="\n")
            json_bytes = (
                jp.stat().st_size
                if jp.exists()
                else sum(q.stat().st_size for q in jp.parent.glob(jp.stem + "_part*of*" + jp.suffix))
            )
            report.append(
                {
                    "file": rel.as_posix(),
                    "json_bytes": json_bytes,
                    "md_bytes": dest.stat().st_size,
                    **stats,
                }
            )

    report_path = args.report_out or (args.output.parent / "_Discord変換レポート.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(
            {
                "format_version": FORMAT_VERSION,
                "user_map_loaded": len(umap),
                "total_files": len(report),
                "total_messages": sum(r["messages"] for r in report),
                "skipped_files": corpus.skipped,
                "files": report,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        f"Converted {len(report)} files ({sum(r['messages'] for r in report):,} msgs), "
        f"user_map={len(umap)}, skipped={len(corpus.skipped)}, report={report_path}"
    )


if __name__ == "__main__":
    main()
