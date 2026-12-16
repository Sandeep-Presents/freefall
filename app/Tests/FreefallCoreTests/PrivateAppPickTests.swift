import Testing
@testable import FreefallCore

@Suite struct PrivateAppPickTests {
    /// Running apps as the lookup sees them: bundle identifier first, then
    /// name, the first match winning (the order `Apps.find` uses).
    struct Running {
        var pid: Int32
        var name: String
        var bundleID: String
    }

    static let safari = Running(pid: 501, name: "Safari", bundleID: "com.apple.Safari")
    static let notes = Running(pid: 502, name: "Notes", bundleID: "com.apple.Notes")

    static func lookup(_ apps: [Running]) -> (String) -> Int32? {
        { q in
            let q = q.lowercased()
            return (apps.first { $0.bundleID.lowercased() == q } ?? apps.first { $0.name.lowercased() == q })?.pid
        }
    }

    static func picked(_ app: Running) -> PrivateAppPick.Picked {
        .init(pid: app.pid, name: app.name, bundleID: app.bundleID)
    }

    // The app list stores the app's name; a picked window stores the same.
    @Test func aPickedWindowStoresItsAppsNameLikeTheList() {
        let apps = [Self.safari, Self.notes]
        #expect(PrivateAppPick.stored(Self.picked(Self.notes), ownPID: 1, resolve: Self.lookup(apps)) == "Notes")
        #expect(PrivateAppPick.stored(Self.picked(Self.safari), ownPID: 1, resolve: Self.lookup(apps)) == "Safari")
    }

    @Test func freefallsOwnWindowIsNeverStored() {
        let own = Running(pid: 77, name: "Freefall", bundleID: "ai.freefall.app")
        #expect(PrivateAppPick.stored(Self.picked(own), ownPID: 77, resolve: Self.lookup([own])) == nil)
    }

    /// Two different apps with one name: the name would share the first one,
    /// so the second is stored by bundle identifier.
    @Test func aNameThatLandsOnAnotherAppFallsBackToTheBundleIdentifier() {
        let other = Running(pid: 600, name: "Notes", bundleID: "com.example.notes")
        let apps = [Self.notes, other]
        #expect(PrivateAppPick.stored(Self.picked(Self.notes), ownPID: 1, resolve: Self.lookup(apps)) == "Notes")
        #expect(PrivateAppPick.stored(Self.picked(other), ownPID: 1, resolve: Self.lookup(apps)) == "com.example.notes")
    }

    /// A second instance of the same app cannot be told apart by name or
    /// bundle identifier: store nothing rather than share the first instance.
    @Test func aSecondInstanceOfTheSameAppStoresNothing() {
        let second = Running(pid: 601, name: "Notes", bundleID: "com.apple.Notes")
        let apps = [Self.notes, second]
        #expect(PrivateAppPick.stored(Self.picked(second), ownPID: 1, resolve: Self.lookup(apps)) == nil)
    }

    @Test func anAppThatIsNoLongerRunningStoresNothing() {
        #expect(PrivateAppPick.stored(Self.picked(Self.notes), ownPID: 1, resolve: Self.lookup([Self.safari])) == nil)
        #expect(PrivateAppPick.stored(Self.picked(Self.notes), ownPID: 1, resolve: { _ in nil }) == nil)
    }

    @Test func aMissingOrBlankNameUsesTheBundleIdentifier() {
        let lookup = Self.lookup([Self.notes])
        #expect(PrivateAppPick.stored(.init(pid: 502, name: nil, bundleID: "com.apple.Notes"), ownPID: 1, resolve: lookup) == "com.apple.Notes")
        #expect(PrivateAppPick.stored(.init(pid: 502, name: "  ", bundleID: "com.apple.Notes"), ownPID: 1, resolve: lookup) == "com.apple.Notes")
        #expect(PrivateAppPick.stored(.init(pid: 502, name: nil, bundleID: nil), ownPID: 1, resolve: lookup) == nil)
    }

    /// Capture reads a stored number as a process id, so a name made only of
    /// digits is never stored as it is.
    @Test func aNameMadeOfDigitsIsNotStoredAsAProcessID() {
        let app = Running(pid: 700, name: "1234", bundleID: "com.example.digits")
        #expect(PrivateAppPick.stored(Self.picked(app), ownPID: 1, resolve: Self.lookup([app])) == "com.example.digits")
    }
}
