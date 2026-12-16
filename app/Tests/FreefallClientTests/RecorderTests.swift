import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Teach by showing (#139): synthetic events + a fake hit test. No tap,
/// screen or AX. The load-bearing checks: secure text is never stored,
/// our own events are ignored, and the log shape matches the brain's
/// `tasks/teach.py` expectations.
@Suite struct RecorderTests {
    let searchField = RecordedHit(role: "AXTextField", label: "Search", app: "FixtureApp")
    let searchButton = RecordedHit(role: "AXButton", label: "Search", app: "FixtureApp")
    let secureField = RecordedHit(role: "AXTextField", label: "Password", subrole: "AXSecureTextField", secure: true, app: "FixtureApp")

    func key(_ code: UInt16, text: String? = nil, ours: Bool = false) -> (ObservedInput, String?) {
        (ObservedInput(kind: .keyDown, keyCode: code, userData: ours ? Freefall.eventTag : 0, time: 0), text)
    }

    @Test func typingThenClickConvertsToTypeAndPressEvents() {
        let r = Recorder()
        r.start()
        for ch in ["J", "e", "v"] {
            let (input, text) = key(0, text: ch)
            r.observe(input, hit: searchField, typedText: text)
        }
        r.observe(ObservedInput(kind: .mouseDown, time: 0), hit: searchButton)
        r.stop()
        #expect(r.events.count == 2)
        #expect(r.events[0].kind == .type && r.events[0].text == "Jev")
        #expect(r.events[0].elementRole == "AXTextField" && r.events[0].elementLabel == "Search")
        #expect(r.events[1].kind == .click && r.events[1].elementRole == "AXButton")
    }

    @Test func secureTypingIsNeverStored() {
        let r = Recorder()
        r.start()
        for ch in ["s", "3", "c", "r", "e", "t"] {
            let (input, text) = key(0, text: ch)
            r.observe(input, hit: secureField, typedText: text)
        }
        r.observe(ObservedInput(kind: .mouseDown, time: 0), hit: searchButton)
        r.stop()
        let encoded = (try? JSONEncoder().encode(r.events)).flatMap { String(data: $0, encoding: .utf8) } ?? ""
        #expect(!encoded.contains("s3cret"))
        #expect(r.events.first?.kind == .type && r.events.first?.text == nil)
    }

    @Test func ourOwnEventsAreIgnored() {
        let r = Recorder()
        r.start()
        let (input, text) = key(0, text: "x", ours: true)
        #expect(!r.observe(input, hit: searchField, typedText: text))
        #expect(r.events.isEmpty)
    }

    @Test func notRecordingIgnoresEverything() {
        let r = Recorder()
        let (input, text) = key(0, text: "x")
        #expect(!r.observe(input, hit: searchField, typedText: text))
    }

    @Test func logPayloadMatchesBrainShape() {
        let r = Recorder()
        r.start()
        let (input, text) = key(0, text: "Jev")
        r.observe(input, hit: searchField, typedText: text)
        r.observe(ObservedInput(kind: .mouseDown, time: 0), hit: searchButton)
        let payload = r.logPayload
        // First event: type with nested element {role, title}.
        guard case .object(let first) = payload[0] else { Issue.record("expected object"); return }
        #expect(first["kind"] == .string("type"))
        #expect(first["text"] == .string("Jev"))
        guard case .object(let el) = first["element"] else { Issue.record("expected element object"); return }
        #expect(el["role"] == .string("AXTextField"))
        #expect(el["title"] == .string("Search"))
    }
}

