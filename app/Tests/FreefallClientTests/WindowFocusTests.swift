import Foundation
import FreefallCore
import Testing
@testable import FreefallClient

@Suite struct WindowFocusTests {
    @Test func ranksTitlesWithoutTakingFocusInDryRun() {
        var raised = ""
        let windows = ["notes.txt — Summer-Planting-Notes", "Summer Planning", "README — Other Project"].map { title in
            WindowFocus.Candidate(title: title) { _ in raised = title; return true }
        }
        func pick(_ text: String, _ mode: InputMode = .drive) -> ExecOutcome {
            WindowFocus.choose(WindowFocus.words(text), from: windows, mode: mode, clock: SessionClock())
        }
        #expect(pick("summer planting", .dryRun).ok && raised.isEmpty)
        #expect(pick("summer").error == "window_ambiguous" && raised.isEmpty)
        #expect(pick("totally unrelated").error == "window_not_found" && raised.isEmpty)
        #expect(pick("summer plating").ok && raised == windows[0].title)
        #expect(pick("summer planning").ok && raised == windows[1].title)
        #expect(pick("summer planting notes").observed == ["open": "window"])
    }

    @Test func stoppedLookupNeverRaisesItsWindow() {
        var raised = false
        let item = WindowFocus.Candidate(title: "Summer notes") { _ in raised = true; return true }
        let out = WindowFocus.choose(["summer"], from: [item], mode: .drive, clock: SessionClock(), isCurrent: { false })
        #expect(out.error == "stopped" && !raised)
    }

    @Test func stopDuringFocusVerificationEndsTheWait() {
        var current = true
        var reads = 0
        let item = WindowFocus.Candidate(title: "Summer notes") { isCurrent in
            WindowFocus.waitForFocus(isCurrent: isCurrent) {
                reads += 1
                current = false
                return false
            }
        }
        let out = WindowFocus.choose(["summer"], from: [item], mode: .drive, clock: SessionClock(), isCurrent: { current })
        #expect(reads == 1)
        #expect(out.error == "stopped" && !out.ok)
    }

    @Test func applicationHintsAreSeparateFromTitleWords() {
        let editor = ["visual", "studio", "code"]
        for phrase in ["reports VS Code", "reports in VSCode", "reports in Visual Studio Code"] {
            let result = WindowFocus.scope(phrase, appNames: [editor, ["code"]])
            #expect(result.query == ["reports"] && result.app == editor)
        }
        let missing = WindowFocus.scope("reports in Preview", appNames: [editor])
        #expect(missing.app == ["preview"])
    }

    @Test func modesThatCannotRaiseAWindowRefuseBeforeLookup() {
        for mode in [InputMode.guide, .background] {
            let e = Executor(mode: mode)
            let r = e.execute(.open(target: "[window] Summer notes"), mapping: nil)
            #expect(!r.ok && e.postedCount == 0)
        }
    }
}
