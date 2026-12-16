import Foundation
import FreefallClient
import FreefallCore
import Testing
@testable import FreefallApp

/// Follow-up to the #435 port: a mode change reconnects Live, and if the
/// brain then fails to start, Live must turn off and close the mic instead of
/// staying on and showing Listening with audio going nowhere.
@MainActor
@Test func liveTurnsOffWhenTheBrainFailsToStartOnReconnect() {
    let state = onboardingState()
    state.autoStartBrain = true
    state.brainURL = "ws://127.0.0.1:8765/v1/session"
    var starts = 0
    state.ensureBrain = { _, done in
        starts += 1
        done(.failed("The brain could not start."))
    }
    state.mode = .background
    state.session = ClientSession(config: SessionConfig())  // an open session, as when Live is on
    state.live = true
    state.consent = Disclosure.Consent(accepted: Set(state.recipients(includeLive: true)))  // Live's company accepted
    state.overlay.model.set(state: .listening)

    state.mode = .guide  // closes the session and reconnects because Live is on

    #expect(starts == 1)
    #expect(state.status == .unreachable("The brain could not start."))
    #expect(!state.live && state.liveDetail == nil)
    #expect(state.overlay.model.state != .listening)
}

/// Without Live the same failure leaves Live off and only reports the brain.
@MainActor
@Test func aFailedBrainStartWithoutLiveChangesNoLiveState() {
    let state = onboardingState()
    state.autoStartBrain = true
    state.brainURL = "ws://127.0.0.1:8765/v1/session"
    state.ensureBrain = { _, done in done(.failed("The brain could not start.")) }
    state.connect()
    #expect(state.status == .unreachable("The brain could not start.") && !state.live)
}

@MainActor
@Test func doubaoLiveIsAnExplicitChoiceForJustTheSeedPlanner() {
    let suite = "ai.freefall.app.doubao-live-choice"
    guard let store = UserDefaults(suiteName: suite) else { return }
    store.removePersistentDomain(forName: suite)
    defer { store.removePersistentDomain(forName: suite) }
    store.set("Doubao", forKey: "provider")
    store.set(BrainLaunch.provider(named: "Doubao").defaultModel, forKey: "model")
    let state = AppState(store: store)
    #expect(!state.doubaoLive && !state.live)
    #expect(state.selectedLiveProvider == LiveProviders.appDefault)
    state.liveProvider = "openai-realtime:gpt-realtime-2.1"
    state.doubaoLive = true
    #expect(!state.live && state.selectedLiveProvider == LiveProviders.doubao)
    #expect(state.keyAccountsForBrain.contains("ARK_API_KEY"))
    #expect(!state.keyAccountsForBrain.contains("GEMINI_API_KEY"))
    let saved = AppState(store: store)
    #expect(!saved.live && saved.usesDoubaoLive)
    saved.live = true
    saved.model = "ep-other"
    #expect(!saved.live && !saved.usesDoubaoLive)
    #expect(saved.selectedLiveProvider == "openai-realtime:gpt-realtime-2.1")
}

@MainActor
@Test func doubaoStopsOnModeChangeAndRespectsLocalSpeech() {
    let state = onboardingState()
    state.provider = "Doubao"
    state.model = BrainLaunch.provider(named: "Doubao").defaultModel
    state.doubaoLive = true
    state.mode = .background
    state.session = ClientSession(config: SessionConfig())
    state.live = true
    var starts = 0
    state.ensureBrain = { _, _ in starts += 1 }
    state.mode = .guide
    #expect(!state.live && state.session == nil && starts == 0)
    state.voiceLocal = true
    state.setLive(true)
    #expect(!state.live && !state.wantsLive && starts == 0)
}
