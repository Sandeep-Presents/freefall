import Foundation
import FreefallClient
import FreefallCore
import Testing
@testable import FreefallApp
@testable import FreefallClient

/// An AppState with throwaway settings, memory and History, like `onboardingState()`
/// but safe for tests that record tasks or remember them.
@MainActor
private func shortcutState() -> (state: AppState, directory: URL) {
    KeychainStore.service = "ai.freefall.shortcut-tests"  // never the real keys
    let suite = "ai.freefall.app.shortcut-tests-\(UUID().uuidString)"
    let store = UserDefaults(suiteName: suite)!
    store.removePersistentDomain(forName: suite)
    let directory = FileManager.default.temporaryDirectory
        .appendingPathComponent("freefall-shortcut-tests-\(UUID().uuidString)", isDirectory: true)
    let state = AppState(store: store, memory: MemoryStore(directory: directory))
    state.keyIsSaved = { _ in false }
    state.chatgptSignIn = .chatgpt
    state.agentAccounts = [.codex: .signedIn, .claude: .missing, .antigravity: .missing]
    state.speechModel = ""
    state.provider = "OpenAI"
    state.model = "gpt-6-luna"
    state.captureMode = .screen
    state.voiceOn = true
    state.consent = Disclosure.Consent(accepted: Set(state.recipients(includeLive: false)))
    return (state, directory)
}

@MainActor
@Test func shortcutAskDefaultsToDryRunAndReturnsTheFinalAnswer() async throws {
    let before = HistoryStore.enabled
    HistoryStore.enabled = false
    let (state, dir) = shortcutState()
    defer {
        HistoryStore.enabled = before
        try? FileManager.default.removeItem(at: dir)
    }
    state.autoStartBrain = false
    state.brainURL = "ws://127.0.0.1:39999/v1/session"
    // A stand-in connected session already in Dry-run: no socket is opened.
    var cfg = SessionConfig()
    cfg.mode = .dryRun
    cfg.captureEnabled = false
    cfg.inputTap = false
    let session = ClientSession(config: cfg)
    var sent: [Envelope] = []
    session.connection.sentTap = { sent.append($0) }
    state.session = session
    state.status = .connected
    state.forcedMode = nil

    let task = Task { @MainActor in
        await state.shortcutAsk("summarize unread emails", mode: ShortcutMode.dryRun.inputMode, timeout: 2)
    }
    // The request is sent, the task is marked as coming from a Shortcut, and the answer is visible.
    try await Task.sleep(nanoseconds: 100_000_000)
    #expect(sent.map(\.type) == [EventType.inputTextAppend])
    #expect(state.shortcutBusy && state.forcedMode == .dryRun)
    state.taskUpdated(TaskUpdated(taskID: "7", state: "active", title: "summarize unread emails", origin: "user"))
    #expect(state.tasks.first?.source == "Shortcut")
    state.say("3 unread emails: one from Sam.")
    state.taskUpdated(TaskUpdated(taskID: "7", state: "done", title: "summarize unread emails", notes: ["done"]))
    let answer = await task.value
    #expect(answer == "3 unread emails: one from Sam.")
    #expect(state.answer == "3 unread emails: one from Sam.")
    #expect(!state.shortcutBusy && state.forcedMode == nil && state.session === session)
    // The connected session in the requested mode was reused, not replaced: only the
    // request and the memory update went out, with no reconnect.
    #expect(sent.map(\.type) == [EventType.inputTextAppend, EventType.memorySet])
    // Shortcut-started tasks are user tasks and stay in memory (in the temp directory only).
    #expect(state.rememberedTaskIDs.contains("7"))
    #expect(MemoryStore(directory: dir).contents.tasks.contains { $0.text == "summarize unread emails" })
}

