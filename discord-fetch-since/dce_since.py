r"""
dce_since.py — 指定した日時より後に更新されたDiscordチャンネルだけを、DiscordChatExporter で JSON に書き出す

このファイル1つで完結する（Python 3.9 以上、標準ライブラリのみ）。README がなくても、この説明だけで使えるように書いてある。
作成 2026-12-22（Claude Code）。動作確認：DiscordChatExporter コマンドライン版 v2.48.0、Windows 11、約250チャンネルのサーバー。
同日改訂：別のサーバーで95件（9回に分けて約30分・失敗0件）を取った結果をもとに、書き出したJSONの検査、新設チャンネルの印、--only の不具合を直した。

■ 何をするか
  1. Discord API（Discord公式のHTTP API）に、ボットのトークンで読み取りの問い合わせをして、
     サーバーの全チャンネルと全スレッドの「最後のメッセージID」を調べる（数秒、十数回の呼び出し）。
  2. 最後のメッセージが、指定した日時（--since）より後のものだけを選ぶ。
  3. 選んだものを、DiscordChatExporter のコマンドライン版（DiscordChatExporter.Cli.exe）で、
     指定した日時から最新まで、JSON 形式で書き出す。形式とファイル名は、画面操作版の DiscordChatExporter と同じ。
  4. 何を取り、何が失敗したかを _manifest.json に書く。

  前回の取得結果は一切見ない。結果は --since だけで決まる。記録ファイルも持たない。
  過去の取得分との合流や重複の除去は、使う側の仕事（同じメッセージはメッセージIDで同一と判断できる）。

■ 使い方（LLMエージェントが実行する前提）
  python dce_since.py --guild <サーバーID> --since "2026-12-20 00:00" --out <出力先の親フォルダ> --token-file <トークンを書いたファイル>
  python dce_since.py ... --dry-run          対象のチャンネルを一覧するだけ（書き出さない）。開始日時より後に作られたものには［新設］と付く
  python dce_since.py ... --only <ID> <ID>   指定したチャンネル・スレッドだけ（失敗分の取り直し用）

  --since   "2026-12-20" / "2026-12-20 09:30" / "2026-12-20T09:30+09:00" など。時刻帯がなければ、このPCの時刻帯として扱う。
            取りこぼしを避けるには、前回の取得を「始めた」時刻より1時間ほど前を指定する。フォルダ名の日付は当てにせず、
            前回のJSONの exportedAt を見る。前回が何回かに分かれていたら、いちばん早い回に合わせる（重なりは発言IDで除ける）。
  --token-file  トークンを書いたテキストファイル。メモが混ざっていてもよい（英数字.英数字.英数字 の部分だけを使う）。
            省略すると環境変数 DISCORD_TOKEN を使う。トークンは画面にもファイルにも出さない。
  --cli     DiscordChatExporter.Cli.exe の場所。省略時は PATH と winget の導入先を探す。
  --batch   1回の書き出しに渡すチャンネル数（既定 10）。

■ 出力
  <出力先の親フォルダ>/<実行日時>_since_<開始日時>/
    *.json           DiscordChatExporter の JSON。1チャンネル（スレッドも1つ）につき1ファイル。
                     ファイル名の末尾に「[チャンネルID]」と「(after 日付)」が付く。同一チャンネルの判定はIDで行うこと。
    _manifest.json   開始日時、対象一覧（ID・名前・作成日時・最後のメッセージ日時・発言数・結果）、失敗一覧、一覧取得のエラー
    _cli.log         DiscordChatExporter の出力（トークンは含まない）

■ 実行したエージェントがすること
  - 書き出す前に --dry-run の一覧を見て、前回の取得にないものを2つに分けて人間に伝える。
    ［新設］は開始日時より後にできたもので、全部の発言が取れる。［新設］でないものは前回取らなかったもので、開始日時より後の分しか取れない
    （わざと外したものかもしれない。要るなら --since を古くして丸ごと取る）。
  - 運営用など非公開のチャンネルが対象に混ざっていないかを見る。ボットに見えるものは区別なく取れるので、配布や公開の前に人間に確かめる。
  - _manifest.json の "failed" を見る。失敗があれば、少し待ってから --only でそのIDだけ取り直す。
  - "listing_errors" があれば、そのチャンネルのスレッド一覧が取れていない（権限不足が多い）。人間に伝える。
  - 0件・失敗が続くチャンネルは、ボットの権限（チャンネルを見る・メッセージ履歴を読む）を人間に確認してもらう。
  - 取得の頻度や自動実行は、このスクリプトでは決めない。サーバーの管理者や使う人の判断に従う。

■ 扱わないもの
  - 非公開スレッドのアーカイブ（「スレッドの管理」権限が必要なため対象外）。
  - 過去のメッセージの編集・削除（最後のメッセージIDは変わらないため検出できない。必要なら --since を古くして取り直す）。
  - 添付ファイルの保存、過去分との合流、重複の除去。

■ 落とし穴（実際に起きたこと）
  1. フォーラムのスレッドが「一覧には出るが中身が0件」：ボットにそのフォーラムで「メッセージ履歴を読む」権限がない。
     フォーラムやスレッドはチャンネルごとに権限が上書きされていることが多い。
  2. フォーラム本体のIDを書き出そうとすると失敗する（スレッドを個別に取る必要がある）。このスクリプトはフォーラム本体を対象にしない。
  3. カテゴリのIDを書き出しに渡すと、中のチャンネルが全部書き出される。このスクリプトはカテゴリを対象にしない。
  4. 多数のチャンネルを1回で書き出すと、DiscordChatExporter が1チャンネルごとにサーバーのチャンネル一覧を取り直すため
     レート制限（429 too many requests）に当たり、再試行せずに全体が止まる（約250件で13分後に停止した）。
     だから更新されたものだけを、少数ずつ・並列なしで渡す。同じトークンで別の取得を同時に走らせないこと。
  5. 発言が0件のファイルができることがある（終了コードは0）。最後の発言が消されても、Discord が返す最後のメッセージIDは消えた発言のまま
     なので、更新されたように見えるため。失敗ではなく、_manifest.json の結果は "empty" になる。
  6. 画面操作版の DiscordChatExporter が Settings.dat に保存したトークンは暗号化されていて（enc: で始まる）、コマンドライン版では使えない。
  7. Windows PowerShell 5.1 から DiscordChatExporter を直接呼ぶ場合：BOMなしの .ps1 は日本語が文字化けする。
     末尾が \ のパスを "…\" と渡すと引数が壊れる。このスクリプトは Python から引数をリストで渡すので、どちらも起きない。
  8. --after に日時の文字列を渡すと時刻帯の解釈がずれうる。このスクリプトはメッセージIDの形（スノーフレーク）に変換して渡す。
"""
import argparse, datetime as dt, glob, json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path

