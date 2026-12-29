# discord-image-sort

DiscordChatExporter で取ったログから、画像や作品のファイルを探し、数え、仕分けるための道具です。雑談に混ざった画像のうち、どれがオリジナルの作品かはAIに会話の流れを読ませて判定し、その前後の作業をスクリプトで行います。サーバーは限定しません。

要るもの：Python 3.10以上（標準ライブラリだけで動きます）、画像を取るときは [DiscordChatExporter](https://github.com/Tyrrrz/DiscordChatExporter) のコマンドライン版。

## どれを使うか

| やりたいこと | 道具 |
| :--- | :--- |
| どのチャンネルに画像が何枚あるかを知る | `stats_by_group.py` |
| 作品発表のチャンネルの添付ファイルを、フォルダ別に写す | `organize_works.py` |
| 雑談から、ネタや引用を除いたオリジナルの画像だけを拾う | `extract_contexts.py` → AIの判定 → `merge_reviews.py` → `sort_additional_images.py` |

`_common.py` は共通の部品です。単独では使いません。

## 画像の取り方

トークンは環境変数 `DISCORD_TOKEN` に入れ、コマンドや文書に直接書かないでください。

```
DiscordChatExporter.Cli export -c <チャンネルID> -f Json --media --reuse-media --media-dir "<フォルダ>/_media" -o "<フォルダ>/json/"
```

画像の付いた発言だけでよければ、`--filter "has:image"` を足します。`_media` にはアイコンや絵文字も混ざりますが、下の道具は添付ファイルだけを拾います。

## 使い方

```
python stats_by_group.py <JSONのフォルダ> [<フォルダ> ...]
python organize_works.py --base <フォルダ>
```

雑談から拾うとき：

```
python extract_contexts.py --input <JSONのフォルダ> --channel <チャンネルID>=<ラベル> --output contexts
python merge_reviews.py --contexts contexts --reviews reviews --output review.csv
python sort_additional_images.py --base <フォルダ> --review-csv review.csv --reviewed-channel <チャンネルID>
```

1行目のあと、`contexts/<ラベル>_part1.txt` などをAIに読ませ、答えを `reviews/` にJSONで保存してから、2行目に進みます。

### AIに渡す指示の例

> 添付のテキストは、画像の付いた発言（POST）と、その前後の会話（PREV、NEXT）です。画像そのものは見られないので、会話とファイル名から判断してください。
> 投稿者が自分で作った作品や設定の画像なら PICK、ネタ画像、引用、スクリーンショットなら EXCLUDE、どちらとも言えなければ CHECK とします。迷ったら CHECK にしてください。
> すべての msg_id について、次の形のJSONの配列だけを返してください。
> `[{"msg_id": "…", "verdict": "PICK", "category": "短い分類名", "reason": "そう判断した理由"}]`

## 出力

| 道具 | 出力 |
| :--- | :--- |
| `organize_works.py` | `works/<カテゴリ>/<チャンネル>/日時_投稿者_発言ID_元の名前` と `works/index.csv` |
| `sort_additional_images.py` | `判定した画像/picked/<分類>/`、`check_needed/`、`excluded/`、`チャンネル別/<チャンネル>/` と `index_all.csv` |

## 注意

- 元のJSONと画像は変えません。写すだけなので、画像の分だけ空き容量が要ります。
- 前回の出力があると止まります。消して作り直すときだけ `--rebuild` を付けてください。手で動かしたり直したりしたファイルも消えます。
- AIの判定は会話からの推測です。`check_needed` と `excluded` は、人が目で確かめてください。
- 出力には、投稿者の名前と発言の一部が入ります。公開する前に中身を確かめてください。
