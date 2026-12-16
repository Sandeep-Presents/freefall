import Foundation
import FreefallClient
import Testing
@testable import FreefallCore
@testable import FreefallApp

@MainActor
struct LiveProviderTests {
    @Test func liveProviderPersistsWithoutChangingThePlannerOrStartingLive() {
        let state = onboardingState()
        state.provider = ChatGPTPlan.providerName
        state.model = "default"
        let accepted = state.consent.stored
        var applied = 0
        state.applyBrainSettings = { applied += 1 }
        #expect(state.liveChoice == .gemini)
        #expect(state.keyAccountsForBrain == ["GEMINI_API_KEY", "OPENAI_API_KEY"])
        state.liveChoice = .openAI
        #expect(state.liveProvider == "openai-realtime:gpt-realtime-2.1")
        #expect(state.provider == ChatGPTPlan.providerName && state.model == "default")
        #expect(state.consent.stored == accepted)
        #expect(state.recipients(includeLive: true) == ["OpenAI"])
        #expect(state.keyAccountsForBrain == ["OPENAI_API_KEY"])
        #expect(!state.live && !state.wantsLive && state.session == nil)
        #expect(AppState(store: state.defaults).liveChoice == .openAI)
        state.liveChoice = .openAI
        #expect(applied == 1)
        state.liveChoice = .gemini
        #expect(applied == 2 && state.liveProvider == LiveProviders.appDefault)
        #expect(state.shownRecipients == ["OpenAI"])
        #expect(state.recipients(includeLive: true).contains("Google"))
        #expect(!state.consent.covers(state.recipients(includeLive: true)))
    }

    @Test func liveProviderKeepsExistingModelOverridesAndAvoidsUnneededRestarts() {
        let state = onboardingState()
        state.defaults.set("realtime:custom", forKey: "liveProvider")
        let loaded = AppState(store: state.defaults)
        var applied = 0
        loaded.applyBrainSettings = { applied += 1 }
        #expect(loaded.liveChoice == .openAI)
        loaded.liveChoice = .openAI
        #expect(loaded.liveProvider == "realtime:custom")
        loaded.provider = "Gemini"  // The planner already needs this key.
        loaded.liveChoice = .gemini
        #expect(loaded.liveChoice == .gemini && applied == 0)
    }

    @Test func liveProviderCannotChangeDuringUseOrConsent() {
        let state = onboardingState()
        state.applyBrainSettings = { Issue.record("Unexpected restart") }
        state.live = true
        state.liveChoice = .openAI
        state.live = false
        state.wantsLive = true
        state.liveChoice = .openAI
        state.wantsLive = false
        state.listening = true
        state.liveChoice = .openAI
        state.listening = false
        state.status = .connecting
        state.liveChoice = .openAI
        state.status = .connected
        state.brainSession = "current"
        state.tasks = [TaskRecord(id: "1", run: "current/1", title: "Busy", state: "queued", started: Date(), mode: "background")]
        state.liveChoice = .openAI
        state.tasks[0].state = "active"
        state.liveChoice = .openAI
        state.tasks.removeAll()
        state.pendingText = ["Waiting for a connection"]
        state.liveChoice = .openAI
        #expect(state.liveChoice == .gemini)
    }

    @Test func unfinishedHistoryFromAnEarlierSessionDoesNotLockThePicker() {
        let state = onboardingState()
        state.status = .connected
        state.brainSession = "current"
        state.tasks = [
            TaskRecord(id: "1", run: "previous/1", title: "Old", state: "active", started: Date(), mode: "background"),
            TaskRecord(id: "2", run: "previous/2", title: "Older", state: "queued", started: Date(), mode: "background"),
        ]
        #expect(state.canChangeLiveProvider)
        state.liveChoice = .openAI
        #expect(state.liveChoice == .openAI)
        #expect(state.tasks.map(\.state) == ["active", "queued"])
    }

    @Test func externalLiveServersKeepTheirOwnKeysAndSession() {
        let state = onboardingState()
        state.applyBrainSettings = { Issue.record("An external brain manages its own keys") }
        state.brainURL = "wss://brain.example.com/v1/session"
        #expect(!state.liveUsesKeychain)
        state.liveChoice = .openAI
        #expect(state.liveChoice == .openAI && state.session == nil)

        state.brainURL = Freefall.defaultBrainURL
        state.autoStartBrain = false
        #expect(!state.liveUsesKeychain)
        state.autoStartBrain = true
        #expect(state.liveUsesKeychain)
        let session = ClientSession(config: SessionConfig())
        state.session = session  // a local server the app did not start
        state.status = .connected
        #expect(!state.liveUsesKeychain)
        state.liveChoice = .gemini
        #expect(state.liveChoice == .gemini && state.session === session)
    }

    @Test func liveFailureShowsGuidanceWithoutEchoingTheBackendError() {
        let state = onboardingState()
        let session = ClientSession(config: SessionConfig())
        state.session = session
        state.wire(session)
        state.applyBrainSettings = { Issue.record("An external brain manages its own keys") }
        state.live = true
        state.liveDetail = "Starting"
        session.events.liveState(LiveState(on: false, error: "ProviderError: no Gemini API key (set GEMINI_API_KEY)"))
        #expect(!state.live && state.liveDetail == nil)
        #expect(state.liveProblem == "Gemini key missing · Settings → Models")
        state.liveChoice = .openAI
        #expect(state.liveProblem == nil)
        state.live = true
        session.events.liveState(LiveState(on: false, error: "ProviderError: no openai API key"))
        #expect(state.liveProblem == "OpenAI key missing · Settings → Models")
        state.live = true
        session.events.liveState(LiveState(on: false, error: "Unexpected error with secret text"))
        #expect(state.liveProblem == "Live failed · Check Settings → Models")
        state.live = true
        session.events.liveState(LiveState(on: true, provider: state.liveProvider, fps: 1))
        #expect(state.live && state.liveProblem == nil)
        state.endLive(notify: false)
        session.events.liveState(LiveState(on: false, error: "late error"))
        #expect(state.liveProblem == nil)
    }

    @Test func onlyTheMatchingKeyClearsMissingKeyGuidance() {
        let state = onboardingState()
        state.provider = ChatGPTPlan.providerName
        state.liveProblem = "Gemini key missing · Settings → Models"
        state.keySaved(account: "OPENAI_API_KEY")
        #expect(state.liveProblem != nil)
        state.keySaved(account: "GEMINI_API_KEY")
        #expect(state.liveProblem == nil)
        #expect(state.provider == ChatGPTPlan.providerName && !state.live && state.session == nil)
    }
}