API = "https://discord.com/api/v10"
DISCORD_EPOCH_MS = 1420070400000
TOKEN_RE = re.compile(r"[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{20,}")
# チャンネルの種類（Discord API の type）
CATEGORY, FORUM, MEDIA = 4, 15, 16
HAS_THREADS = {0, 5, 15, 16}          # スレッドを持てる：テキスト・アナウンス・フォーラム・メディア
THREAD_TYPES = {10, 11, 12}


def to_snowflake(t):
    return (int(t.timestamp() * 1000) - DISCORD_EPOCH_MS) << 22


def from_snowflake(sf):
    return dt.datetime.fromtimestamp(((int(sf) >> 22) + DISCORD_EPOCH_MS) / 1000, dt.timezone.utc)


def parse_since(s):
    s = s.strip().replace("Z", "+00:00")
    t = dt.datetime.fromisoformat(s.replace(" ", "T", 1) if len(s) > 10 else s)
    return (t if t.tzinfo else t.astimezone()).astimezone(dt.timezone.utc)


def read_token(path):
    if path:
        m = TOKEN_RE.search(Path(path).read_text(encoding="utf-8-sig", errors="ignore"))
        if m:
            return m.group(0)
        sys.exit("トークンファイルにトークンが見つかりません。")
    if os.environ.get("DISCORD_TOKEN"):
        return os.environ["DISCORD_TOKEN"]
    sys.exit("トークンがありません（--token-file か 環境変数 DISCORD_TOKEN）。")


