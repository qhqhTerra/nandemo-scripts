"""organize_works.py と sort_additional_images.py などが使う、共通の部品。"""

import re
import shutil
from datetime import datetime
from pathlib import Path

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".avif"}
INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def is_image(att: dict) -> bool:
    return Path((att.get("fileName") or "").lower()).suffix in IMAGE_EXTS


def sanitize(text: str, max_len: int = 50) -> str:
    s = INVALID_CHARS.sub("_", text).strip().rstrip(".")
    s = re.sub(r"\s+", "_", s)
    return s[:max_len] if s else "unnamed"


def sanitize_filename(filename: str, max_stem_len: int = 60) -> str:
    p = Path(filename)
    stem = sanitize(p.stem, max_len=max_stem_len)
    suffix = INVALID_CHARS.sub("", p.suffix).strip().rstrip(".")
    return f"{stem}{suffix}"


def format_timestamp(ts: str) -> str:
    try:
        return datetime.fromisoformat(ts).strftime("%Y%m%d_%H%M%S")
    except Exception:
        return sanitize(ts, 19)


def resolve_media_path(url: str, json_dir: Path, media_dir: Path) -> Path | None:
    if not url or url.startswith(("http://", "https://")):
        return None
    for cand in ((json_dir / url).resolve(), (media_dir / Path(url).name).resolve()):
        if cand.is_file():
            return cand
    return None


def unique_path(path: Path) -> Path:
    """同じ名前のファイルがあれば、後ろに番号を付ける。"""
    cand, n = path, 1
    while cand.exists():
        cand = path.with_name(f"{path.stem}_{n}{path.suffix}")
        n += 1
    return cand


def prepare_output(folders: list[Path], rebuild: bool) -> None:
    """前回の出力があるときは、--rebuild を付けたときだけ消して作り直す（人が手で動かしたものを、黙って消さない）。"""
    found = [d for d in folders if d.exists()]
    if found and not rebuild:
        raise SystemExit("前回の出力があります。消して作り直すなら --rebuild を付けてください。\n" + "\n".join(f"  {d}" for d in found))
    for d in found:
        shutil.rmtree(d)
