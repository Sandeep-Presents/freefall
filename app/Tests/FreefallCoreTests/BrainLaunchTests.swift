import Foundation
import Testing
@testable import FreefallCore

@Suite struct BrainLaunchTests {
    static let fake = "sk-or-v1-" + String(repeating: "x", count: 16)  // synthetic, built at runtime
    @Test func providerSpecUsesModelOrDefault() {
        #expect(BrainLaunch.spec(provider: "OpenRouter", model: "google/gemini-3.1-flash-lite") == "openrouter:google/gemini-3.1-flash-lite")
        #expect(BrainLaunch.spec(provider: "Anthropic", model: "  ") == "anthropic:claude-haiku-5-5")
        #expect(BrainLaunch.spec(provider: "Local", model: "llava") == "ollama:llava")
        #expect(BrainLaunch.spec(provider: "Demo", model: "") == "fake:demo")
        #expect(BrainLaunch.spec(provider: "openai", model: "gpt-6-luna") == "openai:gpt-6-luna")
        #expect(BrainLaunch.keyAccounts == ["OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY",
                                            "DEEPSEEK_API_KEY"])
        #expect(BrainLaunch.spec(provider: "DeepSeek", model: "") == "deepseek:deepseek-flash")
        #expect(BrainLaunch.provider(named: "Demo").keyAccount == nil)
    }

    @Test func brainGetsTheSelectedProvidersKeyNotEveryKey() {
        #expect(BrainLaunch.brainKeyAccounts(provider: "OpenRouter", liveProvider: "gemini-live:gemini-4-live")
            == ["OPENROUTER_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY"])
        #expect(BrainLaunch.brainKeyAccounts(provider: "Anthropic", liveProvider: "openai-realtime:gpt-realtime")
            == ["ANTHROPIC_API_KEY", "OPENAI_API_KEY"])
        #expect(BrainLaunch.brainKeyAccounts(provider: "Demo", liveProvider: "gemini-live:x") == ["GEMINI_API_KEY", "OPENAI_API_KEY"])
        #expect(!BrainLaunch.brainKeyAccounts(provider: "OpenAI", liveProvider: "openai:x").contains("OPENROUTER_API_KEY"))
    }

    @Test func childEnvironmentCarriesKeysAndOnlyTheirNames() {
        let env = BrainLaunch.childEnvironment(base: ["PATH": "/usr/bin", "OPENAI_API_KEY": "inherited"],
                                               keys: ["OPENROUTER_API_KEY": Self.fake, "OPENAI_API_KEY": ""])
        #expect(env["OPENROUTER_API_KEY"] == Self.fake)
        #expect(env["OPENAI_API_KEY"] == "inherited")  // an empty Keychain value never blanks the environment
        #expect(env["FREEFALL_APP_KEYS"] == "OPENROUTER_API_KEY")
        #expect(env["FREEFALL_EXIT_WITH_APP"] == "1" && env["PYTHONUNBUFFERED"] == "1" && env["PATH"] == "/usr/bin")
        #expect(BrainLaunch.childEnvironment(base: [:], keys: [:])["FREEFALL_APP_KEYS"] == "")
    }

    @Test func ownerTokenIsFreshAndOnlyInTheChildEnvironment() {
        let a = BrainLaunch.newOwnerToken(), b = BrainLaunch.newOwnerToken()
        #expect(a.count == 64 && b.count == 64 && a != b)
        #expect(a.allSatisfy { $0.isHexDigit })
        let env = BrainLaunch.childEnvironment(base: ["PATH": "/usr/bin"], keys: [:], ownerToken: a)
        #expect(env[BrainLaunch.ownerTokenEnv] == a)
        // A token inherited from the app's own environment never reaches a brain.
        let stale = BrainLaunch.childEnvironment(base: [BrainLaunch.ownerTokenEnv: b], keys: [:])
        #expect(stale[BrainLaunch.ownerTokenEnv] == nil)
        #expect(BrainLaunch.childEnvironment(base: [BrainLaunch.ownerTokenEnv: b], keys: [:], ownerToken: a)[BrainLaunch.ownerTokenEnv] == a)
    }

    @Test func keyFingerprintChangesWithTheKey() {
        let a = BrainLaunch.fingerprint(["OPENROUTER_API_KEY": "one"])
        #expect(a == BrainLaunch.fingerprint(["OPENROUTER_API_KEY": "one", "OPENAI_API_KEY": ""]))
        #expect(a != BrainLaunch.fingerprint(["OPENROUTER_API_KEY": "two"]))
        #expect(a != BrainLaunch.fingerprint([:]))
    }

    @Test func externalBrainNoteSaysKeysStayInTheApp() {
        let n = BrainLaunch.externalBrainNote(brainURL: "ws://127.0.0.1:8765/v1/session", provider: "OpenRouter", keySaved: true)
        #expect(n.contains("already running") && n.contains("started outside the app") && n.contains("OPENROUTER_API_KEY"))
        #expect(!BrainLaunch.externalBrainNote(brainURL: "u", provider: "OpenRouter", keySaved: false).contains("outside the app"))
        #expect(!BrainLaunch.externalBrainNote(brainURL: "u", provider: "Demo", keySaved: true).contains("key"))
    }

    @Test func redactScrubsKeysAndTokenShapes() {
        let key = "plain-synthetic-value-42"
        let t = BrainLaunch.redact("bad \(key) Bearer abcdef123456 sk-or-v1-abcdef123 ?key=AIzaXYZ&alt=sse", secrets: [key, "short"])
        #expect(!t.contains(key) && !t.contains("abcdef123456") && !t.contains("sk-or") && !t.contains("AIzaXYZ"))
        #expect(t.contains("Bearer [redacted]") && t.contains("alt=sse") && t.hasPrefix("bad "))
    }

    @Test func demoModelAlwaysGetsADryRun() {
        // Demo picked with Drive allowed: the scripted click and typing must stay a dry run
        // (or Guide, which never acts and refuses those lines in the executor).
        for requested in InputMode.allCases {
            for consent in [false, true] {
                #expect(BrainLaunch.effectiveMode(requested: requested, provider: "Demo", driveConsent: consent)
                        == (requested == .guide ? .guide : .dryRun))
            }
        }
        #expect(BrainLaunch.provider(named: "Demo").scripted)
        #expect(BrainLaunch.providers.filter(\.scripted).map(\.name) == ["Demo"])
        // Real models keep the requested mode; Drive still needs consent.
        #expect(BrainLaunch.effectiveMode(requested: .drive, provider: "OpenAI", driveConsent: true) == .drive)
        #expect(BrainLaunch.effectiveMode(requested: .drive, provider: "OpenAI", driveConsent: false) == .background)
        #expect(BrainLaunch.effectiveMode(requested: .background, provider: "Local", driveConsent: false) == .background)
        #expect(BrainLaunch.effectiveMode(requested: .dryRun, provider: "Gemini", driveConsent: true) == .dryRun)
    }

    @Test func onlyLocalURLsAreStarted() {
        let a = BrainLaunch.localEndpoint("ws://127.0.0.1:8765/v1/session")
        #expect(a?.host == "127.0.0.1" && a?.port == 8765)
        let b = BrainLaunch.localEndpoint("ws://localhost:9000/v1/session")
        #expect(b?.host == "127.0.0.1" && b?.port == 9000)
        #expect(BrainLaunch.localEndpoint("ws://localhost/v1/session")!.port == 8765)
        #expect(BrainLaunch.localEndpoint("wss://brain.example.com/v1/session") == nil)
        #expect(BrainLaunch.localEndpoint("not a url") == nil)
    }

    let app = "/src/freefall/app/build/Freefall.app"

    func command(_ install: BrainLaunch.Install?, files: Set<String>) throws -> BrainLaunch.Command {
        try BrainLaunch.command(install: install, bundlePath: app, uvCandidates: ["/u/.local/bin/uv", "/opt/homebrew/bin/uv"],
                                host: "127.0.0.1", port: 8765, providerSpec: "fake:demo", exists: { files.contains($0) })
    }

    @Test func prefersRecordedVenvThenVenvNextToTheApp() throws {
        #expect(BrainLaunch.rootNextTo(bundlePath: app) == "/src/freefall")
        let recorded = try command(.init(python: "/x/.venv/bin/python", root: "/x"), files: ["/x/.venv/bin/python", "/x/pyproject.toml"])
        #expect(recorded.executable == "/x/.venv/bin/python")
        #expect(recorded.arguments == ["-m", "freefall.cli", "serve", "--host", "127.0.0.1", "--port", "8765", "--provider", "fake:demo"])
        let near = try command(nil, files: ["/src/freefall/pyproject.toml", "/src/freefall/.venv/bin/python"])
        #expect(near.executable == "/src/freefall/.venv/bin/python")
    }

    @Test func prefersTheBrainBundledInTheApp() throws {
        let bundled = BrainLaunch.bundledPython(bundlePath: app)
        #expect(bundled == "/src/freefall/app/build/Freefall.app/Contents/Resources/brain/python/bin/python3")
        // Even with a recorded venv and a repo next to the app, the DMG build uses its own brain.
        let cmd = try command(.init(python: "/x/.venv/bin/python", root: "/x"),
                              files: [bundled, "/x/.venv/bin/python", "/x/pyproject.toml", "/src/freefall/pyproject.toml"])
        #expect(cmd.executable == bundled && cmd.bundled)
        #expect(cmd.arguments == ["-I", "-B", "-u", "-m", "freefall.cli", "serve", "--host", "127.0.0.1",
                                  "--port", "8765", "--provider", "fake:demo"])
        // Without it, the source-build order is unchanged and not marked bundled.
        let venv = try command(.init(python: "/x/.venv/bin/python", root: "/x"), files: ["/x/.venv/bin/python", "/x/pyproject.toml"])
        #expect(venv.executable == "/x/.venv/bin/python" && !venv.bundled && venv.arguments.first == "-m")
    }

    @Test func aDamagedBundledBrainAsksForAFreshDownload() {
        let tail = "ModuleNotFoundError: No module named 'websockets'"
        #expect(BrainLaunch.explain(logTail: tail, port: 8765, bundled: true).contains("Download Freefall again"))
        #expect(BrainLaunch.explain(logTail: "dyld: Library not loaded: @executable_path/../lib/libpython3.13.dylib",
                                    port: 8765, bundled: true).contains("Download Freefall again"))
        #expect(BrainLaunch.explain(logTail: tail, port: 8765).contains("make app"))  // source builds keep their fix
        #expect(BrainLaunch.explain(logTail: "error: port 8765 is already in use.", port: 8765, bundled: true).hasPrefix("Port 8765"))
    }

    @Test func theBundledBrainGetsTheVoiceArgumentsToo() throws {
        let bundled = BrainLaunch.bundledPython(bundlePath: app)
        let cmd = try BrainLaunch.command(
            install: nil, bundlePath: app, uvCandidates: [], host: "127.0.0.1", port: 8765, providerSpec: "fake:demo",
            extraArguments: BrainLaunch.Voice(local: true, language: "es").serveArguments, exists: { $0 == bundled })
        #expect(cmd.bundled && Array(cmd.arguments.prefix(3)) == ["-I", "-B", "-u"])
        #expect(Array(cmd.arguments.suffix(4)) == ["--stt", "whisper-local", "--stt-language", "es"])
    }

    @Test func voiceSettingsBecomeServeArguments() throws {
        #expect(BrainLaunch.Voice().serveArguments == [])
        #expect(BrainLaunch.Voice(local: true).serveArguments == ["--stt", "whisper-local"])
        #expect(BrainLaunch.Voice(local: true, language: "es").serveArguments
            == ["--stt", "whisper-local", "--stt-language", "es"])
        #expect(BrainLaunch.Voice(language: "ja").serveArguments == ["--stt-language", "ja"])
        // A stored value that is not a known code never reaches the command line.
        #expect(BrainLaunch.Voice(language: "--provider").serveArguments == [])
        #expect(BrainLaunch.Voice(language: "xx").serveArguments == [])
        #expect(BrainLaunch.Voice.localURL.hasPrefix("http://127.0.0.1:"))
        let codes = BrainLaunch.Voice.languages.map(\.code)
        for c in ["es", "fr", "de", "pt", "ar", "hi", "zh", "ja", "ko", "ru"] { #expect(codes.contains(c)) }
        let cmd = try BrainLaunch.command(
            install: .init(python: "/x/.venv/bin/python", root: "/x"), bundlePath: app, uvCandidates: [],
            host: "127.0.0.1", port: 8765, providerSpec: "fake:demo",
            extraArguments: BrainLaunch.Voice(local: true, language: "fr").serveArguments,
            exists: { ["/x/.venv/bin/python", "/x/pyproject.toml"].contains($0) })
        #expect(Array(cmd.arguments.suffix(4)) == ["--stt", "whisper-local", "--stt-language", "fr"])
    }

    @Test func disclosureSaysVoiceStaysLocalOnlyWhenTheBrainReportsIt() throws {
        // Only the connected brain's report counts: not the setting, not our launch flags.
        #expect(BrainLaunch.Voice.staysLocal(brainReported: true))
        #expect(!BrainLaunch.Voice.staysLocal(brainReported: false))
        #expect(!BrainLaunch.Voice.staysLocal(brainReported: nil))  // not connected yet, or an older brain
        // session.created carries it; older brains leave it out.
        let new = try JSONDecoder().decode(SessionCreated.self, from: Data(#"{"session":"s","brain":"b","voice_local":true}"#.utf8))
        #expect(BrainLaunch.Voice.staysLocal(brainReported: new.voice_local))
        let old = try JSONDecoder().decode(SessionCreated.self, from: Data(#"{"session":"s","brain":"b"}"#.utf8))
        #expect(old.voice_local == nil && !BrainLaunch.Voice.staysLocal(brainReported: old.voice_local))

    }

    @Test func passesTheSpeechToTextChoice() throws {
        let c = try BrainLaunch.command(install: .init(python: "/x/py", root: "/x"), bundlePath: app, uvCandidates: [],
                                        host: "127.0.0.1", port: 1, providerSpec: "fake:demo",
                                        extraArguments: BrainLaunch.Voice(local: true, model: LocalSpeechModel.all[0].id).serveArguments,
                                        exists: { $0 == "/x/py" })
        #expect(Array(c.arguments.suffix(4)) == ["--provider", "fake:demo", "--stt", "parakeet:v3"])
    }

    @Test func fallsBackToUvThenExplains() throws {
        let uv = try command(nil, files: ["/src/freefall/pyproject.toml", "/opt/homebrew/bin/uv"])
        #expect(uv.executable == "/opt/homebrew/bin/uv")
        #expect(Array(uv.arguments.prefix(5)) == ["run", "--quiet", "--project", "/src/freefall", "python"])
        #expect(throws: BrainLaunch.LaunchError.notInstalled) { try command(nil, files: ["/opt/homebrew/bin/uv"]) }
        #expect(throws: BrainLaunch.LaunchError.notInstalled) { try command(.init(python: "/gone/python"), files: []) }
    }

    @Test func explainsCommonFailuresInPlainWords() {
        #expect(BrainLaunch.explain(logTail: "ModuleNotFoundError: No module named 'websockets'", port: 8765).contains("make app"))
        #expect(BrainLaunch.explain(logTail: "error: port 8765 is already in use.", port: 8765).hasPrefix("Port 8765 is taken"))
        #expect(BrainLaunch.explain(logTail: "PermissionError: ~/.freefall must be private (0700)", port: 1).contains("chmod 700"))
        #expect(BrainLaunch.explain(logTail: "boom\nValueError: bad provider\n\n", port: 1) == "The brain stopped: ValueError: bad provider")
        #expect(BrainLaunch.explain(logTail: "", port: 1).contains("brain.log"))
    }

    /// "config.toml" in Settings: the app-managed brain starts without
    /// --provider, so the file decides the planner (#800).
    @Test func configFileChoiceLeavesTheProviderToTheBrain() throws {
        #expect(BrainLaunch.provider(named: "config.toml").fromConfigFile)
        #expect(BrainLaunch.provider(named: "config.toml").keyAccount == nil)
        #expect(!BrainLaunch.keyAccounts.contains("CONFIG_API_KEY"))
        let cmd = try BrainLaunch.command(install: .init(python: "/x/py", root: "/x"), bundlePath: "/src/freefall/app/build/Freefall.app",
                                          uvCandidates: [], host: "127.0.0.1", port: 8765, providerSpec: nil,
                                          exists: { $0 == "/x/py" })
        #expect(cmd.arguments == ["-m", "freefall.cli", "serve", "--host", "127.0.0.1", "--port", "8765"])
        #expect(!cmd.arguments.contains("--provider"))
    }

    @Test func resolveConfigFileResolvesPlannerAndGatewayAndReloadsChanges() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("freefall-config-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let path = dir.appendingPathComponent("config.toml").path
        let example = """
        provider = "openai-compatible:group/vision"

        [base_urls]
        openai-compatible = "http://127.0.0.1:3425/agent/freefall/v1"
        """
        try example.write(toFile: path, atomically: true, encoding: .utf8)
        let first = BrainLaunch.resolveConfigFile(path: path, environment: [:])
        let planner = try #require(first.planner)
        #expect(planner.providerSpec == "openai-compatible:group/vision")
        #expect(planner.vendor == "openai-compatible" && planner.model == "group/vision")
        #expect(planner.baseURL == "http://127.0.0.1:3425/agent/freefall/v1")
        #expect(planner.isLoopbackGateway && planner.configuredBaseURL)
        #expect(planner.recipient == "the gateway at http://127.0.0.1:3425/agent/freefall/v1")
        #expect(first.errorMessage == nil)

        // Editing the file is picked up on the next resolution (brain restart).
        let changed = """
        provider = "openrouter:anthropic/claude-haiku-5.5"

        [base_urls]
        openrouter = "https://gateway.example.test/v1"
        """
        try changed.write(toFile: path, atomically: true, encoding: .utf8)
        let second = try #require(BrainLaunch.resolveConfigFile(path: path, environment: [:]).planner)
        #expect(second.providerSpec == "openrouter:anthropic/claude-haiku-5.5")
        #expect(second.baseURL == "https://gateway.example.test/v1")
        #expect(second.recipient == "OpenRouter (Anthropic model) via the gateway at https://gateway.example.test/v1")
        #expect(second.recipient != planner.recipient)
    }

    @Test func missingOrInvalidConfigIsExplainedBeforeAnyConnection() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("freefall-config-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let missingPath = dir.appendingPathComponent("none.toml").path
        let missing = BrainLaunch.resolveConfigFile(path: missingPath, environment: [:])
        #expect(missing == .missing(path: missingPath))
        #expect(missing.errorMessage?.contains(missingPath) == true)
        #expect(missing.errorMessage?.contains("Create it") == true)

        let path = dir.appendingPathComponent("config.toml").path
        try "provider = \"openai-compatible:x\"\n[base_urls]\nopenai-compatible = \"".write(toFile: path, atomically: true, encoding: .utf8)
        let broken = BrainLaunch.resolveConfigFile(path: path, environment: [:])
        guard case .invalid(_, let reason) = broken else {
            Issue.record("expected invalid, got \(broken)")
            return
        }
        #expect(reason.contains("unterminated") || reason.contains("line"))
        #expect(broken.errorMessage?.contains("invalid") == true)

        // Cleartext HTTP to a non-loopback gateway is refused like the brain does.
        try "provider = \"openai-compatible:x\"\n[base_urls]\nopenai-compatible = \"http://gateway.example.test/v1\"\n"
            .write(toFile: path, atomically: true, encoding: .utf8)
        let cleartext = BrainLaunch.resolveConfigFile(path: path, environment: [:])
        guard case .invalid(_, let why) = cleartext else {
            Issue.record("expected cleartext URL to be rejected")
            return
        }
        #expect(why.contains("cleartext"))
        // Environment overrides match the brain's lookup order.
        let env = BrainLaunch.resolveConfigText(
            "provider = \"fake:demo\"\n", path: path,
            environment: ["FREEFALL_PROVIDER": "openai:gpt-6-luna", "FREEFALL_OPENAI_BASE_URL": "https://proxy.example.test/v1"])
        #expect(env.planner?.providerSpec == "openai:gpt-6-luna")
        #expect(env.planner?.baseURL == "https://proxy.example.test/v1")
        #expect(env.planner?.recipient == "OpenAI via the gateway at https://proxy.example.test/v1")
    }
}
