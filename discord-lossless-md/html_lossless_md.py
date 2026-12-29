"""DiscordChatExporter の HTML を、lossless_md.py（JSON版）と同じ書式のロスレス最小Markdownに変換する。

方針
- 入力のHTMLは読むだけ。1つのHTMLから1つのMarkdownを作る（名前は拡張子だけ .md に替える）。
- 発言は1件も落とさない。システム通知（通話・参加・ピン留めなど）も残し、種別を印で示す。
- HTMLには元のDiscord記法が残っていないので、本文は表示用のHTMLから機械的に復元する。
    <strong>→**…**、<em>→*…*、<u>→__…__、<s>→~~…~~、スポイラー→||…||、
    インラインコード→`…`、複数行コード→```言語 … ```、引用→行頭「> 」、
    見出し h1〜h3→行頭「# 」〜「### 」、箇条書き→行頭「- 」、
    リンク→表示文字とURLが同じならURLのまま、違えば [表示](URL)、
    メンション・絵文字→表示どおりの文字（カスタム絵文字は :名前:）。
- 本文の行が構造の記号と紛れる場合は、JSON版と同じく行頭へ「\\」を1文字だけ足す（取れば復元した本文に戻る）。
- HTMLに含まれないもの（リアクションした人の名前、添付の正確なバイト数、ニックネームの履歴など）は書けない。
- 落とすのは、アイコンURL・色・CDNの署名付きURLなど、発言の中身でないメタデータだけ。

使い方
    python -I -X utf8 html_lossless_md.py --output <出力先フォルダ> <HTML> [<HTML> ...]
    複数のHTMLを一度に渡すと、ファイルをまたぐ返信・メッセージリンクも解決する。
"""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString, Tag

FORMAT_VERSION = "html-1.0"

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
RE_JTS = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日\s+(\d{1,2}):(\d{2})")
RE_CHID = re.compile(r"\[(\d+)\]$")

SYSTEM_LABELS = [
    ("started a call", "通話"),
    ("joined the server", "参加通知"),
    ("added ", "追加通知"),
    ("removed ", "削除通知"),
    ("left the group", "退出通知"),
    ("pinned a message", "ピン留め通知"),
    ("changed the channel name", "チャンネル名変更"),
    ("changed the channel icon", "アイコン変更"),
    ("started a thread", "スレッド作成"),
    ("boosted", "ブースト"),
]


def jts(title: str | None) -> tuple[str, str]:
    """'2025年6月15日 20:19' → ('25/06/15 20:19', '2025-06-15')"""
    m = RE_JTS.search(title or "")
    if not m:
        return "??/??/?? ??:??", "????-??-??"
    y, mo, d, h, mi = m.groups()
    return f"{y[2:]}/{int(mo):02d}/{int(d):02d} {int(h):02d}:{mi}", f"{y}-{int(mo):02d}-{int(d):02d}"


def escape_body(text: str) -> list[str]:
    return ["\\" + ln if ESCAPE_RX.match(ln) else ln for ln in text.replace("\r\n", "\n").split("\n")]


def short_ids(ids: list[str]) -> dict[str, str]:
    n = 6
    while True:
        tails = Counter(i[-n:] for i in ids)
        if all(c == 1 for c in tails.values()) or n >= 20:
            return {i: i[-n:] for i in ids}
        n += 1


def classes(t: Tag) -> list[str]:
    return t.get("class") or []


def emoji_text(img: Tag) -> str:
    src = img.get("src") or ""
    alt = img.get("alt") or img.get("title") or "?"
    if "cdn.discordapp.com/emojis" in src:
        return alt if alt.startswith(":") else f":{alt}:"
    return alt


def strip_query(url: str) -> str:
    return url.split("?", 1)[0] if "cdn.discordapp.com" in url or "media.discordapp.net" in url else url


