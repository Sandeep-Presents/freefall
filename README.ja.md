<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-logo-light.png">
    <img src="assets/freefall-logo-light.png" alt="Freefall" width="320">
  </picture>
</h1>

<p align="center">
  <a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <strong>日本語</strong> · <a href="README.ko.md">한국어</a>
</p>

<p align="center">
  <a href="https://github.com/walidboulanouar/freefall/actions/workflows/ci.yml"><img src="https://github.com/walidboulanouar/freefall/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT ライセンス"></a>
  <img src="https://img.shields.io/badge/macOS-14%2B-black?logo=apple" alt="macOS 14 以降">
</p>

<p align="center"><b>OpenAI Skydive に代わる定番のオープンソース。話しかけるだけでクリック。</b></p>

<p align="center">
  <img src="assets/freefall-hook-talk-small.gif" alt="やりたいことを伝えると、Freefall のアシスタントが画面上の目的の場所に移動して操作します。" width="420">
</p>

Freefall は音声と画面を使う macOS 向けエージェントです。OpenAI、Anthropic、Google Gemini、OpenRouter のほか、手元のマシンで動くモデルも選べます。画面と音声をストリーミングで受け取り、話し終わる前に操作を始めます。素早い判断は軽快な判定モデルに任せ、大規模モデルは計画に専念します。

<a name="install"></a>

## インストール

