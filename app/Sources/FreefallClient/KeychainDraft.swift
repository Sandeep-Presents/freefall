import Foundation

/// Editable state for a credential form. The submitted text is retained until
/// the Keychain accepts the replacement.
public struct KeychainDraft {
    public var value = ""
    public private(set) var replacing = false
    public private(set) var saveFailed = false
    /// Bumped on every edit: a key check started earlier is stale when the
    /// draft's revision no longer matches, even if the text ends up identical.
    public private(set) var revision = 0

    public init() {}

    public var canSave: Bool { !trimmedValue.isEmpty }

    /// The field's text changed: a previous save error no longer applies.
    public mutating func noteEdit() {
        saveFailed = false
        revision += 1
    }

    public mutating func beginReplacement() {
        replacing = true
        saveFailed = false
    }

    @discardableResult
    public mutating func save(using persist: (String) -> Bool) -> Bool {
        let key = trimmedValue
        guard !key.isEmpty else { return false }
        guard persist(key) else {
            saveFailed = true
            return false
        }
        self = KeychainDraft()
        return true
    }

    private var trimmedValue: String {
        value.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
