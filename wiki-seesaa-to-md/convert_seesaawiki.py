"""Seesaa Wiki 記法のテキスト（手動の貼り付け、保存したファイル）を、Markdown が壊れない範囲で変換する。

方針
- 通信はしない。手元のテキストファイルまたはフォルダを読み、Markdown（.md）を書き出す。入力は書き換えない。
- Python の標準ライブラリだけで動く。
- 変換は、Markdown の構造が壊れない最小限にとどめる:
  1. 装飾（色、背景色、サイズ、太字、斜体、下線、表の列書式、#contents()）だけ外す。
  2. 意味を持つ記号（取り消し線 %%...%% → ~~...~~、引用 >）は残す。
  3. 行頭の見出し（* / ** / ***）を ## / ### / #### にする（H1 はページ名に使う。--no-headings で無効）。
  4. 書きかけ、見出しの失敗、重複、誤字脱字、改行の乱れは直さない。
  5. Markdown の構造を壊す行（閉じていないコードフェンス、行頭の #）だけ、\\ を足して守る。

入力（--input にファイルまたはフォルダ）
- ファイル: 区切り線（既定は `===` だけの行）で、複数ページを続けて貼れる。
- フォルダ: 中の .txt / .md を、1ファイル1ページとして変換する（フォルダの構成は保つ）。
- 中身は、生のソースだけでも、ページ名、URL、編集履歴、最終更新を一緒に貼ったものでもよい。

使い方
    python -X utf8 convert_seesaawiki.py --input <ファイルまたはフォルダ> --output <出力先>
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

FORMAT_VERSION = "1.1"
JST = timezone(timedelta(hours=9))

# メタ情報抽出用（貼られていれば拾い、なければ空のまま進む）
RE_SEESAA_URL = re.compile(r"https?://seesaawiki\.jp/([^/\s]+)/d/([^\s\)\]>\"']+)")
RE_ANY_URL = re.compile(r"https?://\S+")
RE_JP_DATETIME = re.compile(
    r"(\d{4})年(\d{1,2})月(\d{1,2})日(?:\([^)]*\))?\s*(\d{1,2}):(\d{2})(?::(\d{2}))?"
)
RE_ISO_DATETIME = re.compile(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}(?::\d{2})?))?")
RE_MODIFIED_BY = re.compile(
    r"(\d{4})年(\d{1,2})月(\d{1,2})日(?:\([^)]*\))?\s*(\d{1,2}):(\d{2})(?::(\d{2}))?"
    r".*?(?:Modified|Created)\s+by\s+\[?([A-Za-z0-9_.-]+)\]?",
    re.I,
)
RE_LAST_UPDATE_LINE = re.compile(r"^\s*(?:>\s*)?最終更新[：:]\s*(.+)$")
RE_USER_QUERY = re.compile(r"/r/\?u=([A-Za-z0-9_.-]+)")

# Seesaa Wiki 記法の判定用
RE_CONTENTS_PLUGIN = re.compile(r"^\s*#contents(?:\([^)]*\))?\s*$", re.I)
RE_FOLD_MARKER = re.compile(r"^\s*(?:\[\+\]|\[END\])\s*$")
RE_TABLE_FORMAT_ROW = re.compile(
    r"^\|(?:(?:LEFT|CENTER|RIGHT|BGCOLOR\([^)]*\)|&?COLOR\([^)]*\)|&?SIZE\([^)]*\)|W\([^)]*\)|TOP|MIDDLE|BOTTOM|\d+|~|:|\s)*\|)+\s*[chf]\s*$",
    re.I,
)
RE_NUM_CHARREF = re.compile(r"&#(?:x[0-9a-fA-F]+|\d+);")
RE_SEESAA_HEADING = re.compile(r"^(\*{1,3})([^\s*].*|\s+\S.*)$")
RE_HEADING_ANCHOR = re.compile(r"\s*\[#[A-Za-z0-9_-]+\]\s*$")
RE_WIN_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def now_jst() -> datetime:
    return datetime.now(JST)


def decode_eucjp_slug(slug: str) -> str:
    raw = urllib.parse.unquote_to_bytes(slug)
    for enc in ("euc_jis_2004", "euc_jp", "utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def encode_eucjp_slug(title: str) -> str:
    """ページ名から Seesaa Wiki 互換の EUC-JP パーセントエンコードURLスラッグを作る。"""
    try:
        raw = title.encode("euc_jp")
    except UnicodeEncodeError:
        try:
            raw = title.encode("euc_jis_2004")
        except UnicodeEncodeError:
            raw = title.encode("euc_jp", errors="xmlcharrefreplace")
    return urllib.parse.quote_from_bytes(raw, safe="-_.~").lower()


def unescape_numeric_charrefs(text: str) -> str:
    """HTML数値文字参照（&#38727; 等）だけを元の文字へ復元する（&color 等の記法には触れない）。"""
    return RE_NUM_CHARREF.sub(lambda m: html_lib.unescape(m.group(0)), text)