macOS 14 以降に対応しています。Windows と Linux はプレビュー版です。[リリースページ](https://github.com/walidboulanouar/freefall/releases)から Windows 用 MSI（未署名）と Linux 用 AppImage を入手できます。

<p>
  <a href="https://github.com/walidboulanouar/freefall/releases/latest/download/Freefall-macOS.dmg"><img src="https://img.shields.io/badge/Download-Freefall%20for%20macOS-black?style=for-the-badge&logo=apple" alt="macOS 版 Freefall をダウンロード（DMG）"></a>
</p>

ターミナルで次の 1 行を実行します。インストール前に SHA-256 を検証します。sudo は不要です。

```bash
curl -fsSL https://walidboulanouar.github.io/freefall/install.sh | sh
```

Homebrew 版はまだ公開されていません。上記のコマンドか DMG を使ってください。

ソースからのビルドには Command Line Tools（`xcode-select --install` でインストール、Xcode は不要）と Python 3.11 以降または [uv](https://docs.astral.sh/uv/) が必要です。

```bash
git clone https://github.com/walidboulanouar/freefall && cd freefall
make app                      # .venv 内の Python バックエンドと Freefall.app をまとめてビルド
open app/build/Freefall.app
```

**DMG から初めて起動する場合。** Freefall はまだ Apple Developer ID で署名されていないため、macOS が初回起動をブロックします。

1. Freefall を「アプリケーション」にドラッグし、一度開きます。macOS による確認ができない旨のメッセージが表示されます。
2. 「システム設定」>「プライバシーとセキュリティ」で**このまま開く**をクリックします。macOS 14 では右クリックして**開く**を選ぶこともできます。

この操作は一度だけです。上記のインストールコマンドでは、配布元の `SHA256SUMS` でファイルを検証してから Freefall.app の隔離属性を解除するため、この手順は不要です。

アプリがバックエンド（brain）を起動します。初期設定では 3 つの権限を許可し、モデルを選んでキーを貼り付けます。キーはログインキーチェーンに保存されます。送信内容と送信先の説明（[コンピュータから送信されるデータ](#what-leaves-your-computer)）に続き、**ドライラン**が始まります。実際の画面を見て手順と操作位置を示しますが、クリックはしません。キーがない場合は **Demo** を選ぶと、台本どおりに動くモデルをオフラインで試せます。

コマンドラインでも `freefall run --provider fake:demo --decider local --text hi` で同じデモを試せます。既定のクリック位置が画像の外なら中央を使います。

アプリを使わずターミナルだけで試す

```bash
make demo                     # キー不要のデモをドライラン
make doctor                   # 不足しているものと対処法を表示
```

`freefall doctor --ping` で接続を確認できます。キーを設定済みの対応サービスごとに短いテキストを送るため、料金が発生する場合があります。設定と一致するテキストサービスには指定したモデルを、ほかには既定モデルを使います。特定のモデルだけを試すには `freefall doctor --ping --ping-spec gemini:YOUR_MODEL_ID` を実行します。20 トークン以内にテキストが返らない場合はアクセス可否を判定できず、失敗と表示されます。

<a name="how-it-works"></a>

## 仕組み

<p align="center">
  <img src="assets/freefall-feature-how-it-works.png" alt="画面と音声から計画モデルが 1 行ずつ命令を作り、判定モデルが素早く判断します。安全確認後に Mac で実行し、新しい画像を返します。Esc を 2 回押すと停止、マウスやキーの操作で一時停止します。">
</p>

```mermaid
flowchart LR
    S["画面ストリーム<br/>変更時のみ、時刻付き"] --> P
    V["音声<br/>途中の文字起こし"] --> D
    D{"判定モデル<br/>呼びかけ？完了？危険？"} --> P
    P["計画モデル<br/>1 行に 1 命令"] -->|"1 行ごとに送信"|" G
    D --> G
    G[安全チェック<br/>規則、リスク、確認] --> E[実行部<br/>マウスとキーボード]
    E --> M[手元の Mac]
    M -->"|"新しいフレーム"|" S
    U[ユーザー操作<br/>Esc を 2 回、マウス、キー] -.->"|"停止または一時停止"| E
```

<a name="features"></a>

## 主な機能

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-readme-hero-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-readme-hero-light.png">
    <img src="assets/freefall-readme-hero-light.png" alt="「連絡先で Jev を探して」と言うと、Freefall のカーソルが Mac の連絡先アプリの検索欄に移動します。">
  </picture>
</p>

- **macOS ネイティブアプリ。** メニューバーから使えます。既定では ⌃Space を押しながら話すと、アシスタントが操作位置を示します。ドライラン、バックグラウンド（ポインタを動かさず別アプリを操作）、ドライブ、ガイド（説明、指示、描画のみ）の 4 モードがあります。[macOS アプリ](#the-macos-app)を参照してください。
- **読み上げは既定でオフ。** 回答は画面に表示されます。Settings > Voice の Speak replies を有効にすると、届いた回答を Mac 上で即座に読み上げます。キーも通信も不要です。OpenAI の音声も選べます。話すときのキー（既定は ⌃Space）か Esc で即時停止します。
- **モデルを自由に選択。** `vendor:model` で OpenAI、Anthropic、Gemini、OpenRouter、Ollama、LM Studio、vLLM、OpenAI 互換サーバーを計画に使えます。ログイン済みの Codex CLI 経由なら API キーなしで ChatGPT の契約を使えます。各アダプターは軽量な HTTP クライアントで、ベンダーの SDK は不要です。
- **画面を継続取得。** ScreenCaptureKit で変化したフレームだけを縮小し、時刻を付けて送ります。Retina と複数画面に対応し、`--exclude-app <bundle id>` でアプリを除外できます。
- **音声入力。** マイクまたは WAV ファイルに対応。発話中から文字起こしを確認し、依頼内容がそろうと動き始めます。
- **音声は Mac の中だけで処理。** `--stt whisper-local`（Settings > Voice > Voice stays on this Mac）は 127.0.0.1 の Whisper で文字起こしし、ほかのホスト、リダイレクト、プロキシを使いません。[Mac 内での音声認識](#voice-that-stays-on-your-mac)を参照してください。
- **母語で話せます。** `--stt-language es`（fr、de、pt-BR、ar、hi、zh、ja、ko、ru なども可）は音声認識と計画モデルに言語を伝えます。命令は英語のままです。
- **モデル不要の即時コマンド。** 「Scroll down」「next tab」「zoom in」「press cmd+t」「click」「type hello」「open Safari」や、スクロール後の「again」「a little more」はキー不要で約 1 ミリ秒で処理します。安全チェックとモードは通常と同じです。他の依頼はモデルに送ります。[コマンドの書式](#command-grammar)を参照してください。
- **生成しながら実行。** 計画モデルが `click`、`type`、`press`、`drag`、`scroll` などを 1 行ずつ書き、行が完成した時点で実行します。
- **高速な判定。** 呼びかけ、完了、リスク、計画の有効性など、答えの型が決まった質問は判定用バックエンドが処理します。OpenAI Decisions、各社の構造化出力、TypeSafe、オフラインの経験則を選べます。
- **リアルタイム・コンピュータ操作モデル。** OpenAI Realtime、Gemini Live、Gemini Computer Use に対応します。
- **Live モード（プレビュー）。** 音声と画面をつないだまま、1 つのリアルタイムモデルが話を聞き、画面を見ながらツールで操作します。[Live モード](#live-mode-preview)を参照してください。
- **6 区間の計測。** 観測、転送、推論、命令送出、アプリ応答、フィードバックの時間を操作ごとにローカルの JSONL に記録します。`freefall replay` で一覧を表示し、`freefall bench` で画面取得とサービスの遅延を測れます。
- **MCP サーバー。** `freefall mcp` を使うと Claude Code、Codex、Cursor などが画面を確認し、タスクを開始し、同じ安全チェックを通して命令を送れます。[他のエージェントから使う](#use-it-from-other-agents-mcp)を参照してください。
- **バックエンド。** `freefall serve` で計画、判定、安全チェック、タスク一覧をローカル WebSocket 経由で提供します。macOS アプリが映像と音声を送ります。
- **作業を妨げません。** 既定はバックグラウンドで、送信、削除、支払い、パスワード入力の前だけ確認します。Esc を 2 回押すとすべて停止します。CLI は `--live` を指定しない限りドライランです。[安全機能](#safety)を参照してください。

<a name="command-line"></a>

## コマンドライン

`make app`（アプリが不要なら `make brain-only`）で `freefall` コマンドが `.venv` に入ります。手動インストールの手順は次のとおりです。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"            # マイクを使うには ,voice を追加して ".[dev,voice]" に変更
```

使用するターミナルに画面収録、アクセシビリティ、入力監視を許可します。`doctor` は権限、認識した API キーの名前（値は非表示）、選択モデル、ターミナルとアプリでのキーの利用可否、応答したモデルを表示し、対処法とシステム設定の該当ページを示します。

```bash
freefall doctor
```

実際の画面でドライランします。命令と対応する OS イベントを表示し、入力は送りません。

```bash
export OPENROUTER_API_KEY=...       # 判定モデルには OPENAI_API_KEY も必要
freefall run --dry-run --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

ドライランの結果を確認したら実行に移ります。最初に確認が求められます。1 秒以内に **Esc を 2 回**押すと全停止、マウスやキーの操作で一時停止します。

```bash
freefall run --live --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

音声で入力する場合

```bash
freefall run --voice --provider gemini:gemini-3.1-flash-lite           # マイク
freefall run --voice-file hello.wav --provider gemini:gemini-3.1-flash-lite
freefall run --voice-file hola.wav --stt whisper-local --stt-language es   # Mac 内で音声認識（下記）
freefall replay runs/                                                  # 直前の実行の計測表
```

<a name="voice-that-stays-on-your-mac"></a>

### Mac 内での音声認識

`--stt whisper-local`（Settings > Voice > Voice stays on this Mac）では Mac 上の Whisper サーバーで文字起こしします。送信先は IP で直接指定したループバック（127.0.0.1 または ::1）に限り、リダイレクトやプロキシは使わず、キーも送りません。マイク音声をモデルに送る Live モードとは併用できません。依頼文は選んだモデルに送ります。モデルは付属しないため、最初にサーバーをインストールします。whisper.cpp v1.9.5（コミット `d1be6fde11ac6e0407606b4e42fe72d34add8037`）で確認済みです。

```bash
git clone --depth 1 --branch v1.9.5 https://github.com/ggml-org/whisper.cpp
cmake -S whisper.cpp -B whisper.cpp/build -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_SERVER=ON -DWHISPER_SDL2=OFF -DWHISPER_CURL=OFF
cmake --build whisper.cpp/build -j 8 --target whisper-server
curl -L --fail -o whisper.cpp/models/ggml-base.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.bin
shasum -a 256 whisper.cpp/models/ggml-base.bin   # 60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe
whisper.cpp/build/bin/whisper-server --host 127.0.0.1 --port 8178 \
  --inference-path /v1/audio/transcriptions -l auto -m whisper.cpp/models/ggml-base.bin
freefall doctor --stt whisper-local --stt-language es   # ローカルサーバーの応答を確認
```

英語以外では多言語モデル（`.en` 以外）を使い、`-l auto` を指定します。サーバーの既定値は英語です。ポート変更には `FREEFALL_WHISPER_LOCAL_BASE_URL=http://127.0.0.1:PORT/v1` を使います。`--stt-language` には ISO 639-1 の言語コード（`es`、`fr`、`de`、`pt-BR`、`ar`、`hi`、`zh`、`ja`、`ko`、`ru` など）を指定できます。

アプリ別メモは、そのアプリが操作対象か最前面のときだけ送る指示です。確認を無効にはできません。最大 10 アプリ、各 5 件まで `~/.freefall/app-notes.json` に保存します。Settings > Privacy > Notes for one app に実行中のアプリが Mac の表示名で並びます（フランス語環境では Mail は Courrier）。設定に `app_notes = false` を指定すると送信しません。

```bash
freefall notes add Mail "Sign emails with 'Best, Sam'"
freefall notes                                                         # メモの一覧
freefall notes remove Mail                                             # または freefall notes clear
```

<a name="live-mode-preview"></a>

## Live モード（プレビュー）

Live モードは 1 つのリアルタイムマルチモーダルモデルに常時接続します。音声を聞き続け、変化した画面を確認し（発話中は約 1 フレーム毎秒、待機中はそれ以下）、発話中からツールを呼び出します。`--live` フラグはドライランを解除するだけの別機能です。

- **ツール。** `act` は命令を実行します。`find` は対象アプリのアクセシビリティツリーから説明に合う要素を探し、見つからなければ位置特定モデルを使います。`check` は判定モデルに完了を確認し、`say` は吹き出しに文字を表示し、`task` は長い複数手順の作業を通常の計画モデルに渡します。
- **共通の安全チェック。** 送信、削除、支払い、認証情報入力時の確認、ドライラン、バックグラウンド、ドライブ、Esc 2 回での停止が同様に適用されます。座標の直接指定は `find` が返した対象の近くに限ります。
- **プライバシー。** Live 中は音声と全画面をモデルに送ります。プライベートモードでは、キャプチャとアクセシビリティ照会を選んだアプリに限定し、ウインドウ外を隠します。どちらもパスワード欄の値は読みません。
- **プロバイダー。** `live_provider` は `freefall.toml` で設定し、`gemini-live:<model>`（既定）または `openai-realtime:<model>` を指定します。`qwen:<model>`（Qwen Omni リアルタイム）は未検証の実験機能で CLI 専用です。`fake:fixture` はオフラインテスト用です。

ポップオーバーの **Live**、または画面なしなら `app/build/freefall-client connect --target-app FixtureApp --mode background --live` で開始します。`freefall bench live` は `FixtureApp` 上で Live と通常の計画ループを比較し、試行数、成功率、遅延の中央値と p95 を報告します。最初の操作は画面取得からモデル応答、入力送出、結果受信までの 3 区間も計測します。`--clients headless,overlay` を加えるとアシスタントのオーバーレイでも同じ依頼を試せます。失敗を含む全結果を `results.json` に保存します。

Live はプレビュー段階です。実モデルでの測定は継続中で、OpenAI Realtime バックエンドはまだ実際の API で試していません。

<a name="the-macos-app"></a>

## macOS アプリ

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-app-popover-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-app-popover-light.png">
    <img src="assets/freefall-app-popover-light.png" alt="メニューバーの入力欄、Control-Space のヒント、モード切替、Jev の検索の進捗。検索ボタンを押すまで 3 秒で、停止ボタンもあります。" width="360">
  </picture>
  <img src="assets/freefall-app-onboarding-light.png" alt="全 6 段階の初期設定の 4 番目。プロバイダーとモデルの選択、キーのキーチェーンへの保存、Demo への切替ができます。" width="440">
</p>

Mac 版は `app/` にある Swift 製メニューバーアプリです。macOS 14 以降で画面と音声を Freefall バックエンドに送り、受け取った命令を実行します。Command Line Tools だけでビルドでき、Xcode は不要です。

```bash
make app                             # .venv のバックエンドと app/build/Freefall.app をアドホック署名でビルド
make app-debug                       # 同じ構成を短時間でデバッグビルド
```

アドホック署名はビルドごとに変わります。macOS は画面収録、アクセシビリティ、入力監視、マイクの許可を署名に結び付けるため、再ビルドするとシステム設定に旧版の許可が残っていても使えません。頻繁にビルドするなら `make app-stable` を使います。初回に専用キーチェーンで自己署名用の識別情報を作成し（`app/scripts/local-identity.sh`）、以降も同じ署名を使って許可を維持します。識別情報は Mac 内だけにあり、Developer ID ではありません。アドホック版から `make app-stable` に切り替える際は再度許可が必要です。

バックエンドの URL（既定は `ws://127.0.0.1:8765/v1/session`）に応答がなければ、このディレクトリの `.venv` または `uv run` から選択したモデルで起動し、アプリ終了時に停止します。初期設定や Settings で貼り付けたキーはログインキーチェーンに保存し、起動したプロセスだけに環境変数で渡します。受け渡しにネットワークは使わず、ファイルやログにも残しません。キー保存時やモデル変更時には再起動して即時反映します。不足があればポップオーバーにコマンドが表示されます。ログは `~/Library/Logs/Freefall/brain.log` です。

別ポート、リモート環境、独自の環境変数などで自分で管理するには、先に起動してアプリから接続するか、Settings の Start the brain automatically をオフにします。自分で起動したサービスにはアプリのキーが渡らないため、`freefall serve` の前にエクスポートしてください。

```bash
freefall serve --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

どのアプリでも **⌃Space（Control＋スペース）を押しながら話し**、話し終えたら放します。複数のキーボード配列がある Mac では ⌃Space が入力ソース切替に使われるため、既定は ⌃⇧Space（Control＋Shift＋スペース）です。ポップオーバーから文字でも入力できます。ショートカットは初期設定の最終画面、入力欄の下、Settings > Shortcuts に表示されます。キーがなくても初期設定のドライランで「scroll down」などを試せます。

短い発話が別の言語として認識される場合は、ISO 639-1 言語コード（フランス語は `fr`、中国語は `zh` など）をバックエンドの `~/.config/freefall/config.toml` のトップレベルに追加します。

```toml
stt_language = "fr"
```

バックエンドを再起動します（自動起動ならアプリを開き直します）。手動起動では `FREEFALL_STT_LANGUAGE=fr` も使えます。言語コードは音声認識（OpenAI、Groq、互換サーバー、whisper-local、Gemini）と計画モデルに伝わります。Live では言語を自動判別します。未設定または空欄なら自動判別のままです。

端末上の Canary は英語（`en`）、フランス語（`fr`）、ドイツ語（`de`）、スペイン語（`es`）にこの設定を使います。`auto` や他の言語なら通常の優先設定に従います。端末上の Parakeet と Whisper は引き続き自動判別します。

**権限。** 初期設定で各項目を案内し、該当するシステム設定を開きます。

| 権限 | 用途 |
|---|---|
| 画面収録 | モデルに画面を提供 |
| アクセシビリティ | ボタン操作、欄へのフォーカス、文字挿入、入力送出、ユーザーのマウス・キー操作の検出 |
| マイク | 発話キー（既定は ⌃Space）を押している間のみ使用 |
| 入力監視 | 許可なしで macOS が読み取り専用の入力監視を拒む場合のみ |

画面取得を開始できないときはオーバーレイに理由が出ます。「システム設定」>「プライバシーとセキュリティ」で Freefall の画面収録を確認してください。権限は次回起動時に有効になるのでアプリを開き直します。プライベートモードではアプリを選び、現在のデスクトップにウインドウを表示したまま再接続します。全画面共有に自動で切り替わることはありません。

**4 つのモード。** ポップオーバーで選びます。

<p align="center">
  <img src="assets/freefall-feature-modes.png" alt="ドライランは計画の表示のみ、バックグラウンドはポインタを動かさず対象アプリを操作、ドライブは実際のマウスとキーボードを使用します。マウス移動で操作を取り戻し、Esc 2 回で停止します。">
</p>

| モード | 動作 | ポインタ | マウスやキーを操作したとき |
|---|---|---|---|
| ドライラン（Dry-run） | 入力を計画し対象位置にアシスタントを表示。入力は送らない | 変化なし | 現在の命令を停止 |
| バックグラウンド（Background、既定） | アクセシビリティで押下、フォーカス、文字挿入を行い、使えなければ対象アプリだけに入力を送る。他のアプリを前面に保てる | 移動しない | 影響なし。他のアプリで作業を続けられる |
| ドライブ（Drive） | 実際のマウスとキーボードを使用。Settings の Allow Drive mode で許可が必要 | 移動する | ユーザーに操作を戻し、命令を停止してキーとボタンを放す |
| ガイド（Guide） | 操作方法を音声で答え、対象をラベル、丸、強調表示、矢印で案内。クリックや文字入力など実際の操作はすべて拒否 | 移動しない | 影響なし。説明に沿って操作できる |

ドライブとドライランでは計画中でもマウス移動や入力で依頼が中断されることがあります。承認を求められたら通常どおり確認画面を操作してください。

全モードで 1 秒以内に **Esc を 2 回**押すとすべて停止します。確認が必要な操作には Cancel（取消）と Now（今すぐ実行）付きのカウントダウンが表示されます。

<p align="center">
  <img src="assets/freefall-app-confirm-light.png" alt="Directory の上に 30 秒後に検索を押す確認が出て、アシスタントがボタン上で待機します。取消または即時実行を選べます。" width="600">
</p>

アシスタントの表示で Freefall の状態がわかります。

<p align="center">
  <img src="assets/freefall-app-states-dark.png" alt="7 つの状態。待機中はカーソルを追い、聞き取り中は声に合わせて輪が動き、思考中は輝き、作業中は軌跡を残します。一時停止は琥珀色、エラー時は一度震えて理由を表示し、完了時は着地して結果を確認します。">
</p>

バックグラウンドでは Cmd+A で欄内の全文が選択されたことを確認してから置換します。

付属の小さなテストアプリ `FixtureApp` でバックグラウンドを通しで検証しました。検索欄に入力して Search を押し、アクセシビリティで「Results for Jev」を読み取りました。最前面のアプリは変わりませんでした。

スクリプトや CI には同じ仕組みのヘッドレスクライアントがあります。

```bash
app/build/freefall-client doctor           # 権限、ディスプレイ、キーボード配列
app/build/freefall-client connect --brain ws://127.0.0.1:8765 --mode background --target-app FixtureApp
```

Swift のテストはオフラインで、画面取得、マイク、入力送出は使いません。`.venv` があれば、1 件だけそこからローカルの空きポートでバックエンドを起動します。

```bash
cd app && ./scripts/test.sh                # Command Line Tools のみなら `swift test` の代わりにこのスクリプトを使用
```

<a name="use-it-from-other-agents-mcp"></a>

## 他のエージェントから使う（MCP）

`freefall mcp` は標準入出力で MCP を提供します。HTTP では `FREEFALL_MCP_TOKEN` に `openssl rand -hex 32` で生成したランダムな秘密値を設定し、`freefall mcp --http 127.0.0.1:8766` を起動します。各リクエストに `Authorization: Bearer <token>` を付けて `http://127.0.0.1:8766/mcp` に送ります。プロバイダーのキーは起動環境に設定します。クライアントが `freefall` を見つけられないときは `command -v freefall` の出力する絶対パスを使います。

Claude Code

```bash
claude mcp add freefall -- freefall mcp
```

Codex（`~/.codex/config.toml`）

```toml
[mcp_servers.freefall]
command = "freefall"
args = ["mcp"]
```

Cursor（`.cursor/mcp.json`）

```json
{ "mcpServers": { "freefall": { "command": "freefall", "args": ["mcp"] } } }
```

ツール

| ツール | 機能 |
|---|---|
| `freefall_observe` | 最新の画面、ラベル、モード、タスク |
| `freefall_run_task` | タスクを開始し ID を返す（`text`、`mode`、任意で `provider` と `decider`） |
| `freefall_task_status`, `freefall_tasks` | 個別のタスクを追跡、または一覧表示 |
| `freefall_act` | 命令を検証し、安全チェックを経て送信 |
| `freefall_decide` | 現在の画面について回答の型を指定して判定モデルに質問 |
| `freefall_point` | マウス操作を 1 つ（`Click the "Apply" button`）オプションのポインタ機能に渡す |
| `freefall_stop` | 計画を停止し待機中の命令を取消 |
| `freefall_set_mode` | 待機中に `dry-run`、`background`、`drive`、`guide` を切り替え |

`freefall serve` を起動してアプリを接続すると、MCP サーバーは同じバックエンドからアプリを操作します。アプリ未接続時は自ら画面を取得し、ドライランだけを行います。

<a name="use-any-model"></a>

## モデルの選択

| プロバイダー指定 | 用途 |
|---|---|
| `openai:<model>` | OpenAI Responses API のストリーミング |
| `openai-realtime:<model>` | WebSocket 経由の OpenAI Realtime |
| `anthropic:<model>` | Anthropic Messages API のストリーミング |
| `gemini:<model>` | Google Gemini のストリーミング |
| `gemini-live:<model>` | Gemini Live API（音声と画像を入力） |
| `gemini-computer-use:<model>` | Gemini Computer Use の操作を命令に変換 |
| `openrouter:<model id>` | OpenRouter 上の任意のモデル（例 `openrouter:anthropic/claude-haiku-5.5`） |
| `deepseek:<model>` | DeepSeek Chat Completions。思考モードをオフにしてストリーミング。例 `deepseek:deepseek-flash`（`deepseek-v4-pro` は画像非対応） |
| `ollama:<model>`, `lmstudio:<model>`, `vllm:<model>`, `openai-compatible:<model>` | ローカルまたはセルフホストのサーバー |
| `chatgpt:` または `chatgpt:<model>` | インストールしてログイン済みの Codex CLI（`codex login`）で ChatGPT の契約を利用。API キー不要。読み取り専用の一時セッションで命令行を返すツール 1 つだけを許可し、シェル、アプリ、ウェブ検索、MCP サーバーは無効。Settings > Models > Use my ChatGPT plan で選択。 |

判定モデル（`--decider`）は `openai:gpt-6-luna`（OpenAI Decisions API）、`structured:<provider string>`（上記プロバイダーの JSON 回答）、`jev`（TypeSafe）、`jev:openrouter:typesafe/jev-1.14`（OpenRouter Decisions API 経由の Jev、計画モデルと同じ OpenRouter キー）、`nemotron`（自前の vLLM または SGLang で NVIDIA Nemotron 3.5 Decision 8B を実行。キー不要、テキストのみで画像送信なし）から選べます。Nemotron でもオフラインの安全チェックは常に行い、空や形式不正の回答なら実行前に確認します。Live の `check` と MCP の `decide` は使えません。接続先は `FREEFALL_NEMOTRON_BASE_URL` で指定し、既定は `http://127.0.0.1:8000/v1` です。`local` はオフラインの経験則で、キー未設定時に使います。

`run --voice` では文字起こしの失敗や呼びかけの判定不能でも聞き取りを続けます。最初の依頼を待つ間、各エラーを 1 回だけ報告し、`--stt` または `--decider` を案内します。

`run --voice-file` では判定モデルが Freefall への呼びかけかを判断し、応答がなければその発話を飛ばします。ファイル終了までに依頼を受理できなければ、文字起こしか判定の失敗は終了コード 3、無音または背景の会話のみなら 1 です。

プッシュトゥトークの音声認識（`--stt`）は既定で `openai:gpt-4o-mini-transcribe` です。`deepseek:asr`、`gemini:<model>`、または下表のキー不要な端末内モデルも使えます。DeepSeek を選択し OpenAI キーがない場合、`freefall serve` とアプリは自動で `deepseek:asr` を使います。

| モデル | ダウンロード容量 | 備考 |
|---|---|---|
| `parakeet:v3` | 670 MB | 推奨。欧州の 25 言語に対応 |
| `canary:180m-flash` | 580 MB | 英語、フランス語、ドイツ語、スペイン語。`stt_language` またはシステム設定で選択 |
| `whisper:small` | 250 MB | 99 言語。単語だけの認識はやや苦手 |
| `whisper:turbo` | 1.1 GB | 99 言語。Intel Mac では低速 |

Settings > Voice でモデルをダウンロードして選びます。CLI では `freefall speech-model install parakeet:v3` の後に `freefall serve --stt parakeet:v3` を実行します。Freefall.dmg には音声エンジン（ONNX Runtime、約 121 MB）が含まれます。ソース版は Python 3.12 または 3.13 で `make app` か `pip install -e '.[local-stt]'` を使うと追加されます。その後 Python パッケージの追加はなく、Settings > Voice ではモデルだけを取得します。利用中は音声が Mac 内にとどまり Live はオフです。Hugging Face の固定リビジョンを SHA-256 で検証し、Handy が取得済みなら再利用します。以降の文字起こしはオフラインです。Parakeet と Canary は NVIDIA（CC BY 4.0）、Whisper は OpenAI、ONNX ファイルは istupakov と onnx-community の提供です。

削除には `freefall speech-model remove <model>` を使います。例は `freefall speech-model remove parakeet:v3` です。Windows でファイルが使用中と表示されたら、そのモデルを使うプログラムを閉じて再試行します。フォルダーがなくなると `missing` と表示されます。

キーは呼び出し時に環境変数（`OPENAI_API_KEY`、`ANTHROPIC_API_KEY`、`GEMINI_API_KEY`、`OPENROUTER_API_KEY`、`DEEPSEEK_API_KEY` など）から読み、ディスクには書きません。`--key-env anthropic=MY_CLAUDE_KEY` で別の変数名を指定できます。`.env.example` を参照してください。

**オプションのポインタ機能。** `FREEFALL_POINTER=dexter` を設定し、`FREEFALL_DEXTER_URL=ws://host:port/ws` で稼働中の Dexter-1 を指定します。計画モデルが `point "Click the \"Apply\" button"` と書くと小型モデルが対象を特定します。クリック、スクロール、ドラッグには共通の安全チェックとモードが適用されます。見えるのは対象アプリだけです。M1 Pro（MLX）では 1 手約 0.95 秒、4090 クラスの GPU では約 0.13 秒が設計目標です。`freefall doctor` で接続を確認します。指示文とアプリ画像を送るため、リモートでは `wss://` または SSH トンネルを使い、`DEXTER_SERVER_KEY`（サーバー側）と `FREEFALL_DEXTER_KEY`（Freefall 側）を設定します。他ホストへの `ws://` は `FREEFALL_DEXTER_ALLOW_CLEARTEXT=1` を設定しない限り拒否されます。

<a name="why-it-feels-fast"></a>

## 応答が速い理由

- **画面を継続取得。** 画面が変わるたびにフレームが届くため、計画モデルは次の撮影を待たずに最新の状態を確認できます。
- **1 行ずつ命令を送信。** モデルが 2 行目を書いている間に最初のクリックを実行します。
- **専用モデルで高速判定。** 二択や単一選択の質問を判定モデルに任せます。同じ画像で OpenAI Decisions API は型指定の判定 5 件に 736 ミリ秒、Responses API は最初のテキストまで 2,619 ミリ秒でした。単発の測定で、ベンチマークではありません。
- **生成と並行してリスクを確認。** 回答の完成を待たず、命令を 1 行受け取るたびに評価します。

発話終了からフィードバック、最初の操作、最初の回答までの時間は [BENCHMARKS.md](BENCHMARKS.md) にあります。`make bench-speed` でモデルや通信なしに測定でき、ページはコミット済みの生データから生成されます。

<a name="freefall-compared"></a>

## Freefall と他製品の比較

<p align="center">
  <img src="assets/freefall-feature-compare.png" alt="下表の 3 製品についてソース公開、モデル、OS、価格を比較。Freefall は MIT で任意のモデルを使え、macOS ではモデル利用料のみです。">
</p>

| 項目 | Freefall | OpenAI Skydive | HeyClicky |
|---|---|---|---|
| オープンソース | はい、MIT | いいえ | いいえ（旧版の MIT スナップショットあり） |
| モデル | OpenAI、Anthropic、Gemini、OpenRouter、ローカルなど任意 | OpenAI のみ | 提供元が選択 |
| 対応 OS | macOS、Windows と Linux はプレビュー | macOS | macOS と Windows |
| 料金 | 無料、モデル利用料のみ負担 | ChatGPT Pro、月額 100 米ドルから | 無料枠、20 米ドルと 100 米ドルのプラン |

他製品の情報は 2026 年 12 月時点です。

<a name="command-grammar"></a>

## コマンドの書式

```
move X Y            click X Y [left|right|middle] [xN]     double X Y
drag X1 Y1 X2 Y2    scroll X Y DX DY                        type "text"
press KEY[+KEY]     hold KEY | release KEY                  wait MS
hold mouse [left|right|middle] | release mouse
inspect X Y W H     say "short spoken reply"                done "summary"
task add "..." | task activate ID | task done ID | note "..."
point "Click the \"Apply\" button"   (ポインタ機能の設定時のみ)
press #N            type #N "text"      focus #N             (番号 N のアクセシビリティ要素)
open "Safari"       open "Downloads"                        (アプリやフォルダーを開く)
open "https://example.com"   open "mailto:hello@example.com"  (Mac アプリでウェブページを開くかメールの下書きを作成)
point X Y ["label"] | point #N ["label"]                     (ガイドモードで場所だけを示し、操作しない)
circle X Y R        arrow X1 Y1 X2 Y2   highlight X Y W H    clear   (オーバーレイに描画)
```

**即時コマンド。** バックエンドは以下の依頼を先に照合し、モデルを呼ばずに上記の命令を同じ安全チェックとモードで処理します。

| 音声または文字で入力 | 動作 |
|---|---|
| scroll up / down [N], scroll down a bit | ポインタ位置（発話キー使用時）または画面中央で `scroll` |
| next tab, previous tab | `press control+tab`、`press control+shift+tab`（次のタブ、前のタブ） |
| zoom in, zoom out | `press cmd+=`、`press cmd+-`（拡大、縮小） |
| press cmd+t, press return | `press ...`（指定したキーの組み合わせや Return を押す） |
| click, double click, right click | 発話キー（既定は ⌃Space）を放したときのポインタ位置でクリック |
| type hello, type "see you at 5, ok" | `type "..."`（依頼のように読める文字列は引用符で囲む） |
| open Safari, open the Downloads folder | `open "..."`。バックグラウンドはフォーカスを奪わず、ドライブは前面に表示し、ドライランは名前だけを確認 |
| open example.com, open github.com/trending | Mac アプリはドメインに `https://` を補い、既定のブラウザで開きます。プライベートモードではそのブラウザの共有が必要です。 |
| open mailto:hello@example.com?subject=Hello%20there | 既定のメールアプリで下書きを作成。`subject` と `body` のみ対応。プライベートモードでは拒否されます。 |
| again, a little more | 15 秒以内なら直前と同じ量または半分の量をスクロール |

macOS の `open` には Mac の言語と異なるローカライズ名も使えます。ファイル名と実行中のアプリを先に調べ、標準のアプリケーションフォルダーの名前とバンドル ID を検索します。別アプリのファイル名、バンドル ID、Info.plist 名が翻訳名より優先されます。同順位で複数見つかれば開きません。正確なファイル名かバンドル ID を指定してください。プライベートモードの `open` はどの名前でも共有中のアプリしか開きません。

座標は画像のピクセル単位で、実行部が画面上のポイントに変換します。対象が 1 アプリなら、毎ターンそのアクセシビリティ要素が `#N` として並び、モデルは番号で操作できます。実行直前に要素を再確認し、変化があれば拒否します。

0～1000 の座標系ではガイドがペンとマーカーの各点を画像に合わせて変換し、枠、強調表示、楕円、消しゴムの範囲を画面内に収めます。線や矢印の両端が同じピクセルになると拒否します。

<a name="what-leaves-your-computer"></a>

## コンピュータから送信されるデータ

他の画面エージェントと同様、Freefall は動作中に画面を選択したモデルに送ります。最初のフレームを送る前に「実行中は画面、音声、使用中のアプリのテキストを選択したプロバイダーに送信します」と表示し、一度同意を求めます。接続中のメニューバーには、作業時は「画面 → OpenAI」、待機時は「依頼時に OpenAI と共有」、転送時は「OpenRouter（Google モデル）」のように送信先が表示されます。

| データ | 全画面（既定） | プライベートモード（1 アプリ） |
|---|---|---|
| 画面 | 使用中のディスプレイの全ウインドウ | 対象アプリのウインドウのみ、他は黒塗り |
| 音声 | 発話キー（既定は ⌃Space）を押している間、または Live 中は常時 | 同左 |
| アクセシビリティのテキスト | 操作中のアプリ。パスワード欄を除く | 対象アプリのみ。パスワード欄を除く |

| 送信先 | 内容 | 頻度 |
|---|---|---|
| 選択モデル（OpenRouter、OpenAI、Anthropic、Google、DeepSeek） | 最新画像、タスク、アクセシビリティのテキスト、使用中のアプリのメモ | 計画の各ターンに 1 回 |
| Live モデル（既定は Google、または OpenAI） | 音声と画面 | Live 中、発話時は毎秒約 1 フレーム |
| DeepSeek（選択中で OpenAI キー未保存、かつ端末内音声モデル未選択の場合） | 発話キー使用時の音声 | 発話キーを押すごと |
| OpenAI（キーを保存している場合） | 発話キーの音声（端末内音声モデル選択時を除く）、安全チェック用の操作と画像 | 発話キーを押すごと、クリックや文字入力のたび |

ローカルモデルならデータを Mac 内に保てます。全画面とプライベートモードは Settings > Privacy で切り替えます。

<a name="safety"></a>

## 安全機能

Freefall は作業を妨げずに操作を代行し、いつでも停止できます。

- **アプリは既定でバックグラウンド。** ポインタを動かさず操作します。ドライラン（計画のみ）とドライブ（実際のマウスとキーを使用、Settings で許可が必要）にワンクリックで切り替えられます。CLI は `--live` を指定して確認するまでドライランです。
- **取り消せない操作の前に確認。** メッセージやメールの送信、削除、購入、支払い、認証情報の入力前に確認します。それ以外は確認なしで実行します。Settings > Safety で確認をすべてオフにできます。
- **Esc を 2 回で全停止。** 1 秒以内に 2 回押すと押下中のキーを放します。検出できない環境では `--live` は起動しません。
- **ユーザー入力を優先。** CLI、ドライブ、ドライランではマウス移動や入力で停止します。バックグラウンドでは他のアプリで作業でき、Esc 2 回でも停止できます。ゲームパッドやヘッドポインタなどを使う場合は Settings > Safety > Pointer tolerance を Assistive にします。微小なずれを無視し、意図した移動、クリック、キー入力で操作を引き継げます。
- **パスワードを保護。** パスワード欄や保護された入力欄の値は読み取りも送信もしません。
- **テレメトリなし。** 計測ログは端末内の `runs/` に保存します。画像は選択したモデルの提供元だけに送ります。送信を避けたい場合はローカルモデルを使ってください。
- **MCP はローカル限定。** HTTP は `127.0.0.1` にバインドし、Bearer トークンが必要です。トークンがあれば同じバックエンドを利用し画面を見られるため、信頼できるクライアントだけに渡してください。

脆弱性は非公開で報告してください。[SECURITY.md](SECURITY.md) を参照してください。

<a name="faq"></a>

## よくある質問

**API キーは必要ですか？** 試すだけなら不要です。Demo はオフラインで動き、Ollama のローカルモデルにもキーは不要です。実用には OpenRouter キー 1 つでほとんどのモデルを利用でき、OpenAI、Anthropic、Gemini のキーも直接使えます。

**キーはどこに保存されますか？** アプリはログインキーチェーンに保存し、必要なキー（選択モデル、Live モデル、音声用の OpenAI）だけを自分で起動したバックエンドの環境変数として渡します。手動起動のバックエンドと CLI はユーザーの環境変数を読みます。ファイルやログにキーは書きません。サービスのエラーに含まれたキーは表示や記録の前に取り除きます。

**Mac の外に何が送られますか？** 実行中の全画面（プライベートモードでは 1 アプリのウインドウ）、発話キー（既定は ⌃Space）を押している間や Live 中の音声、使用中のアプリのテキストを選択した提供元に送ります。[コンピュータから送信されるデータ](#what-leaves-your-computer)を参照してください。テレメトリはありません。端末内で完結させるにはローカルモデルを選びます。

**マウスを操作されますか？** Settings で許可したドライブモードだけです。ドライランは入力を送らず、バックグラウンドはポインタを動かしません。どのモードも Esc 2 回で停止します。

**`network (cache write failed)` というメッセージが `freefall models` で表示されるのはなぜですか？** 一覧は最新ですが、オフライン用に保存できませんでした。`catalog` フォルダー（設定した `data_dir` の下）に書き込めることを確認し、`--refresh` で再試行します。

**Xcode は必要ですか？** いいえ。Command Line Tools だけでビルドとテストができます。

**バックエンドが見つからないと表示されます。** Freefall フォルダーで `make app` を実行して場所を記録し、Retry をクリックします。ほかに足りないものは `make doctor` で確認できます。

**Windows や Linux に対応していますか？** 現在はプレビュー版です。Freefall は macOS 14 以降に対応し、v0.2.0 から Windows（未署名 MSI）と Linux（X11、Wayland 用 AppImage）のプレビュー版を[リリースページ](https://github.com/walidboulanouar/freefall/releases)で配布しています。どちらも実機テストがさらに必要です。問題を見つけたらお知らせください。

<a name="roadmap"></a>

## ロードマップ

- 署名・公証済みアプリを配布し、ユーザーによるビルドを不要にする。
- MCP サーバーのツール追加とリモートバックエンド対応。
- モデル提供元と判定バックエンドの拡充。
- 各モデルの遅延ベンチマークを公開。

<a name="contributing"></a>

## コントリビューション

プルリクエストを歓迎します。テストはオフラインで、ネットワークも実際の入力も使いません。環境構築と利用者のマシンを守るためのルールは [CONTRIBUTING.md](CONTRIBUTING.md) をお読みください。

```bash
make test                     # Python、Swift の順にテスト。macOS の CI と同じ
```

<a name="license"></a>

## ライセンス

MIT ライセンスです。[LICENSE](LICENSE) を参照してください。

オプションのポインタ機能は Steelman Labs の [Dexter-1 0.8B](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B) に接続します。モデルと[サーバーコード](https://github.com/Steelman-Labs/dexter)は Apache 2.0 ライセンスです。どちらも同梱されないので、サーバーはご自身で起動してください。
