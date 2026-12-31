# nandemo-scripts
自分用にAIで作ったスクリプト置き場。使いたい人は自由にどうぞ。動作の保証やサポートはありません。自分のAIエージェントに後で読んで理解してもらうために、使い道や使い方を書いてあります。ここに置いてあるものを使うなら、全て自己責任で使ってください。ここにあるものは全て、権利を主張できない範囲のツールであると認識しています。もしあえて出典を書きたかったらここに向けて書いてもよいです。

A place for scripts I made with AI for my own use. Anyone who wants to use them is welcome to. There is no warranty and no support. I have written down what each script is for and how to use it, so that my own AI agents can read and understand it later. If you use anything here, you do so entirely at your own risk. My understanding is that everything here is the kind of tool over which no rights can be claimed. If you would still like to credit a source, you are welcome to point to this repository.

## 主なツール / Main tools

2026-12-31時点。くわしい使い方は、それぞれのフォルダの `README.md` にあります。

As of 2026-12-31. See the `README.md` in each folder for details (in Japanese).

- フォルダは目的ごとに1つです。名前は「対象-すること」の形です。続けて使うスクリプトは、同じフォルダに入れてあります。<br>There is one folder per purpose, named "subject-action". Scripts that are used one after another share a folder.
- フォルダの直下にあるものが本線（おすすめ）です。`variants/` があるときは、特定の事情のために作った枝が入っています。どんなときに枝を使うかは、`README.md` の最初に書いてあります。迷ったら本線を使ってください。<br>The scripts directly inside each folder are the main, recommended version. A `variants/` folder, where present, holds versions made for special situations; the `README.md` starts by saying when to use them. When in doubt, use the main version.

### Discord

| フォルダ / Folder | 要約 / Summary |
| :--- | :--- |
| [`discord-fetch-since`](discord-fetch-since/) | Discordサーバーから、指定した日時より後に更新されたチャンネルとスレッドだけをJSONで取る。DiscordChatExporterとボットのトークンを使う。<br>Exports only the Discord channels and threads updated after a given time, as JSON. Uses DiscordChatExporter and a bot token. |
| [`discord-lossless-md`](discord-lossless-md/) | DiscordChatExporterのログを、発言を1件も落とさずに軽いMarkdownにする。元のログとの照合、分割、追加分の合流もできる。なりきりbotの多いサーバー向けの枝もある。<br>Turns DiscordChatExporter logs into compact Markdown without dropping a single message. Can also check the result against the original, split large logs, and merge later exports. Includes a variant for servers with many roleplay-bot messages. |
| [`discord-image-sort`](discord-image-sort/) | 雑談に混ざった画像から、参加者のオリジナルの作品を、会話を読んだAIに選ばせる。前後の下ごしらえと仕分けをスクリプトで行う。画像を数える、フォルダ別に写す道具もある。<br>Has an AI pick out members' original works from the images in chat channels by reading the surrounding conversation. The scripts prepare the text for the AI and sort the images by its answers. Also includes tools that count images and copy them into folders. |

### Wiki

| フォルダ / Folder | 要約 / Summary |
| :--- | :--- |
| [`wiki-seesaa-to-md`](wiki-seesaa-to-md/) | Seesaa Wikiのページのソースを、飾りだけを外してMarkdownにする。<br>Turns Seesaa Wiki page source into Markdown, removing only the decoration. |
| [`wiki-pukiwiki-to-md`](wiki-pukiwiki-to-md/) | PukiWikiのバックアップを、ページ名と階層を元に戻して、まとめてMarkdownにする。<br>Converts a whole PukiWiki backup into Markdown, restoring page names and hierarchy. |

### 地図 / Maps

| フォルダ / Folder | 要約 / Summary |
| :--- | :--- |
| [`map-area-measure`](map-area-measure/) | 色で塗り分けた世界地図（正距円筒図法）の画像から、国や地域や大陸の面積を出す。国境線の太さによるずれの目安も出る。地図に書かれた番号や国名を、AIに読ませるための一覧の画像も作れる。<br>Measures the areas of countries, regions and continents from a flat-coloured world map image (equirectangular projection), with an estimate of the uncertainty caused by border lines. Can also make contact sheets of the labels on a map for an AI to read. |