def read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp932", "euc_jis_2004", "euc_jp"):
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def fmt_jp_dt(m: re.Match[str]) -> str:
    y, mo, d, hh, mm, ss = m.groups()
    return f"{int(y):04d}-{int(mo):02d}-{int(d):02d} {int(hh):02d}:{int(mm):02d}:{int(ss or 0):02d}"


def sanitize_filename(title: str, max_len: int = 120) -> str:
    name = RE_WIN_INVALID.sub("_", title).strip().rstrip(". ")
    return (name[:max_len].rstrip(". ") if len(name) > max_len else name) or "untitled"


def yaml_quote(s: str) -> str:
    escaped = s.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")
    return f'"{escaped}"'


def fill_template(template: str, values: dict[str, str]) -> str:
    """ひな型の {{名前}} を値に置き換える。知らない名前があれば止める。"""
    def put(m: re.Match[str]) -> str:
        if m.group(1) not in values:
            raise SystemExit(f"ひな型に使えない名前があります: {m.group(1)}（使えるのは {', '.join(values)}）")
        return yaml_quote(values[m.group(1)])[1:-1]
    return re.sub(r"\{\{(\w+)\}\}", put, template.strip("\n"))


def make_doc_id(prefix: str, wiki_slug: str, title: str, url: str) -> str:
    key = url or f"{wiki_slug}:{title}"
    h = hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]
    safe_prefix = re.sub(r"[^a-z0-9-]+", "-", prefix.lower()).strip("-") or "wiki-seesaa"
    safe_wiki = re.sub(r"[^a-z0-9-]+", "-", wiki_slug.lower()).strip("-")
    return f"{safe_prefix}-{safe_wiki}-{h}" if safe_wiki else f"{safe_prefix}-{h}"


