import FreefallClient
import Testing

@Test func failedKeyReplacementKeepsTheDraftForRetry() {
    var draft = KeychainDraft()
    draft.beginReplacement()
    draft.value = " example-value "
    #expect(draft.replacing)
    #expect(!draft.save { _ in false })
    #expect(draft.replacing)
    #expect(draft.saveFailed)
    #expect(draft.value == " example-value ")

    var written = ""
    #expect(draft.save { key in
        written = key
        return true
    })
    #expect(written == "example-value")
    #expect(!draft.replacing)
    #expect(!draft.saveFailed)
    #expect(draft.value.isEmpty)
}

@Test func whitespaceIsNotSentToKeychain() {
    var draft = KeychainDraft()
    draft.value = " \n"
    #expect(!draft.canSave)
    #expect(!draft.save { _ in
        Issue.record("Whitespace-only input reached the save operation")
        return true
    })
}

/// An edit after a failed save clears the error and bumps the revision, so a
/// key check started earlier is stale even when the same text is pasted back
/// (#845).
@Test func editsClearSaveErrorsAndRetireInFlightChecks() {
    var draft = KeychainDraft()
    draft.value = "first"
    let rev = draft.revision
    #expect(!draft.save { _ in false })
    #expect(draft.saveFailed)
    draft.noteEdit()
    #expect(!draft.saveFailed)
    #expect(draft.revision != rev)
    draft.value = "first"  // identical text is still a new revision
    draft.noteEdit()
    #expect(draft.revision != rev)
}