def find_cli(path):
    if path:
        return path
    for n in ("DiscordChatExporter.Cli", "DiscordChatExporter.Cli.exe"):
        if shutil.which(n):
            return shutil.which(n)
    hits = glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages",
                                  "Tyrrrz.DiscordChatExporter.CLI*", "DiscordChatExporter.Cli.exe"))
    if hits:
        return hits[0]
    sys.exit("DiscordChatExporter.Cli.exe が見つかりません。--cli で場所を指定してください。")


def api_get(token, path):
    """Discord API の読み取り。429（レート制限）は指示された秒数だけ待って再試行する。"""
    for _ in range(6):
        req = urllib.request.Request(API + path, headers={"Authorization": "Bot " + token, "User-Agent": "DiscordBot (dce_since, 1.0)"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(float(json.loads(e.read() or b"{}").get("retry_after", 5)) + 0.5)
                continue
            raise
    raise RuntimeError(f"レート制限が続いたため中止: {path}")


def list_targets(token, guild, since):
    """更新されたチャンネル・スレッドの一覧と、一覧取得のエラーを返す。"""
    since_sf = to_snowflake(since)
    chans = api_get(token, f"/guilds/{guild}/channels")
    byid = {c["id"]: c for c in chans}
    threads, errors = [], []
    threads += api_get(token, f"/guilds/{guild}/threads/active").get("threads", [])
    for c in chans:
        if c["type"] not in HAS_THREADS:
            continue
        before = None
        while True:  # アーカイブ済み公開スレッド。アーカイブ日時の新しい順に来るので、開始日時より前に来たら打ち切る
            q = f"/channels/{c['id']}/threads/archived/public?limit=100" + (f"&before={before}" if before else "")
            try:
                page = api_get(token, q)
            except urllib.error.HTTPError as e:
                errors.append({"id": c["id"], "name": c["name"], "error": f"HTTP {e.code}（スレッド一覧を取れない。権限不足が多い）"})
                break
            ts = page.get("threads", [])
            threads += ts
            if not ts or not page.get("has_more"):
                break
            before = ts[-1]["thread_metadata"]["archive_timestamp"]
            if dt.datetime.fromisoformat(before.replace("Z", "+00:00")) < since:
                break

    def label(c):
        parent = byid.get(c.get("parent_id") or "", {})
        return f'{parent.get("name", "")} / {c["name"]}'.strip(" /")

    out, seen = [], set()
    for c in chans + threads:
        if c["id"] in seen or c["type"] in (CATEGORY, FORUM, MEDIA):
            continue
        seen.add(c["id"])
        last = c.get("last_message_id")
        if last and int(last) > since_sf:
            out.append({"id": c["id"], "label": label(c), "kind": "thread" if c["type"] in THREAD_TYPES else "channel",
                        "created_at": from_snowflake(c["id"]).astimezone().isoformat(timespec="seconds"), "new": int(c["id"]) > since_sf,
                        "last_message_at": from_snowflake(last).astimezone().isoformat(timespec="seconds"), "message_count": c.get("message_count")})
    return out, errors


def export(cli, token, ids, since, outdir, log):
    env = dict(os.environ, DISCORD_TOKEN=token, FUCK_RUSSIA="true")  # 後者は CLI の支援メッセージ表示を止める公式の設定
    args = [cli, "export", "-c", *ids, "-f", "Json", "-o", outdir.as_posix() + "/", "--after", str(to_snowflake(since)), "--parallel", "1"]
    r = subprocess.run(args, env=env, capture_output=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"\n=== export {len(ids)} channel(s), exit {r.returncode}\n")
        f.write((r.stdout + b"\n" + r.stderr).decode("utf-8", errors="replace"))


def file_of(outdir, cid):
    fs = glob.glob(str(outdir / f"*[[]{cid}[]]*.json"))
    return Path(fs[0]).name if fs else None


def count_messages(outdir, cid):
    """書き出したJSONを読み、発言数を返す。ファイルがない・途中で切れて読めないときは None。"""
    name = file_of(outdir, cid)
    try:
        return len(json.loads((outdir / name).read_text(encoding="utf-8"))["messages"]) if name else None
    except (ValueError, KeyError):
        return None


def main():
    sys.stdout.reconfigure(errors="replace")  # 出力を受け取る側が cp932 のとき、表せない文字（チャンネル名の記号など）で止まらないように
    ap = argparse.ArgumentParser(description="指定日時より後に更新されたチャンネルだけを DiscordChatExporter で書き出す（詳しくはこのファイルの先頭）")
    ap.add_argument("--guild", required=True, help="サーバーID")
    ap.add_argument("--since", required=True, help='開始日時（例 "2026-12-20 09:30"）')
    ap.add_argument("--out", required=True, help="出力先の親フォルダ（この中に実行ごとのフォルダを作る）")
    ap.add_argument("--token-file")
    ap.add_argument("--cli")
    ap.add_argument("--batch", type=int, default=10)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    since = parse_since(a.since)
    token = read_token(a.token_file)
    started = dt.datetime.now()
    targets, errors = list_targets(token, a.guild, since)
    if a.only is not None:  # --only のあとにIDがないときは0件（全件にしない）
        targets = [t for t in targets if t["id"] in a.only]
        for x in sorted(set(a.only) - {t["id"] for t in targets}):
            print(f"  --only の {x} は、開始日時より後に更新されていないか、ボットから見えません。")
    print(f"開始日時 {since.astimezone().isoformat()} より後に更新: {len(targets)} 件（一覧取得エラー {len(errors)} 件）")
    if a.dry_run:
        for t in sorted(targets, key=lambda t: t["last_message_at"]):
            print(f'  {t["id"]}  {t["last_message_at"][:16]}  {"［新設］" if t["new"] else ""}{t["label"]}')
        return

    outdir = Path(a.out) / f'{started:%Y%m%d_%H%M%S}_since_{since.astimezone():%Y%m%d-%H%M}'
    outdir.mkdir(parents=True, exist_ok=True)
    log = outdir / "_cli.log"
    cli = find_cli(a.cli)
    ids = [t["id"] for t in targets]
    for i in range(0, len(ids), a.batch):
        export(cli, token, ids[i:i + a.batch], since, outdir, log)
    missing = [x for x in ids if count_messages(outdir, x) is None]
    if missing:  # 取れなかったもの・壊れているものを、少し待って1件ずつ1回だけ取り直す
        time.sleep(30)
        for x in missing:
            export(cli, token, [x], since, outdir, log)

    for t in targets:
        t["file"] = file_of(outdir, t["id"])
        t["messages"] = count_messages(outdir, t["id"])
        t["status"] = "failed" if t["messages"] is None else "ok" if t["messages"] else "empty"
    failed = [t for t in targets if t["status"] == "failed"]
    manifest = {"guild_id": a.guild, "since": since.isoformat(), "since_local": since.astimezone().isoformat(),
                "started_at": started.astimezone().isoformat(), "finished_at": dt.datetime.now().astimezone().isoformat(),
                "exported": len(targets) - len(failed), "failed": [{"id": t["id"], "label": t["label"]} for t in failed],
                "listing_errors": errors, "targets": targets,
                "note": "failed（ファイルがない・JSONが壊れている）は --only で取り直す。empty は発言0件で、最後の発言が消された場合などに起きる。listing_errors はそのチャンネルのスレッド一覧が取れていない（権限不足が多い）。"}
    (outdir / "_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"書き出し {manifest['exported']} 件（うち発言0件 {sum(t['status'] == 'empty' for t in targets)} 件） / 失敗 {len(failed)} 件 -> {outdir}")


if __name__ == "__main__":
    main()
