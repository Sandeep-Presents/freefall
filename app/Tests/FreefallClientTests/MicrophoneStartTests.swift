import AVFoundation
import Testing
@testable import FreefallClient

/// Offline. Neither a real audio tap nor a permission dialog is needed.
@Suite struct MicrophoneStartTests {
    @Test func requiresAnExplicitRetryAfterTheFirstPermissionRequest() throws {
        var requests = 0
        #expect(throws: MicStreamer.StartError.requested) {
            try MicStreamer.requireAccess(.notDetermined) { requests += 1 }
        }
        for status in [AVAuthorizationStatus.denied, .restricted] {
            #expect(throws: MicStreamer.StartError.permission) {
                try MicStreamer.requireAccess(status) { requests += 1 }
            }
        }
        try MicStreamer.requireAccess(.authorized) { requests += 1 }
        #expect(requests == 1)
    }
}