class MD:
    """表示用HTMLから Discord 記法の本文を組み立てる。"""

    def __init__(self):
        self.buf: list[str] = []
        self.after_block = False

    def text(self, s: str):
        if self.after_block and s.startswith("\n"):
            s = s[1:]
        if s:
            self.after_block = False
        self.buf.append(s)

    def cur(self) -> str:
        return "".join(self.buf)

    def block(self, s: str):
        c = self.cur()
        if c and not c.endswith("\n"):
            self.buf.append("\n")
        self.buf.append(s + "\n")
        self.after_block = True

    def result(self) -> str:
        s = self.cur()
        if self.after_block and s.endswith("\n"):
            s = s[:-1]
        return s


def inline(node, md: MD | None = None) -> str:
    """要素の中身を Discord 記法の文字列にする。"""
    own = md is None
    md = md or MD()
    for ch in node.children:
        if isinstance(ch, NavigableString):
            md.text(str(ch))
            continue
        if not isinstance(ch, Tag):
            continue
        cl = classes(ch)
        n = ch.name
        if "chatlog__edited-timestamp" in cl:
            continue
        if n == "strong":
            md.text("**" + inline(ch) + "**")
        elif n == "em":
            md.text("*" + inline(ch) + "*")
        elif n == "u":
            md.text("__" + inline(ch) + "__")
        elif n == "s":
            md.text("~~" + inline(ch) + "~~")
        elif "chatlog__markdown-spoiler" in cl:
            md.text("||" + inline(ch) + "||")
        elif n == "code" and "chatlog__markdown-pre--multiline" in cl:
            lang = next((c[9:] for c in cl if c.startswith("language-")), "")
            body = ch.get_text()
            md.block("```" + lang + "\n" + body + ("" if body.endswith("\n") else "\n") + "```")
        elif n == "code":
            t = ch.get_text()
            fence = "``" if "`" in t else "`"
            md.text(fence + t + fence)
        elif n == "a":
            href = ch.get("href") or ""
            t = inline(ch)
            md.text(href if t.strip() == href or not t.strip() else f"[{t}]({href})")
        elif n == "img":
            md.text(emoji_text(ch))
        elif "chatlog__markdown-quote" in cl:
            q = ch.select_one(".chatlog__markdown-quote-content")
            body = inline(q) if q else ""
            md.block("\n".join("> " + ln for ln in body.split("\n")))
        elif n in ("h1", "h2", "h3"):
            md.block("#" * int(n[1]) + " " + inline(ch).strip())
        elif n in ("ul", "ol"):
            md.block(list_md(ch, 0))
        elif n == "br":
            md.text("\n")
        else:  # mention / timestamp / preserve / その他 → 中身をそのまま
            inline(ch, md)
    return md.result() if own else ""


def list_md(lst: Tag, depth: int) -> str:
    """箇条書き。入れ子の箇条書きは、原文の位置（項目の途中でも）に置く。"""
    lines = []
    for i, li in enumerate(lst.find_all("li", recursive=False), 1):
        mark = f"{i}." if lst.name == "ol" else "-"
        first = True
        tmp = BeautifulSoup("<div></div>", "lxml").div
        pieces: list[str] = []

        def flush():
            nonlocal first, tmp
            txt = inline(tmp)
            if txt.strip() or first:
                txt = txt.strip("\n")
                pieces.append(("  " * depth + f"{mark} " if first else "") + (txt.lstrip(" ") if first else txt))
                first = False
            tmp = BeautifulSoup("<div></div>", "lxml").div

        for c in list(li.children):
            if isinstance(c, Tag) and c.name in ("ul", "ol"):
                flush()
                pieces.append(list_md(c, depth + 1))
            else:
                tmp.append(c.__copy__() if isinstance(c, Tag) else NavigableString(str(c)))
        if tmp.contents or first:
            flush()
        lines.append("\n".join(pieces))
    return "\n".join(lines)


def plain(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)) if node else ""


class Msg:
    """1件の発言。属性: id ts day user display uid bot kind edited pinned reply body extras reacts sid html_text"""
    reacts: list[str] | None = None


