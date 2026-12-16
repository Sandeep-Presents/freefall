import Foundation
import Testing
@testable import FreefallApp
@testable import FreefallClient
@testable import FreefallCore

/// Parameter detection for the review sheet (#139): changing typed values
/// are offered by field name; plain request words and secure typing are not.
@Suite struct DetectedParameterTests {
    @Test func changingValuesAreDetectedAndPlainWordsAreNot() {
        let events = [
            RecordedEvent(kind: .type, text: "Jev", elementRole: "AXTextField", elementLabel: "Search"),
            RecordedEvent(kind: .type, text: "42.50", elementRole: "AXTextField", elementLabel: "Amount"),
            RecordedEvent(kind: .type, text: nil, elementRole: "AXTextField", elementLabel: "Password"),
        ]
        let params = AppState.detectedParameters(events, request: "search for Jev")
        #expect(params.map(\.name) == ["amount"])
        #expect(params.first?.value == "42.50")
        #expect(params.first?.field == "Amount")
    }
}
