/// Private mode's "Pick a window…": the app that owns the window the user
/// clicked in the system picker, as the value Private mode stores. Pure, so
/// the rule is testable without a picker or a running app.
public enum PrivateAppPick {
    /// The picked window's owning app, as the system reports it.
    public struct Picked: Equatable, Sendable {
        public var pid: Int32
        public var name: String?
        public var bundleID: String?
        public init(pid: Int32, name: String?, bundleID: String?) {
            self.pid = pid
            self.name = name
            self.bundleID = bundleID
        }
    }

    /// The value to store for the picked app, or nil when it cannot be shared.
    ///
    /// The app list stores the app's name, so the name comes first. Capture
    /// and input look the stored value up again among the running apps
    /// (`resolve`: bundle identifier, then name), so a value is used only when
    /// that lookup lands on the picked process. When the name would land on
    /// another process, the bundle identifier is tried; when neither lands on
    /// the pick, nothing is stored, so Private mode never shares a different
    /// app from the one clicked. Freefall itself is never shared.
    public static func stored(_ picked: Picked, ownPID: Int32, resolve: (String) -> Int32?) -> String? {
        guard picked.pid != ownPID else { return nil }
        let candidates = [picked.name, picked.bundleID]
            .compactMap { $0?.trimmingCharacters(in: .whitespaces) }
            // A number alone would be read as a process id by capture.
            .filter { !$0.isEmpty && Int32($0) == nil }
        return candidates.first { resolve($0) == picked.pid }
    }
}