def looks_like_seesaa_body_start(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    return bool(
        RE_CONTENTS_PLUGIN.match(s)
        or s.startswith("*")
        or s.startswith("|")
        or s.startswith("#")
    )


def parse_page_block(raw_block: str, fallback_title: str) -> dict:
    """1ページ分の入力テキストからメタ情報（あれば）と生Wiki本文を分離する。

    対応パターン:
    1. 冒頭にページ名・URL・履歴行（Modified by）・最終更新があり、本文が ``` ... ``` で囲まれている
    2. 冒頭にメタ行があり、空行または Seesaa 記法開始行（#contents / * / |）から本文が始まる
    3. メタ行がなく、Seesaa Wiki 記法の本文だけが直接貼られている
    """
    text = raw_block.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    lines = text.split("\n")

    meta_lines: list[str] = []
    body_lines: list[str] = []

    # パターン1: 冒頭メタのあとにコードフェンス（```）で本文が囲まれている場合
    fence_open = None
    fence_close = None
    for idx, ln in enumerate(lines):
        if re.match(r"^\s*```", ln):
            if fence_open is None:
                # フェンスより前の行にメタらしき情報（URL / 最終更新 / Modified by / 短いタイトル行）がある場合のみ外殻フェンスとみなす
                pre = lines[:idx]
                has_meta = any(
                    RE_ANY_URL.search(x) or RE_LAST_UPDATE_LINE.match(x) or RE_MODIFIED_BY.search(x)
                    for x in pre
                )
                if has_meta or all(not looks_like_seesaa_body_start(x) for x in pre if x.strip()):
                    fence_open = idx
            else:
                fence_close = idx
                break

    if fence_open is not None:
        meta_lines = lines[:fence_open]
        if fence_close is not None:
            body_lines = lines[fence_open + 1 : fence_close]
            # 閉じフェンスの後ろに追記があれば落とさず残す
            trailing = [x for x in lines[fence_close + 1 :] if x.strip()]
            if trailing:
                body_lines.extend(["", *lines[fence_close + 1 :]])
        else:
            body_lines = lines[fence_open + 1 :]
    else:
        # パターン2/3: フェンスなし。先頭からメタ行（URL/履歴/最終更新/先頭タイトル）が続く範囲だけ分離
        meta_end = 0
        saw_meta_marker = False
        for idx, ln in enumerate(lines):
            s = ln.strip()
            if not s:
                if saw_meta_marker:
                    meta_end = idx + 1
                continue
            if looks_like_seesaa_body_start(s):
                break
            if (
                RE_ANY_URL.search(s)
                or RE_LAST_UPDATE_LINE.match(s)
                or RE_MODIFIED_BY.search(s)
                or (
                    idx == 0
                    and len(lines) > 1
                    and (
                        RE_ANY_URL.search(lines[1])
                        or RE_LAST_UPDATE_LINE.match(lines[1])
                        or RE_MODIFIED_BY.search(lines[1])
                    )
                )
            ):
                saw_meta_marker = True
                meta_end = idx + 1
            elif saw_meta_marker:
                break
            else:
                break

        if saw_meta_marker:
            meta_lines = lines[:meta_end]
            body_lines = lines[meta_end:]
        else:
            meta_lines = []
            body_lines = lines

    meta_text = "\n".join(meta_lines)

    # URL・Wikiスラッグ抽出
    source_url = ""
    wiki_slug = ""
    title_from_url = ""
    m_sw = RE_SEESAA_URL.search(meta_text)
    if m_sw:
        source_url = m_sw.group(0)
        wiki_slug = m_sw.group(1)
        title_from_url = decode_eucjp_slug(m_sw.group(2))
    else:
        m_u = RE_ANY_URL.search(meta_text)
        if m_u:
            source_url = m_u.group(0)

    # 履歴（Modified by）抽出
    history_entries: list[dict[str, str]] = []
    for ln in meta_lines:
        m_h = RE_MODIFIED_BY.search(ln)
        if m_h:
            y, mo, d, hh, mm, ss, editor = m_h.groups()
            at = f"{int(y):04d}-{int(mo):02d}-{int(d):02d} {int(hh):02d}:{int(mm):02d}:{int(ss or 0):02d}"
            history_entries.append({"at": at, "editor": editor})

    # 最終更新行抽出
    updated_at: str | None = None
    last_editor: str | None = None
    for ln in meta_lines:
        m_lu = RE_LAST_UPDATE_LINE.match(ln)
        if m_lu:
            rest = m_lu.group(1).strip()
            m_dt = RE_JP_DATETIME.search(rest)
            if m_dt:
                updated_at = fmt_jp_dt(m_dt)
            else:
                m_iso = RE_ISO_DATETIME.search(rest)
                if m_iso:
                    updated_at = m_iso.group(1) + (f" {m_iso.group(2)}" if m_iso.group(2) else "")
            m_uq = RE_USER_QUERY.search(rest)
            if m_uq:
                last_editor = m_uq.group(1)
            else:
                # "cheesesteaksyo cheesesteaksyo 2026年..." のような先頭アカウント名を拾う
                before_dt = RE_JP_DATETIME.split(rest)[0].strip()
                tokens = [t.strip("[]()<>") for t in before_dt.split() if t.strip("[]()<>")]
                for tok in tokens:
                    if re.match(r"^[A-Za-z0-9_.-]{2,40}$", tok) and not tok.startswith("20"):
                        last_editor = tok
                        break

    if not updated_at and history_entries:
        updated_at = history_entries[0]["at"]
    if not last_editor and history_entries:
        last_editor = history_entries[0]["editor"]

    # ページタイトル決定: 1行目タイトル → URLデコード名 → 本文最初の *見出し → ファイル名
    title = ""
    for ln in meta_lines:
        s = ln.strip()
        if not s:
            continue
        if (
            RE_ANY_URL.search(s)
            or RE_LAST_UPDATE_LINE.match(s)
            or RE_MODIFIED_BY.search(s)
            or s.startswith("（")
            or s.startswith("(")
        ):
            continue
        title = re.sub(r"^#+\s*", "", s).strip()
        break
    if not title and title_from_url:
        title = title_from_url
    if not title:
        for ln in body_lines:
            m_h1 = re.match(r"^\*([^*\s].*?)\s*$", ln.strip())
            if m_h1:
                title = RE_HEADING_ANCHOR.sub("", m_h1.group(1)).strip()
                break
    if not title:
        title = fallback_title

    return {
        "title": title,
        "wiki_slug": wiki_slug,
        "source_url": source_url,
        "updated_at": updated_at,
        "last_editor": last_editor,
        "history_entries": history_entries,
        "raw_body": "\n".join(body_lines).strip("\n"),
    }


def strip_seesaa_inline(text: str) -> str:
    """Seesaa Wiki の装飾記号（色・サイズ・配置・太字・リンク・画像）だけを堅く安全に剥がす。

    意味を持つ取り消し線（%%...%% / &s(){...}）は Markdown の ~~...~~ へ変換して残す。
    誤字脱字・文章・既存の Markdown 記法（**太字** 等）には触れない。
    """
    s = unescape_numeric_charrefs(text)

    # 1. 画像リンク付き &ref: [[&ref(thumb)>full]] / [[&ref(thumb)>full,width=100)]] -> [画像: full]
    s = re.sub(
        r"\[\[\s*&ref\([^)]*\)\s*>\s*(https?://[^,\)\]\s]+)(?:[^\]\n]*)\s*\]\]",
        r"[画像: \1]",
        s,
        flags=re.I,
    )
    # 2. 単独 &ref(url, ...) / #ref(url, ...) -> [画像: url]
    s = re.sub(
        r"[&#]ref\(\s*([^,\)\s]+)(?:,[^)]*)?\)",
        r"[画像: \1]",
        s,
        flags=re.I,
    )

    # 3. 入れ子になり得るインライン装飾プラグイン（最大4回展開して堅く剥がす）
    for _ in range(4):
        prev = s
        # 意味のある取り消し線だけは ~~...~~ として残す
        s = re.sub(r"&(?:s|del)\([^)]*\)\{([^{}]*)\}", r"~~\1~~", s, flags=re.I)
        # 色・背景色・サイズ・配置・太字・斜体・下線は中身だけ残す
        s = re.sub(
            r"&(?:color|bgcolor|size|sizex|align|b|bold|i|italic|u|underline|font)\([^)]*\)\{([^{}]*)\}",
            r"\1",
            s,
            flags=re.I,
        )
        if s == prev:
            break

    # 4. 閉じ波括弧を伴わない色・配置・サイズ指定（例: &color(#ffffff)''正式名称'' / &align(center)~~）
    s = re.sub(r"&(?:color|bgcolor|size|sizex|align)\([^)]*\)", "", s, flags=re.I)
    # 5. インライン改行 &br() -> スペース（表セルを壊さない）
    s = re.sub(r"&br\(\)", " ", s, flags=re.I)

    # 6. Seesaa Wiki の取り消し線 %%text%% -> ~~text~~（意味を残す）
    s = re.sub(r"%%([^%\n]+?)%%", r"~~\1~~", s)

    # 7. Seesaa Wiki の斜体・太字（'''text''' / ''text''）-> 中身だけ残す
    s = re.sub(r"'''([^'\n]+?)'''", r"\1", s)
    s = re.sub(r"''([^'\n]+?)''", r"\1", s)

    # 8. Wiki リンク [[表示>外部URL]] -> [表示](外部URL)、[[表示>内部ページ]] -> 表示、[[ページ名]] -> ページ名
    s = re.sub(r"\[\[([^\]>\n]+?)>(https?://[^\]\s]+)\]\]", r"[\1](\2)", s)
    s = re.sub(r"\[\[([^\]>\n]+?)>[^\]\n]+\]\]", r"\1", s)
    s = re.sub(r"\[\[([^\]\n]*?)\]\]", lambda m: m.group(1).strip(), s)

    return s


def clean_seesaa_table_row(line: str) -> str:
    """Seesaa Wiki の表行（|...|）から配色・幅・配置・結合指定だけを外し、Markdownで壊れない形にする。"""
    raw = line.rstrip()
    ends_pipe = raw.endswith("|")
    inner = raw[1:-1] if ends_pipe else raw[1:]
    cells = inner.split("|")
    cleaned: list[str] = []
    for cell in cells:
        c = cell.strip()
        # セル結合マーカーだけのセル（> 横結合 / ^ 縦結合）はスキップして見やすくする
        if c in (">", "^"):
            continue
        # セル先頭の装飾指定（bgcolor/color/size/w/LEFT/CENTER/RIGHT/~）を順に剥がす
        while True:
            prev = c
            c = re.sub(
                r"^(?:bgcolor\([^)]*\)|color\([^)]*\)|size\([^)]*\)|w\([^)]*\)|LEFT|CENTER|RIGHT|TOP|MIDDLE|BOTTOM):?",
                "",
                c,
                flags=re.I,
            ).strip()
            if c.startswith("~") and not c.startswith("~~"):
                c = c[1:].strip()
            if c == prev:
                break
        c = strip_seesaa_inline(c)
        # Seesaa Wiki 表セル内の改行記号 ~~ をスペースへ（Markdown 取り消し線との誤認防止）
        c = re.sub(r"\s*~~\s*", " ", c).strip()
        cleaned.append(c)

    # すべて空セルの行（|>|| 等）は空文字にしてノイズを落とす
    non_empty = [c for c in cleaned if c]
    if not non_empty:
        return ""
    # 1セル空＋画像だけの特殊行（例: |bgcolor(...):|[[&ref(...)>...]]）は画像行として素直に出す
    if len(non_empty) == 1 and non_empty[0].startswith("[画像:"):
        return non_empty[0]
    return "| " + " | ".join(cleaned) + " |"


def convert_seesaa_body(raw_body: str, convert_headings: bool = True) -> tuple[str, dict]:
    """Seesaa Wiki 記法の本文を、Markdownが壊れない最小限のルールで変換する。"""
    stats = {
        "headings_converted": 0,
        "table_rows_cleaned": 0,
        "layout_lines_dropped": 0,
        "escaped_lines": 0,
    }
    raw_lines = raw_body.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    # 未閉じのコードフェンス（```）があると後続全体が壊れるため、あらかじめ奇数個かを検査する
    fence_indices = [i for i, ln in enumerate(raw_lines) if re.match(r"^\s*```", ln)]
    unclosed_fence_idx = fence_indices[-1] if len(fence_indices) % 2 == 1 else -1

    out: list[str] = []
    in_code_fence = False

    for idx, line in enumerate(raw_lines):
        # コードフェンスの開閉（未閉じの最後の1本だけは \ で保護）
        if re.match(r"^\s*```", line):
            if idx == unclosed_fence_idx:
                out.append("\\" + line)
                stats["escaped_lines"] += 1
            else:
                in_code_fence = not in_code_fence
                out.append(line)
            continue

        if in_code_fence:
            out.append(line)
            continue

        # #contents()・折り畳み記号([+]/[END])・表の列書式指定行（|RIGHT:250|c 等）はレイアウト制御のため除外
        if RE_CONTENTS_PLUGIN.match(line) or RE_FOLD_MARKER.match(line):
            stats["layout_lines_dropped"] += 1
            continue
        if RE_TABLE_FORMAT_ROW.match(line.strip()):
            stats["layout_lines_dropped"] += 1
            continue

        # 見出し階層（* / ** / *** → ## / ### / ####。H1はページ名用に予約）
        if convert_headings:
            m_h = RE_SEESAA_HEADING.match(line)
            if m_h:
                stars, rest = m_h.group(1), m_h.group(2).strip()
                # Markdown の **太字**（同じ行に閉じ ** がある）や、アスタリスクだけの区切り線は誤変換しない
                is_md_bold = len(stars) == 2 and "**" in rest
                is_md_italic = len(stars) == 1 and line.startswith("* ") and "*" in rest
                is_hr_only = not rest or set(rest) <= {"*", " ", "\t"}
                if not is_md_bold and not is_md_italic and not is_hr_only:
                    heading_text = strip_seesaa_inline(RE_HEADING_ANCHOR.sub("", rest)).strip()
                    level = len(stars) + 1  # * -> ##, ** -> ###, *** -> ####
                    out.append(f"{'#' * level} {heading_text}")
                    stats["headings_converted"] += 1
                    continue

        # 表の行（| で始まる行）
        if line.startswith("|"):
            cleaned_row = clean_seesaa_table_row(line)
            if cleaned_row:
                out.append(cleaned_row)
                stats["table_rows_cleaned"] += 1
            else:
                stats["layout_lines_dropped"] += 1
            continue

        # 素の行頭 #（Markdown 見出しと紛れる Seesaa プラグイン行や生 #）は lossless_md.py に揃え \ で保護
        if re.match(r"^[ \t]*#", line):
            out.append("\\" + strip_seesaa_inline(line))
            stats["escaped_lines"] += 1
            continue

        # 通常行（インライン装飾だけ外し、改行・誤字・書きかけ・箇条書き・CSV行はそのまま残す）
        out.append(strip_seesaa_inline(line))

    text = "\n".join(out).strip("\n")
    # 4行以上の過剰な連続空行だけ詰める（作者の意図的な空行・改行頻発は保つ）
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    return text, stats


def summarize_editors(history_entries: list[dict[str, str]], last_editor: str | None, updated_at: str | None) -> str:
    if history_entries:
        order: list[str] = []
        dates_by_user: dict[str, list[str]] = {}
        for item in history_entries:
            u = item["editor"]
            dt = item["at"][:10]
            if u not in dates_by_user:
                order.append(u)
                dates_by_user[u] = []
            if dt not in dates_by_user[u]:
                dates_by_user[u].append(dt)
        return " / ".join(f"`{u}` ({', '.join(dates_by_user[u][:4])})" for u in order)
    if last_editor:
        dt_part = f" ({updated_at[:10]})" if updated_at else ""
        return f"`{last_editor}`{dt_part}（最終更新のみ）"
    return "記録なし"


def render_page_md(
    *,
    page: dict,
    body: str,
    doc_id: str,
    frontmatter_mode: str,
    converted_date: str,
    wiki_label: str,
    wiki_top_url: str = "",
    template: str = "",
) -> str:
    title = page["title"]
    url = page["source_url"]
    upd = page["updated_at"] or "不明"
    ed = page["last_editor"] or "不明"
    editors_str = summarize_editors(page["history_entries"], page["last_editor"], page["updated_at"])

    out: list[str] = []

    if template:
        # --frontmatter-file のひな型。{{名前}} を、YAML の "" の中に書ける形にして埋める
        values = {
            "doc_id": doc_id,
            "title": title,
            "url": url,
            "source": url or f"手動入力（{title}）",
            "updated_at": upd,
            "updated_date": upd[:10] if page["updated_at"] else "更新日不明",
            "last_editor": ed,
            "wiki_label": wiki_label,
            "wiki_top_url": wiki_top_url,
            "converted_date": converted_date,
        }
        out.extend(fill_template(template, values).split("\n"))
        out.append("")
    elif frontmatter_mode == "minimal":
        out.extend([
            "---",
            f"title: {yaml_quote(title)}",
            "source_type: seesaa-wiki",
            f"source_url: {yaml_quote(url)}",
            f"wiki_updated_at: {yaml_quote(upd)}",
            f"wiki_last_editor: {yaml_quote(ed)}",
            f"converted_at: {converted_date}",
            "---",
            "",
        ])

    # lossless_md.py と揃えた H1 + メタ箇条書き
    out.append(f"# {title}")
    out.append("")
    if url:
        out.append(f"- 元URL: {url}")
    out.append(f"- 最終更新: `{upd}`（最終更新アカウント: `{ed}`）")
    out.append(f"- 編集履歴（入力記載分）: {editors_str}")
    out.append(
        f"- 変換日: `{converted_date}` / 方針: 装飾記号除去と見出し階層化のみ"
        "（書きかけ・記法失敗・誤字脱字の校正なし、取り消し線 `~~` と引用 `>` は保持、行頭の `\\` は構造保護）"
    )
    out.append("")
    out.append(body)
    out.append("")
    return "\n".join(out)


def split_multi_page_text(text: str, separator: str) -> list[str]:
    """区切り線（既定 `===` の単独行）で複数ページへ分割する。"""
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    sep_rx = re.compile(rf"(?m)^[ \t]*{re.escape(separator)}[ \t]*$")
    blocks = [b.strip() for b in sep_rx.split(norm) if b.strip()]
    return blocks


def write_index_md(out_dir: Path, records: list[dict], converted_date: str) -> None:
    sorted_recs = sorted(
        records,
        key=lambda r: (r.get("wiki_updated_at") or "0000-00-00", r.get("title") or ""),
        reverse=True,
    )
    lines = [
        f"# Seesaa Wiki 変換一覧（{converted_date}）",
        "",
        f"- 件数: {len(records)} 件",
        "- 各本文は Seesaa Wiki 記法の装飾除去と見出し階層化のみ実施（誤字・書きかけ・記法失敗は原文のまま保持）。",
        "",
        "| ページ名 | ファイル名 | 最終更新 | 最終更新アカウント | 文字数 | 元URL |",
        "| :--- | :--- | :--- | :--- | ---: | :--- |",
    ]
    for r in sorted_recs:
        t = (r["title"] or "").replace("|", "\\|")
        fn = (r["rel_path"] or "").replace("|", "\\|")
        upd = r.get("wiki_updated_at") or "不明"
        ed = r.get("wiki_last_editor") or "不明"
        chars = r.get("body_chars", 0)
        url = r.get("source_url") or ""
        lines.append(f"| {t} | `{fn}` | `{upd}` | `{ed}` | {chars:,} | {url} |")
    (out_dir / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="Seesaa Wiki 記法のテキストをローカルで安全にMarkdown変換する")
    ap.add_argument("--input", type=Path, required=True, help="入力ファイル（単一/複数ページ結合）または入力フォルダ")
    ap.add_argument("--output", type=Path, required=True, help="出力先フォルダ")
    ap.add_argument(
        "--frontmatter",
        choices=("minimal", "none"),
        default="minimal",
        help="YAMLフロントマターの形式（既定: minimal）",
    )
    ap.add_argument("--frontmatter-file", type=Path, help="自分用のフロントマターのひな型（--- の行も含めて書く。{{title}} などが使える）")
    ap.add_argument("--wiki-label", default="", help="出典表記に使うWiki名（任意。ひな型の {{wiki_label}} に入る）")
    ap.add_argument("--wiki-base", default="", help="URL省略時にページ名からEUC-JP URLを自動生成するベースURL（例: https://seesaawiki.jp/<Wiki名>/d/）")
    ap.add_argument("--doc-id-prefix", default="wiki-seesaa", help="doc_id の接頭辞（既定: wiki-seesaa）")
    ap.add_argument("--separator", default="===", help="単一ファイル内に複数ページを貼るときの区切り行（既定: ===）")
    ap.add_argument("--no-headings", action="store_true", help="Seesaa 見出し（* / ** / ***）の変換を行わず原文のまま残す")
    args = ap.parse_args()

    template = args.frontmatter_file.read_text(encoding="utf-8-sig").replace("\r\n", "\n") if args.frontmatter_file else ""
    inp: Path = args.input
    out_dir: Path = args.output
    out_dir.mkdir(parents=True, exist_ok=True)
    converted_date = now_jst().strftime("%Y-%m-%d")

    # (sub_rel_dir, fallback_title, raw_block) のリストを組み立てる
    jobs: list[tuple[Path, str, str]] = []
    if inp.is_file():
        blocks = split_multi_page_text(read_text_auto(inp), args.separator)
        for i, blk in enumerate(blocks, 1):
            fb = inp.stem if len(blocks) == 1 else f"{inp.stem}_{i:03d}"
            jobs.append((Path("."), fb, blk))
    elif inp.is_dir():
        files = sorted(
            p for p in inp.rglob("*")
            if p.is_file() and p.suffix.lower() in (".txt", ".md") and not p.name.startswith("_")
        )
        for p in files:
            rel_parent = p.relative_to(inp).parent
            blocks = split_multi_page_text(read_text_auto(p), args.separator)
            for i, blk in enumerate(blocks, 1):
                fb = p.stem if len(blocks) == 1 else f"{p.stem}_{i:03d}"
                jobs.append((rel_parent, fb, blk))
    else:
        raise SystemExit(f"入力が見つかりません: {inp}")

    if not jobs:
        raise SystemExit(f"変換対象のテキストが見つかりません: {inp}")

    records: list[dict] = []
    used_rel_paths: set[str] = set()

    for rel_parent, fallback_title, raw_block in jobs:
        page = parse_page_block(raw_block, fallback_title)
        if not page["source_url"] and args.wiki_base:
            base = args.wiki_base.rstrip("/")
            page["source_url"] = f"{base}/{encode_eucjp_slug(page['title'])}"
            if not page["wiki_slug"]:
                m_b = re.search(r"seesaawiki\.jp/([^/\s]+)/d/?$", base)
                if m_b:
                    page["wiki_slug"] = m_b.group(1)
        body, stats = convert_seesaa_body(page["raw_body"], convert_headings=not args.no_headings)
        doc_id = make_doc_id(args.doc_id_prefix, page["wiki_slug"], page["title"], page["source_url"])

        fname_base = sanitize_filename(page["title"])
        rel_path = (rel_parent / f"{fname_base}.md").as_posix()
        if rel_path.lower() in used_rel_paths:
            rel_path = (rel_parent / f"{fname_base}_{doc_id[-4:]}.md").as_posix()
        used_rel_paths.add(rel_path.lower())

        target_path = out_dir / rel_path
        target_path.parent.mkdir(parents=True, exist_ok=True)
        wiki_top_url = ""
        if args.wiki_base:
            wiki_top_url = re.sub(r"/d/?$", "/", args.wiki_base.strip())
        elif page["source_url"]:
            m_top = re.match(r"(https?://seesaawiki\.jp/[^/\s]+/)", page["source_url"])
            if m_top:
                wiki_top_url = m_top.group(1)

        md = render_page_md(
            page=page,
            body=body,
            doc_id=doc_id,
            frontmatter_mode=args.frontmatter,
            converted_date=converted_date,
            wiki_label=args.wiki_label,
            wiki_top_url=wiki_top_url,
            template=template,
        )
        target_path.write_text(md, encoding="utf-8", newline="\n")

        records.append({
            "doc_id": doc_id,
            "title": page["title"],
            "rel_path": rel_path,
            "source_url": page["source_url"],
            "wiki_updated_at": page["updated_at"],
            "wiki_last_editor": page["last_editor"],
            "history_count": len(page["history_entries"]),
            "body_chars": len(body),
            "stats": stats,
            "converted_at": converted_date,
        })

    write_index_md(out_dir, records, converted_date)
    (out_dir / "_変換レポート.json").write_text(
        json.dumps(
            {
                "format_version": FORMAT_VERSION,
                "frontmatter_mode": args.frontmatter,
                "converted_at": converted_date,
                "total": len(records),
                "records": records,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
        newline="\n",
    )
    print(f"完了: {len(records)} 件 → {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
