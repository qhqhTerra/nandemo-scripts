"""PukiWiki のバックアップフォルダ（wiki/ と、あれば attach/）を、読みやすい Markdown にまとめて変換する。

方針
- Python の標準ライブラリだけで動く。通信はしない。入力は書き換えない。
- 装飾とレイアウトの指定（&size, &color, '', #skin, #flex_box, #areaedit, [#anchor] など）だけ外し、
  見出し（* / ** / ***）を ## / ### / #### にする。
- 意味を持つもの（取り消し線、ルビ、引用、#comment で投稿されたコメントと日時、画像と添付ファイルの名前、
  // のコメントアウト行）は残す。
- 誤字脱字、書きかけ、重複、矛盾、記法の失敗は直さない。
- 階層のあるページ（親/子）はサブフォルダにし、システムページ（:config など）は _system/ に分けて全部残す。

使い方
    python -X utf8 convert_pukiwiki.py --input <バックアップのフォルダ> --output <出力先>
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

FORMAT_VERSION = "1.0"
JST = timezone(timedelta(hours=9))

SYSTEM_PAGE_NAMES = {
    "BracketName", "FormattingRules", "Help", "InterWiki", "InterWikiName",
    "InterWikiSandBox", "MenuBar", "PukiWiki", "PukiWiki/1.4", "RecentChanges",
    "RecentDeleted", "SandBox", "SideBar", "WikiEngines", "WikiName",
    "WikiWikiWeb", "YukiWiki",
}

RE_HEADING = re.compile(r"^(\*{1,3})([^\s*].*|\s+\S.*)$")
RE_HEADING_ANCHOR = re.compile(r"\s*\[#[A-Za-z0-9_-]+\]\s*$")
RE_NUM_CHARREF = re.compile(r"&#(?:x[0-9a-fA-F]+|\d+);")
RE_WIN_INVALID = re.compile(r'[<>:"\\|?*\x00-\x1f]')

# 除去する単独ブロックプラグイン行（レイアウト・UI制御のみ）
RE_DROP_BLOCK = re.compile(
    r"^\s*#(?:"
    r"skin|areaedit|contents|freeze|nobr|flex_container|flex_box|cssbox|"
    r"endregion|endfold|endaccordion|comment|pcomment|counter|recent|ls2|lsx|marquee|clear|navi"
    r")(?:\([^)]*\))?(?:\{\{*)?\s*$",
    re.I,
)
RE_TABLE_COL_FMT = re.compile(
    r"^\|(?:(?:LEFT|CENTER|RIGHT|BGCOLOR\([^)]*\)|COLOR\([^)]*\)|SIZE\([^)]*\)|TOP|MIDDLE|BOTTOM|\d+|~|:|\s)*\|)+\s*c\s*$",
    re.I,
)
RE_RECENT_LINE = re.compile(
    r"^\s*-\s*(\d{4}-\d{2}-\d{2})\s*\([^)]*\)\s*(\d{2}:\d{2}:\d{2})\s*-\s*\[\[(.+?)\]\]\s*$"
)


def now_jst() -> datetime:
    return datetime.now(JST)


def decode_hex_name(hex_str: str) -> str:
    try:
        raw = bytes.fromhex(hex_str)
    except ValueError:
        return hex_str
    for enc in ("euc_jis_2004", "euc_jp", "utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def decode_bytes_auto(raw: bytes) -> str:
    for enc in ("euc_jis_2004", "euc_jp", "utf-8-sig", "utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("euc_jis_2004", errors="replace")


def sanitize_segment(seg: str, max_len: int = 100) -> str:
    s = RE_WIN_INVALID.sub("_", seg).strip().rstrip(". ")
    if len(s) > max_len:
        s = s[:max_len].rstrip(". ")
    return s or "untitled"


def yaml_quote(s: str) -> str:
    escaped = s.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")
    return f'"{escaped}"'


def unescape_numeric_charrefs(text: str) -> str:
    return RE_NUM_CHARREF.sub(lambda m: html_lib.unescape(m.group(0)), text)


def scan_attachments(attach_dir: Path) -> dict[str, list[str]]:
    """attach/ 内の <HEXページ名>_<HEXファイル名> から ページ名 -> [添付ファイル名] を作る。"""
    by_page: dict[str, set[str]] = defaultdict(set)
    if not attach_dir.is_dir():
        return {}
    for p in attach_dir.iterdir():
        if not p.is_file():
            continue
        name = p.name
        # .log やバックアップ世代 .1 .2 ... は本体ファイルと重複するため除外
        if name.endswith(".log") or re.search(r"\.\d+$", name):
            continue
        if "_" not in name:
            continue
        page_hex, file_hex = name.split("_", 1)
        page_name = decode_hex_name(page_hex)
        file_name = decode_hex_name(file_hex)
        if page_name and file_name:
            by_page[page_name].add(file_name)
    return {k: sorted(v) for k, v in by_page.items()}


def parse_recent_created(wiki_dir: Path) -> dict[str, str]:
    """RecentCreated ページがあれば ページ名 -> 作成日時 を拾う。"""
    created: dict[str, str] = {}
    for p in wiki_dir.glob("*.txt"):
        if decode_hex_name(p.stem) == "RecentCreated":
            txt = decode_bytes_auto(p.read_bytes())
            for ln in txt.replace("\r\n", "\n").splitlines():
                m = RE_RECENT_LINE.match(ln)
                if m:
                    created[m.group(3)] = f"{m.group(1)} {m.group(2)}"
            break
    return created


def strip_pukiwiki_inline(text: str, *, in_table: bool = False) -> str:
    """PukiWiki のインライン装飾のみ外し、意味・ルビ・取り消し線・コメント日時は残す。"""
    s = unescape_numeric_charrefs(text)

    # 画像・添付参照: &ref(file,...); / &attachref(file,...); -> [画像: file]
    s = re.sub(
        r"&(?:attach)?ref\(\s*([^,\)\s;]+)(?:[^)]*)?\)\s*(?:\{[^{}]*\})?\s*;?",
        r"[画像: \1]",
        s,
        flags=re.I,
    )

    # ルビ: &ruby(よみ){漢字}; -> 漢字（よみ）
    s = re.sub(r"&ruby\(([^)]*)\)\{([^{}]*)\};?", r"\2（\1）", s, flags=re.I)

    # コメント日時等: &new{2026-01-01 ...}; -> 2026-01-01 ...
    s = re.sub(r"&new(?:\([^)]*\))?\{([^{}]*)\};?", r"\1", s, flags=re.I)

    # 入れ子インライン装飾（&size, &color, &font, &tategaki, &aname 等）を最大5回展開
    for _ in range(5):
        prev = s
        s = re.sub(
            r"&(?:size|color|bgcolor|font|tategaki|aname|b|bold|i|italic|u|underline)\([^)]*\)\{([^{}]*)\};?",
            r"\1",
            s,
            flags=re.I,
        )
        s = re.sub(r"&(?:tategaki|b|bold|i|italic|u)\{([^{}]*)\};?", r"\1", s, flags=re.I)
        if s == prev:
            break

    # 装飾のみの単発プラグイン除去
    s = re.sub(r"&(?:fa|aname|counter|online|star)\([^)]*\);?", "", s, flags=re.I)
    s = re.sub(r"&(?:counter|online|nbsp);?", " ", s, flags=re.I)
    s = re.sub(r"&(?:size|color|bgcolor|font)\([^)]*\);?", "", s, flags=re.I)

    # &br; -> 表内はスペース、通常文中は改行
    s = re.sub(r"&br;?", " " if in_table else "\n", s, flags=re.I)

    # 取り消し線 %%text%% -> ~~text~~（意味を保持）
    s = re.sub(r"%%([^%\n]+?)%%", r"~~\1~~", s)

    # 斜体・太字（'''text''' / ''text''）-> 中身のみ
    s = re.sub(r"'''([^'\n]+?)'''", r"\1", s)
    s = re.sub(r"''([^'\n]+?)''", r"\1", s)

    # PukiWiki リンク [[表示>URL]] / [[表示:URL]] / [[表示>ページ]] / [[ページ]]
    s = re.sub(r"\[\[([^\]>\n]+?)>(https?://[^\]\s]+)\]\]", r"[\1](\2)", s)
    s = re.sub(r"\[\[([^\]\n]+?):(https?://[^\]\s]+)\]\]", r"[\1](\2)", s)
    s = re.sub(r"\[\[([^\]>\n]+?)>[^\]\n]+\]\]", r"\1", s)
    s = re.sub(r"\[\[([^\]\n]*?)\]\]", lambda m: m.group(1).strip(), s)

    return s


def clean_pukiwiki_table_row(line: str) -> str:
    """PukiWiki の表行（|...| / |...|h / |...|f）から装飾だけ外す。"""
    raw = line.rstrip()
    # 末尾のヘッダ/フッタ印 (h / f) は剥がして中身は残す
    raw = re.sub(r"\|\s*[hf]\s*$", "|", raw, flags=re.I)
    ends_pipe = raw.endswith("|")
    inner = raw[1:-1] if ends_pipe else raw[1:]
    cells = inner.split("|")
    cleaned: list[str] = []
    for cell in cells:
        c = cell.strip()
        if c in (">", "^"):
            continue
        while True:
            prev = c
            c = re.sub(
                r"^(?:BGCOLOR\([^)]*\)|COLOR\([^)]*\)|SIZE\([^)]*\)|W\([^)]*\)|LEFT|CENTER|RIGHT|TOP|MIDDLE|BOTTOM):?",
                "",
                c,
                flags=re.I,
            ).strip()
            if c.startswith("~") and not c.startswith("~~"):
                c = c[1:].strip()
            if c == prev:
                break
        c = strip_pukiwiki_inline(c, in_table=True)
        c = re.sub(r"\s+", " ", c).strip()
        cleaned.append(c)

    non_empty = [c for c in cleaned if c]
    if not non_empty:
        return ""
    if len(non_empty) == 1 and non_empty[0].startswith("[画像:"):
        return non_empty[0]
    return "| " + " | ".join(cleaned) + " |"


def convert_pukiwiki_body(raw_body: str) -> tuple[str, dict]:
    """PukiWiki 本文を、誤字・書きかけを維持しつつ読みやすいMarkdownへ変換する。"""
    stats = {
        "headings_converted": 0,
        "table_rows_cleaned": 0,
        "layout_lines_dropped": 0,
        "escaped_lines": 0,
    }
    raw_lines = raw_body.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    # 未閉じコードフェンスの保護
    fence_indices = [i for i, ln in enumerate(raw_lines) if re.match(r"^\s*```", ln)]
    unclosed_fence_idx = fence_indices[-1] if len(fence_indices) % 2 == 1 else -1

    out: list[str] = []
    in_code_fence = False

    for idx, line in enumerate(raw_lines):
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

        s = line.strip()

        # #br -> 空行
        if re.match(r"^#br(?:\(\))?$", s, re.I):
            out.append("")
            stats["layout_lines_dropped"] += 1
            continue

        # #hr -> ---
        if re.match(r"^#hr(?:\(\))?$", s, re.I):
            out.append("---")
            continue

        # 折り畳み・コンテナ閉じの単独 }} / }}}
        if re.match(r"^\}{2,}$", s):
            stats["layout_lines_dropped"] += 1
            continue

        # 単独レイアウトプラグイン除去
        if RE_DROP_BLOCK.match(line):
            stats["layout_lines_dropped"] += 1
            continue

        # #region(タイトル) / #fold(タイトル){{ / #accordion(タイトル,...){{ -> タイトルがあれば見出しとして残す
        m_fold = re.match(
            r"^\s*#(?:region|fold|accordion)\s*\(([^,)]*)(?:[^)]*)?\)\s*(?:\{\{*)?\s*$",
            line,
            re.I,
        )
        if m_fold:
            label = strip_pukiwiki_inline(m_fold.group(1)).strip()
            if label and label.lower() not in ("close", "open", "true", "false"):
                out.append(f"#### {label}")
                stats["headings_converted"] += 1
            else:
                stats["layout_lines_dropped"] += 1
            continue

        # #shadowheader(level, title)
        m_sh = re.match(r"^\s*#shadowheader\s*\(\s*(\d+)\s*,\s*(.+?)\s*\)\s*$", line, re.I)
        if m_sh:
            lvl = min(6, max(2, int(m_sh.group(1)) + 1))
            t = strip_pukiwiki_inline(m_sh.group(2)).strip()
            out.append(f"{'#' * lvl} {t}")
            stats["headings_converted"] += 1
            continue

        # #includex(ページ名, ...) / #include(ページ名, ...) -> 参照関係を保持
        m_inc = re.match(r"^\s*#includex?\s*\(\s*([^,)]+)(?:[^)]*)?\)\s*$", line, re.I)
        if m_inc:
            out.append(f"[埋込参照: {m_inc.group(1).strip()}]")
            continue

        # #ref(file, ...) -> [画像: file]
        m_ref = re.match(r"^\s*#(?:attach)?ref\s*\(\s*([^,\)\s]+)(?:[^)]*)?\)\s*$", line, re.I)
        if m_ref:
            out.append(f"[画像: {m_ref.group(1).strip()}]")
            continue

        # 列書式行 |...|c は除去
        if RE_TABLE_COL_FMT.match(s):
            stats["layout_lines_dropped"] += 1
            continue

        # 見出し (* / ** / *** -> ## / ### / ####)
        m_h = RE_HEADING.match(line)
        if m_h:
            stars, rest = m_h.group(1), m_h.group(2).strip()
            is_md_bold = len(stars) == 2 and "**" in rest
            is_hr_only = not rest or set(rest) <= {"*", " ", "\t"}
            if not is_md_bold and not is_hr_only:
                heading_text = strip_pukiwiki_inline(RE_HEADING_ANCHOR.sub("", rest), in_table=True).strip()
                level = len(stars) + 1
                out.append(f"{'#' * level} {heading_text}")
                stats["headings_converted"] += 1
                continue

        # 表行
        if line.startswith("|"):
            cleaned_row = clean_pukiwiki_table_row(line)
            if cleaned_row:
                out.append(cleaned_row)
                stats["table_rows_cleaned"] += 1
            else:
                stats["layout_lines_dropped"] += 1
            continue

        # 素の行頭 #（未対応プラグインや生 #）は構造保護のため \ を足す
        if re.match(r"^[ \t]*#", line):
            out.append("\\" + strip_pukiwiki_inline(line))
            stats["escaped_lines"] += 1
            continue

        # PukiWiki の箇条書き（- / -- / ---）はそのままMarkdown箇条書き互換（-- はインデント化）
        m_ul = re.match(r"^(-{1,3})([^-].*)$", line)
        if m_ul and not line.startswith("---"):
            dashes, rest = m_ul.group(1), m_ul.group(2)
            indent = "  " * (len(dashes) - 1)
            cleaned_rest = strip_pukiwiki_inline(rest.lstrip())
            if cleaned_rest.endswith("~") and not cleaned_rest.endswith("~~"):
                cleaned_rest = cleaned_rest[:-1]
            out.append(f"{indent}- {cleaned_rest}")
            continue

        # 通常行（行頭の CENTER:/LEFT:/RIGHT: 除去＋インライン装飾除去＋行末単独 ~ 除去。誤字・改行・// コメントアウトは保持）
        cleaned = re.sub(r"^(?:CENTER|LEFT|RIGHT):", "", line, flags=re.I)
        cleaned = strip_pukiwiki_inline(cleaned)
        if cleaned.endswith("~") and not cleaned.endswith("~~"):
            cleaned = cleaned[:-1]
        out.append(cleaned)

    text = "\n".join(out).strip("\n")
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    return text, stats


def main() -> int:
    ap = argparse.ArgumentParser(description="PukiWiki バックアップ（wiki/ + attach/）を装飾除去Markdownへ一括変換する")
    ap.add_argument("--input", type=Path, required=True, help="PukiWiki バックアップのルート（wiki/ を含むフォルダ）")
    ap.add_argument("--output", type=Path, required=True, help="出力先フォルダ")
    ap.add_argument("--wiki-label", default="", help="出典表記に使うWiki名（任意。省略するとフォルダ名）")
    args = ap.parse_args()

    root: Path = args.input
    wiki_dir = root / "wiki" if (root / "wiki").is_dir() else root
    attach_dir = root / "attach"
    out_dir: Path = args.output
    out_dir.mkdir(parents=True, exist_ok=True)

    converted_date = now_jst().strftime("%Y-%m-%d")
    wiki_label = args.wiki_label or root.name

    attachments_by_page = scan_attachments(attach_dir)
    created_by_page = parse_recent_created(wiki_dir)

    txt_files = sorted(wiki_dir.glob("*.txt"))
    if not txt_files:
        raise SystemExit(f"PukiWiki .txt が見つかりません: {wiki_dir}")

    records: list[dict] = []
    used_rel_paths: set[str] = set()

    for p in txt_files:
        page_name = decode_hex_name(p.stem)
        is_system = page_name.startswith(":") or page_name in SYSTEM_PAGE_NAMES
        mtime_str = datetime.fromtimestamp(p.stat().st_mtime, JST).strftime("%Y-%m-%d %H:%M:%S")
        created_str = created_by_page.get(page_name, "")
        att_list = attachments_by_page.get(page_name, [])

        raw_text = decode_bytes_auto(p.read_bytes())
        body, stats = convert_pukiwiki_body(raw_text)

        # 階層ページ（A/B）をサブフォルダへ展開。システムページは _system/ へ隔離
        segs = [sanitize_segment(seg) for seg in page_name.split("/") if seg.strip()]
        if not segs:
            segs = [p.stem]
        if is_system:
            rel_path = (Path("_system") / ("__".join(segs) + ".md")).as_posix()
        else:
            rel_path = (Path(*segs[:-1]) / f"{segs[-1]}.md").as_posix() if len(segs) > 1 else f"{segs[0]}.md"

        if rel_path.lower() in used_rel_paths:
            h4 = hashlib.sha1(page_name.encode("utf-8")).hexdigest()[:4]
            rp = Path(rel_path)
            rel_path = (rp.parent / f"{rp.stem}_{h4}.md").as_posix()
        used_rel_paths.add(rel_path.lower())

        target = out_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)

        md_lines = [
            "---",
            f"title: {yaml_quote(page_name)}",
            "source_type: pukiwiki-backup",
            f"wiki_label: {yaml_quote(wiki_label)}",
            f"source_file: {yaml_quote(p.name)}",
            f"is_system_page: {'true' if is_system else 'false'}",
            f"wiki_updated_at: {yaml_quote(mtime_str)}",
            f"wiki_created_at: {yaml_quote(created_str or '不明')}",
            'wiki_last_editor: "記録なし（PukiWikiバックアップ仕様）"',
            f"converted_at: {converted_date}",
            "---",
            "",
            f"# {page_name}",
            "",
            f"- 元ファイル: `wiki/{p.name}`",
            f"- 最終更新: `{mtime_str}`（編集ユーザー: 記録なし ※PukiWikiバックアップ仕様）"
            + (f" / 作成: `{created_str}`" if created_str else ""),
            f"- 添付ファイル（attach/）: " + (", ".join(f"`{a}`" for a in att_list) if att_list else "なし"),
            f"- 変換日: `{converted_date}` / 方針: 装飾記号除去と見出し階層化のみ"
            "（誤字脱字・書きかけ・コメント投稿・コメントアウト `//` は原文のまま保持、取り消し線 `~~` とルビと引用 `>` は保持）",
            "",
            body,
            "",
        ]
        target.write_text("\n".join(md_lines), encoding="utf-8", newline="\n")

        records.append({
            "title": page_name,
            "rel_path": rel_path,
            "source_file": p.name,
            "is_system": is_system,
            "wiki_updated_at": mtime_str,
            "wiki_created_at": created_str,
            "attachments": len(att_list),
            "body_chars": len(body),
            "stats": stats,
        })

    # INDEX.md 出力（通常記事→システムページの順、各グループ内は最終更新降順）
    normal_recs = sorted(
        [r for r in records if not r["is_system"]],
        key=lambda r: (r["wiki_updated_at"], r["title"]),
        reverse=True,
    )
    sys_recs = sorted(
        [r for r in records if r["is_system"]],
        key=lambda r: r["title"],
    )

    idx_lines = [
        f"# {wiki_label} Markdown変換一覧（{converted_date}）",
        "",
        f"- 総ページ数: {len(records)} 件（通常記事 {len(normal_recs)} 件 / システムページ `_system/` {len(sys_recs)} 件）",
        "- 編集ユーザー情報: PukiWiki バックアップ（`wiki/`・`attach/`）の仕様上、編集者アカウント名は記録されていません（ページ内の `#comment` 投稿者名・日時は本文中にそのまま残しています）。",
        "- 方針: PukiWiki 装飾の除去と見出し階層化のみ実施。誤字脱字・書きかけ・Discordとの食い違い確認のため、本文の校正は一切行っていません。",
        "",
        "## 通常記事（最終更新降順）",
        "",
        "| ページ名 | ファイル名 | 最終更新 | 作成日 | 添付数 | 文字数 |",
        "| :--- | :--- | :--- | :--- | ---: | ---: |",
    ]
    for r in normal_recs:
        t = r["title"].replace("|", "\\|")
        fn = r["rel_path"].replace("|", "\\|")
        cr = r["wiki_created_at"][:10] if r["wiki_created_at"] else "—"
        idx_lines.append(f"| {t} | `{fn}` | `{r['wiki_updated_at']}` | `{cr}` | {r['attachments']} | {r['body_chars']:,} |")

    idx_lines.extend([
        "",
        "## システムページ（`_system/` 配下）",
        "",
        "| ページ名 | ファイル名 | 最終更新 | 文字数 |",
        "| :--- | :--- | :--- | ---: |",
    ])
    for r in sys_recs:
        t = r["title"].replace("|", "\\|")
        fn = r["rel_path"].replace("|", "\\|")
        idx_lines.append(f"| {t} | `{fn}` | `{r['wiki_updated_at']}` | {r['body_chars']:,} |")

    (out_dir / "INDEX.md").write_text("\n".join(idx_lines) + "\n", encoding="utf-8", newline="\n")
    (out_dir / "_変換レポート.json").write_text(
        json.dumps(
            {
                "format_version": FORMAT_VERSION,
                "wiki_label": wiki_label,
                "converted_at": converted_date,
                "total": len(records),
                "normal_pages": len(normal_recs),
                "system_pages": len(sys_recs),
                "records": records,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
        newline="\n",
    )
    print(f"完了: 全 {len(records)} 件（通常 {len(normal_recs)} / システム {len(sys_recs)}）→ {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