@MainActor
@Test func shortcutAskFallsBackToTheDoneSummaryAndRefusesUnsafeOrBusyCalls() async {
    let before = HistoryStore.enabled
    HistoryStore.enabled = false
    let (state, dir) = shortcutState()
    defer {
        HistoryStore.enabled = before
        try? FileManager.default.removeItem(at: dir)
    }
    #expect(await state.shortcutAsk("  ", mode: .dryRun) == "Ask Freefall needs a request.")

    state.consent = Disclosure.Consent()  // first-run disclosure not accepted yet
    #expect(await state.shortcutAsk("open Mail", mode: .dryRun).contains("accept the first-run disclosure"))

    state.consent = Disclosure.Consent(accepted: Set(state.recipients(includeLive: false)))
    // A different mode reconnects through the app's brain seam; a failed start returns the reason.
    state.autoStartBrain = true
    state.brainURL = "ws://127.0.0.1:39999/v1/session"
    state.ensureBrain = { _, done in done(.failed("The brain could not start.")) }
    let failed = await state.shortcutAsk("open Mail", mode: .background, timeout: 1)
    #expect(failed == "The brain could not start.")
    #expect(!state.shortcutBusy && state.forcedMode == nil && state.session == nil)

    // Done summary is returned when there was no say text.
    var cfg = SessionConfig()
    cfg.mode = .dryRun
    cfg.captureEnabled = false
    cfg.inputTap = false
    let session = ClientSession(config: cfg)
    state.session = session
    state.status = .connected
    let task = Task { @MainActor in
        await state.shortcutAsk("count drafts", mode: .dryRun, timeout: 2)
    }
    try? await Task.sleep(nanoseconds: 100_000_000)
    state.taskUpdated(TaskUpdated(taskID: "1", state: "active", title: "count drafts"))
    state.taskUpdated(TaskUpdated(taskID: "1", state: "done", title: "count drafts", notes: ["2 drafts"]))
    #expect(await task.value == "2 drafts")

    // An active task or pending confirmation on the Mac refuses instead of replacing the session.
    state.tasks = [TaskRecord(id: "a", title: "running task", state: "active", started: Date(), mode: "dry-run")]
    #expect(await state.shortcutAsk("open Mail", mode: .background) == "Freefall is busy with another task.")
    #expect(state.session === session && state.status == .connected)
    state.tasks = []
    state.overlay.model.requestConfirm(id: "c1", summary: "Press Send", countdown: 5)
    #expect(await state.shortcutAsk("open Mail", mode: .background) == "Freefall is waiting for a confirmation on the Mac.")
    #expect(state.session === session && state.status == .connected)
    state.overlay.model.answerConfirm(false)
    state.tasks = [TaskRecord(id: "b", title: "queued", state: "active", started: Date(), mode: "dry-run")]
    state.pendingText = ["waiting for the brain"]
    #expect(await state.shortcutAsk("open Mail", mode: .background) == "Freefall is busy with another task.")
    #expect(state.session === session && state.status == .connected)
    state.tasks = []
    state.pendingText = []
}

@MainActor
@Test func shortcutStopEndsARunningAskAndDropsPendingText() async {
    let before = HistoryStore.enabled
    HistoryStore.enabled = false
    let (state, dir) = shortcutState()
    defer {
        HistoryStore.enabled = before
        try? FileManager.default.removeItem(at: dir)
    }
    var cfg = SessionConfig()
    cfg.mode = .dryRun
    cfg.captureEnabled = false
    cfg.inputTap = false
    let session = ClientSession(config: cfg)
    state.session = session
    state.status = .connected
    // Stop before the brain creates a task: the Ask must end at once, not wait for its timeout.
    let task = Task { @MainActor in
        await state.shortcutAsk("open Mail", mode: .dryRun, timeout: 60)
    }
    try? await Task.sleep(nanoseconds: 100_000_000)
    #expect(state.shortcutBusy)
    state.pendingText = ["still waiting for the brain"]
    let clock = ContinuousClock()
    let start = clock.now
    state.shortcutStop()
    let answer = await task.value
    #expect(answer == "Stopped")
    #expect(clock.now - start < .seconds(2))
    #expect(state.pendingText.isEmpty && session.stopped && !state.shortcutBusy)
}

@MainActor
@Test func shortcutIgnoresUnrelatedBrainErrors() async {
    let (state, dir) = shortcutState()
    defer { try? FileManager.default.removeItem(at: dir) }
    // Before our task exists, no brain error ends the Ask; connect/start failures use failPending.
    state.shortcutBusy = true
    state.shortcutResult = nil
    state.shortcutTaskID = nil
    state.shortcutBrainError(ErrorEvent(code: "task", message: "unrelated failure"))
    #expect(state.shortcutResult == nil)

    // While our task is running, unrelated warnings do not answer for it.
    state.shortcutTaskID = "7"
    state.shortcutBrainError(ErrorEvent(code: "insert", message: "Insert did not run"))
    state.shortcutBrainError(ErrorEvent(code: "bad_event", message: "Invalid event"))
    state.shortcutBrainError(ErrorEvent(code: "audio", message: "No speech heard"))
    #expect(state.shortcutResult == nil)
    // An error for the running task is returned.
    state.shortcutBrainError(ErrorEvent(code: "task", message: "Task failed: boom"))
    #expect(state.shortcutResult == "Task failed: boom")
    state.shortcutBusy = false
    state.shortcutTaskID = nil
    state.shortcutResult = nil
}

@Test func shortcutModesMapToInputModesWithDryRunAsTheDefault() {
    #expect(ShortcutMode.dryRun.inputMode == .dryRun)
    #expect(ShortcutMode.background.inputMode == .background)
    #expect(ShortcutMode.drive.inputMode == .drive)
    #expect(ShortcutMode(rawValue: "dry-run") == .dryRun)
    #expect(FreefallShortcuts.appShortcuts.count == 2)
}
