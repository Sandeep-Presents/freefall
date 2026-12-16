import Foundation

/// Saved routines and their schedules, on disk (#140 app slice).
///
/// Stored only in `~/.freefall/routines.json` (folder 0700, file 0600 —
/// same rules as `MemoryStore`). Sent to the brain it starts with
/// `routines.set` on connect (only when the brain advertises support);
/// the brain validates schedules against the catalog and owns the due
/// check, so this file is the user's editable copy: pause/delete here,
/// and the next send carries the change.
///
/// `first_run_dry_run` lives here: it starts true for a new schedule and
/// the app clears it only after the first scheduled run completes
/// (`markFirstRunDone`), never on a failed or stopped run.
public final class RoutineStore {
    public struct Contents: Codable, Equatable, Sendable {
        public var version = 1
        public var routines: [NamedRoutine] = []
        public var schedules: [RoutineSchedule] = []
        public init() {}
        public var isEmpty: Bool { routines.isEmpty && schedules.isEmpty }
    }

    public enum RoutineStoreError: Error { case folderNotPrivate, writeFailed }

    public static let maxRoutines = 32

    public let directory: URL
    public var url: URL { directory.appendingPathComponent("routines.json") }
    public private(set) var contents = Contents()

    public static var defaultDirectory: URL {
        FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".freefall")
    }

    public init(directory: URL = RoutineStore.defaultDirectory) {
        self.directory = directory
        contents = load()
    }

    public func load() -> Contents {
        guard let d = try? Data(contentsOf: url) else { return Contents() }
        return (try? JSONDecoder.memory.decode(Contents.self, from: d)) ?? Contents()
    }

    /// Save (or replace by case-insensitive name) a routine. Returns false
    /// when the catalog is full.
    @discardableResult
    public func save(_ named: NamedRoutine) -> Bool {
        let key = Self.key(named.name)
        if let i = contents.routines.firstIndex(where: { Self.key($0.name) == key }) {
            contents.routines[i] = named
        } else {
            guard contents.routines.count < Self.maxRoutines else { return false }
            contents.routines.append(named)
        }
        // A schedule for a routine that no longer exists cannot be sent.
        let names = Set(contents.routines.map { Self.key($0.name) })
        contents.schedules.removeAll { !names.contains(Self.key($0.routine)) }
        try? save()
        return true
    }

    public func deleteRoutine(named name: String) {
        let key = Self.key(name)
        contents.routines.removeAll { Self.key($0.name) == key }
        contents.schedules.removeAll { Self.key($0.routine) == key }
        try? save()
    }

    /// Attach (or replace) the one schedule for a routine. The schedule's
    /// `first_run_dry_run` starts true unless the caller says otherwise.
    public func setSchedule(_ schedule: RoutineSchedule) {
        let key = Self.key(schedule.routine)
        contents.schedules.removeAll { Self.key($0.routine) == key }
        contents.schedules.append(schedule)
        try? save()
    }

    public func setPaused(_ paused: Bool, routine: String) {
        let key = Self.key(routine)
        for i in contents.schedules.indices where Self.key(contents.schedules[i].routine) == key {
            contents.schedules[i].paused = paused
        }
        try? save()
    }

    public func deleteSchedule(routine: String) {
        let key = Self.key(routine)
        contents.schedules.removeAll { Self.key($0.routine) == key }
        try? save()
    }

    /// Clear the dry-run-first flag after an approved first scheduled run
    /// completed. Called by the app when a scheduled task finishes done.
    public func markFirstRunDone(routine: String) {
        let key = Self.key(routine)
        var changed = false
        for i in contents.schedules.indices where Self.key(contents.schedules[i].routine) == key {
            if contents.schedules[i].first_run_dry_run == true {
                contents.schedules[i].first_run_dry_run = false
                changed = true
            }
        }
        if changed { try? save() }
    }

    public func schedule(for routine: String) -> RoutineSchedule? {
        let key = Self.key(routine)
        return contents.schedules.first { Self.key($0.routine) == key }
    }

    /// The wire payload for `routines.set` (brain validates it again).
    public func wirePayload() -> [String: JSONValue] {
        var o: [String: JSONValue] = ["routines": .array(contents.routines.map { encode($0) })]
        if !contents.schedules.isEmpty {
            o["schedules"] = .array(contents.schedules.map { encode($0) })
        }
        return o
    }

    private func encode<T: Encodable>(_ value: T) -> JSONValue {
        (try? JSONValue.from(value)) ?? .object([:])
    }

    /// Same normalization as the brain's catalog key (casefolded, collapsed
    /// whitespace) so client and brain agree on identity.
    public static func key(_ name: String) -> String {
        name.split(whereSeparator: \.isWhitespace).map(String.init).joined(separator: " ").lowercased()
    }

    /// Write with 0600 in a 0700 folder; refuses a folder another user owns
    /// or can write (mirrors `MemoryStore.save`).
    public func save() throws {
        let fm = FileManager.default
        if !fm.fileExists(atPath: directory.path) {
            try fm.createDirectory(at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        }
        let attrs = try fm.attributesOfItem(atPath: directory.path)
        let owner = (attrs[.ownerAccountID] as? NSNumber)?.uint32Value
        let mode = (attrs[.posixPermissions] as? NSNumber)?.intValue ?? 0
        guard owner == getuid(), mode & 0o022 == 0 else { throw RoutineStoreError.folderNotPrivate }
        let data = try JSONEncoder.memory.encode(contents)
        let tmp = directory.appendingPathComponent(".routines.json.tmp")
        try? fm.removeItem(at: tmp)
        guard fm.createFile(atPath: tmp.path, contents: data, attributes: [.posixPermissions: 0o600]) else {
            throw RoutineStoreError.writeFailed
        }
        if fm.fileExists(atPath: url.path) {
            _ = try fm.replaceItemAt(url, withItemAt: tmp)
        } else {
            try fm.moveItem(at: tmp, to: url)
        }
        try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
    }
}
