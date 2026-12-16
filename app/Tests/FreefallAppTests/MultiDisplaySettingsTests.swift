import Foundation
import Testing
@testable import FreefallApp
@testable import FreefallClient
@testable import FreefallCore

@MainActor
@Test func shareAllDisplaysIsOffByDefaultPersistsAndPrivateModeIgnoresIt() {
    let suite = "ai.freefall.app.multi-display-tests"
    guard let store = UserDefaults(suiteName: suite) else { return }
    store.removePersistentDomain(forName: suite)
    defer { store.removePersistentDomain(forName: suite) }
    let state = AppState(store: store)
    #expect(!state.shareAllDisplays && state.sharedDisplayCount == 1)
    state.shareAllDisplays = true
    #expect(AppState(store: store).shareAllDisplays)
    #expect(state.sharedDisplayCount == max(1, Displays.all().count))
    state.captureMode = .app
    #expect(state.sharedDisplayCount == 1)
}
