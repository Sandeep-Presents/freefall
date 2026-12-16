import CoreGraphics
import Foundation
import FreefallCore

/// Teach by showing (#139), client side: turn the user's own clicks, keys
/// and typing (with the accessibility element under each) into the event
/// log the brain converts to a routine (`tasks/teach.py`).
///
/// Pure model: `Recorder` consumes `ObservedInput` + a hit-test closure, so
/// tests feed synthetic events with a fake lookup — no tap, screen or AX
/// needed. The live tap wiring (Record button, red indicator, Esc-twice
/// stop) feeds real events into the same `observe` path.
///
/// Safety, enforced here as well as in the brain conversion:
/// - text typed into a secure field is never stored: the event records a
///   placeholder with no text (the brain drops it again regardless);
/// - Freefall's own events (tagged) are ignored — recording shows what
///   the *user* did, not what Freefall posted;
/// - coordinates are kept in the log for the review sheet but the brain
///   never reuses them (bare clicks become plan steps there).
public struct RecordedEvent: Codable, Equatable, Sendable {
    public enum Kind: String, Codable, Sendable { case click, key, type }
    public var kind: Kind
    /// Typed text (type events only). Always nil for secure fields.
    public var text: String?
    /// Key chord description (key events only), e.g. "cmd+t".
    public var chord: String?
    public var elementRole: String?
    public var elementLabel: String?
    public var elementSubrole: String?
    public var app: String?

    public init(kind: Kind, text: String? = nil, chord: String? = nil,
                elementRole: String? = nil, elementLabel: String? = nil,
                elementSubrole: String? = nil, app: String? = nil) {
        self.kind = kind
        self.text = text
        self.chord = chord
        self.elementRole = elementRole
        self.elementLabel = elementLabel
        self.elementSubrole = elementSubrole
        self.app = app
    }

    /// The brain log shape (`tasks/teach.py`): element as a nested object.
    public var logPayload: JSONValue {
        var o: [String: JSONValue] = ["kind": .string(kind.rawValue)]
        if let text { o["text"] = .string(text) }
        if let chord { o["chord"] = .string(chord) }
        if elementRole != nil || elementLabel != nil {
            var el: [String: JSONValue] = [:]
            if let elementRole { el["role"] = .string(elementRole) }
            if let elementLabel { el["title"] = .string(elementLabel) }
            if let elementSubrole { el["subrole"] = .string(elementSubrole) }
            o["element"] = .object(el)
        }
        if let app { o["app"] = .string(app) }
        return .object(o)
    }
}

/// What the hit test found under an event. `secure` mirrors
/// `AXNode.isSecure` (role or subrole AXSecureTextField).
public struct RecordedHit: Equatable, Sendable {
    public var role: String
    public var label: String
    public var subrole: String?
    public var secure: Bool
    public var app: String?

    public init(role: String, label: String, subrole: String? = nil, secure: Bool = false, app: String? = nil) {
        self.role = role
        self.label = label
        self.subrole = subrole
        self.secure = secure
        self.app = app
    }
}

public final class Recorder {
    public private(set) var events: [RecordedEvent] = []
    public private(set) var isRecording = false
    /// Cap matching the brain's MAX_STEPS: a longer showing converts to
    /// the first 40 steps there; stopping early keeps the log honest.
    public static let maxEvents = 40

    private var pendingText = ""
    private var pendingHit: RecordedHit?

    public init() {}

    public func start() {
        events = []
        pendingText = ""
        pendingHit = nil
        isRecording = true
    }

    public func stop() {
        flushText()
        isRecording = false
    }

    private func flushText() {
        guard !pendingText.isEmpty, let hit = pendingHit else {
            pendingText = ""
            pendingHit = nil
            return
        }
        // Secure: never store the text (placeholder only, brain-side too).
        let text = hit.secure ? nil : pendingText
        append(RecordedEvent(kind: .type, text: text, elementRole: hit.role,
                             elementLabel: hit.label, elementSubrole: hit.subrole, app: hit.app))
        pendingText = ""
        pendingHit = nil
    }

    private func append(_ event: RecordedEvent) {
        guard events.count < Self.maxEvents else { return }
        events.append(event)
    }

    /// One observed input. `hit` is the element under the pointer/focus at
    /// event time (nil = unknown). Returns true if it was recorded.
    @discardableResult
    public func observe(_ input: ObservedInput, hit: RecordedHit?, typedText: String? = nil) -> Bool {
        guard isRecording, !input.isOurs else { return false }
        switch input.kind {
        case .mouseDown:
            flushText()
            append(RecordedEvent(kind: .click, elementRole: hit?.role, elementLabel: hit?.label,
                                 elementSubrole: hit?.subrole, app: hit?.app))
            if let hit { pendingHit = hit }
            return true
        case .keyDown:
            // Esc is the stop path (handled by the caller via the tap's
            // onEscape / kill switch); other keys flush pending text.
            if input.keyCode == 53 { return false }
            if let typedText, !typedText.isEmpty {
                if pendingHit == nil { pendingHit = hit }
                pendingText += typedText
                return true
            }
            flushText()
            append(RecordedEvent(kind: .key, chord: input.keyCode.map { "key:\($0)" },
                                 elementRole: hit?.role, elementLabel: hit?.label,
                                 elementSubrole: hit?.subrole, app: hit?.app))
            return true
        default:
            return false
        }
    }

    /// The log payload for the brain conversion (`tasks/teach.py`).
    public var logPayload: [JSONValue] {
        stop()
        return events.map(\.logPayload)
    }
}
