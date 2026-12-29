"""DiscordChatExporter JSON の構造だけを集計する（本文は出力しない）。

使い方: python -X utf8 inventory_json.py <JSONのフォルダ>
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

root = Path(sys.argv[1])
top_keys, msg_keys, types, author_keys = Counter(), Counter(), Counter(), Counter()
sub_keys = {k: Counter() for k in ("reference", "embeds", "attachments", "reactions", "stickers", "mentions", "forwardedMessage", "poll", "interaction", "inlineEmojis")}
patterns = {
    "user_mention <@id>": re.compile(r"<@!?\d+>"),
    "role_mention <@&id>": re.compile(r"<@&\d+>"),
    "channel_mention <#id>": re.compile(r"<#\d+>"),
    "custom_emoji <:n:id>": re.compile(r"<a?:\w+:\d+>"),
    "timestamp <t:..>": re.compile(r"<t:\d+(?::\w)?>"),
    "line_start_hash": re.compile(r"(?m)^[ \t]*#"),
    "line_start_fence": re.compile(r"(?m)^[ \t]*```"),
    "line_start_backslash": re.compile(r"(?m)^\\"),
    "thematic_break": re.compile(r"(?m)^[ \t]*([-*_=])(?:[ \t]*\1){2,}[ \t]*$"),
    "line_start_date_like": re.compile(r"(?m)^\[\d\d/\d\d/\d\d \d\d:\d\d\]"),
    "html_like <x>": re.compile(r"<[A-Za-z/][^>\n]{0,40}>"),
    "discord_msg_url": re.compile(r"discord(?:app)?\.com/channels/\d+/\d+/\d+"),
}
pat_counts = Counter()
tz = Counter()
files = sorted(root.rglob("*.json"))
nmsg = 0
for p in files:
    d = json.loads(p.read_text(encoding="utf-8"))
    top_keys.update(d.keys())
    for m in d.get("messages") or []:
        nmsg += 1
        msg_keys.update(k for k, v in m.items() if v not in (None, [], {}, ""))
        types[m.get("type")] += 1
        author_keys.update((m.get("author") or {}).keys())
        tz[(m.get("timestamp") or "")[-6:]] += 1
        for k, c in sub_keys.items():
            v = m.get(k)
            if isinstance(v, dict):
                c.update(v.keys())
            elif isinstance(v, list):
                for x in v:
                    if isinstance(x, dict):
                        c.update(x.keys())
        text = m.get("content") or ""
        for name, rx in patterns.items():
            n = len(rx.findall(text))
            if n:
                pat_counts[name] += n
print(f"files={len(files)} messages={nmsg}")
print("top_keys", dict(top_keys))
print("msg_keys(non-empty)", dict(msg_keys))
print("types", dict(types))
print("author_keys", dict(author_keys))
print("tz_suffix", dict(tz.most_common(5)))
for k, c in sub_keys.items():
    if c:
        print(f"sub[{k}]", dict(c))
print("patterns", dict(pat_counts))
