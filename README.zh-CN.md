<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-logo-light.png">
    <img src="assets/freefall-logo-light.png" alt="Freefall" width="320">
  </picture>
</h1>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a>
</p>

<p align="center">
  <a href="https://github.com/walidboulanouar/freefall/actions/workflows/ci.yml"><img src="https://github.com/walidboulanouar/freefall/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT 许可证"></a>
  <img src="https://img.shields.io/badge/macOS-14%2B-black?logo=apple" alt="macOS 14 或更高版本">
</p>

<p align="center"><b>OpenAI Skydive 的首选开源替代方案。说出需求，让它替你点击。</b></p>

<p align="center">
  <img src="assets/freefall-hook-talk-small.gif" alt="说出需求，Freefall 助手就会飞到屏幕上的相应位置执行操作。" width="420">
</p>

Freefall 是一款为 macOS 设计的语音和屏幕智能体，可搭配 OpenAI、Anthropic、Google Gemini、OpenRouter 或本机运行的模型。它实时接收屏幕和语音，在你说话时就能开始操作。需要快速判断的问题由专门的决策模型处理，大模型专注于规划。

<a name="install"></a>

## 安装

需要 macOS 14 或更高版本。Windows 和 Linux 目前为预览版，可在[发布页](https://github.com/walidboulanouar/freefall/releases)下载 Windows MSI（尚未签名）和 Linux AppImage。

<p>
  <a href="https://github.com/walidboulanouar/freefall/releases/latest/download/Freefall-macOS.dmg"><img src="https://img.shields.io/badge/Download-Freefall%20for%20macOS-black?style=for-the-badge&logo=apple" alt="下载 macOS 版 Freefall（DMG）"></a>
</p>

在终端运行这一行即可。安装前会校验 SHA-256，无需 sudo。

```bash
curl -fsSL https://walidboulanouar.github.io/freefall/install.sh | sh
```

Homebrew 版本尚未发布。请使用上面的一行安装命令或 DMG。

从源码构建需要命令行工具（运行 `xcode-select --install`，无需安装 Xcode），以及 Python 3.11+ 或 [uv](https://docs.astral.sh/uv/)。

```bash
git clone https://github.com/walidboulanouar/freefall && cd freefall
make app                      # 一次构建 .venv 中的 Python 后端和 Freefall.app
open app/build/Freefall.app
```

**首次打开 DMG 中的应用**

Freefall 尚未使用 Apple Developer ID 签名，macOS 会阻止首次打开。

1. 将 Freefall 拖入“应用程序”文件夹，打开一次。macOS 会提示无法验证应用。
2. 进入“系统设置 > 隐私与安全性”，点按**仍要打开**。在 macOS 14 上也可右键点按应用，选择**打开**。

只需操作一次。使用一行命令安装可跳过这一步，安装程序会先对照发布包的 `SHA256SUMS` 校验下载文件，通过后才清除 Freefall.app 的隔离标记。

应用会自行启动后端服务（brain）。首次设置时会请求三项权限，请你选择模型并粘贴密钥（保存在登录钥匙串），说明数据会发给谁（见[哪些数据会离开电脑](#what-leaves-your-computer)），然后进行**预演**。Freefall 会根据实际屏幕规划步骤并标出操作位置，不会点击。还没有密钥？选择 **Demo** 即可离线使用脚本模型。

命令行也可运行同一演示。执行 `freefall run --provider fake:demo --decider local --text hi`。如果预设点击位置超出截图范围，演示会改用截图中心。

仅用终端，无需应用

```bash
make demo                     # 按脚本预演，无需密钥
make doctor                   # 列出缺少的项目及修复步骤
```

运行 `freefall doctor --ping` 可测试模型服务的访问权限。它会向每个已配置密钥且受支持的服务发送一条简短文本请求，可能产生费用。匹配的文本服务使用你配置的模型，其他服务使用默认模型。只测一个模型时，请运行 `freefall doctor --ping --ping-spec gemini:YOUR_MODEL_ID`。如果前 20 个 token 没有返回文本，就无法判断能否访问，该项会显示为检查失败。

<a name="how-it-works"></a>

## 工作原理

<p align="center">
  <img src="assets/freefall-feature-how-it-works.png" alt="屏幕和语音送入规划模型。快速决策模型负责判断，每行命令经安全检查后由 Mac 执行，最新画面再传回。连按两次 Esc 停止，操作鼠标或键盘可暂停。">
</p>

```mermaid
flowchart LR
    S["屏幕流<br/>只传变化帧，附时间戳"] --> P
    V["语音<br/>实时转写片段"] --> D
    D{"决策模型<br/>在叫我吗？完成了吗？有风险吗？"} --> P
    P["规划模型<br/>每行一条命令"] -->|"写完一行就发送"|" G
    D --> G
    G[安全检查<br/>规则、风险、确认] --> E[执行器<br/>鼠标和键盘]
    E --> M[你的 Mac]
    M -->"|"新画面"|" S
    U[用户操作<br/>双按 Esc、鼠标或键盘] -.->"|"停止或暂停"| E
```

<a name="features"></a>

## 功能

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-readme-hero-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-readme-hero-light.png">
    <img src="assets/freefall-readme-hero-light.png" alt="用户说“在通讯录中找到 Jev”，Freefall 光标移向 Mac 通讯录应用的搜索框。">
  </picture>
</p>

- **原生 macOS 菜单栏应用。** 按住快捷键说话（默认 ⌃Space），屏幕助手会指示操作位置。可选预演、后台（不移动指针即可操作其他应用）、接管和引导（仅讲解、指示和绘图）四种模式。详见 [macOS 应用](#the-macos-app)。
- **语音回复默认关闭。** 回复会显示在屏幕上。在 Settings > Voice 启用 Speak replies 后，Mac 可在收到回复时立即离线朗读，无需密钥。也可选用 OpenAI 语音。按说话快捷键（默认 ⌃Space）或 Esc 立即停止。
- **自由选择模型。** 用 `vendor:model` 指定 OpenAI、Anthropic、Gemini、OpenRouter、Ollama、LM Studio、vLLM 或任意兼容 OpenAI 的服务作为规划模型。也能通过已登录的 Codex CLI 使用 ChatGPT 订阅，无需 API 密钥。所有适配器都是轻量 HTTP 客户端，无需厂商 SDK。
- **持续采集屏幕。** ScreenCaptureKit 仅发送有变化的帧，缩小尺寸并附上时间戳。支持 Retina 和多显示器。用 `--exclude-app <bundle id>` 排除指定应用。
- **语音输入。** 支持实时麦克风和 WAV 文件。你说话时系统会检查转写片段，需求一旦明确就开始执行。
- **语音留在 Mac 上。** `--stt whisper-local`（Settings > Voice > Voice stays on this Mac）通过 127.0.0.1 上的 Whisper 服务转写，拒绝其他主机、重定向和代理。详见[在 Mac 上本地转写语音](#voice-that-stays-on-your-mac)。
- **使用熟悉的语言。** `--stt-language es`（也可填 fr、de、pt-BR、ar、hi、zh、ja、ko、ru 等）会指定转写语言，并提示规划模型如何理解你的话。命令仍用英语。
- **即时指令无需模型。** “Scroll down”“next tab”“zoom in”“press cmd+t”“click”“type hello”“open Safari”以及滚动后的“again”“a little more”约 1 毫秒即可处理，无需密钥，仍遵循相同的安全检查和操作模式。其他请求交给模型。详见[命令语法](#command-grammar)。
- **边生成边执行。** 规划模型每行输出一条命令（`click`、`type`、`press`、`drag`、`scroll` 等），每写完一行就执行。
- **快速决策。** “在对我说话吗”“步骤完成了吗”“操作有风险吗”“计划还有效吗”等限定问题交给支持明确返回类型的决策后端，可用 OpenAI Decisions、任意服务的结构化输出、TypeSafe 或离线规则。
- **实时与计算机操作模型。** 支持 OpenAI Realtime、Gemini Live 和 Gemini Computer Use。
- **Live 模式（预览）。** 保持语音和画面连接，同一个实时模型一边听你说话、观察屏幕，一边调用工具操作。详见 [Live 模式](#live-mode-preview)。
- **六段计时。** 每次操作的观察、传输、推理、分发、应用响应和反馈时间都会写入本地 JSONL。`freefall replay` 打印计时表，`freefall bench` 测量采集和模型服务延迟。
- **MCP 服务器。** `freefall mcp` 让 Claude Code、Codex、Cursor 等智能体查看屏幕、启动任务并通过相同的安全检查发送命令。详见[从其他智能体调用](#use-it-from-other-agents-mcp)。
- **后端服务。** `freefall serve` 通过本机 WebSocket 提供规划、决策、安全检查和任务列表。macOS 应用向它传输画面和音频。
- **减少打扰。** 应用默认在后台操作，仅在发送、删除、付款或输入密码前询问。连按两次 Esc 可全部停止。命令行未指定 `--live` 时仅预演。详见[安全机制](#safety)。

<a name="command-line"></a>

## 命令行

`make app`（跳过应用则用 `make brain-only`）会将 `freefall` 命令安装到 `.venv`。也可以手动安装。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"            # 使用麦克风时加上 ,voice，写作 ".[dev,voice]"
```

为使用的终端授予屏幕录制、辅助功能和输入监控权限，再检查设置。`doctor` 会显示权限、可见的 API 密钥（只显示名称）、所选模型、终端和应用能否使用相应密钥，以及哪些模型有响应。它还会列出修复步骤和要打开的系统设置页面。

```bash
freefall doctor
```

在实际屏幕上预演，打印命令及对应的系统事件，不会注入输入。

```bash
export OPENROUTER_API_KEY=...       # 决策模型还需要 OPENAI_API_KEY
freefall run --dry-run --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

确认预演符合预期后即可实际执行。Freefall 会先请你确认。一秒内**连按两次 Esc** 可全部停止，操作鼠标或键盘可暂停。

```bash
freefall run --live --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

改用语音输入

```bash
freefall run --voice --provider gemini:gemini-3.1-flash-lite           # 麦克风
freefall run --voice-file hello.wav --provider gemini:gemini-3.1-flash-lite
freefall run --voice-file hola.wav --stt whisper-local --stt-language es   # 在 Mac 上本地转写，见下文
freefall replay runs/                                                  # 上一次运行的计时表
```

<a name="voice-that-stays-on-your-mac"></a>

### 在 Mac 上本地转写语音

`--stt whisper-local`（应用内 Settings > Voice > Voice stays on this Mac）使用本机 Whisper 服务转写。音频只发往回环地址的字面 IP（127.0.0.1 或 ::1），不跟随重定向，不使用代理，也不发送密钥。由于 Live 模式会将麦克风音频传给模型，启用本地转写时无法使用 Live。请求文本仍发给所选模型。应用未捆绑 Whisper 模型，需先安装一次服务。已用 whisper.cpp v1.9.5（提交 `d1be6fde11ac6e0407606b4e42fe72d34add8037`）验证。

```bash
git clone --depth 1 --branch v1.9.5 https://github.com/ggml-org/whisper.cpp
cmake -S whisper.cpp -B whisper.cpp/build -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_SERVER=ON -DWHISPER_SDL2=OFF -DWHISPER_CURL=OFF
cmake --build whisper.cpp/build -j 8 --target whisper-server
curl -L --fail -o whisper.cpp/models/ggml-base.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.bin
shasum -a 256 whisper.cpp/models/ggml-base.bin   # 60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe
whisper.cpp/build/bin/whisper-server --host 127.0.0.1 --port 8178 \
  --inference-path /v1/audio/transcriptions -l auto -m whisper.cpp/models/ggml-base.bin
freefall doctor --stt whisper-local --stt-language es   # 检查本地服务是否响应
```

非英语语音请选择多语言模型（不带 `.en`），并指定 `-l auto`，否则服务器默认使用英语。用 `FREEFALL_WHISPER_LOCAL_BASE_URL=http://127.0.0.1:PORT/v1` 更换端口。`--stt-language` 接受 ISO 639-1 语言代码（`es`、`fr`、`de`、`pt-BR`、`ar`、`hi`、`zh`、`ja`、`ko`、`ru` 等）。

应用专属备注仅在对应应用为操作目标或处于前台时随请求发送，不影响操作确认。最多可为 10 个应用各写 5 条，保存在 `~/.freefall/app-notes.json`。Settings > Privacy > Notes for one app 按 Mac 上显示的名称列出运行中的应用（如法语系统的 Mail 显示为 Courrier）。在配置中设置 `app_notes = false` 可禁止发送备注。

```bash
freefall notes add Mail "Sign emails with 'Best, Sam'"
freefall notes                                                         # 列出备注
freefall notes remove Mail                                             # 也可用 freefall notes clear
```

<a name="live-mode-preview"></a>

## Live 模式（预览）

Live 模式与同一个实时多模态模型保持连接。它持续听取语音，画面变化时查看屏幕（说话时约每秒一帧，空闲时更少），在你说话时就能调用工具。命令行的 `--live` 只会关闭预演，与 Live 模式是两项独立功能。

- **工具。** `act` 执行命令行。`find` 先从目标应用的辅助功能树中查找描述的对象，找不到再用视觉定位模型。`check` 请决策模型检查是否完成。`say` 在气泡中显示文字。`task` 把较长的多步任务交给常规规划模型。
- **安全检查一致。** 每项操作都要通过常规检查。发送、删除、付款和输入凭据前会请求确认，支持预演、后台、接管模式和双按 Esc 停止。只接受 `find` 返回目标附近的原始坐标。
- **隐私。** Live 开启时向实时模型传输语音和整个屏幕。隐私模式下仅采集、读取所选应用，辅助功能查询仅限该应用，窗口外的画面会被遮蔽。两种模式都不读取密码字段的值。
- **服务提供商。** 将 `live_provider` 写入 `freefall.toml`，可选 `gemini-live:<model>`（默认）或 `openai-realtime:<model>`。`qwen:<model>`（Qwen Omni 实时版）是未经测试的实验选项，仅命令行可用。`fake:fixture` 用于离线测试。

在应用弹窗中点击 **Live**，无界面运行则用 `app/build/freefall-client connect --target-app FixtureApp --mode background --live`。`freefall bench live` 在 `FixtureApp` 上对比 Live 模式与常规规划循环，报告运行次数、成功率、延迟中位数和 p95。首次操作还分为采集到模型响应、模型响应到发出输入、发出输入到收到结果三段。加上 `--clients headless,overlay` 可用应用的悬浮助手运行相同请求。所有运行记录（包括失败）都会写入 `results.json`。

Live 仍处于预览阶段。真实模型表现还在测量，OpenAI Realtime 后端尚未连接实际 API 测试。

<a name="the-macos-app"></a>

## macOS 应用

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-app-popover-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-app-popover-light.png">
    <img src="assets/freefall-app-popover-light.png" alt="菜单栏弹窗显示输入框、Control-Space 提示、模式切换和搜索 Jev 的任务进度。搜索步骤还需等待 3 秒，可点击停止。" width="360">
  </picture>
  <img src="assets/freefall-app-onboarding-light.png" alt="初始设置第 4 步（共 6 步）可选择服务和模型、将密钥保存到钥匙串或切换到 Demo。" width="440">
</p>

Mac 版是 `app/` 下用 Swift 开发的菜单栏应用，需要 macOS 14 或更高版本。它将屏幕和语音实时传给 Freefall 后端，并执行后端命令。仅用命令行工具即可构建，无需 Xcode。

```bash
make app                             # .venv 后端和 app/build/Freefall.app，临时签名
make app-debug                       # 同上，使用构建更快的调试版本
```

临时签名每次构建都会变化。macOS 将屏幕录制、辅助功能、输入监控和麦克风权限绑定到签名，重新构建后旧权限会失效，系统设置却仍显示旧版本已获授权。经常构建请用 `make app-stable`。首次运行会在独立钥匙串中创建自签名身份（`app/scripts/local-identity.sh`），以后沿用该身份签名，保留授权。此身份仅在本机使用，不属于 Developer ID。从临时签名切换到 `make app-stable` 时需再授权一次。

后端地址（默认 `ws://127.0.0.1:8765/v1/session`）无响应时，应用会用所选模型从当前目录的 `.venv`（或通过 `uv run`）启动后端，退出时关闭。初始设置或 Settings 中粘贴的密钥存入登录钥匙串，仅通过环境变量传给该后端进程，不经网络传递给后端，也不写入文件或日志。保存密钥或更换模型会重启后端，设置立即生效。缺少依赖时弹窗会提示该运行的命令。后端日志位于 `~/Library/Logs/Freefall/brain.log`。

如需自管后端（其他端口、远程计算机或自己的环境变量），可先启动服务让应用直接连接，或在 Settings 中关闭 Start the brain automatically。应用不会向你手动启动的后端发送密钥，请在运行 `freefall serve` 前导出密钥。

```bash
freefall serve --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

**按住 ⌃Space（Control + 空格）说话**，说完松开，任何应用都可用。若 Mac 有多种键盘布局，macOS 会用 ⌃Space 切换输入法，此时默认改为 ⌃⇧Space（Control + Shift + 空格）。也可在弹窗中打字。初始设置最后一页、弹窗输入框下方和 Settings > Shortcuts 都会显示快捷键。没有模型密钥时，可在初始预演中试试“scroll down”等即时指令。

若按键说话的短片段被误判语言，请在后端配置文件的顶层加入 ISO 639-1 语言代码（法语 `fr`、中文 `zh` 等）。文件路径为 `~/.config/freefall/config.toml`。

```toml
stt_language = "fr"
```

重启后端生效（若由应用启动，退出并重开应用）。自管服务也可设 `FREEFALL_STT_LANGUAGE=fr`。语言代码会传给转写服务（OpenAI、Groq、兼容服务、whisper-local 或 Gemini），并提示规划模型如何理解请求。Live 模式自行检测语言。留空或不设置即可保留自动检测。

本机 Canary 支持用此设置指定英语（`en`）、法语（`fr`）、德语（`de`）和西班牙语（`es`）。若设为 `auto` 或其他语言，则沿用 Canary 原有偏好。本机 Parakeet 和 Whisper 仍自行检测语言。

**权限。** 初始设置会逐项说明并打开相应的系统设置页面。

| 权限 | 用途 |
|---|---|
| 屏幕录制 | 向模型提供画面 |
| 辅助功能 | 按按钮、聚焦输入框、插入文字、发送输入并检测用户的鼠标或键盘操作 |
| 麦克风 | 仅按住说话快捷键（默认 ⌃Space）时开启 |
| 输入监控 | 仅当 macOS 不允许以只读方式监听输入时需要 |

屏幕采集启动失败时，悬浮层会说明原因。在“系统设置 > 隐私与安全性”中检查 Freefall 的屏幕录制权限。授权后退出并重新打开，macOS 只在新启动时应用权限。隐私模式下请选择应用，保持窗口在当前桌面可见后重新连接。隐私模式绝不会自动改成共享全屏。

**四种模式。** 在弹窗中选择。

<p align="center">
  <img src="assets/freefall-feature-modes.png" alt="预演仅展示计划，后台仅操作目标应用且不移动指针，接管使用真实键鼠，用户移动鼠标即可接手。连按两次 Esc 全部停止。">
</p>

| 模式 | 作用 | 指针 | 用户操作键鼠时 |
|---|---|---|---|
| 预演（Dry-run） | 规划输入并在目标位置显示助手，不发送输入 | 不受影响 | 停止当前命令 |
| 后台（Background，应用默认） | 优先通过辅助功能按键、聚焦、插入文本，否则仅向目标应用发送输入。其他应用可保持在前台 | 不移动 | 不打断，可继续使用其他应用 |
| 接管（Drive） | 使用真实鼠标和键盘，需在 Settings 中启用 Allow Drive mode | 移动 | 用户接手，停止命令并释放按住的键和鼠标按钮 |
| 引导（Guide） | 语音回答操作问题，助手移动到目标并标注，可圈选、高亮或画箭头。拒绝所有实际操作，不点击也不打字 | 不移动 | 不打断，用户可跟着操作 |

接管和预演模式下，即使模型还在规划，移动鼠标或打字也可能中断请求。Freefall 请求授权时，请正常使用确认提示。

在任何模式下，一秒内**连按两次 Esc** 即可全部停止。需要确认的操作会显示带有 Cancel（取消）和 Now（立即执行）的倒计时提示。

<p align="center">
  <img src="assets/freefall-app-confirm-light.png" alt="Directory 窗口上方显示 30 秒后点击搜索的确认提示，助手在搜索按钮上暂停，用户可取消或立即执行。" width="600">
</p>

通过助手的外观可以判断 Freefall 当前的状态。

<p align="center">
  <img src="assets/freefall-app-states-dark.png" alt="助手的七种状态包括空闲时跟随光标、聆听时声环起伏、思考时闪烁、工作时留下轨迹、暂停时变为琥珀色静止、出错时抖动一次并提示、完成时落定并核验。">
</p>

后台模式替换文本前会确认 Cmd+A 已选中整个输入框的内容。

后台模式已用随包提供的小型测试应用 `FixtureApp` 做过端到端验证。Freefall 在搜索框输入并按下 Search，通过辅助功能读回“Results for Jev”，前台应用始终未变。

脚本和 CI 可使用同一套实现的无界面客户端。

```bash
app/build/freefall-client doctor           # 权限、显示器、键盘布局
app/build/freefall-client connect --brain ws://127.0.0.1:8765 --mode background --target-app FixtureApp
```

Swift 测试离线运行，不采集屏幕、不使用麦克风、不发送输入。如果存在 `.venv`，有一项测试会从中启动后端，使用空闲的本机端口。

```bash
cd app && ./scripts/test.sh                # 只有命令行工具时请用此脚本代替 `swift test`
```

<a name="use-it-from-other-agents-mcp"></a>

## 从其他智能体调用（MCP）

`freefall mcp` 通过 stdio 提供 MCP 服务。使用 HTTP 时，将 `FREEFALL_MCP_TOKEN` 设为由 `openssl rand -hex 32` 生成的随机密钥，运行 `freefall mcp --http 127.0.0.1:8766`，并为每个请求带上 `Authorization: Bearer <token>`，请求地址为 `http://127.0.0.1:8766/mcp`。在服务器启动环境中设置模型服务密钥。如果客户端找不到 `freefall`，请使用 `command -v freefall` 返回的完整路径。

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

工具

| 工具 | 功能 |
|---|---|
| `freefall_observe` | 最新画面、标签、模式和任务 |
| `freefall_run_task` | 启动任务（`text`、`mode`，可选 `provider` 和 `decider`），返回任务 ID |
| `freefall_task_status`, `freefall_tasks` | 跟踪单个任务或列出所有任务 |
| `freefall_act` | 校验命令并经安全检查后发送 |
| `freefall_decide` | 就当前画面向决策模型提出指定返回类型的问题 |
| `freefall_point` | 将一步鼠标操作（`Click the "Apply" button`）交给可选的指针模型 |
| `freefall_stop` | 停止规划并取消待执行的命令 |
| `freefall_set_mode` | 空闲时在 `dry-run`、`background`、`drive` 和 `guide` 间切换 |

启动 `freefall serve` 并连接应用后，MCP 服务器通过同一后端操作应用。未连接应用时，它会自行采集屏幕，仅允许预演。

<a name="use-any-model"></a>

## 选择模型

| 服务标识 | 用途 |
|---|---|
| `openai:<model>` | OpenAI Responses API，流式输出 |
| `openai-realtime:<model>` | 通过 WebSocket 使用 OpenAI Realtime |
| `anthropic:<model>` | Anthropic Messages API，流式输出 |
| `gemini:<model>` | Google Gemini，流式输出 |
| `gemini-live:<model>` | Gemini Live API，输入音频和画面 |
| `gemini-computer-use:<model>` | Gemini Computer Use，将动作转换为命令 |
| `openrouter:<model id>` | OpenRouter 上的任意模型，例如 `openrouter:anthropic/claude-haiku-5.5` |
| `deepseek:<model>` | DeepSeek Chat Completions，关闭思考模式并流式输出，例如 `deepseek:deepseek-flash`（`deepseek-v4-pro` 不支持图片） |
| `ollama:<model>`, `lmstudio:<model>`, `vllm:<model>`, `openai-compatible:<model>` | 本地或自托管服务器 |
| `chatgpt:` 或 `chatgpt:<model>` | 通过已安装并登录的 Codex CLI（`codex login`）使用 ChatGPT 订阅，无需 API 密钥。会话只读、临时，仅允许使用一个返回命令行的工具，禁止 Shell、应用、网络搜索和 MCP 服务器。在应用中选择 Settings > Models > Use my ChatGPT plan。 |

决策模型（`--decider`）可选 `openai:gpt-6-luna`（OpenAI Decisions API）、`structured:<provider string>`（上述任意服务的 JSON 回答）、`jev`（TypeSafe）、`jev:openrouter:typesafe/jev-1.14`（通过 OpenRouter Decisions API 调用 Jev，与规划模型共用 OpenRouter 密钥）、`nemotron`（在自建的 vLLM 或 SGLang 上运行 NVIDIA Nemotron 3.5 Decision 8B，无需密钥，仅传文本，不发画面）。使用 Nemotron 时仍执行离线安全检查，回答为空或格式有误时先询问，不直接执行。Live 的 `check` 和 MCP 的 `decide` 不可用。地址由 `FREEFALL_NEMOTRON_BASE_URL` 指定，默认为 `http://127.0.0.1:8000/v1`。还可选 `local`（离线规则，未设密钥时使用）。

使用 `run --voice` 时，转写失败或决策模型无法确定你是否在对 Freefall 说话，系统仍会继续聆听。等待首个请求期间，每类失败只报告一次，并提示检查 `--stt` 或 `--decider`。

使用 `run --voice-file` 时，决策模型会判断你是否在对 Freefall 说话。没有回答则跳过这句话继续聆听。文件结束时若没有接受任何请求，转写或判断失败返回退出码 3，仅有静音或背景人声则返回 1。

按键说话的语音转文字（`--stt`）默认使用 `openai:gpt-4o-mini-transcribe`，也可用 `deepseek:asr`、`gemini:<model>` 或下表中无需密钥的本地模型。若选用 DeepSeek 且未设置 OpenAI 密钥，`freefall serve` 和应用会自动使用 `deepseek:asr`。

| 模型 | 下载大小 | 说明 |
|---|---|---|
| `parakeet:v3` | 670 MB | 推荐，支持 25 种欧洲语言 |
| `canary:180m-flash` | 580 MB | 英语、法语、德语或西班牙语，通过 `stt_language` 或系统偏好设置选择 |
| `whisper:small` | 250 MB | 支持 99 种语言，单个词的识别较弱 |
| `whisper:turbo` | 1.1 GB | 支持 99 种语言，在 Intel Mac 上较慢 |

在应用的 Settings > Voice 下载并选择模型。命令行先运行 `freefall speech-model install parakeet:v3`，再运行 `freefall serve --stt parakeet:v3`。Freefall.dmg 自带语音引擎（ONNX Runtime，约 121 MB）。源码安装在 Python 3.12 或 3.13 下通过 `make app` 或 `pip install -e '.[local-stt]'` 加装引擎。之后不再安装 Python 包，Settings > Voice 仅下载模型。使用这些模型时语音留在 Mac 上，Live 模式保持关闭。模型文件来自 Hugging Face，版本固定并经 SHA-256 校验，已有 Handy 下载的副本会复用。下载后即可离线转写。Parakeet 和 Canary 由 NVIDIA 提供（CC BY 4.0），Whisper 来自 OpenAI，ONNX 文件由 istupakov 和 onnx-community 提供。

用 `freefall speech-model remove <model>` 移除模型，例如 `freefall speech-model remove parakeet:v3`。若 Windows 提示文件正在使用，关闭使用该模型的程序后重试。模型目录不存在时命令会输出 `missing`。

调用时从环境变量（`OPENAI_API_KEY`、`ANTHROPIC_API_KEY`、`GEMINI_API_KEY`、`OPENROUTER_API_KEY`、`DEEPSEEK_API_KEY` 等）读取密钥，不写入磁盘。用 `--key-env anthropic=MY_CLAUDE_KEY` 指定其他变量名。参见 `.env.example`。

**可选的指针模型。** 设置 `FREEFALL_POINTER=dexter`，用 `FREEFALL_DEXTER_URL=ws://host:port/ws` 指向运行中的 Dexter-1 服务。规划模型可输出 `point "Click the \"Apply\" button"`，由小型指针模型定位。返回的点击、滚动和拖动沿用原有安全检查与模式。模型只能看到客户端指定应用的画面。M1 Pro（MLX）上每步约 0.95 秒，4090 级 GPU 的设计目标约 0.13 秒。用 `freefall doctor` 检查连接。指令文本和目标应用画面会发往该服务器。远程连接请用 `wss://` 或 SSH 隧道，并设置 `DEXTER_SERVER_KEY`（服务器端）和 `FREEFALL_DEXTER_KEY`（Freefall 端）。连接其他主机时，`ws://` 默认被拒绝，除非设置 `FREEFALL_DEXTER_ALLOW_CLEARTEXT=1`。

<a name="why-it-feels-fast"></a>

## 为什么响应快

- **持续获取画面。** 屏幕发生变化时就传输新帧，规划模型无需等待下一次截图。
- **逐行发送命令。** 模型还在写第二行时，第一次点击就已执行。
- **专用模型快速判断。** 是非题和单选题由决策模型处理。同一张截图上，OpenAI Decisions API 完成 5 项指定类型的判断用时 736 毫秒，Responses API 返回首段文本用时 2,619 毫秒。这是单次观察，不能视为基准测试。
- **生成时同步检查风险。** 每收到一行命令就立即评估，无需等待完整回复。

从说话结束到收到反馈、首次操作和首次回答的耗时见 [BENCHMARKS.md](BENCHMARKS.md)。用 `make bench-speed` 可在无需模型和网络的环境下离线测试。页面由仓库中提交的原始记录生成。

<a name="freefall-compared"></a>

## Freefall 与同类产品对比

<p align="center">
  <img src="assets/freefall-feature-compare.png" alt="下表对比三款产品的开源情况、模型、平台与价格。Freefall 采用 MIT 许可，支持多种模型，在 macOS 上免费使用，仅需承担模型费用。">
</p>

| 对比项 | Freefall | OpenAI Skydive | HeyClicky |
|---|---|---|---|
| 开源 | 是，MIT | 否 | 否（有旧版 MIT 快照） |
| 模型 | 任意，包括 OpenAI、Anthropic、Gemini、OpenRouter 和本地模型 | 仅 OpenAI | 由厂商选择 |
| 平台 | macOS，Windows 和 Linux 为预览版 | macOS | macOS 和 Windows |
| 价格 | 软件免费，按模型用量付费 | ChatGPT Pro，每月 100 美元起 | 免费档、20 美元和 100 美元套餐 |

其他产品信息截至 2026 年 12 月。

<a name="command-grammar"></a>

## 命令语法

```
move X Y            click X Y [left|right|middle] [xN]     double X Y
drag X1 Y1 X2 Y2    scroll X Y DX DY                        type "text"
press KEY[+KEY]     hold KEY | release KEY                  wait MS
hold mouse [left|right|middle] | release mouse
inspect X Y W H     say "short spoken reply"                done "summary"
task add "..." | task activate ID | task done ID | note "..."
point "Click the \"Apply\" button"   (已配置指针模型时可用)
press #N            type #N "text"      focus #N             (编号为 N 的辅助功能元素)
open "Safari"       open "Downloads"                        (打开应用或文件夹)
open "https://example.com"   open "mailto:hello@example.com"  (Mac 应用，打开网页或创建邮件草稿)
point X Y ["label"] | point #N ["label"]                     (引导模式，仅指示，不执行)
circle X Y R        arrow X1 Y1 X2 Y2   highlight X Y W H    clear   (在悬浮层绘图)
```

**即时指令。** 后端先匹配这些请求，无需调用模型即可生成上述命令，仍按相同的模式执行并通过安全检查。

| 说出或输入 | 执行内容 |
|---|---|
| scroll up / down [N], scroll down a bit | 在指针位置（按键说话时）或屏幕中心执行 `scroll` |
| next tab, previous tab | `press control+tab`、`press control+shift+tab`（下一个、上一个标签页） |
| zoom in, zoom out | `press cmd+=`、`press cmd+-`（放大、缩小） |
| press cmd+t, press return | `press ...`（按下指定组合键或回车键） |
| click, double click, right click | 在松开说话快捷键（默认 ⌃Space）时的指针位置点击 |
| type hello, type "see you at 5, ok" | `type "..."`（若文本像任务指令，请加引号） |
| open Safari, open the Downloads folder | `open "..."`。后台打开但不抢占焦点，接管时切到前台，预演仅检查名称 |
| open example.com, open github.com/trending | Mac 应用会为裸域名补上 `https://` 并用默认浏览器打开。隐私模式要求共享该浏览器。 |
| open mailto:hello@example.com?subject=Hello%20there | 在默认邮件应用中创建草稿，仅支持 `subject` 和 `body`。隐私模式禁止创建邮件草稿。 |
| again, a little more | 15 秒内重复上次滚动，或滚动一半距离 |

在 macOS 中，`open` 可使用应用的本地化显示名称，即使 Mac 当前语言不同。Freefall 先检查文件名和运行中的应用，再查常用“应用程序”目录下的名称和包标识符。翻译名称的优先级低于其他应用的文件名、包标识符和 Info.plist 名称。同一级别匹配多个应用时不会打开任何一个，请指定准确文件名或包标识符。隐私模式下无论使用哪个名称，`open` 都只能打开已共享的应用。

坐标以截图像素为单位，执行器会映射为屏幕点。限定单个应用时，每轮还会以 `#N` 列出其辅助功能元素，模型可按编号操作。应用会在执行前再次检查元素，如有变化则拒绝执行。

对采用 0–1000 网格的模型，引导模式将钢笔和记号笔的笔迹逐点缩放到截图尺寸，并将方框、高亮、椭圆和擦除范围裁剪到画面内。线段或箭头两端落在同一像素时会被拒绝。

<a name="what-leaves-your-computer"></a>

## 哪些数据会离开电脑

和其他屏幕智能体一样，Freefall 运行时会将画面实时传给你选择的模型。首次发送任何画面前，会先显示提示并请你同意一次：“Freefall 运行期间会将屏幕、语音和当前应用的文本发送给所选服务商。”连接时，菜单栏会说明数据去向，例如工作时显示“屏幕 → OpenAI”，空闲时显示“提出请求时与 OpenAI 共享”，通过路由服务转发时显示“OpenRouter（Google 模型）”。

| 数据 | 全屏（默认） | 隐私模式（单个应用） |
|---|---|---|
| 屏幕画面 | 当前显示器上的所有窗口 | 只保留该应用的窗口，其余区域涂黑 |
| 语音 | 按住说话快捷键（默认 ⌃Space）期间，或 Live 开启的整个时段 | 相同 |
| 辅助功能文本 | 正在操作的应用，排除密码字段 | 仅限该应用，排除密码字段 |

| 接收方 | 数据 | 频率 |
|---|---|---|
| 所选模型（OpenRouter、OpenAI、Anthropic、Google、DeepSeek） | 最新画面、任务、辅助功能文本和当前应用的专属备注 | 每轮规划一次 |
| Live 模型（默认 Google，也可选 OpenAI） | 语音和画面 | Live 开启期间，讲话时约每秒一帧 |
| DeepSeek（选择该模型、未保存 OpenAI 密钥且未选择本机语音模型时） | 按键说话的音频 | 每次按键说话 |
| OpenAI（已保存其密钥时） | 按键说话的音频（已选择本机语音模型时除外），以及安全检查所需的操作和画面 | 每次按键说话，以及每次点击或输入文本 |

使用本地模型可让数据留在 Mac 上。在 Settings > Privacy 中切换全屏与隐私模式。

<a name="safety"></a>

## 安全机制

Freefall 帮你操作时会尽量减少打扰，你随时可以让它停下。

- **应用默认后台运行。** 指针保持不动，Freefall 在应用内操作。可一键切换到预演（只规划）或接管（使用真实键鼠，需在 Settings 单独授权）。命令行只有在传入 `--live` 并确认后才实际执行。
- **不可撤销的操作才会询问。** 发送消息或邮件、删除、购买、付款和输入凭据前需要确认，其他操作不弹窗。可在 Settings > Safety 完全关闭确认。
- **双按 Esc 全部停止。** 一秒内按两次即可停止并释放按住的键。无法监听该操作时，`--live` 会拒绝启动。
- **用户输入优先。** 使用 CLI、应用的接管或预演模式时，移动鼠标或打字会停止智能体。在后台模式下可继续使用其他应用，双按 Esc 仍然有效。使用手柄、头控指针或其他辅助设备时，将 Settings > Safety > Pointer tolerance 设为 Assistive，可忽略指针漂移，同时保留主动移动、点击或按键接手的功能。
- **保护密码。** 不读取也不发送密码和安全输入框的值。
- **无遥测。** 计时日志仅保存在本机 `runs/` 下。画面只发给你选择的模型提供商。如果不能接受，请使用本地模型。
- **MCP 限本机使用。** HTTP 绑定到 `127.0.0.1`，需要 Bearer 令牌。持有令牌的人可以使用同一后端并查看屏幕图像，请只与可信客户端共享。

请私下报告安全漏洞，详见 [SECURITY.md](SECURITY.md)。

<a name="faq"></a>

## 常见问题

**需要 API 密钥吗？** 试用不需要。Demo 按脚本离线运行，Ollama 本地模型也不需要密钥。实际使用时，一枚 OpenRouter 密钥可访问大多数模型，也可直接使用 OpenAI、Anthropic 和 Gemini 的密钥。

**密钥保存在哪里？** 应用将密钥保存在登录钥匙串，仅把所需密钥（所选模型、Live 模型和语音用的 OpenAI 密钥）作为环境变量传给它启动的后端进程。自行启动的后端和命令行则读取你的环境变量。密钥不会写入文件或日志。若服务商的错误信息包含密钥，显示或记录前会先将其移除。

**哪些数据会离开 Mac？** 运行时的全屏画面（隐私模式下仅一个应用的窗口）、按住说话快捷键（默认 ⌃Space）或启用 Live 时的语音，以及当前应用的文本，会发送给所选服务商。详见[哪些数据会离开电脑](#what-leaves-your-computer)。没有遥测。如需数据留在本机，请选择本地模型。

**会接管我的鼠标吗？** 只有在 Settings 中授权的接管模式会这样做。预演不发送输入，后台模式不移动指针。任何模式下连按两次 Esc 都能全部停止。

**`network (cache write failed)` 在 `freefall models` 中是什么意思？** 列表已更新，但未能保存离线副本。请确认 `catalog` 文件夹（位于配置的 `data_dir` 下）可写，再用 `--refresh` 重试。

**需要 Xcode 吗？** 不需要。命令行工具即可完成构建和测试。

**应用提示找不到后端怎么办？** 在 Freefall 目录运行 `make app` 记录后端位置，然后点 Retry。`make doctor` 会说明还缺少什么。

**支持 Windows 或 Linux 吗？** 两者目前为预览版。Freefall 支持 macOS 14 及以上。v0.2.0 增加了 Windows 预览版（未签名的 MSI）和 Linux 预览版（适用于 X11 和 Wayland 的 AppImage），可在[发布页](https://github.com/walidboulanouar/freefall/releases)下载。两者都需要更多真机测试，遇到问题欢迎反馈。

<a name="roadmap"></a>

## 路线图

- 提供已签名并经公证的应用下载，无需自行构建。
- 为 MCP 服务器增加工具，支持远程后端。
- 支持更多模型服务和决策后端。
- 发布不同模型的延迟基准测试。

<a name="contributing"></a>

## 参与贡献

欢迎提交 Pull Request。测试离线运行，不使用网络，也不发送真实输入。请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，了解环境搭建方法和保障用户设备安全的贡献规范。

```bash
make test                     # 先运行 Python 测试，再运行 Swift 测试，macOS CI 顺序相同
```

<a name="license"></a>

## 许可证

采用 MIT 许可证。详见 [LICENSE](LICENSE)。

可选的指针功能连接 Steelman Labs 的 [Dexter-1 0.8B](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B)。该模型及其[服务器代码](https://github.com/Steelman-Labs/dexter)均采用 Apache 2.0 许可证。两者均未捆绑，需自行运行服务器。
