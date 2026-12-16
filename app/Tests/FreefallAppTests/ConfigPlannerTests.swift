import Foundation
import FreefallCore
import Testing
@testable import FreefallApp

/// #800: the app-managed brain can follow config.toml. Missing/invalid files
/// stop before any brain starts (and so before any frame), and edits are
/// re-resolved on the next connect/restart.
@MainActor
private func configState(_ configText: String?) throws -> (AppState, URL, UserDefaults, String) {
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent("freefall-app-config-\(UUID().uuidString)")
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    let url = dir.appendingPathComponent("config.toml")
    if let configText { try configText.write(to: url, atomically: true, encoding: .utf8) }
    let suite = "ai.freefall.app.config-tests-\(UUID().uuidString)"
    let store = UserDefaults(suiteName: suite)!
    store.removePersistentDomain(forName: suite)
    store.set("config.toml", forKey: "provider")
    store.set("ws://127.0.0.1:8765/v1/session", forKey: "brainURL")
    let state = AppState(store: store, configURL: url, configEnvironment: [:])
    state.keyIsSaved = { _ in false }
    state.autoStartBrain = true
    return (state, dir, store, suite)
}

@Test func configPlannerAcceptsCRLFCommentsAndLiteralStrings() {
    let text = "# managed by the gateway\r\nprovider = 'ollama:demo-model'\r\nmax_turns = 5\r\n"
    guard case .ready(let planner) = BrainLaunch.resolveConfigText(text, path: "/tmp/config.toml") else {
        Issue.record("expected a ready config plan")
        return
    }
    #expect(planner.providerSpec == "ollama:demo-model")
    #expect(planner.vendor == "ollama")
    #expect(planner.model == "demo-model")
    #expect(planner.baseURL == "http://localhost:11434/v1")
}

@MainActor
@Test func configChoiceExplainsMissingFileBeforeStartingTheBrain() throws {
    let (state, dir, store, suite) = try configState(nil)
    defer {
        try? FileManager.default.removeItem(at: dir)
        store.removePersistentDomain(forName: suite)
    }
    var starts = 0
    state.ensureBrain = { _, done in
        starts += 1
        done(.failed("should not start"))
    }
    state.consent = Disclosure.Consent(accepted: Set(state.recipients(includeLive: false)))
    state.provider = "config.toml"  // already stored; refresh now that the state exists
    state.connect()
    #expect(starts == 0)
    #expect(state.providerSpec == nil)
    guard case .missing(let path) = state.configPlan else {
        Issue.record("expected missing plan, got \(String(describing: state.configPlan))")
        return
    }
    #expect(path == state.configURL.path)
    #expect(state.status == .unreachable(state.configPlan?.errorMessage ?? ""))
    #expect(state.brainNote?.contains("No planner config") == true)
    #expect(state.session == nil)
}

@MainActor
@Test func configChoiceShowsGatewayAndPicksUpChangedGatewayOnReload() throws {
    let first = """
    provider = "openai-compatible:group/vision"
    [base_urls]
    openai-compatible = "http://127.0.0.1:3425/agent/freefall/v1"
    """
    let (state, dir, store, suite) = try configState(first)
    defer {
        try? FileManager.default.removeItem(at: dir)
        store.removePersistentDomain(forName: suite)
    }
    state.provider = "config.toml"
    #expect(state.providerSpec == nil)
    #expect(state.recipients(includeLive: false) == ["the gateway at http://127.0.0.1:3425/agent/freefall/v1"])
    #expect(state.notesRecipient == "the gateway at http://127.0.0.1:3425/agent/freefall/v1")
    #expect(state.configPlan?.planner?.providerSpec == "openai-compatible:group/vision")

    var urls: [String] = []
    state.ensureBrain = { url, done in
        urls.append(url)
        done(.failed("test stop"))
    }
    state.consent = Disclosure.Consent(accepted: Set(state.recipients(includeLive: false)))
    state.connect()
    #expect(urls.count == 1)
    // providerSpec is nil: no --provider, so the brain reads the file itself.
    #expect(state.providerSpec == nil)

    // Edit the managed gateway/model and resolve again (next restart/connect).
    try """
    provider = "openai-compatible:group/vision-2"
    [base_urls]
    openai-compatible = "http://127.0.0.1:3435/agent/freefall/v1"
    """.write(to: state.configURL, atomically: true, encoding: .utf8)
    state.connect()
    // A changed gateway is a new recipient: no brain starts until the
    // disclosure names it again.
    #expect(urls.count == 1)
    #expect(state.recipients(includeLive: false) == ["the gateway at http://127.0.0.1:3435/agent/freefall/v1"])
    state.consent.accept(state.shownRecipients)
    state.connect()
    #expect(urls.count == 2)
    #expect(state.providerSpec == nil)
    #expect(state.configPlan?.planner?.model == "group/vision-2")
    #expect(state.configPlan?.planner?.baseURL == "http://127.0.0.1:3435/agent/freefall/v1")

    // A broken file now stops before starting the brain again.
    try "provider = \"\"\n".write(to: state.configURL, atomically: true, encoding: .utf8)
    state.connect()
    #expect(urls.count == 2)
    guard case .invalid = state.configPlan else {
        Issue.record("expected invalid config plan")
        return
    }
    #expect(state.brainNote?.contains("invalid") == true)
}
