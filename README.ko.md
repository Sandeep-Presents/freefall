<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-logo-light.png">
    <img src="assets/freefall-logo-light.png" alt="Freefall" width="320">
  </picture>
</h1>

<p align="center">
  <a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.ja.md">日本語</a> · <strong>한국어</strong>
</p>

<p align="center">
  <a href="https://github.com/walidboulanouar/freefall/actions/workflows/ci.yml"><img src="https://github.com/walidboulanouar/freefall/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT 라이선스"></a>
  <img src="https://img.shields.io/badge/macOS-14%2B-black?logo=apple" alt="macOS 14 이상">
</p>

<p align="center"><b>OpenAI Skydive를 대체할 대표적인 오픈 소스 도구입니다. 말하면 클릭합니다.</b></p>

<p align="center">
  <img src="assets/freefall-hook-talk-small.gif" alt="원하는 작업을 말하면 Freefall 도우미가 화면에서 해당 위치로 이동해 실행합니다." width="420">
</p>

Freefall은 화면을 보고 음성을 듣는 macOS용 에이전트입니다. OpenAI, Anthropic, Google Gemini, OpenRouter는 물론 로컬 모델도 사용할 수 있습니다. 화면과 음성을 실시간으로 받아 말이 끝나기 전부터 작업을 시작합니다. 빠른 판단은 별도의 판단 모델이 맡고 대형 모델은 계획에 집중합니다.

<a name="install"></a>

## 설치

