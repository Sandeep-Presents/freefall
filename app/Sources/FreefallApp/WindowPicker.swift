import AppKit
import FreefallClient
import FreefallCore
import ScreenCaptureKit
import SwiftUI

/// Private mode's "Pick a window…": the system picker (the one video calls
/// use), asked only which window the user means. The filter it returns is
/// read for the window's owning app and then dropped; capture still builds
/// its own filter from the stored app, as it does for the app list.
@MainActor
final class WindowPicker: NSObject, ObservableObject, SCContentSharingPickerObserver {
    /// Why the last pick could not be used, for the alert.
    @Published var note: String?
    private var onPick: ((String) -> Void)?

    /// The picker exists from macOS 14, but its filter only says which window
    /// was picked from macOS 15.2 (`includedWindows`). Older systems keep the list.
    static var isAvailable: Bool {
        if #available(macOS 15.2, *) { return true }
        return false
    }

    /// Shows the picker. `onPick` gets the value to store for the picked
    /// window's app. Cancelling calls nothing.
    func present(onPick: @escaping (String) -> Void) {
        self.onPick = onPick
        let picker = SCContentSharingPicker.shared
        var config = SCContentSharingPickerConfiguration()
        config.allowedPickerModes = [.singleWindow, .singleApplication]
        config.excludedBundleIDs = [Bundle.main.bundleIdentifier].compactMap { $0 }
        config.allowsChangingSelectedContent = false
        picker.defaultConfiguration = config
        picker.remove(self)
        picker.add(self)
        picker.isActive = true
        picker.present()
    }

    private func finish(_ picked: PrivateAppPick.Picked?, failure: String? = nil) {
        let picker = SCContentSharingPicker.shared
        picker.remove(self)
        picker.isActive = false
        let done = onPick
        onPick = nil
        if let failure {
            note = failure
            return
        }
        guard var picked else { return }  // cancelled
        // The names the app list shows come from the running app.
        if let running = NSRunningApplication(processIdentifier: picked.pid) {
            picked.name = running.localizedName ?? picked.name
            picked.bundleID = running.bundleIdentifier ?? picked.bundleID
        }
        let own = ProcessInfo.processInfo.processIdentifier
        if let value = PrivateAppPick.stored(picked, ownPID: own, resolve: { Apps.find($0)?.processIdentifier }) {
            done?(value)
        } else {
            note = "Pick a window from another app, or choose the app from the list."
        }
    }

    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didUpdateWith filter: SCContentFilter, for stream: SCStream?) {
        var picked: PrivateAppPick.Picked?
        if #available(macOS 15.2, *),
           let app = filter.includedWindows.first?.owningApplication ?? filter.includedApplications.first {
            picked = .init(pid: app.processID, name: app.applicationName, bundleID: app.bundleIdentifier)
        }
        let failure = picked == nil ? "Freefall could not tell which window that was. Choose the app from the list." : nil
        Task { @MainActor in self.finish(picked, failure: failure) }
    }

    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didCancelFor stream: SCStream?) {
        Task { @MainActor in self.finish(nil) }
    }

    nonisolated func contentSharingPickerStartDidFailWithError(_ error: Error) {
        let why = error.localizedDescription
        Task { @MainActor in self.finish(nil, failure: "The window picker could not open: \(why)") }
    }
}

/// "Pick a window…" next to Private mode's app list. Picking a window shares
/// the app it belongs to; cancelling changes nothing. Callers set the button
/// style and the VoiceOver label (`label`, `hint`).
struct PickWindowButton: View {
    @ObservedObject var state: AppState
    @StateObject private var picker = WindowPicker()

    static let title = "Pick a window…"
    static let label = "Pick a window to share in Private mode"
    static let hint = "Opens the system window picker. Click a window and Freefall shares only the app it belongs to."

    var body: some View {
        Button(Self.title) {
            picker.present { state.sharePickedApp($0) }
        }
        .alert("Freefall can't share that window", isPresented: Binding(get: { picker.note != nil }, set: { if !$0 { picker.note = nil } })) {
            Button("OK") { picker.note = nil }
        } message: {
            Text(picker.note ?? "")
        }
    }
}
