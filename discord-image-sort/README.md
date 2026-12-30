# discord-image-sort

Discordの雑談に混ざった大量の画像から、**参加者が自分で作った作品や設定の画像だけを、AIに選ばせる**ための道具です。サーバーは限定しません。

選ぶのはスクリプトではなく、会話を読んだAIです。スクリプトは、AIが読める形に整える前の作業と、AIの答えどおりに画像を分ける後の作業を受け持ちます。AIを使わず、画像を数えたり写したりするだけの道具も入っています。

要るもの：Python 3.10以上（標準ライブラリだけで動きます）、文章を読んでJSONで答えられるAI（種類は問いません）、画像を取るときは [DiscordChatExporter](https://github.com/Tyrrrz/DiscordChatExporter) のコマンドライン版。

## AIに解決させた課題

頼んだのは、「雑談の画像のうち、ネタ画像ではなく、どこかからの引用でもない、創作に役立つものを拾ってほしい」ということです。

これはスクリプトだけではできません。ファイル名は `image.png` のように中身の分からないものが多く、大きさや形式を見ても、自作の地図と、引用した現実の地図は見分けられないからです。手がかりは、「国境を直しました」「これWikipediaから」のような、前後の会話にあります。会話を読んで意味を取るのは、AIの得意なことです。

一方で、画像そのものを取り直すには時間がかかります。会話のログは、すでに手元にありました。そこで、**画像を見せずに、会話だけで先に分ける**ことにしました。

| 順番 | 担当 | すること |
| :--- | :--- | :--- |
| 1 | スクリプト（`extract_contexts.py`） | 画像の付いた発言と、前後3件ずつの会話、ファイル名、大きさを抜き出し、60件ごとのテキストに分ける |
| 2 | **AI** | 会話を読み、1件ずつ `PICK`、`CHECK`、`EXCLUDE` に分け、分類と理由を付ける |
| 3 | スクリプト（`merge_reviews.py`） | 答えを1つの表にまとめ、答え漏れがないかを数える |
| 4 | スクリプト（`sort_additional_images.py`） | 表のとおりに画像をフォルダへ写す。判定のあとに投稿された新しい画像は、確認が要るほうへ入れる |
| 5 | 人、または画像を見られるAI | `check_needed` の画像を実際に見て、最後の判断をする |

工夫したところ：

- **「分からない」を答えに入れた。** `CHECK` があるので、本文のない投稿などを、AIが無理に決めずに済みます。目で見る画像は、ここに絞れます。
- **理由を短く書かせた。** 表を見れば、どうしてそう分けたかを人が確かめられます。
- **小さく分けた。** 複数のAIに同時に読ませられます。長い文章を一度に渡して、読み飛ばされるのを防ぐねらいもあります。
- **全部に答えさせ、スクリプトで数えた。** AIは一部を飛ばすことがあるためです。
- **時間のかかる画像の取得と同時に進めた。** 判定に要るのは、すでに持っている会話のログだけです。画像がそろうのを待たずに始められます。

### AIに渡した指示

実際に使った指示です。サーバー名、チャンネル名、ファイルの場所だけを `<…>` に替えてあります。分け方の基準は、自分の目的に合わせて書き換えてください。

```text
Read the following context files from a fictional-world collaborative creation Discord server ("<server>", channel "<channel>"):
- <path to *_part1.txt>
- <path to *_part2.txt>

For EVERY message entry (`msg_id=...`) in all files, classify the attached image(s) based on the conversation context (PREV, POST, NEXT, filename, file size):
- `PICK`: Likely useful original creative work for the fictional world (original maps, territory maps, flags, emblems, heraldry, original illustrations, character art, diagrams, timelines, fictional military/ships/vehicles, worldbuilding charts, etc., NOT quoted from outside).
- `CHECK`: Ambiguous from text alone (e.g. no text or vague comment) and needs visual check once downloaded.
- `EXCLUDE`: Likely a meme/joke image (ネタ画像), external reference/quote (Wikipedia, real-world historical photo, real-world map, news/article screenshot, someone else's work), or plain UI/app/error/chat screenshot.

Return ONLY a valid JSON array (inside a json code block) containing one object per `msg_id`, with keys:
- `msg_id`: string
- `verdict`: "PICK" | "CHECK" | "EXCLUDE"
- `category`: short Japanese label (e.g. "地図", "国旗・紋章", "イラスト", "設定・資料", "兵器・乗り物", "引用・現実資料", "ネタ画像", "UIスクショ", "不明")
- `reason`: concise Japanese reason (<= 25 chars)

Do not skip any msg_id.
```

## 使い方

### 1. 雑談から作品を選ぶ（AIを使う）

```
python extract_contexts.py --input <JSONのフォルダ> --channel <チャンネルID>=<ラベル> --output contexts
```

`contexts/<ラベル>_part1.txt` などを、上の指示と一緒にAIに読ませます。答えのJSONの部分を `reviews/` に保存します（チャンクごとに複数のJSONファイルに分けて置いてかまいません。まとめて読み込まれます）。次に、答えをまとめ、画像を分けます。

```
python merge_reviews.py --contexts contexts --reviews reviews --output review.csv
python sort_additional_images.py --base <フォルダ> --review-csv review.csv --reviewed-channel <チャンネルID>
```

`<フォルダ>` は、下の「画像の取り方」で保存した場所です。結果は `判定した画像/` の `picked/<分類>/`、`check_needed/`、`excluded/` に入ります。判定していないチャンネルの画像は `チャンネル別/<チャンネル>/` に入り、全体の一覧は `index_all.csv` です。

### 2. 作品発表のチャンネルを整理する（AIは使わない）

```
python organize_works.py --base <フォルダ>
```

画像ごと書き出した `_media` フォルダには、作品のほかにアイコンや絵文字も、分かりにくい名前で混ざります。そこから添付ファイルだけを拾い、`works/<カテゴリ>/<チャンネル>/日時_投稿者_発言ID_元の名前` に写します。作品だけが投稿されるチャンネルなら、AIに選ばせる必要はありません。なお、`organize_works.py` は画像以外の添付ファイル（PDF・動画・音声など）も対象にします（ほかの3本は画像拡張子のみ対象です）。

### 3. どこに画像が多いかを調べる（AIは使わない）

```
python stats_by_group.py <JSONのフォルダ> [<フォルダ> ...]
```

取得済みのログだけで、チャンネルごとの枚数と大きさを数えます。どのチャンネルの画像を取り、AIに選ばせるかを決めるときに、最初に使います。

`_common.py` は共通の部品です。単独では使いません。

## 画像の取り方

トークンは環境変数 `DISCORD_TOKEN` に入れ、コマンドや文書に直接書かないでください。

```
DiscordChatExporter.Cli export -c <チャンネルID> -f Json --media --reuse-media --media-dir "<フォルダ>/_media" -o "<フォルダ>/json/"
```

画像の付いた発言だけでよければ `--filter "has:image"` を、フォーラムやスレッドも含めるなら `--include-threads All` を足します。WindowsのPowerShellでは `-o` の末尾を `\` にすると引用符の解釈で失敗するため、上のように末尾は `/` にしてください。

## 注意

- AIは画像を見ていません。判定は会話からの推測なので、`picked` と `excluded` にも間違いはあります。大事な使い方をする前に、目で確かめてください。
- 元のJSONと画像は変えません。写すだけなので、画像の分だけ空き容量が要ります。
- 前回の出力があると止まります。消して作り直すときだけ `--rebuild` を付けてください。手で動かしたり直したりしたファイルも消えます。
- 会話をAIに渡すと、そのAIのサービスに発言の内容が送られます。非公開のチャンネルでは気を付けてください。
- 出力には、投稿者の名前と発言の一部が入ります。公開する前に中身を確かめてください。
