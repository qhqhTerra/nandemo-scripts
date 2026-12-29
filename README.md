# nandemo-scripts
自分用にAIで作ったスクリプト置き場。使いたい人は自由にどうぞ。動作の保証やサポートはありません。自分のAIエージェントに後で読んで理解してもらうために、使い道や使い方を書いてあります。ここに置いてあるものを使うなら、全て自己責任で使ってください。ここにあるものは全て、権利を主張できない範囲のツールであると認識しています。もしあえて出典を書きたかったらここに向けて書いてもよいです。

A place for scripts I made with AI for my own use. Anyone who wants to use them is welcome to. There is no warranty and no support. I have written down what each script is for and how to use it, so that my own AI agents can read and understand it later. If you use anything here, you do so entirely at your own risk. My understanding is that everything here is the kind of tool over which no rights can be claimed. If you would still like to credit a source, you are welcome to point to this repository.

## 主なツール / Main tools

2026-12-30時点。くわしい使い方は、それぞれのフォルダの `README.md` にあります。

As of 2026-12-30. See the `README.md` in each folder for details (in Japanese).

| フォルダ / Folder | 要約 / Summary |
| :--- | :--- |
| [`discord-fetch-since`](discord-fetch-since/) | Discordサーバーから、指定した日時より後に更新されたチャンネルとスレッドだけをJSONで取る。DiscordChatExporterとボットのトークンを使う。<br>Exports only the Discord channels and threads updated after a given time, as JSON. Uses DiscordChatExporter and a bot token. |
| [`discord-lossless-md`](discord-lossless-md/) | DiscordChatExporterのログを、発言を1件も落とさずに軽いMarkdownにする。元のログとの照合、分割、追加分の合流もできる。<br>Turns DiscordChatExporter logs into compact Markdown without dropping a single message. Can also check the result against the original, split large logs, and merge later exports. |
| [`discord-image-sort`](discord-image-sort/) | Discordのログから、画像や作品のファイルを数え、フォルダ別に写し、仕分ける。雑談の画像は、会話の流れをAIに読ませて選ぶ。<br>Counts, copies and sorts images and other attachments from Discord logs. For chat channels, an AI picks the original works by reading the surrounding conversation. |
