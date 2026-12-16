import Testing
@testable import FreefallClient

@Suite @MainActor struct SpeechBubbleTests {
    @Test func sayBubbleHandlesTimelineFrameBeforeReplyArrives() {
        let bubble = BuddyModel.Bubble(text: "返信🙂", style: .say, start: 10)
        #expect(bubble.visible(at: 9.9) == 0)
        #expect(bubble.visible(at: 10) == 0)
        #expect(bubble.visible(at: 10.03) == 1)
        #expect(String(bubble.text.prefix(bubble.visible(at: 10.05))) == "返信")
        #expect(bubble.visible(at: 11) == 3)
        // Reading the actual SwiftUI body exercises the crashing prefix call.
        _ = SpeechBubble(bubble: bubble, time: 9.9, tailOnLeft: true).body
    }

    @Test func emptyReplyAndImmediateTranscriptStaySafe() {
        let empty = BuddyModel.Bubble(text: "", style: .say, start: 10)
        let transcript = BuddyModel.Bubble(text: "入力", style: .transcript, start: 10)
        #expect(empty.visible(at: 11) == 0)
        #expect(transcript.visible(at: 9) == 2)
    }
}