def parse_file(path: Path) -> dict:
    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "lxml")
    pre = [e.get_text(strip=True) for e in soup.select(".preamble__entry")]
    post = [e.get_text(strip=True) for e in soup.select(".postamble__entry")]
    m = RE_CHID.search(path.stem)
    chid = m.group(1) if m else "?"
    msgs: list[Msg] = []
    for group in soup.select(".chatlog__message-group"):
        g_user = g_disp = g_uid = None
        g_bot = False
        for cont in group.select(".chatlog__message-container"):
            x = Msg()
            x.id = cont.get("data-message-id") or (cont.get("id") or "").rsplit("-", 1)[-1]
            prim = cont.select_one(".chatlog__message-primary")
            x.pinned = "chatlog__message-container--pinned" in classes(cont)
            x.kind = ""
            x.reply = None
            x.extras = []
            sysa = prim.select_one(".chatlog__system-notification-author")
            if sysa is not None:
                x.user = sysa.get("title") or sysa.get_text(strip=True)
                x.display = sysa.get_text(strip=True)
                x.uid = sysa.get("data-user-id") or "?"
                x.bot = False
                tsn = prim.select_one(".chatlog__system-notification-timestamp")
                x.ts, x.day = jts(tsn.get("title") if tsn else None)
                content = prim.select_one(".chatlog__system-notification-content")
                txt = plain(content)
                x.kind = next((lab for k, lab in SYSTEM_LABELS if k in txt), "システム通知")
                x.body = txt
                x.html_text = txt
                x.edited = None
                msgs.append(x)
                continue
            au = prim.select_one(".chatlog__author")
            if au is not None:
                g_user = au.get("title") or au.get_text(strip=True)
                g_disp = au.get_text(strip=True)
                g_uid = au.get("data-user-id") or "?"
                g_bot = prim.select_one(".chatlog__author-tag") is not None
                tse = prim.select_one(".chatlog__timestamp")
            else:
                tse = cont.select_one(".chatlog__short-timestamp")
            x.user, x.display, x.uid, x.bot = g_user or "?", g_disp or "?", g_uid or "?", g_bot
            x.ts, x.day = jts(tse.get("title") if tse else None)
            ed = prim.select_one(".chatlog__content .chatlog__edited-timestamp")
            x.edited = jts(ed.get("title"))[0] if ed is not None else None
            rp = prim.select_one(".chatlog__reply")
            if rp is not None:
                link = rp.select_one(".chatlog__reply-link")
                rid = None
                if link is not None:
                    mm = re.search(r"scrollToMessage\(event,\s*'(\d+)'\)", link.get("onclick") or "")
                    rid = mm.group(1) if mm else None
                ra = rp.select_one(".chatlog__reply-author")
                x.reply = {"id": rid, "author": (ra.get("title") if ra else None) or plain(ra),
                           "text": plain(rp.select_one(".chatlog__reply-content")) or plain(rp)}
            content = prim.select_one(".chatlog__content")
            x.body = inline(content) if content is not None else ""
            x.html_text = content.get_text() if content is not None else ""
            ex = x.extras
            for a in prim.select(".chatlog__attachment"):
                hid = "（スポイラー）" if "chatlog__attachment--hidden" in classes(a) else ""
                gen = a.select_one(".chatlog__attachment-generic")
                if gen is not None:
                    name = plain(gen.select_one(".chatlog__attachment-generic-name"))
                    size = plain(gen.select_one(".chatlog__attachment-generic-size"))
                    ex.append(f"〔添付: {name} ({size}){hid}〕")
                    continue
                media = a.select_one("[title]")
                t = (media.get("title") if media is not None else "") or ""
                mm = re.match(r"^\w+: (.*) \(([\d.,]+ \w+)\)$", t)
                if mm:
                    ex.append(f"〔添付: {mm.group(1)} ({mm.group(2)}){hid}〕")
                else:
                    href = (a.select_one("a") or {}).get("href", "") if a.select_one("a") else ""
                    ex.append(f"〔添付: {t or strip_query(href).rsplit('/', 1)[-1]}{hid}〕")
            for st in prim.select(".chatlog__sticker"):
                ex.append(f"〔スタンプ: {st.get('title') or '?'}〕")
            for e in prim.select(".chatlog__embed"):
                inv = e.select_one(".chatlog__embed-invite-container")
                if inv is not None:
                    gl = inv.select_one(".chatlog__embed-invite-guild-name a")
                    ex.append(f"〔招待: {plain(gl)} | {gl.get('href') if gl else ''}〕")
                    cn = plain(inv.select_one(".chatlog__embed-invite-channel-name"))
                    if cn:
                        ex.append(f"  チャンネル: {cn}")
                    continue
                gi = e.select_one(".chatlog__embed-generic-image, .chatlog__embed-generic-video, .chatlog__embed-generic-gifv")
                if gi is not None and e.select_one(".chatlog__embed-text") is None:
                    ex.append(f"〔埋込: 画像・動画 | {strip_query(gi.get('src') or '')}〕")
                    continue
                tl = e.select_one(".chatlog__embed-title")
                tlink = e.select_one(".chatlog__embed-title-link")
                head = " | ".join(v for v in (inline(tl).strip() if tl else "", tlink.get("href") if tlink else "") if v)
                ex.append(f"〔埋込: {head}〕" if head else "〔埋込〕")
                lines = []
                aut = e.select_one(".chatlog__embed-author")
                if aut is not None:
                    lines.append(f"作者: {plain(aut)}")
                ds = e.select_one(".chatlog__embed-description")
                if ds is not None:
                    lines.append(inline(ds))
                for f in e.select(".chatlog__embed-field"):
                    lines.append(f"{inline(f.select_one('.chatlog__embed-field-name') or f).strip()}: "
                                 f"{inline(f.select_one('.chatlog__embed-field-value') or f).strip()}")
                ft = e.select_one(".chatlog__embed-footer-text")
                if ft is not None:
                    lines.append(f"フッター: {plain(ft)}")
                yt = e.select_one(".chatlog__embed-youtube")
                if yt is not None and not tlink:
                    lines.append(f"動画: {yt.get('src')}")
                for ln in "\n".join(lines).split("\n"):
                    if ln:
                        ex.append(f"  {ln}")
            reacts = []
            for r in prim.select(".chatlog__reaction"):
                img = r.select_one("img")
                lab = emoji_text(img) if img is not None else (r.get("title") or "?")
                reacts.append(f"{lab}{plain(r.select_one('.chatlog__reaction-count'))}")
            if reacts:
                x.reacts = reacts
            msgs.append(x)
    return {"path": path, "chid": chid, "pre": pre, "post": post, "msgs": msgs}


