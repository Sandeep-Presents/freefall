import CoreGraphics
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

@Suite struct MultiDisplayTests {
    static let d1 = DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 100, heightPt: 50, scale: 2)
    static let d2 = DisplayGeometry(id: 2, x: 100, y: 0, widthPt: 200, heightPt: 100, scale: 1)

    func frame(_ display: DisplayGeometry, seq: UInt32 = 9) -> CapturedFrame {
        CapturedFrame(jpeg: Data([0xFF, 0xD8]), seq: seq, ts: 1.0, width: 100, height: 50, display: display)
    }

    @Test func multiDisplayFrameCarriesGlobalSequenceIndexCountAndPointer() {
        let second = ClientSession.multiDisplayFrame(frame(Self.d2), seq: 7, index: 2, count: 2, pointerDisplay: 1)
        #expect(second.seq == 7 && second.displayIndex == 2 && second.displayCount == 2 && second.pointer == false)
        let first = ClientSession.multiDisplayFrame(frame(Self.d1, seq: 1), seq: 6, index: 1, count: 2, pointerDisplay: 1)
        #expect(first.seq == 6 && first.pointer == true && first.mapping.display.id == 1)
        let meta = second.meta
        #expect(meta.display_index == 2 && meta.display_count == 2 && meta.pointer == false)
        #expect(meta.display == 2 && meta.width == 100 && meta.height == 50)
    }

    @Test func defaultFrameMetaStaysUnchangedWithoutMultiDisplayFields() throws {
        let meta = frame(Self.d1).meta
        #expect(meta.display_index == nil && meta.display_count == nil && meta.pointer == nil)
        let json = String(decoding: try JSONEncoder().encode(meta), as: UTF8.self)
        #expect(!json.contains("display_index") && !json.contains("display_count") && !json.contains("pointer"))
        #expect(json.contains(#""display":1"#) && json.contains(#""seq":9"#))
    }

    @Test func frameHistoryIgnoresOtherDisplaysWhenCheckingStaleness() {
        var h = FrameHistory(staleMs: 100)
        h.record(seq: 1, ts: 0, changedRect: nil, display: 1)
        h.record(seq: 2, ts: 0, changedRect: [0, 0, 10, 10], display: 2)
        #expect(!h.isStale(seq: 1, now: 1.0, point: (5, 5)))  // only display 2 changed
        h.record(seq: 3, ts: 0.5, changedRect: [0, 0, 10, 10], display: 1)
        #expect(h.isStale(seq: 1, now: 1.0, point: (5, 5)))
        #expect(!h.isStale(seq: 1, now: 1.0, point: (90, 40)))
        // Records without a display keep the old behavior.
        var old = FrameHistory(staleMs: 100)
        old.record(seq: 1, ts: 0, changedRect: nil)
        old.record(seq: 2, ts: 0.5, changedRect: [0, 0, 10, 10])
        #expect(old.isStale(seq: 1, now: 1.0, point: (5, 5)))
    }

    @Test func disclosureAndMenuBarNameHowManyDisplays() {
        let two = Disclosure.firstRun(recipients: ["OpenAI"], displayCount: 2)
        #expect(two.contains("your 2 screens") && !two.contains("your screen,"))
        #expect(Disclosure.firstRun(recipients: ["OpenAI"], voiceLocal: true, displayCount: 2).contains("your 2 screens"))
        #expect(Disclosure.firstRun(recipients: [], displayCount: 3).contains("your 3 screens"))
        #expect(Disclosure.firstRun(recipients: ["OpenAI"]) == Disclosure.firstRun(recipients: ["OpenAI"], displayCount: 1))
        #expect(Disclosure.menuBarTitle(capture: .screen, targetApp: nil, recipients: ["OpenAI"], displayCount: 2) == "2 screens → OpenAI")
        #expect(Disclosure.menuBarTitle(capture: .screen, targetApp: nil, recipients: ["OpenAI"], active: false, displayCount: 2)
                == "2 screens shared with OpenAI when you ask")
        #expect(Disclosure.indicator(capture: .screen, targetApp: nil, recipients: ["OpenAI"], displayCount: 2)
                == "Sending your 2 screens, voice and app text to OpenAI")
        #expect(Disclosure.indicator(capture: .screen, targetApp: nil, recipients: ["OpenAI"], active: false, displayCount: 2)
                == "Shared with OpenAI when you ask: your 2 screens, voice and app text")
        #expect(Disclosure.indicator(capture: .screen, targetApp: nil, recipients: [], displayCount: 2)
                == "Your 2 screens, voice and app text stay on this Mac")
        // Private mode ignores the display count in the wording and title.
        #expect(Disclosure.menuBarTitle(capture: .app, targetApp: "Safari", recipients: ["OpenAI"], displayCount: 2) == "Safari → OpenAI")
        #expect(Disclosure.menuBarTitle(capture: .screen, targetApp: nil, recipients: ["OpenAI"]) == "Screen → OpenAI")
    }

}
