# discord-lossless-md

DiscordChatExporter が書き出したログを、発言を1件も落とさず、本文を原文のまま残して、軽いMarkdownにする道具です。サーバーは限定しません。ログの取得には [`discord-fetch-since`](../discord-fetch-since/) を使えます。

## どちらを使うか

**迷ったら、このフォルダの直下にあるもの（本線）を使ってください。** `variants/` は、特定の事情があるサーバーのために作った枝です。

| サーバーの様子 | 使うもの |
| :--- | :--- |
| ふつうのサーバー、または、まだ様子が分からない | **本線**：`lossless_md.py` |
| なりきりbot（Tupperboxなど）を通した発言が多く、誰がどのキャラで話したかを見分けたい | 枝：[`variants/roleplay-bots`](variants/roleplay-bots/) |
| 意味のないbotの発言が多く、AIに読ませる前に減らしたい | 枝：[`variants/roleplay-bots`](variants/roleplay-bots/) の `roleplay_light_md.py` |

本線には、元のログと1件ずつ照合する道具（`verify_lossless.py`）があります。枝の出力は形が違うので、この照合は使えません。

## 本線の使い方

```
python -X utf8 lossless_md.py --input <JSONのフォルダ> --output <出力先>
python -X utf8 verify_lossless.py --input <JSONのフォルダ> --output <出力先>
```

## 入っているもの

| ファイル | 役目 |
| :--- | :--- |
| `lossless_md.py` | JSONをMarkdownにする |
| `verify_lossless.py` | できたMarkdownを、JSONと1件ずつ照合する |
| `rebuild_lossless.py` | 何回かに分けて取得したJSONを合わせ、Markdownと索引を作り直す |
| `split_json.py` | 大きいJSONを、月ごと、または大きさで分ける |
| `inventory_json.py` | JSONの構造を数える（本文は表示しない） |
| `html_lossless_md.py` | JSONがなくHTMLだけがあるときに、HTMLをMarkdownにする。`beautifulsoup4` が要る |
| `仕様書.md` | 出力の形式と、それぞれの使い方 |

`html_lossless_md.py` のほかは、Pythonの標準ライブラリだけで動きます。

## ほかのサーバーで使うとき

- **1回だけ変換する**：`lossless_md.py` で変換し、`verify_lossless.py` で照合します。
- **追加で取得しながら使い続ける**：親フォルダの中に `YYYY-MM-DD 生JSON` という名前のフォルダと、空の `ロスレスMarkdown` フォルダを作り、`rebuild_lossless.py` を使います。最初は、すべてのチャンネルの置き場所を `--place` で渡します。渡していないものは一覧に出ます。
- **時刻**：JSONに書いてある時刻をそのまま写し、「JST」と添えます。日本時間で書き出したJSONを使ってください。
- **非公開のチャンネル**：公開分と一緒に読ませないでください。返信先として、本文の先頭が公開分のMarkdownに出ます。