def build(files: list[Path], outdir: Path) -> list[dict]:
    docs = [parse_file(p) for p in files]
    index: dict[str, dict] = {}
    chnames = {}
    for d in docs:
        name = d["pre"][-1] if d["pre"] else d["path"].stem
        chnames[d["chid"]] = name.split(" / ")[-1]
        sids = short_ids([m.id for m in d["msgs"]])
        for m in d["msgs"]:
            m.sid = sids[m.id]
            c = (m.body or "").replace("\n", " ")
            if not c:
                c = "[添付]" if any(e.startswith("〔添付") for e in m.extras) else ("[埋込]" if m.extras else "")
            index[m.id] = {"ch": d["chid"], "ts": m.ts, "name": m.user, "sid": m.sid,
                           "snip": c[:20] + ("…" if len(c) > 20 else "")}

    def ch_label(cid):
        return f"#{chnames[cid]}" if cid in chnames else f"#未取得チャンネル({cid})"

    def ref_label(mid, here):
        t = index.get(mid)
        if not t:
            return None
        where = "" if t["ch"] == here else ch_label(t["ch"]) + " "
        return f"{where}{t['ts']} {t['name']} ·{t['sid']}「{t['snip']}」"

    stats = []
    outdir.mkdir(parents=True, exist_ok=True)
    for d in docs:
        msgs, cid = d["msgs"], d["chid"]
        people: dict[str, dict] = {}
        types = Counter()
        for m in msgs:
            p = people.setdefault(m.uid, {"name": m.user, "nicks": [], "n": 0, "bot": getattr(m, "bot", False)})
            p["n"] += 1
            if m.display and m.display != m.user and m.display not in p["nicks"]:
                p["nicks"].append(m.display)
            types[m.kind or ("返信" if m.reply else "通常")] += 1
        pre = d["pre"]
        server = pre[0] if pre else "?"
        chname = pre[1] if len(pre) > 1 else d["path"].stem
        cat, _, name = chname.rpartition(" / ")
        exported = next((x for x in d["post"] if x.startswith("Exported")), "")
        tz = next((x for x in d["post"] if x.startswith("Timezone")), "")
        out = [f"# {name}", ""]
        out.append(f"- 元HTML: `{d['path'].name}`（DiscordChatExporter のHTML書き出し。{exported}{' / ' + tz if tz else ''}）")
        out.append(f"- サーバー: {server}" + (f" / カテゴリ: {cat}" if cat else "") + f" / チャンネルID: {cid}")
        if msgs:
            out.append(f"- 期間: {msgs[0].ts} 〜 {msgs[-1].ts}（JST）")
        tlist = " / ".join(f"{k} {v:,}" for k, v in types.most_common())
        empty = sum(1 for m in msgs if not m.body and not m.extras and not getattr(m, "reacts", None))
        out.append(f"- 発言数: {len(msgs):,}件（{tlist}）" + (f"。うち本文・添付ともにないもの {empty}件（投票など、HTMLに中身が書き出されていない発言）" if empty else ""))
        out.append("- 記法: 発言は `[YY/MM/DD HH:MM] ユーザー名 ·発言ID末尾`。(編 日時)=編集済み、(ピン)=ピン留め、↳=返信先、"
                   "〔〕=付帯情報、行頭の `\\` は構造保護のために足した1文字（取れば本文に戻る）。")
        out.append("- 本文はHTMLの表示から機械的に復元したDiscord記法（**太字**、__下線__、~~取消~~、`コード`、> 引用、# 見出し、- 箇条書き）。"
                   "リアクションした人の名前と、添付の正確なバイト数はHTMLにないため書いていない。")
        out.append(f"- 変換: html_lossless_md.py（書式 {FORMAT_VERSION}）")
        out.append("")
        out.append("| ユーザー名 | 表示名 | 発言数 | ユーザーID |")
        out.append("|---|---|---:|---|")
        for uid, p in sorted(people.items(), key=lambda kv: -kv[1]["n"]):
            nicks = "、".join(p["nicks"]).replace("|", "｜")
            out.append(f"| {p['name']}{'（Bot）' if p['bot'] else ''} | {nicks} | {p['n']:,} | {uid} |")
        out.append("")
        prev = None
        for m in msgs:
            if m.day != prev:
                out += [f"## {m.day}", ""]
                prev = m.day
            head = f"[{m.ts}] {m.user} ·{m.sid}"
            if m.kind:
                head += f" 〈{m.kind}〉"
            if m.edited:
                head += f" (編 {m.edited})"
            if m.pinned:
                head += " (ピン)"
            if m.reply:
                lab = ref_label(m.reply["id"], cid) if m.reply["id"] else None
                if lab:
                    head += f" ↳{lab}"
                elif m.reply["id"]:
                    snip = m.reply["text"][:20] + ("…" if len(m.reply["text"]) > 20 else "")
                    head += f" ↳{m.reply['author']} 発言 {m.reply['id']}（未取得）「{snip}」"
                else:
                    head += f" ↳（返信先なし）「{m.reply['text'][:20]}」"
            out.append(head)
            if m.body:
                out += escape_body(m.body)
            extras = list(m.extras)
            for ch_id, msg_id in RE_DISCORD_URL.findall(m.body or ""):
                if msg_id:
                    lab = ref_label(msg_id, cid)
                    extras.append(f"〔リンク先: {lab or ch_label(ch_id) + ' 発言 ' + msg_id + '（未取得）'}〕")
                else:
                    extras.append(f"〔リンク先: {ch_label(ch_id)}〕")
            if getattr(m, "reacts", None):
                extras.append("〔リアクション: " + " ".join(m.reacts) + "〕")
            out += extras
            out.append("")
        dst = outdir / (d["path"].stem + ".md")
        dst.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
        stats.append({"file": dst.name, "messages": len(msgs), "exported": exported, "types": dict(types), "docs": d})
    return stats


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("html", type=Path, nargs="+")
    a = ap.parse_args()
    for s in build(a.html, a.output):
        print(s["file"], s["messages"], s["exported"], s["types"])


if __name__ == "__main__":
    main()
