"""【枝】なりきりbotの多いサーバーのログを、AIに読ませて要約させるための軽いMarkdownにする。

ロスレスではない。雑音を減らすだけで、話の中身の要約はしない。要約はAIに頼む（README の「AIに任せること」）。
裏取りには roleplay_lossless_md.py の出力を使う。

すること
  1. 意味のないbotの発言と、botへの命令の行を外す（--exclude-bot、--exclude-prefix で足せる）。
     名前を挙げたbotだけを外す。知らないbotの発言は残す。
  2. なりきりbotの発言は残し、[Tupper] の印を付ける（--humans-only で外せる）。
  3. なりきりbotの返信に付く長いURLを「> ↩ @相手:」に縮める。
  4. 同じ人の短い間の連投（既定180秒以内）を1つにまとめる。
  5. リアクション、発言ID、GIFのURLを省く。
  6. 大きいチャンネル（既定350KB超）を、期間で分ける。
  7. 各ファイルの先頭に、AIへの注意書きを入れる（--notice で自分の文に替えられる）。
  8. 返信の書式から「キャラ ↔ 操作している人」の対応表を作る。

使い方
    python -X utf8 roleplay_light_md.py --input <JSONのフォルダ> --output <出力先> --user-map <ユーザー識別対照表.csv>
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

FORMAT_VERSION = "1.1-roleplay-light"

DEFAULT_EXCLUDED_BOTS = {
    "Tupperbox",
    "デイコード（ディスコード連携日程調整サービスbot）",
    "Jockie Music",
}
DEFAULT_EXCLUDED_PREFIXES = ("tul!", "m!")

GIF_HOSTS = ("tenor.com", "klipy.com", "media.tenor.com", "giphy.com")
RE_GIF_ONLY_URL = re.compile(r"^https?://(?:www\.|media\.)?(?:tenor\.com|klipy\.com|giphy\.com)/\S+$", re.I)
RE_TUPPER_REPLY = re.compile(
    r"^>\s*\[Reply to\]\(<https://discord\.com/channels/[^>]+>\):\s*@([^\(@\n]+?)\s*\(@([^\n]+)\)\s*$",
    re.M,
)
PART_RX = re.compile(r"^(.*)_part(\d+)of(\d+)(?:_(.+))?$")

TYPE_LABELS = {
    "Default": "",
    "Reply": "",
    "ThreadCreated": "スレッド作成",
    "ChannelPinnedMessage": "ピン留め通知",
    "PollResult": "投票結果",
    "GuildMemberJoin": "参加通知",
    "ChannelNameChange": "チャンネル名変更",
}


def is_webhook_tupper(author: dict) -> bool:
    return bool(author.get("isBot")) and str(author.get("discriminator") or "") == "0000"


def load_user_map(path: Path | None) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """Returns (uid -> info dict, reverse_lookup_str -> uid)."""
    umap: dict[str, dict[str, str]] = {}
    rev: dict[str, str] = {}
    if not path or not path.exists():
        return umap, rev
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            uid = (row.get("Discord ID") or "").strip()
            if not uid:
                continue
            alias = (row.get("識別用ニックネーム") or "").strip()
            nick = (row.get("最新サーバーニックネーム") or "").strip()
            handle = (row.get("ユーザー名(handle)") or "").strip()
            umap[uid] = {"alias": alias, "nick": nick, "handle": handle}
            for key in (nick, handle, alias):
                if key:
                    rev.setdefault(key, uid)
                    rev.setdefault(key.lower(), uid)
    return umap, rev


def parse_ts(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def short_ts(ts: str) -> str:
    return f"{ts[2:4]}/{ts[5:7]}/{ts[8:10]} {ts[11:16]}" if ts else "??/??/?? ??:??"


def is_gif_embed(embed: dict) -> bool:
    url = (embed.get("url") or "").lower()
    return any(h in url for h in GIF_HOSTS)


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
        for _, _, _, _, d in items:
            if data is None:
                data = d
            else:
                data["messages"] += d["messages"]
        whole.append((base, data))

    return sorted(whole, key=lambda x: str(x[0])), skipped


def build_notice_lines(humans_only: bool, notice_file: Path | None = None) -> list[str]:
    if notice_file:
        text = notice_file.read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip("\n")
        return [("> " + ln).rstrip() for ln in text.split("\n")] + [""]
    mode_desc = "人間の発言だけ" if humans_only else "人間の発言と [Tupper] の発言"
    return [
        "> **【AIが読むときの注意（自動で付けたもの）】**",
        f"> - これは、botへの命令、リアクション、GIFのURLなどを省き、短い間の連投をまとめた軽い版です（{mode_desc}）。原文の確認には、ロスレス版を使ってください。",
        "> - 参加者は「識別用ニックネーム (Discord ID)」の形で書いてあります。",
        "> - 個人名の付いたチャンネルにも、複数の人が書き込んでいることがあります。チャンネル名だけで、発言した人や話の対象を決めないでください。",
        "> - `[Tupper]` は、なりきりbotを通した発言です。冗談や「もしも」の話と、大事な設定が混ざります。捨てずに読み、確定した設定とは決めつけず「要確認」として扱ってください。",
        "> - ほかの資料と食い違うときは、日付の新しさだけで正しいほうを決めず、両方を並べて人に確認してください。",
        "",
    ]


def render_embeds_light(embeds: list[dict], prefix: str = "") -> list[str]:
    out = []
    for e in embeds or []:
        if is_gif_embed(e):
            continue
        title = e.get("title") or ""
        url = e.get("url") or ""
        desc = (e.get("description") or "").strip()
        fields = e.get("fields") or []
        author_name = (e.get("author") or {}).get("name") or ""
        if not any((title, url, desc, fields, author_name)):
            continue
        head = " | ".join(x for x in (title, url) if x)
        out.append(f"{prefix}〔埋込: {head}〕" if head else f"{prefix}〔埋込〕")
        if author_name:
            out.append(f"{prefix}  作者: {author_name}")
        if desc:
            for ln in desc.replace("\r\n", "\n").split("\n"):
                if ln.strip():
                    out.append(f"{prefix}  {ln}")
        for f in fields:
            out.append(f"{prefix}  {f.get('name') or ''}: {f.get('value') or ''}")
    return out


def resolve_alias(author: dict, umap: dict[str, dict[str, str]]) -> str:
    uid = str(author.get("id") or "")
    if not author.get("isBot") and uid in umap and umap[uid]["alias"]:
        return umap[uid]["alias"]
    return (author.get("nickname") or author.get("name") or "?").strip()


def main() -> None:
    ap = argparse.ArgumentParser(description="【枝】なりきりbotの多いサーバー向け：Discordログ → AIに読ませる軽いMarkdown")
    ap.add_argument("--input", type=Path, required=True, help="DiscordChatExporter JSONフォルダ")
    ap.add_argument("--output", type=Path, required=True, help="軽量ビューMarkdown出力先フォルダ")
    ap.add_argument("--user-map", type=Path, default=None, help="3層ユーザー識別対照表CSV（任意）")
    ap.add_argument(
        "--tupper-map-dir",
        type=Path,
        default=None,
        help="キャラ ↔ 操作ユーザー対応表の出力先フォルダ（既定: 出力フォルダの親）",
    )
    ap.add_argument("--merge-seconds", type=int, default=180, help="同一発言者の連投を結合する秒数（既定: 180）")
    ap.add_argument("--split-kb", type=int, default=350, help="このKBを超えるチャンネルを期間分割（0で分割なし、既定: 350）")
    ap.add_argument("--exclude-bot", action="append", default=[], help="追加で除外するBotアプリ名（複数指定可）")
    ap.add_argument("--exclude-prefix", action="append", default=[], help="追加で除外するコマンド接頭辞（複数指定可）")
    ap.add_argument("--notice", type=Path, default=None, help="各ファイルの先頭に入れる注意書きのテキストファイル（省略すると既定の文）")
    ap.add_argument("--humans-only", action="store_true", help="[Tupper]発言を除外して人間発言のみ出力する")
    ap.add_argument("--skip-errors", action="store_true", help="ロック中・0バイトJSONをスキップして続行")
    args = ap.parse_args()

    umap, rev_user = load_user_map(args.user_map)
    excluded_bots = set(DEFAULT_EXCLUDED_BOTS) | set(args.exclude_bot)
    excluded_prefixes = tuple(p.lower() for p in (DEFAULT_EXCLUDED_PREFIXES + tuple(args.exclude_prefix)))

    files = sorted(args.input.rglob("*.json"))
    loaded, skipped = load_files(files, skip_errors=args.skip_errors)
    args.output.mkdir(parents=True, exist_ok=True)

    # Supplement reverse lookup with all observed human nicknames/handles in loaded JSONs
    observed_users: dict[str, dict[str, str]] = {}
    ch_names: dict[str, str] = {}
    msg_index: dict[str, dict] = {}
    for p, data in loaded:
        ch = data.get("channel") or {}
        cid = str(ch.get("id"))
        ch_names[cid] = ch.get("name") or p.stem
        for m in data.get("messages") or []:
            a = m.get("author") or {}
            uid = str(a.get("id") or "")
            if not a.get("isBot") and uid:
                aname = (a.get("name") or "").strip()
                nick = (a.get("nickname") or aname).strip()
                observed_users[uid] = {
                    "alias": umap[uid]["alias"] if (uid in umap and umap[uid]["alias"]) else nick,
                    "nick": umap[uid]["nick"] if (uid in umap and umap[uid]["nick"]) else nick,
                    "handle": umap[uid]["handle"] if (uid in umap and umap[uid]["handle"]) else aname,
                }
                for key in (nick, aname):
                    if key:
                        rev_user.setdefault(key, uid)
                        rev_user.setdefault(key.lower(), uid)

            txt = (m.get("content") or "").replace("\n", " ").strip()
            if not txt:
                txt = (
                    "[添付]"
                    if m.get("attachments")
                    else ("[埋込]" if m.get("embeds") else "[転送]" if m.get("forwardedMessage") else "")
                )
            msg_index[str(m["id"])] = {
                "cid": cid,
                "ts": short_ts(m.get("timestamp") or ""),
                "name": resolve_alias(a, umap),
                "snip": txt[:24] + ("…" if len(txt) > 24 else ""),
            }

    tupper_owner_pairs: Counter[tuple[str, str]] = Counter()
    tupper_owner_channels: dict[tuple[str, str], set[str]] = defaultdict(set)

    index_rows: list[dict] = []
    totals = Counter()

    for p, data in loaded:
        rel = p.relative_to(args.input)
        ch = data.get("channel") or {}
        cid = str(ch.get("id"))
        cname = ch.get("name") or p.stem
        cat = ch.get("category") or ""
        ctype = ch.get("type") or ""
        msgs = data.get("messages") or []

        blocks: list[dict] = []
        dropped_noise = 0
        tupper_kept = 0
        total_att = 0
        total_body_chars = 0

        for m in msgs:
            totals["raw_msgs"] += 1
            a = m.get("author") or {}
            aname = (a.get("name") or "?").strip()
            uid = str(a.get("id") or "")
            is_bot = bool(a.get("isBot"))
            is_tup = is_webhook_tupper(a)

            content = (m.get("content") or "").replace("\r\n", "\n")
            stripped = content.strip()

            # 1. Extract Tupperbox reply ownership pairs BEFORE any filtering
            if stripped:
                for tm in RE_TUPPER_REPLY.finditer(content):
                    char_name = tm.group(1).strip()
                    owner_name = tm.group(2).strip()
                    tupper_owner_pairs[(char_name, owner_name)] += 1
                    tupper_owner_channels[(char_name, owner_name)].add(cname)

            # 2. Exclude blacklisted Bot apps (not Webhooks)
            if is_bot and not is_tup and aname in excluded_bots:
                dropped_noise += 1
                totals["dropped_bot"] += 1
                continue

            # 3. Exclude command prefix lines (e.g. tul!)
            if not is_bot and stripped and stripped.lower().startswith(excluded_prefixes):
                dropped_noise += 1
                totals["dropped_cmd"] += 1
                continue

            # 4. Optional --humans-only filter
            if args.humans_only and is_tup:
                totals["dropped_tupper_opt"] += 1
                continue

            # 5. Clean Tupperbox reply URL lines -> compact quote
            cleaned = RE_TUPPER_REPLY.sub(r"> ↩ @\1:", content).strip()

            # 6. Drop Tenor/Klipy GIF-only URL messages
            is_gif_only = bool(cleaned and RE_GIF_ONLY_URL.match(cleaned))
            if is_gif_only:
                cleaned = ""

            atts = m.get("attachments") or []
            embs_lines = render_embeds_light(m.get("embeds") or [])
            fwd = m.get("forwardedMessage")
            mtype = str(m.get("type") or "Default")

            if not cleaned and not atts and not embs_lines and not fwd and mtype in ("Default", "Reply"):
                if is_gif_only:
                    totals["dropped_gif"] += 1
                else:
                    totals["dropped_empty"] += 1
                dropped_noise += 1
                continue

            if is_tup:
                tupper_kept += 1

            total_att += len(atts)
            total_body_chars += len(cleaned)

            ts_str = m.get("timestamp") or ""
            ts_dt = parse_ts(ts_str)
            day = ts_str[:10] if ts_str else "unknown"
            ym = ts_str[:7] if ts_str else "unknown"

            if is_tup:
                speaker_head = f"[Tupper] {aname}"
            elif is_bot:
                speaker_head = f"[Bot] {aname} ({uid})"
            else:
                alias = resolve_alias(a, umap)
                speaker_head = f"{alias} ({uid})"
            speaker_key = (uid, aname, is_tup)

            ref = m.get("reference") or {}
            has_reply = bool(ref.get("messageId") and not fwd and mtype != "ThreadCreated")
            reply_label = ""
            if has_reply:
                t = msg_index.get(str(ref["messageId"]))
                if t:
                    where = "" if t["cid"] == cid else f"#{ch_names.get(t['cid'], t['cid'])} "
                    reply_label = f" ↳{where}{t['ts']} {t['name']}「{t['snip']}」"
                else:
                    reply_label = f" ↳#{ch_names.get(str(ref.get('channelId')), '未取得')}（未取得発言）"

            extras: list[str] = []
            if atts:
                if len(atts) == 1:
                    a0 = atts[0]
                    extras.append(f"〔添付: {a0.get('fileName')} ({(a0.get('fileSizeBytes') or 0)/1024:,.0f}KB)〕")
                else:
                    names = ", ".join(a.get("fileName") or "?" for a in atts)
                    extras.append(f"〔添付 {len(atts)}件: {names}〕")
            extras.extend(embs_lines)
            if mtype == "ThreadCreated" and ref.get("channelId"):
                extras.append(f"〔スレッド作成: #{ch_names.get(str(ref['channelId']), str(ref['channelId']))}〕")
            if fwd:
                src = f"#{ch_names.get(str(ref.get('channelId')), '不明')}" if ref.get("channelId") else "?"
                extras.append(f"〔転送 元: {src} {short_ts(fwd.get('timestamp') or '')}〕")
                fcontent = (fwd.get("content") or "").replace("\r\n", "\n").strip()
                if fcontent:
                    extras.extend(f"> {ln}" for ln in fcontent.split("\n"))
                for fa in fwd.get("attachments") or []:
                    extras.append(f"> 〔添付: {fa.get('fileName')}〕")
                extras.extend(render_embeds_light(fwd.get("embeds") or [], prefix="> "))

            can_merge = (
                bool(blocks)
                and blocks[-1]["speaker_key"] == speaker_key
                and blocks[-1]["day"] == day
                and not has_reply
                and not fwd
                and mtype == "Default"
                and blocks[-1]["mtype"] == "Default"
                and not blocks[-1]["has_fwd"]
                and ts_dt is not None
                and blocks[-1]["last_dt"] is not None
                and abs((ts_dt - blocks[-1]["last_dt"]).total_seconds()) <= args.merge_seconds
            )

            if can_merge:
                prev = blocks[-1]
                prev["last_dt"] = ts_dt
                prev["merged_count"] += 1
                if cleaned:
                    prev["lines"].append(cleaned)
                prev["lines"].extend(extras)
                totals["merged_msgs"] += 1
            else:
                type_badge = f" 〈{TYPE_LABELS[mtype]}〉" if mtype in TYPE_LABELS and TYPE_LABELS[mtype] else ""
                pin_badge = " (ピン)" if m.get("isPinned") else ""
                head = f"[{short_ts(ts_str)}] {speaker_head}{type_badge}{pin_badge}{reply_label}"
                body_lines = []
                if cleaned:
                    body_lines.append(cleaned)
                body_lines.extend(extras)
                blocks.append(
                    {
                        "day": day,
                        "ym": ym,
                        "speaker_key": speaker_key,
                        "human_uid": None if (is_bot or is_tup) else uid,
                        "last_dt": ts_dt,
                        "mtype": mtype,
                        "has_fwd": bool(fwd),
                        "merged_count": 1,
                        "head": head,
                        "lines": body_lines,
                    }
                )

        totals["output_blocks"] += len(blocks)

        def render_blocks_to_md(sub_blocks: list[dict], part_info: tuple[int, int, str] | None = None) -> str:
            title_suffix = f"（Part {part_info[0]}/{part_info[1]}: {part_info[2]}）" if part_info else ""
            out = [f"# {cname}{title_suffix}", ""]
            out.append(f"- カテゴリ: {cat} / 種類: {ctype} / 元JSON: `{rel.name}`")
            if sub_blocks:
                out.append(
                    f"- 期間: {sub_blocks[0]['day']} 〜 {sub_blocks[-1]['day']} / "
                    f"ブロック数: {len(sub_blocks):,}（元発言数: {sum(b['merged_count'] for b in sub_blocks):,}件）"
                )
            else:
                out.append("- ブロック数: 0")
            if not part_info:
                out.append(f"- 除外ノイズ: {dropped_noise:,}件 / Tupper発言: {tupper_kept:,}件 / 添付: {total_att:,}件")
            out.append("")
            out.extend(build_notice_lines(args.humans_only, args.notice))

            # 3-layer participant mini-table for this file/part
            part_counts: Counter[str] = Counter()
            for b in sub_blocks:
                if b["human_uid"]:
                    part_counts[b["human_uid"]] += b["merged_count"]
            if part_counts:
                out.append("### 参加者ミニ対照表（3層）")
                out.append("")
                out.append("| 識別用ニックネーム | 最新サーバーニックネーム | Discord ID | 発言数 |")
                out.append("| :--- | :--- | :--- | ---: |")
                for h_uid, cnt in part_counts.most_common():
                    info = umap.get(h_uid) or observed_users.get(h_uid) or {"alias": h_uid, "nick": ""}
                    esc = lambda s: s.replace("|", "｜")
                    out.append(f"| {esc(info['alias'])} | {esc(info['nick'])} | `{h_uid}` | {cnt:,} |")
                out.append("")

            prev_day = None
            for b in sub_blocks:
                if b["day"] != prev_day:
                    out.append(f"## {b['day']}")
                    out.append("")
                    prev_day = b["day"]
                out.append(b["head"])
                out.extend(b["lines"])
                out.append("")
            return "\n".join(out)

        full_text = render_blocks_to_md(blocks)
        full_bytes = len(full_text.encode("utf-8"))
        split_limit = args.split_kb * 1024 if args.split_kb > 0 else 0

        written_files: list[tuple[Path, int]] = []
        if split_limit and full_bytes > split_limit and blocks:
            by_ym: list[tuple[str, list[dict]]] = []
            for b in blocks:
                if not by_ym or by_ym[-1][0] != b["ym"]:
                    by_ym.append((b["ym"], [b]))
                else:
                    by_ym[-1][1].append(b)

            chunks: list[tuple[str, list[dict]]] = []
            cur_blocks: list[dict] = []
            cur_yms: list[str] = []
            cur_est = 0
            for ym, ym_blocks in by_ym:
                est = sum(
                    len(b["head"].encode("utf-8")) + sum(len(l.encode("utf-8")) for l in b["lines"]) + 4
                    for b in ym_blocks
                )
                if cur_blocks and (cur_est + est > split_limit):
                    label = cur_yms[0] if len(cur_yms) == 1 else f"{cur_yms[0]}_{cur_yms[-1]}"
                    chunks.append((label, cur_blocks))
                    cur_blocks = list(ym_blocks)
                    cur_yms = [ym]
                    cur_est = est
                else:
                    cur_blocks.extend(ym_blocks)
                    cur_yms.append(ym)
                    cur_est += est
            if cur_blocks:
                label = cur_yms[0] if len(cur_yms) == 1 else f"{cur_yms[0]}_{cur_yms[-1]}"
                chunks.append((label, cur_blocks))

            total_parts = len(chunks)
            for idx, (label, cblocks) in enumerate(chunks, 1):
                md_text = render_blocks_to_md(cblocks, (idx, total_parts, label))
                dest = args.output / rel.parent / f"{rel.stem}_part{idx:02d}of{total_parts:02d}_{label}.md"
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(md_text, encoding="utf-8", newline="\n")
                written_files.append((dest, dest.stat().st_size))
        else:
            dest = args.output / rel.with_suffix(".md")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(full_text, encoding="utf-8", newline="\n")
            written_files.append((dest, dest.stat().st_size))

        tags = []
        if total_att >= 5 and (total_body_chars / max(total_att, 1)) < 80:
            tags.append("画像中心")
        if len(msgs) >= 20 and (tupper_kept / max(len(msgs), 1)) >= 0.15:
            tags.append("Tupper多め")
        if len(written_files) > 1:
            tags.append(f"分割({len(written_files)}本)")

        index_rows.append(
            {
                "cat": cat,
                "name": cname,
                "type": ctype,
                "raw_msgs": len(msgs),
                "blocks": len(blocks),
                "chars": total_body_chars,
                "tupper": tupper_kept,
                "att": total_att,
                "out_kb": round(sum(sz for _, sz in written_files) / 1024, 1),
                "files": ", ".join(f"`{wf.relative_to(args.output).as_posix()}`" for wf, _ in written_files),
                "tags": " / ".join(tags) if tags else "—",
            }
        )

    # Write INDEX.md
    idx_lines = [
        "# Discordログ（AIに読ませる軽い版）の一覧",
        "",
        f"- 対象チャンネル／スレッド数: {len(index_rows)} 件（スキップ: {len(skipped)} 件）",
        f"- 元発言総数: {totals['raw_msgs']:,} 件 → 整形後ブロック総数: {totals['output_blocks']:,} 件",
        "- ユーザー表記: `識別用ニックネーム (Discord ID)`。各ファイルの冒頭に、そのファイルの参加者の表がある",
        f"- 除外内訳: ノイズBot {totals['dropped_bot']:,}件 / コマンド行 {totals['dropped_cmd']:,}件 / GIF URLのみ {totals['dropped_gif']:,}件 / 空発言 {totals['dropped_empty']:,}件 / 短時間連投マージ {totals['merged_msgs']:,}件",
        "",
        "| カテゴリ | チャンネル／スレッド名 | 元発言 | 整形後 | 本文文字数 | Tupper | 添付 | 出力KB | 特徴タグ | 出力ファイル |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- | :--- |",
    ]
    for r in sorted(index_rows, key=lambda x: (-x["raw_msgs"], x["cat"], x["name"])):
        idx_lines.append(
            f"| {r['cat']} | {r['name']} | {r['raw_msgs']:,} | {r['blocks']:,} | {r['chars']:,} | "
            f"{r['tupper']:,} | {r['att']:,} | {r['out_kb']:,.1f} | {r['tags']} | {r['files']} |"
        )
    (args.output / "INDEX.md").write_text("\n".join(idx_lines) + "\n", encoding="utf-8", newline="\n")

    # Write Tupperbox Char <-> Owner reference table WITH 3-layer user identity
    map_dir = args.tupper_map_dir or args.output.parent
    map_dir.mkdir(parents=True, exist_ok=True)
    map_md = map_dir / "Tupperbox_キャラ操作者対応表（自動抽出）.md"
    map_csv = map_dir / "Tupperbox_キャラ操作者対応表（自動抽出）.csv"

    md_lines = [
        "# Tupperbox キャラ ↔ 操作ユーザー対応表（自動抽出）",
        "",
        "- **抽出根拠**：Discordログ内の Tupperbox 返信引用構文（`@キャラ名 (@操作ユーザー名)`）から抽出し、`ユーザー識別対照表` で `Discord ID`・`識別用ニックネーム`・`最新サーバーニックネーム` を自動照合したもの。",
        "- **用途**：なりきりbotの発言を、実際に操作していた人と結び付けるための補助。返信に使われたキャラしか載らない。",
        f"- **抽出ペア数**：{len(tupper_owner_pairs)} 組（総検出回数 {sum(tupper_owner_pairs.values()):,} 回）",
        "",
        "| キャラの名義（Tupperbox） | 識別用ニックネーム | 最新サーバーニックネーム | Discord ID | 検出回数 | 確認チャンネル例 |",
        "| :--- | :--- | :--- | :--- | ---: | :--- |",
    ]
    csv_rows = []
    matched_count = 0
    for (char_name, owner_raw), cnt in tupper_owner_pairs.most_common():
        matched_uid = rev_user.get(owner_raw) or rev_user.get(owner_raw.lower()) or ""
        if matched_uid:
            matched_count += 1
            info = umap.get(matched_uid) or observed_users.get(matched_uid) or {"alias": owner_raw, "nick": owner_raw}
            alias = info["alias"]
            latest_nick = info["nick"]
            uid_disp = f"`{matched_uid}`"
        else:
            alias = owner_raw
            latest_nick = f"{owner_raw}（対照表未照合）"
            uid_disp = "未照合"
        chs = "、".join(sorted(tupper_owner_channels[(char_name, owner_raw)])[:5])
        esc = lambda s: s.replace("|", "｜")
        md_lines.append(
            f"| {esc(char_name)} | {esc(alias)} | {esc(latest_nick)} | {uid_disp} | {cnt} | {esc(chs)} |"
        )
        csv_rows.append([char_name, alias, latest_nick, matched_uid, owner_raw, cnt, chs])

    map_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8", newline="\n")
    with map_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["キャラの名義", "識別用ニックネーム", "最新サーバーニックネーム", "Discord ID", "元ログ記載名", "検出回数", "確認チャンネル例"])
        w.writerows(csv_rows)

    total_out_kb = sum(r["out_kb"] for r in index_rows)
    print(
        f"Light view done: {len(index_rows)} channels, {totals['raw_msgs']:,} msgs -> "
        f"{totals['output_blocks']:,} blocks, total={total_out_kb/1024:.2f} MB, "
        f"tupper_pairs={len(tupper_owner_pairs)} (id_matched={matched_count}), skipped={len(skipped)}"
    )


if __name__ == "__main__":
    main()
