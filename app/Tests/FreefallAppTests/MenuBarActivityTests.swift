import Foundation
import FreefallClient
import Testing
@testable import FreefallApp

@Test func connectedRestingLabelWithClosedMicShowsIdleTemplate() {
    let activity = MenuBarActivity(label: BuddyState(label: "Listening"), microphoneOpen: false)
    #expect(activity.displayLabel == .idle)
    #expect(!activity.isActive)
    #expect(StatusIcon.image(running: activity.isActive).isTemplate)
}

@Test(arguments: [BuddyState.idle, .listening])
func openMicShowsListeningEvenBeforeBrainUpdatesLabel(label: BuddyState) {
    let activity = MenuBarActivity(label: label, microphoneOpen: true)
    #expect(activity.displayLabel == .listening)
    #expect(activity.isActive)
}

@Test(arguments: [BuddyState.thinking, .working, .waiting])
func tasksKeepTheirStatusWithTheMicClosed(label: BuddyState) {
    let activity = MenuBarActivity(label: label, microphoneOpen: false)
    #expect(activity.displayLabel == label)
    #expect(activity.isActive)
}

@Test func pausedTaskKeepsItsLabelAndReflectsWhetherTheMicIsOpen() {
    let closed = MenuBarActivity(label: .paused, microphoneOpen: false)
    let open = MenuBarActivity(label: .paused, microphoneOpen: true)
    #expect(closed.displayLabel == .paused)
    #expect(!closed.isActive)
    #expect(open.isActive)
}

@MainActor
@Test func iconOnlyWhenIdleIsOptInAndPersists() throws {
    let suite = "ai.freefall.tests.menu-bar.\(UUID().uuidString)"
    let store = try #require(UserDefaults(suiteName: suite))
    defer { store.removePersistentDomain(forName: suite) }
    let state = AppState(store: store)
    #expect(!state.showsMenuBarTitle)
    state.status = .connected
    #expect(state.showsMenuBarTitle)
    state.iconOnlyWhenIdle = true
    #expect(!state.showsMenuBarTitle)

    let restored = AppState(store: store)
    restored.status = .connected
    #expect(!restored.showsMenuBarTitle)
    restored.iconOnlyWhenIdle = false
    #expect(restored.showsMenuBarTitle)
    #expect(!AppState(store: store).iconOnlyWhenIdle)
}

@MainActor
@Test func idleIconRestoresTheTitleForTasksAndMicrophoneUse() throws {
    let suite = "ai.freefall.tests.menu-bar.\(UUID().uuidString)"
    let store = try #require(UserDefaults(suiteName: suite))
    defer { store.removePersistentDomain(forName: suite) }
    let state = AppState(store: store)
    state.status = .connected
    state.iconOnlyWhenIdle = true
    for label in [BuddyState.thinking, .working, .waiting] {
        state.label = label
        #expect(state.showsMenuBarTitle)
    }
    state.label = .listening
    #expect(!state.showsMenuBarTitle)
    state.listening = true
    #expect(state.showsMenuBarTitle)
    state.listening = false
    #expect(!state.showsMenuBarTitle)
    state.live = true
    #expect(state.showsMenuBarTitle)
    state.live = false
    #expect(!state.showsMenuBarTitle)
}