macOS 14 이상이 필요합니다. Windows와 Linux는 미리 보기 단계입니다. [릴리스 페이지](https://github.com/walidboulanouar/freefall/releases)에서 Windows MSI(아직 서명되지 않음)와 Linux AppImage를 받을 수 있습니다.

<p>
  <a href="https://github.com/walidboulanouar/freefall/releases/latest/download/Freefall-macOS.dmg"><img src="https://img.shields.io/badge/Download-Freefall%20for%20macOS-black?style=for-the-badge&logo=apple" alt="macOS용 Freefall 다운로드(DMG)"></a>
</p>

터미널에서 다음 한 줄을 실행합니다. 설치 전에 SHA-256을 확인하며 sudo는 필요 없습니다.

```bash
curl -fsSL https://walidboulanouar.github.io/freefall/install.sh | sh
```

Homebrew에는 아직 배포되지 않았습니다. 위 명령이나 DMG를 사용하세요.

소스에서 빌드하려면 명령줄 도구(`xcode-select --install`로 설치, Xcode 불필요)와 Python 3.11 이상 또는 [uv](https://docs.astral.sh/uv/)가 필요합니다.

```bash
git clone https://github.com/walidboulanouar/freefall && cd freefall
make app                      # .venv의 Python 백엔드와 Freefall.app을 한 번에 빌드
open app/build/Freefall.app
```

**DMG에서 처음 실행할 때** Freefall은 아직 Apple Developer ID로 서명되지 않아 macOS가 첫 실행을 차단합니다.

1. Freefall을 응용 프로그램 폴더로 드래그한 뒤 한 번 엽니다. macOS가 앱을 확인할 수 없다고 알립니다.
2. 시스템 설정 > 개인정보 보호 및 보안에서 **그래도 열기**를 클릭합니다. macOS 14에서는 앱을 우클릭한 뒤 **열기**를 선택해도 됩니다.

한 번만 하면 됩니다. 한 줄 설치 명령은 릴리스의 `SHA256SUMS`와 대조해 다운로드 파일을 검증한 뒤에만 Freefall.app의 격리 속성을 해제하므로 이 단계를 건너뜁니다.

앱이 백엔드(brain)를 직접 시작합니다. 초기 설정에서 권한 세 가지를 요청하고 모델 선택과 키 입력을 안내합니다. 키는 로그인 키체인에 저장됩니다. 전송할 데이터와 수신자([컴퓨터 밖으로 전송되는 데이터](#what-leaves-your-computer) 참고)를 설명한 뒤 **모의 실행**을 시작합니다. 실제 화면을 바탕으로 계획과 조작 위치만 보여 주며 클릭하지 않습니다. 키가 없다면 **Demo**를 선택하세요. 미리 작성된 시나리오로 오프라인에서 동작합니다.

명령줄에서 `freefall run --provider fake:demo --decider local --text hi`를 실행하면 같은 데모를 볼 수 있습니다. 기본 클릭 위치가 스크린샷 밖이면 중앙을 사용합니다.

앱 없이 터미널만 사용하기

```bash
make demo                     # 키 없이 시나리오 모의 실행
make doctor                   # 누락된 항목과 해결 방법 표시
```

`freefall doctor --ping`으로 모델 서비스 접근 권한을 확인합니다. 키가 있는 각 지원 서비스로 짧은 텍스트 요청을 보내므로 요금이 발생할 수 있습니다. 설정과 일치하는 텍스트 서비스에는 지정한 모델을, 나머지에는 기본 모델을 사용합니다. 한 모델만 확인하려면 `freefall doctor --ping --ping-spec gemini:YOUR_MODEL_ID`를 실행하세요. 20토큰 안에 텍스트가 반환되지 않으면 접근 가능 여부를 알 수 없어 실패로 표시됩니다.

<a name="how-it-works"></a>

## 작동 방식

<p align="center">
  <img src="assets/freefall-feature-how-it-works.png" alt="계획 모델이 화면과 음성으로 명령을 한 줄씩 작성하고 판단 모델이 빠르게 판단합니다. 안전 검사 후 Mac이 명령을 실행하고 새 화면을 보냅니다. Esc 두 번으로 중지하고 마우스나 키보드로 일시 정지합니다.">
</p>

```mermaid
flowchart LR
    S["화면 스트림<br/>변경 시에만 시간 정보와 전송"] --> P
    V["음성<br/>부분 전사"] --> D
    D{"판단 모델<br/>나를 불렀나? 완료됐나? 위험한가?"} --> P
    P["계획 모델<br/>한 줄에 명령 하나"] -->|"작성한 줄부터 전송"|" G
    D --> G
    G[안전 검사<br/>규칙, 위험, 확인] --> E[실행기<br/>마우스와 키보드]
    E --> M[사용자 Mac]
    M -->"|"새 프레임"|" S
    U[사용자 입력<br/>Esc 두 번, 마우스 또는 키보드] -.->"|"중지 또는 일시 정지"| E
```

<a name="features"></a>

## 주요 기능

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-readme-hero-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-readme-hero-light.png">
    <img src="assets/freefall-readme-hero-light.png" alt="“주소록에서 Jev 찾아 줘”라고 말하면 Freefall 커서가 Mac 연락처 앱의 검색창으로 이동합니다.">
  </picture>
</p>

- **macOS 네이티브 앱.** 메뉴 막대 앱에서 단축키(기본 ⌃Space)를 누르고 말하면 도우미가 조작 위치를 표시합니다. 모의 실행, 백그라운드(포인터를 움직이지 않고 다른 앱 조작), 직접 제어, 가이드(설명과 표시, 그리기만 지원) 모드를 제공합니다. [macOS 앱](#the-macos-app)을 참고하세요.
- **음성 답변은 기본적으로 꺼져 있습니다.** 답변은 화면에 표시됩니다. Settings > Voice에서 Speak replies를 켜면 키나 네트워크 없이 Mac이 답변을 즉시 읽어 줍니다. OpenAI 음성도 선택할 수 있습니다. 말하기 단축키(기본 ⌃Space)나 Esc로 즉시 멈춥니다.
- **자유로운 모델 선택.** `vendor:model`으로 OpenAI, Anthropic, Gemini, OpenRouter, Ollama, LM Studio, vLLM 또는 OpenAI 호환 서버를 계획 모델로 지정합니다. 로그인한 Codex CLI를 통해 API 키 없이 ChatGPT 구독도 활용할 수 있습니다. 모든 어댑터는 공급사 SDK 없이 경량 HTTP 클라이언트로 동작합니다.
- **연속 화면 캡처.** ScreenCaptureKit으로 변경된 프레임만 축소하고 타임스탬프를 붙여 전송합니다. Retina와 다중 모니터를 지원하며 `--exclude-app <bundle id>`으로 앱을 제외할 수 있습니다.
- **음성 입력.** 마이크 또는 WAV 파일을 지원합니다. 말하는 동안 부분 전사를 확인해 요청이 완성되면 즉시 시작합니다.
- **Mac에서만 음성 처리.** `--stt whisper-local` 옵션(Settings > Voice > Voice stays on this Mac)은 127.0.0.1의 Whisper 서버로 전사하며 다른 호스트, 리디렉션, 프록시를 거부합니다. [Mac에서 로컬 음성 인식](#voice-that-stays-on-your-mac)을 참고하세요.
- **다국어 지원.** `--stt-language es`(fr, de, pt-BR, ar, hi, zh, ja, ko, ru 등도 가능)로 전사 언어를 지정하고 계획 모델에 해석할 언어를 알립니다. 명령어는 영어로 유지됩니다.
- **모델이 필요 없는 즉시 명령.** “Scroll down”, “next tab”, “zoom in”, “press cmd+t”, “click”, “type hello”, “open Safari”와 스크롤 직후의 “again”, “a little more”는 키 없이 약 1밀리초에 처리됩니다. 같은 안전 검사와 모드가 적용되며 나머지는 모델에 전달됩니다. [명령어 문법](#command-grammar)을 참고하세요.
- **생성과 동시에 실행.** 계획 모델이 `click`, `type`, `press`, `drag`, `scroll` 등을 한 줄에 하나씩 작성하며 완성된 줄부터 실행합니다.
- **빠른 판단.** 나에게 한 말인지, 단계가 끝났는지, 위험한지, 계획이 여전히 유효한지처럼 답의 형식이 정해진 질문은 판단 백엔드가 처리합니다. OpenAI Decisions, 각 서비스의 구조화 출력, TypeSafe, 오프라인 규칙 중 선택합니다.
- **실시간 및 컴퓨터 조작 모델.** OpenAI Realtime, Gemini Live, Gemini Computer Use를 지원합니다.
- **Live 모드(미리 보기).** 연결을 유지하며 실시간 모델 하나가 음성을 듣고 화면을 보면서 도구를 호출합니다. [Live 모드](#live-mode-preview)를 참고하세요.
- **여섯 구간 시간 측정.** 관찰, 전송, 추론, 명령 전달, 앱 응답, 피드백 시간을 작업마다 로컬 JSONL에 기록합니다. `freefall replay`로 표를 출력하고 `freefall bench`로 캡처 및 모델 서비스 지연을 측정합니다.
- **MCP 서버.** `freefall mcp`를 통해 Claude Code, Codex, Cursor 등이 화면을 보고 작업을 시작하며 동일한 안전 검사를 거쳐 명령을 보냅니다. [다른 에이전트에서 사용하기](#use-it-from-other-agents-mcp)를 참고하세요.
- **백엔드 서버.** `freefall serve`는 로컬 WebSocket으로 계획, 판단, 안전 검사, 작업 목록을 제공합니다. macOS 앱이 화면과 오디오를 보냅니다.
- **작업 방해 최소화.** 앱은 기본적으로 백그라운드에서 동작하고 전송, 삭제, 결제, 비밀번호 입력 전에만 확인합니다. Esc 두 번으로 모두 중지합니다. 명령줄에서는 `--live`를 지정해야 실제 실행됩니다. [안전 기능](#safety)을 참고하세요.

<a name="command-line"></a>

## 명령줄

`make app`(앱을 제외하려면 `make brain-only`)로 `freefall` 명령을 `.venv`에 설치합니다. 수동으로 설치하려면 다음을 실행하세요.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"            # 마이크를 쓰려면 ,voice를 추가해 ".[dev,voice]"로 변경
```

사용할 터미널에 화면 기록, 손쉬운 사용, 입력 모니터링 권한을 부여합니다. `doctor`는 권한, 감지한 API 키 이름(값 제외), 선택한 모델, 터미널과 앱에서 키 사용 가능 여부, 응답하는 모델을 표시하고 해결 방법과 시스템 설정 위치를 알려 줍니다.

```bash
freefall doctor
```

실제 화면에서 모의 실행합니다. 명령과 해당 OS 이벤트를 출력하며 입력을 보내지 않습니다.

```bash
export OPENROUTER_API_KEY=...       # 판단 모델에는 OPENAI_API_KEY도 필요
freefall run --dry-run --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

모의 실행 결과가 맞으면 실제 실행으로 전환합니다. 먼저 확인을 요청합니다. 1초 안에 **Esc를 두 번** 누르면 모두 중지하고 마우스나 키보드를 조작하면 일시 정지합니다.

```bash
freefall run --live --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

음성으로 입력하기

```bash
freefall run --voice --provider gemini:gemini-3.1-flash-lite           # 마이크
freefall run --voice-file hello.wav --provider gemini:gemini-3.1-flash-lite
freefall run --voice-file hola.wav --stt whisper-local --stt-language es   # Mac에서 로컬 전사(아래 참고)
freefall replay runs/                                                  # 마지막 실행 시간표
```

<a name="voice-that-stays-on-your-mac"></a>

### Mac에서 로컬 음성 인식

`--stt whisper-local`(Settings > Voice > Voice stays on this Mac)는 Mac의 Whisper 서버에서 음성을 전사합니다. IP로 직접 지정한 루프백 주소(127.0.0.1 또는 ::1)에만 오디오를 보내며 리디렉션과 프록시를 사용하지 않고 키도 전송하지 않습니다. 마이크 음성을 모델로 보내는 Live 모드와는 함께 쓸 수 없습니다. 요청 텍스트는 선택한 모델에 전달됩니다. 모델은 포함되지 않으므로 처음에 서버를 설치하세요. whisper.cpp v1.9.5(커밋 `d1be6fde11ac6e0407606b4e42fe72d34add8037`)에서 확인했습니다.

```bash
git clone --depth 1 --branch v1.9.5 https://github.com/ggml-org/whisper.cpp
cmake -S whisper.cpp -B whisper.cpp/build -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_SERVER=ON -DWHISPER_SDL2=OFF -DWHISPER_CURL=OFF
cmake --build whisper.cpp/build -j 8 --target whisper-server
curl -L --fail -o whisper.cpp/models/ggml-base.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.bin
shasum -a 256 whisper.cpp/models/ggml-base.bin   # 60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe
whisper.cpp/build/bin/whisper-server --host 127.0.0.1 --port 8178 \
  --inference-path /v1/audio/transcriptions -l auto -m whisper.cpp/models/ggml-base.bin
freefall doctor --stt whisper-local --stt-language es   # 로컬 서버 응답 확인
```

영어 이외의 언어에는 다국어 모델(`.en` 제외)과 `-l auto`를 사용하세요. 서버 기본값은 영어입니다. 포트는 `FREEFALL_WHISPER_LOCAL_BASE_URL=http://127.0.0.1:PORT/v1`로 변경합니다. `--stt-language`에는 ISO 639-1 언어 코드(`es`, `fr`, `de`, `pt-BR`, `ar`, `hi`, `zh`, `ja`, `ko`, `ru` 등)를 지정합니다.

앱별 메모는 해당 앱이 대상이거나 맨 앞에 있을 때만 요청에 포함되는 지침입니다. 확인 절차를 끌 수는 없습니다. 최대 10개 앱에 각각 5개까지 `~/.freefall/app-notes.json`에 저장합니다. Settings > Privacy > Notes for one app에서 실행 중인 앱을 Mac 표시 이름으로 볼 수 있습니다(프랑스어 환경에서 Mail은 Courrier). 설정에 `app_notes = false`를 지정하면 메모를 보내지 않습니다.

```bash
freefall notes add Mail "Sign emails with 'Best, Sam'"
freefall notes                                                         # 메모 목록
freefall notes remove Mail                                             # 또는 freefall notes clear
```

<a name="live-mode-preview"></a>

## Live 모드(미리 보기)

Live 모드는 실시간 멀티모달 모델 하나와 연결을 유지합니다. 계속 음성을 듣고 화면 변화를 확인하며(발화 중 초당 약 한 프레임, 대기 중에는 더 적게) 말하는 도중에도 도구를 호출합니다. `--live` 옵션은 모의 실행만 해제하는 별도 기능입니다.

- **도구.** `act`는 명령을 실행합니다. `find`는 대상 앱의 접근성 트리에서 설명에 맞는 항목을 먼저 찾고 없으면 위치 추정 모델을 사용합니다. `check`는 판단 모델에 완료 여부를 묻고 `say`는 말풍선에 텍스트를 표시합니다. `task`는 긴 다단계 작업을 일반 계획 모델에 넘깁니다.
- **동일한 안전 검사.** 전송, 삭제, 결제, 인증 정보 입력 전 확인과 모의 실행, 백그라운드, 직접 제어, Esc 두 번으로 중지가 그대로 적용됩니다. 직접 지정한 좌표는 `find`가 반환한 대상 근처에서만 허용합니다.
- **개인정보 보호.** Live가 켜져 있으면 음성과 전체 화면을 모델로 보냅니다. 비공개 모드에서는 선택한 앱만 캡처하고 접근성 정보도 그 앱만 조회하며 창 바깥을 가립니다. 두 모드 모두 비밀번호 값을 읽지 않습니다.
- **제공 업체.** `live_provider` 설정은 `freefall.toml`에서 `gemini-live:<model>`(기본값) 또는 `openai-realtime:<model>`를 지정합니다. `qwen:<model>`(Qwen Omni 실시간)는 아직 테스트하지 않은 실험 기능으로 CLI에서만 지원합니다. `fake:fixture`는 오프라인 테스트용입니다.

앱 팝오버에서 **Live**를 누르거나 화면 없이 `app/build/freefall-client connect --target-app FixtureApp --mode background --live`로 시작합니다. `freefall bench live`는 `FixtureApp`에서 Live와 일반 계획 루프를 비교해 실행 횟수, 성공률, 지연 중앙값과 p95를 보고합니다. 첫 작업은 캡처부터 모델 응답, 입력 전송, 결과 수신까지 세 구간도 측정합니다. `--clients headless,overlay`를 추가하면 도우미 오버레이에서도 같은 요청을 실행합니다. 실패를 포함한 모든 기록은 `results.json`에 저장됩니다.

Live는 미리 보기 단계입니다. 실제 모델 성능을 측정 중이며 OpenAI Realtime 백엔드는 아직 실제 API로 테스트하지 않았습니다.

<a name="the-macos-app"></a>

## macOS 앱

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-app-popover-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-app-popover-light.png">
    <img src="assets/freefall-app-popover-light.png" alt="메뉴 막대 팝오버에 입력창, Control-Space 안내, 모드 전환, Jev 검색 진행 상황이 보입니다. 검색 버튼을 누르기까지 3초 남았으며 중지할 수 있습니다." width="360">
  </picture>
  <img src="assets/freefall-app-onboarding-light.png" alt="초기 설정 6단계 중 4단계에서 제공 업체와 모델을 선택하고 키를 키체인에 저장하거나 Demo를 선택합니다." width="440">
</p>

Mac 버전은 `app/`에 있는 Swift 메뉴 막대 앱으로 macOS 14 이상에서 실행됩니다. 화면과 음성을 Freefall 백엔드로 실시간 전송하고 명령을 실행합니다. Xcode 없이 명령줄 도구만으로 빌드합니다.

```bash
make app                             # .venv 백엔드와 app/build/Freefall.app, 임시 서명
make app-debug                       # 같은 구성으로 더 빠른 디버그 빌드
```

임시 서명은 빌드할 때마다 바뀝니다. macOS는 화면 기록, 손쉬운 사용, 입력 모니터링, 마이크 권한을 서명에 연결하므로 다시 빌드하면 시스템 설정에 이전 버전의 권한이 표시돼도 작동하지 않습니다. 자주 빌드한다면 `make app-stable`를 사용하세요. 처음에 전용 키체인에 자체 서명 ID를 만들고(`app/scripts/local-identity.sh`) 이후에도 같은 서명으로 권한을 유지합니다. 이 ID는 Mac에만 남으며 Developer ID와 다릅니다. 임시 서명에서 `make app-stable`로 전환할 때 한 번 더 권한을 허용해야 합니다.

백엔드 주소(기본 `ws://127.0.0.1:8765/v1/session`)에서 응답이 없으면 현재 폴더의 `.venv` 또는 `uv run`으로 선택한 모델의 백엔드를 시작하고 앱 종료 시 중지합니다. 초기 설정이나 Settings에서 붙여 넣은 키는 로그인 키체인에 저장하며 해당 프로세스에만 환경 변수로 전달합니다. 이 과정에 네트워크를 사용하지 않고 파일이나 로그에도 기록하지 않습니다. 키 저장이나 모델 변경 시 재시작해 즉시 반영합니다. 누락된 항목은 팝오버에서 명령으로 안내합니다. 로그는 `~/Library/Logs/Freefall/brain.log`에 있습니다.

다른 포트, 원격 컴퓨터, 자체 환경 변수 등으로 백엔드를 직접 관리하려면 먼저 서버를 시작하거나 Settings에서 Start the brain automatically를 끄세요. 직접 시작한 서버에는 앱에 저장된 키가 전달되지 않으므로 `freefall serve` 전에 키를 내보내세요.

```bash
freefall serve --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

어느 앱에서든 **⌃Space(Control+스페이스)를 누르고 말한 뒤** 손을 뗍니다. 키보드 배열이 여러 개면 macOS가 ⌃Space로 입력 소스를 바꾸므로 기본값은 ⌃⇧Space(Control+Shift+스페이스)입니다. 팝오버에 직접 입력해도 됩니다. 단축키는 초기 설정 마지막 화면, 입력창 아래, Settings > Shortcuts에 표시됩니다. 모델 키가 없어도 초기 모의 실행에서 “scroll down” 같은 즉시 명령을 시험할 수 있습니다.

짧은 음성이 다른 언어로 인식되면 ISO 639-1 언어 코드(프랑스어 `fr`, 중국어 `zh` 등)를 백엔드의 `~/.config/freefall/config.toml` 최상위에 추가합니다.

```toml
stt_language = "fr"
```

백엔드를 다시 시작하면 적용됩니다. 자동 시작을 사용하면 앱을 다시 여세요. 직접 시작할 때는 `FREEFALL_STT_LANGUAGE=fr`도 가능합니다. 코드는 음성 인식 서비스(OpenAI, Groq, 호환 서버, whisper-local, Gemini)와 계획 모델에 전달됩니다. Live는 언어를 직접 감지합니다. 자동 감지를 유지하려면 비워 두세요.

기기 내 Canary는 영어(`en`), 프랑스어(`fr`), 독일어(`de`), 스페인어(`es`)에 이 설정을 사용합니다. `auto` 또는 다른 언어를 지정하면 기존 언어 설정을 따릅니다. 로컬 Parakeet과 Whisper는 계속 자동 감지합니다.

**권한.** 초기 설정에서 각 권한을 안내하고 해당 시스템 설정 페이지를 엽니다.

| 권한 | 용도 |
|---|---|
| 화면 기록 | 모델에 화면 제공 |
| 손쉬운 사용 | 버튼 누르기, 필드 포커스, 텍스트 삽입, 입력 전송, 마우스·키보드 조작 감지 |
| 마이크 | 말하기 단축키(기본 ⌃Space)를 누르는 동안만 사용 |
| 입력 모니터링 | 권한 없이 macOS가 읽기 전용 입력 감지를 거부할 때만 필요 |

캡처가 시작되지 않으면 오버레이가 이유를 표시합니다. 시스템 설정 > 개인정보 보호 및 보안에서 Freefall의 화면 기록 권한을 확인하세요. 새로 시작해야 권한이 적용되므로 앱을 다시 여세요. 비공개 모드에서는 앱을 선택하고 현재 데스크톱에 창이 보이는 상태에서 다시 연결합니다. 전체 화면 공유로 자동 전환되지 않습니다.

**네 가지 모드.** 팝오버에서 선택합니다.

<p align="center">
  <img src="assets/freefall-feature-modes.png" alt="모의 실행은 계획만 표시하고 백그라운드는 포인터 이동 없이 대상 앱을 조작합니다. 직접 제어는 실제 마우스와 키보드를 사용하며 사용자가 움직이면 제어권이 돌아옵니다. Esc 두 번으로 중지합니다.">
</p>

| 모드 | 동작 | 포인터 | 마우스나 키보드 조작 시 |
|---|---|---|---|
| 모의 실행(Dry-run) | 입력을 계획하고 대상에 도우미 표시. 입력은 보내지 않음 | 변화 없음 | 현재 명령 중지 |
| 백그라운드(Background, 앱 기본값) | 손쉬운 사용으로 누르기, 포커스, 텍스트 삽입을 처리하고 불가능하면 대상 앱에만 입력 전송. 다른 앱을 앞에 둘 수 있음 | 이동 안 함 | 다른 앱에서 계속 작업 가능 |
| 직접 제어(Drive) | 실제 마우스와 키보드 사용. Settings에서 Allow Drive mode 허용 필요 | 이동함 | 사용자에게 제어권 반환, 명령 중지 및 눌린 키와 버튼 해제 |
| 가이드(Guide) | 방법을 음성으로 안내하고 도우미가 이동해 라벨, 원, 강조, 화살표 표시. 클릭과 입력 등 실제 조작 명령은 모두 거부 | 이동 안 함 | 안내에 따라 조작 가능 |

직접 제어와 모의 실행에서는 계획 중에도 마우스 이동이나 입력으로 요청이 중단될 수 있습니다. 승인을 요청하면 확인 창을 평소처럼 사용하세요.

모든 모드에서 1초 안에 **Esc를 두 번** 누르면 모두 중지합니다. 확인이 필요하면 Cancel(취소)과 Now(즉시 실행)가 있는 카운트다운이 표시됩니다.

<p align="center">
  <img src="assets/freefall-app-confirm-light.png" alt="Directory 창 위에 30초 후 검색을 누른다는 안내가 표시됩니다. 도우미가 검색 버튼에서 기다리는 동안 취소하거나 즉시 실행할 수 있습니다." width="600">
</p>

도우미의 모습으로 Freefall 상태를 알 수 있습니다.

<p align="center">
  <img src="assets/freefall-app-states-dark.png" alt="일곱 가지 상태. 대기 중 커서 추적, 듣는 중 음성에 반응하는 고리, 생각 중 반짝임, 작업 중 궤적, 일시 정지 시 호박색으로 정지, 오류 시 한 번 흔들리며 메시지 표시, 완료 시 착지 후 결과 확인.">
</p>

백그라운드에서는 Cmd+A로 입력란 전체가 선택됐는지 확인한 뒤 내용을 바꿉니다.

포함된 테스트 앱 `FixtureApp`로 백그라운드 동작을 처음부터 끝까지 확인했습니다. 검색창에 입력하고 Search를 누른 뒤 손쉬운 사용을 통해 “Results for Jev”를 읽었으며 맨 앞 앱은 그대로였습니다.

스크립트와 CI에서는 같은 구조의 헤드리스 클라이언트를 사용할 수 있습니다.

```bash
app/build/freefall-client doctor           # 권한, 디스플레이, 키보드 배열
app/build/freefall-client connect --brain ws://127.0.0.1:8765 --mode background --target-app FixtureApp
```

Swift 테스트는 화면 캡처, 마이크, 입력 전송 없이 오프라인으로 진행합니다. `.venv`가 있으면 한 테스트에서 로컬의 빈 포트로 백엔드를 시작합니다.

```bash
cd app && ./scripts/test.sh                # 명령줄 도구만 있다면 `swift test` 대신 이 스크립트 사용
```

<a name="use-it-from-other-agents-mcp"></a>

## 다른 에이전트에서 사용하기(MCP)

`freefall mcp`는 표준 입출력으로 MCP를 제공합니다. HTTP를 사용하려면 `FREEFALL_MCP_TOKEN`에 `openssl rand -hex 32`로 만든 임의의 비밀값을 설정하고 `freefall mcp --http 127.0.0.1:8766`를 시작합니다. 모든 요청에 `Authorization: Bearer <token>`을 포함해 `http://127.0.0.1:8766/mcp`로 보냅니다. 모델 서비스 키는 서버 시작 환경에 설정합니다. 클라이언트가 `freefall`을 찾지 못하면 `command -v freefall`로 확인한 전체 경로를 사용하세요.

Claude Code

```bash
claude mcp add freefall -- freefall mcp
```

Codex(`~/.codex/config.toml`)

```toml
[mcp_servers.freefall]
command = "freefall"
args = ["mcp"]
```

Cursor(`.cursor/mcp.json`)

```json
{ "mcpServers": { "freefall": { "command": "freefall", "args": ["mcp"] } } }
```

도구

| 도구 | 기능 |
|---|---|
| `freefall_observe` | 최신 화면, 라벨, 모드, 작업 |
| `freefall_run_task` | 작업 시작(`text`, `mode` 및 선택 항목 `provider`, `decider`) 후 작업 ID 반환 |
| `freefall_task_status`, `freefall_tasks` | 개별 작업 추적 또는 목록 조회 |
| `freefall_act` | 명령을 검증하고 안전 검사 후 전송 |
| `freefall_decide` | 현재 화면에 대해 응답 형식을 지정해 판단 모델에 질문 |
| `freefall_point` | 마우스 동작 하나(`Click the "Apply" button`)를 선택적 포인터 기능에 전달 |
| `freefall_stop` | 계획을 중지하고 대기 중인 명령 취소 |
| `freefall_set_mode` | 대기 중 `dry-run`, `background`, `drive`, `guide` 간 전환 |

`freefall serve`를 실행하고 앱을 연결하면 MCP 서버가 같은 백엔드를 통해 앱을 조작합니다. 연결된 앱이 없으면 직접 화면을 캡처하고 모의 실행만 합니다.

<a name="use-any-model"></a>

## 모델 선택

| 서비스 식별자 | 용도 |
|---|---|
| `openai:<model>` | OpenAI Responses API 스트리밍 |
| `openai-realtime:<model>` | WebSocket을 통한 OpenAI Realtime |
| `anthropic:<model>` | Anthropic Messages API 스트리밍 |
| `gemini:<model>` | Google Gemini 스트리밍 |
| `gemini-live:<model>` | Gemini Live API(음성과 화면 입력) |
| `gemini-computer-use:<model>` | Gemini Computer Use의 동작을 명령으로 변환 |
| `openrouter:<model id>` | OpenRouter의 모든 모델(예시 `openrouter:anthropic/claude-haiku-5.5`) |
| `deepseek:<model>` | DeepSeek Chat Completions, 사고 모드를 끈 스트리밍. 예시 `deepseek:deepseek-flash`(`deepseek-v4-pro`는 이미지 미지원) |
| `ollama:<model>`, `lmstudio:<model>`, `vllm:<model>`, `openai-compatible:<model>` | 로컬 또는 자체 호스팅 서버 |
| `chatgpt:` 또는 `chatgpt:<model>` | 설치하고 로그인한 Codex CLI(`codex login`)로 API 키 없이 ChatGPT 구독 사용. 읽기 전용 임시 세션에서 명령을 반환하는 도구 하나만 허용하고 셸, 앱, 웹 검색, MCP 서버는 차단. Settings > Models > Use my ChatGPT plan에서 선택. |

판단 모델(`--decider`)은 `openai:gpt-6-luna`(OpenAI Decisions API), `structured:<provider string>`(위 서비스의 JSON 응답), `jev`(TypeSafe), `jev:openrouter:typesafe/jev-1.14`(OpenRouter Decisions API로 Jev 사용, 계획 모델과 같은 OpenRouter 키), `nemotron`(자체 vLLM 또는 SGLang에서 NVIDIA Nemotron 3.5 Decision 8B 실행, 키 불필요, 이미지 없이 텍스트만 전송)을 지원합니다. Nemotron도 오프라인 안전 검사를 유지하고 응답이 비었거나 형식이 잘못되면 실행 전 확인합니다. Live의 `check`와 MCP의 `decide`는 사용할 수 없습니다. 주소는 `FREEFALL_NEMOTRON_BASE_URL`로 지정하며 기본값은 `http://127.0.0.1:8000/v1`입니다. `local`은 키가 없을 때 쓰는 오프라인 규칙입니다.

`run --voice`에서는 전사에 실패하거나 판단 모델이 Freefall에 한 말인지 구분하지 못해도 계속 듣습니다. 첫 요청을 기다리는 동안 오류 유형별로 한 번씩 알리고 `--stt` 또는 `--decider`를 안내합니다.

`run --voice-file`에서는 판단 모델이 Freefall에 한 말인지 확인합니다. 응답이 없으면 해당 발화를 건너뛰고 계속 듣습니다. 파일 끝까지 수락한 요청이 없을 때 전사나 판단 오류가 있으면 종료 코드 3, 무음이나 배경 대화뿐이면 1을 반환합니다.

눌러서 말하기의 음성 인식(`--stt`)은 기본적으로 `openai:gpt-4o-mini-transcribe`를 사용합니다. `deepseek:asr`, `gemini:<model>` 또는 아래의 키가 필요 없는 로컬 모델도 가능합니다. DeepSeek을 선택하고 OpenAI 키가 없으면 `freefall serve`와 앱이 자동으로 `deepseek:asr`를 사용합니다.

| 모델 | 다운로드 크기 | 설명 |
|---|---|---|
| `parakeet:v3` | 670 MB | 권장, 유럽 25개 언어 지원 |
| `canary:180m-flash` | 580 MB | 영어, 프랑스어, 독일어, 스페인어. `stt_language` 또는 시스템 설정으로 선택 |
| `whisper:small` | 250 MB | 99개 언어, 단독 단어 인식은 다소 약함 |
| `whisper:turbo` | 1.1 GB | 99개 언어, Intel Mac에서 느림 |

Settings > Voice에서 모델을 다운로드하고 선택합니다. CLI에서는 `freefall speech-model install parakeet:v3` 실행 후 `freefall serve --stt parakeet:v3`를 실행합니다. Freefall.dmg에는 음성 엔진(ONNX Runtime, 약 121 MB)이 포함됩니다. 소스 설치는 Python 3.12 또는 3.13에서 `make app` 또는 `pip install -e '.[local-stt]'`로 엔진을 추가합니다. 이후 Python 패키지를 더 설치하지 않으며 Settings > Voice에서는 모델만 다운로드합니다. 사용 중 음성은 Mac에 머물고 Live는 꺼집니다. Hugging Face에서 고정 버전을 내려받아 SHA-256으로 검증하며 Handy가 이미 받은 파일은 재사용합니다. 이후 전사는 오프라인입니다. Parakeet과 Canary는 NVIDIA(CC BY 4.0), Whisper는 OpenAI, ONNX 파일은 istupakov와 onnx-community가 제공합니다.

`freefall speech-model remove <model>`로 모델을 삭제합니다. 예를 들어 `freefall speech-model remove parakeet:v3`를 실행합니다. Windows에서 파일이 사용 중이라고 하면 모델을 쓰는 프로그램을 닫고 재시도하세요. 모델 폴더가 없으면 `missing`가 출력됩니다.

호출 시 환경 변수(`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY` 등)에서 키를 읽고 디스크에 기록하지 않습니다. `--key-env anthropic=MY_CLAUDE_KEY`로 다른 변수명을 지정할 수 있습니다. `.env.example`을 참고하세요.

**선택적 포인터 기능.** `FREEFALL_POINTER=dexter`을 설정하고 `FREEFALL_DEXTER_URL=ws://host:port/ws`로 실행 중인 Dexter-1 서버를 지정합니다. 계획 모델이 `point "Click the \"Apply\" button"`를 출력하면 소형 모델이 대상을 찾습니다. 클릭, 스크롤, 드래그에 같은 안전 검사와 모드가 적용되며 대상 앱 화면만 봅니다. M1 Pro(MLX)에서 단계당 약 0.95초, 4090급 GPU의 설계 목표는 약 0.13초입니다. `freefall doctor`로 연결을 확인합니다. 지시문과 앱 화면을 전송하므로 원격에서는 `wss://` 또는 SSH 터널을 사용하고 `DEXTER_SERVER_KEY`(서버)와 `FREEFALL_DEXTER_KEY`(Freefall)를 설정하세요. 다른 호스트로의 `ws://` 연결은 `FREEFALL_DEXTER_ALLOW_CLEARTEXT=1`을 설정하지 않으면 거부합니다.

<a name="why-it-feels-fast"></a>

## 빠르게 반응하는 이유

- **연속 화면 수신.** 화면이 바뀔 때마다 새 프레임을 받아 계획 모델이 별도의 캡처를 기다릴 필요가 없습니다.
- **한 줄씩 명령 전달.** 모델이 두 번째 줄을 작성하는 동안 첫 클릭을 실행합니다.
- **전용 모델의 빠른 판단.** 예·아니요 질문과 단일 선택 문제는 판단 모델이 처리합니다. 같은 화면에서 OpenAI Decisions API의 형식 지정 판단 5건은 736밀리초, Responses API의 첫 텍스트 응답은 2,619밀리초가 걸렸습니다. 단일 측정이며 벤치마크 결과는 아닙니다.
- **생성과 동시에 위험 검사.** 응답 전체를 기다리지 않고 명령이 한 줄씩 도착할 때마다 평가합니다.

발화 종료부터 피드백, 첫 동작, 첫 답변까지 걸린 시간은 [BENCHMARKS.md](BENCHMARKS.md)를 참고하세요. `make bench-speed`로 모델과 네트워크 없이 측정하며 페이지는 저장소에 커밋한 원본 결과에서 생성합니다.

<a name="freefall-compared"></a>

## Freefall과 다른 제품 비교

<p align="center">
  <img src="assets/freefall-feature-compare.png" alt="아래 세 제품의 소스 공개, 모델, 플랫폼, 요금 비교. Freefall은 MIT 라이선스로 모든 모델을 지원하며 macOS에서 모델 사용료만 부담합니다.">
</p>

| 항목 | Freefall | OpenAI Skydive | HeyClicky |
|---|---|---|---|
| 오픈 소스 | 예, MIT | 아니요 | 아니요(과거 MIT 스냅샷 있음) |
| 모델 | OpenAI, Anthropic, Gemini, OpenRouter, 로컬 등 자유롭게 선택 | OpenAI만 지원 | 공급사 지정 |
| 플랫폼 | macOS, Windows와 Linux는 미리 보기 | macOS | macOS 및 Windows |
| 요금 | 무료, 모델 사용료 별도 | ChatGPT Pro 월 100달러부터 | 무료 등급, 20달러 및 100달러 요금제 |

다른 제품 정보는 2026년 12월 기준입니다.

<a name="command-grammar"></a>

## 명령어 문법

```
move X Y            click X Y [left|right|middle] [xN]     double X Y
drag X1 Y1 X2 Y2    scroll X Y DX DY                        type "text"
press KEY[+KEY]     hold KEY | release KEY                  wait MS
hold mouse [left|right|middle] | release mouse
inspect X Y W H     say "short spoken reply"                done "summary"
task add "..." | task activate ID | task done ID | note "..."
point "Click the \"Apply\" button"   (포인터 기능 설정 시)
press #N            type #N "text"      focus #N             (접근성 요소 N)
open "Safari"       open "Downloads"                        (앱 또는 폴더 열기)
open "https://example.com"   open "mailto:hello@example.com"  (Mac 앱에서 웹 페이지 열기 또는 메일 초안 작성)
point X Y ["label"] | point #N ["label"]                     (가이드 모드에서 표시만 하고 조작하지 않음)
circle X Y R        arrow X1 Y1 X2 Y2   highlight X Y W H    clear   (오버레이에 그리기)
```

**즉시 명령.** 백엔드가 다음 요청을 먼저 대조하고 모델 호출 없이 위 명령을 같은 안전 검사와 모드로 처리합니다.

| 음성 또는 텍스트 입력 | 실행 내용 |
|---|---|
| scroll up / down [N], scroll down a bit | 포인터 위치(눌러서 말하기) 또는 화면 중앙에서 `scroll` |
| next tab, previous tab | `press control+tab`, `press control+shift+tab`(다음 탭, 이전 탭) |
| zoom in, zoom out | `press cmd+=`, `press cmd+-`(확대, 축소) |
| press cmd+t, press return | `press ...`(지정한 단축키나 Return 누르기) |
| click, double click, right click | 말하기 단축키(기본 ⌃Space)를 놓을 때의 포인터 위치에서 클릭 |
| type hello, type "see you at 5, ok" | `type "..."`(작업 지시처럼 보이는 텍스트는 따옴표로 감싸기) |
| open Safari, open the Downloads folder | `open "..."`. 백그라운드는 포커스 변경 없이 열고 직접 제어는 앞으로 가져오며 모의 실행은 이름만 확인 |
| open example.com, open github.com/trending | Mac 앱이 도메인에 `https://`를 붙여 기본 브라우저로 엽니다. 비공개 모드에서는 해당 브라우저를 공유해야 합니다. |
| open mailto:hello@example.com?subject=Hello%20there | 기본 메일 앱에서 초안을 만듭니다. `subject`와 `body`만 지원합니다. 비공개 모드에서는 초안 작성을 거부합니다. |
| again, a little more | 15초 이내에 직전 스크롤 거리 전체 또는 절반만큼 반복 |

macOS의 `open`은 Mac 언어와 다른 현지화 표시 이름도 지원합니다. 파일명과 실행 중인 앱을 먼저 확인한 뒤 일반 응용 프로그램 폴더에서 이름과 번들 ID를 찾습니다. 다른 앱의 파일명, 번들 ID, Info.plist 이름이 번역된 이름보다 우선합니다. 같은 순위에 여러 앱이 일치하면 아무것도 열지 않습니다. 정확한 파일명이나 번들 ID를 쓰세요. 비공개 모드에서 `open`은 어떤 이름을 쓰든 공유 중인 앱만 엽니다.

좌표는 스크린샷 픽셀 단위이며 실행기가 화면 포인트로 변환합니다. 앱 하나만 대상으로 할 때는 매번 접근성 요소를 `#N`으로 나열해 모델이 번호로 조작할 수 있습니다. 실행 직전에 요소를 다시 확인하고 변경됐으면 거부합니다.

0–1000 격자를 쓰는 모델에서는 가이드가 펜과 마커의 각 점을 스크린샷에 맞게 조정하고 상자, 강조, 타원, 지우개 영역을 화면 안으로 자릅니다. 선이나 화살표 양 끝이 같은 픽셀이면 거부합니다.

<a name="what-leaves-your-computer"></a>

## 컴퓨터 밖으로 전송되는 데이터

다른 화면 에이전트와 마찬가지로 Freefall은 실행 중 선택한 모델로 화면을 전송합니다. 첫 프레임 전송 전에 “실행 중 화면과 음성, 사용 중인 앱의 텍스트를 선택한 제공 업체에 보냅니다”라는 안내를 표시하고 한 번 동의를 받습니다. 연결 중에는 메뉴 막대에 작업 시 “화면 → OpenAI”, 대기 시 “요청할 때 OpenAI와 공유”, 중계 서비스 사용 시 “OpenRouter(Google 모델)”처럼 전송 대상을 표시합니다.

| 데이터 | 전체 화면(기본값) | 비공개 모드(앱 하나) |
|---|---|---|
| 화면 | 사용 중인 모니터의 모든 창 | 해당 앱 창만 표시하고 나머지는 검게 처리 |
| 음성 | 말하기 단축키(기본 ⌃Space)를 누르는 동안 또는 Live가 켜진 내내 | 동일 |
| 접근성 텍스트 | 조작 중인 앱에서 비밀번호 필드 제외 | 해당 앱만, 비밀번호 필드 제외 |

| 수신자 | 내용 | 빈도 |
|---|---|---|
| 선택한 모델(OpenRouter, OpenAI, Anthropic, Google, DeepSeek) | 최신 화면, 작업, 접근성 텍스트, 현재 앱 메모 | 계획 주기마다 한 번 |
| Live 모델(기본 Google 또는 OpenAI) | 음성과 화면 | Live 사용 중 발화 시 초당 약 한 프레임 |
| DeepSeek(선택된 모델이며 OpenAI 키를 저장하지 않고 로컬 음성 모델도 선택하지 않은 경우) | 눌러서 말하기 오디오 | 말하기 키를 누를 때마다 |
| OpenAI(키가 저장된 경우) | 눌러서 말하기 오디오(로컬 음성 모델 선택 시 제외), 안전 검사용 동작 및 화면 | 말하기 키를 누를 때마다, 클릭이나 텍스트 입력 시마다 |

로컬 모델을 사용하면 데이터를 Mac에 보관할 수 있습니다. Settings > Privacy에서 전체 화면과 비공개 모드를 전환합니다.

<a name="safety"></a>

## 안전 기능

Freefall은 작업 방해를 최소화하며 언제든지 중지할 수 있습니다.

- **앱의 기본값은 백그라운드입니다.** 포인터를 움직이지 않고 앱을 조작합니다. 모의 실행(계획만 생성)과 직접 제어(실제 마우스와 키보드 사용, Settings에서 별도 허용)로 바로 전환할 수 있습니다. CLI는 `--live`를 지정하고 확인해야 실제 실행됩니다.
- **되돌릴 수 없는 작업 전에 확인합니다.** 메시지나 메일 전송, 삭제, 구매, 결제, 인증 정보 입력 전에 확인하며 나머지는 묻지 않습니다. Settings > Safety에서 확인을 모두 끌 수 있습니다.
- **Esc 두 번으로 모두 중지합니다.** 1초 안에 두 번 누르면 눌린 키도 해제됩니다. 이를 감지할 수 없으면 `--live`가 시작되지 않습니다.
- **사용자 입력이 우선합니다.** CLI와 앱의 직접 제어 및 모의 실행에서는 마우스를 움직이거나 타이핑하면 에이전트가 멈춥니다. 백그라운드에서는 다른 앱을 계속 사용할 수 있고 Esc 두 번으로 중지합니다. 게임패드나 머리 포인터 등 보조 장치를 사용하면 Settings > Safety > Pointer tolerance를 Assistive로 설정하세요. 포인터 흔들림은 무시하고 의도적인 움직임, 클릭, 키 입력으로 제어권을 돌려받습니다.
- **비밀번호 보호.** 비밀번호와 보안 필드의 값을 읽거나 보내지 않습니다.
- **원격 측정 없음.** 시간 기록은 로컬 `runs/`에만 저장합니다. 화면은 선택한 모델 제공 업체에만 보냅니다. 원치 않으면 로컬 모델을 사용하세요.
- **MCP는 로컬 전용입니다.** HTTP는 `127.0.0.1`에 바인딩되며 Bearer 토큰이 필요합니다. 토큰 소지자는 같은 백엔드와 화면을 볼 수 있으므로 신뢰하는 클라이언트에만 공유하세요.

보안 취약점은 비공개로 신고해 주세요. [SECURITY.md](SECURITY.md)를 참고하세요.

<a name="faq"></a>

## 자주 묻는 질문

**API 키가 필요한가요?** 체험에는 필요 없습니다. Demo는 오프라인 시나리오로 실행되며 Ollama 로컬 모델도 키 없이 쓸 수 있습니다. 실제 사용 시 OpenRouter 키 하나로 대부분의 모델을 이용하거나 OpenAI, Anthropic, Gemini 키를 직접 사용할 수 있습니다.

**키는 어디에 저장되나요?** 앱은 로그인 키체인에 저장하고 필요한 키(선택한 모델, Live 모델, 음성용 OpenAI 키)만 앱이 시작한 백엔드 프로세스의 환경 변수로 전달합니다. 직접 시작한 백엔드와 CLI는 사용자 환경 변수를 읽습니다. 파일이나 로그에 키를 쓰지 않으며 서비스 오류에 포함된 키도 표시하거나 기록하기 전에 제거합니다.

**Mac 밖으로 무엇이 전송되나요?** 실행 중 전체 화면(비공개 모드는 한 앱의 창), 말하기 단축키(기본 ⌃Space)를 누르거나 Live가 켜진 동안의 음성, 사용 중인 앱의 텍스트를 선택한 업체로 보냅니다. [컴퓨터 밖으로 전송되는 데이터](#what-leaves-your-computer)를 참고하세요. 원격 측정은 없습니다. 기기 내에서만 처리하려면 로컬 모델을 선택하세요.

**마우스를 직접 움직이나요?** Settings에서 허용한 직접 제어 모드에서만 움직입니다. 모의 실행은 입력을 보내지 않고 백그라운드는 포인터를 움직이지 않습니다. 모든 모드에서 Esc 두 번으로 중지합니다.

**`network (cache write failed)` 메시지가 `freefall models`에 나타나는 이유는 무엇인가요?** 목록은 최신이지만 오프라인용 저장에 실패했습니다. `catalog` 폴더(설정한 `data_dir` 아래)에 쓰기 권한이 있는지 확인한 뒤 `--refresh`로 다시 시도하세요.

**Xcode가 필요한가요?** 아니요. 명령줄 도구만으로 빌드와 테스트가 가능합니다.

**앱에서 백엔드를 찾을 수 없다고 합니다.** Freefall 폴더에서 `make app`을 실행해 위치를 기록하고 Retry를 누르세요. `make doctor`로 다른 누락 항목을 확인할 수 있습니다.

**Windows나 Linux도 지원하나요?** 현재 미리 보기 단계입니다. Freefall은 macOS 14 이상을 지원하며 v0.2.0부터 Windows(미서명 MSI)와 Linux(X11 및 Wayland용 AppImage) 미리 보기를 [릴리스 페이지](https://github.com/walidboulanouar/freefall/releases)에서 제공합니다. 두 버전 모두 실제 기기에서 검증이 더 필요하므로 문제를 발견하면 알려 주세요.

<a name="roadmap"></a>

## 로드맵

- 직접 빌드할 필요 없이 서명 및 공증된 앱 제공
- MCP 서버 도구 확장 및 원격 백엔드 지원
- 모델 제공 업체와 판단 백엔드 추가
- 모델별 지연 시간 벤치마크 공개

<a name="contributing"></a>

## 기여하기

풀 리퀘스트를 환영합니다. 테스트는 네트워크나 실제 입력 없이 오프라인으로 실행됩니다. 환경 설정과 사용자 기기의 안전을 위한 규칙은 [CONTRIBUTING.md](CONTRIBUTING.md)를 읽어 주세요.

```bash
make test                     # Python 테스트 후 Swift 테스트 실행, macOS CI와 동일
```

<a name="license"></a>

## 라이선스

MIT 라이선스입니다. [LICENSE](LICENSE)를 참고하세요.

선택적 포인터 기능은 Steelman Labs의 [Dexter-1 0.8B](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B)와 통신합니다. 모델과 [서버 코드](https://github.com/Steelman-Labs/dexter)는 Apache 2.0 라이선스입니다. 둘 다 포함되지 않으므로 서버는 직접 실행해야 합니다.
