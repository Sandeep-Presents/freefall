import AppKit
import CoreGraphics
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

// Synthetic values built at runtime: never real credentials, never secret-like literals.
private func fakeUser() -> String { ["sample", "user", "canary"].joined(separator: "-") }
private func fakePass() -> String { ["not", "a", "real", "secret", "9f3a"].joined(separator: "-") }

private func fakeLogin(_ name: String = "expense-site",
                       bundleID: String = "com.google.Chrome",
                       teamID: String = "TEAM123456",
                       host: String = "expense.example.com") -> SavedLogin {
    SavedLogin(name: name, bundleID: bundleID, teamID: teamID, host: host,
               username: fakeUser(), password: fakePass())!
}

private func fakeIdentity(_ bundleID: String = "com.google.Chrome", teamID: String = "TEAM123456") -> AppIdentity {
    AppIdentity(bundleID: bundleID, teamID: teamID)!
}

private final class Values {
    var user: [String] = []
    var pass: [String] = []
}

private func node(_ role: String, _ frame: CGRect?, secure: Bool = false, pid: pid_t = 42, enabled: Bool = true,
                  settable: Bool = true, name: String = "", children: [LoginFieldNode] = [],
                  onSet: ((String) -> Void)? = nil) -> LoginFieldNode {
    LoginFieldNode(role: role, pid: pid, enabled: enabled, frame: frame, isSecure: secure, settable: settable,
                   name: name, children: children, setValue: { onSet?($0); return true })
}

@Suite struct SavedLoginFillTests {
    @Test func fillLoginParsesMirroringPythonAndIsRefusedInGuide() {
        #expect(CommandParser.parse(#"fill login "expense-site""#)?.command == .fillLogin(name: "expense-site"))
        #expect(CommandParser.parse("Fill login 'expense-site'")?.command == .fillLogin(name: "expense-site"))
        #expect(CommandParser.parse("fill login: “expense-site”")?.command == .fillLogin(name: "expense-site"))
        #expect(CommandParser.parse("Fill the login form") == nil)
        #expect(CommandParser.parse("fill password")?.command == nil)
        #expect(CommandParser.parse("fill login \"a b\"")?.command == .fillLogin(name: "a b"))
        #expect(CommandParser.parse("fill login \"\"")?.command == nil)
        let long = String(repeating: "x", count: CommandParser.maxLoginName + 1)
        #expect(CommandParser.parse(#"fill login "\#(long)""#)?.command == nil)
        let c = Command.fillLogin(name: "expense-site")
        #expect(c.isMutating && !c.isGuideSafe && !c.isShow && c.element == nil)
        var held = HeldState()
        #expect(try! EventPlanner.plan(c, mapping: nil, held: &held).isEmpty)
    }

    @Test func hostParsingAcceptsHttpUrlsAndRejectsProseOrOtherSchemes() {
        #expect(SavedLoginFill.host(fromAddress: "https://Expense.Example.com/path?q=1") == "expense.example.com")
        #expect(SavedLoginFill.host(fromAddress: "expense.example.com/login") == "expense.example.com")
        #expect(SavedLoginFill.host(fromAddress: "http://sub.expense.example.com:8443") == "sub.expense.example.com")
        for bad in [nil, "", "   ", "Search or type URL", "No search yet", "https:///missing",
                    "javascript:alert(1)", "file:///etc/passwd"] as [String?] {
            #expect(SavedLoginFill.host(fromAddress: bad) == nil)
        }
    }

    @Test func confirmationAndPresencePromptsNameTargetAppAndSite() {
        let ctx = SavedLoginContext(identity: fakeIdentity(), appName: "Google Chrome", host: "expense.example.com", pid: 42)
        #expect(SavedLoginFill.confirmationSummary(#"fill login "expense-site""#, context: ctx)
            == #"fill login "expense-site" in Google Chrome on expense.example.com"#)
        #expect(SavedLoginFill.confirmationSummary("click 10 10", context: ctx) == nil)
        #expect(SavedLoginFill.confirmationSummary(#"fill login "expense-site""#, context: nil) == nil)
        let native = SavedLoginContext(identity: fakeIdentity("com.apple.mail"), appName: "Mail", host: nil, pid: 42)
        #expect(SavedLoginFill.confirmationSummary(#"fill login "mail""#, context: native) == #"fill login "mail" in Mail"#)
        let prompt = SavedLogin.prompt(loginName: "expense-site", appName: ctx.appName, host: ctx.host)
        #expect(prompt.contains("Google Chrome") && prompt.contains("expense.example.com"))
    }

    @Test func formLocatorTakesUsernameFromTheSameFormNotAnotherFieldOnThePage() {
        let values = Values()
        let user = node("AXTextField", CGRect(x: 10, y: 60, width: 100, height: 20), name: "Username",
                        onSet: { values.user.append($0) })
        let pass = node("AXTextField", CGRect(x: 10, y: 90, width: 100, height: 20), secure: true, name: "Password",
                        onSet: { values.pass.append($0) })
        let search = node("AXTextField", CGRect(x: 10, y: 0, width: 100, height: 20), name: "Search",
                          onSet: { values.user.append("WRONG:\($0)") })
        let form = node("AXGroup", CGRect(x: 0, y: 50, width: 200, height: 80), children: [user, pass])
        let window = node("AXWindow", CGRect(x: 0, y: 0, width: 400, height: 300), children: [search, form])
        let found = LoginFieldLocator.form(in: window, pid: 42)!
        #expect(found.frames == [CGRect(x: 10, y: 60, width: 100, height: 20), CGRect(x: 10, y: 90, width: 100, height: 20)])
        #expect(found.fillUsername("u") && found.fillPassword("p"))
        #expect(values.user == ["u"] && values.pass == ["p"])  // the search field outside the form is untouched

        // No form container and multiple fields in the window: fail closed, never guess another field.
        let loose = node("AXWindow", CGRect(x: 0, y: 0, width: 400, height: 300), children: [search, user, pass])
        #expect(LoginFieldLocator.form(in: loose, pid: 42) == nil)
        // A single-field native window is unambiguous and allowed.
        let single = node("AXWindow", CGRect(x: 0, y: 0, width: 400, height: 300), children: [user, pass])
        #expect(LoginFieldLocator.form(in: single, pid: 42) != nil)
        // A different process's field is ignored.
        let foreign = node("AXGroup", CGRect(x: 0, y: 50, width: 200, height: 80), children: [user, pass])
        #expect(LoginFieldLocator.form(in: foreign, pid: 7) == nil)
    }

    func executor(_ mode: InputMode) -> Executor {
        Executor(mode: mode, poster: RecordingPoster())
    }

    func browserContext(host: String? = "expense.example.com", pid: pid_t = 42) -> SavedLoginContext {
        SavedLoginContext(identity: fakeIdentity(), appName: "Google Chrome", host: host, pid: pid)
    }

    @Test func dryRunDoesNotReadTheKeychainPresenceOrFields() {
        let ex = executor(.dryRun)
        ex.loginAuthorize = { _ in Issue.record("dry-run asked for user presence"); return LoginAuthorization(allowed: false) }
        ex.loginLookup = { _, _ in Issue.record("dry-run read the Keychain"); return nil }
        ex.loginContext = { _ in Issue.record("dry-run read the app identity/URL"); return nil }
        ex.loginForm = { _ in Issue.record("dry-run looked for fields"); return nil }
        let out = ex.execute(Command.fillLogin(name: "expense-site"), mapping: nil)
        #expect(out.ok && out.via == "dry-run")
        #expect(out.observed == ["login": "expense-site"])
        #expect(!"\(out.observedJSON)".contains(fakePass()) && !"\(out.observedJSON)".contains(fakeUser()))
    }

    @Test func fillRequiresPresenceAndTargetsOnlyTheConfiguredApp() {
        let ex = executor(.background)
        let values = Values()
        let frames = [CGRect(x: 10, y: 60, width: 100, height: 20), CGRect(x: 10, y: 90, width: 100, height: 20)]
        var reasons: [String] = []
        var contextPIDs: [pid_t] = []
        var formPIDs: [pid_t] = []
        var lookupContext: AnyObject?
        var filledFrames: [CGRect] = []
        ex.targetApp = "FixtureApp"
        ex.resolveTargetPID = { _ in 42 }
        ex.frontmostPID = { Issue.record("fill read the frontmost app instead of target-app"); return 99 }
        ex.loginContext = { pid in
            contextPIDs.append(pid)
            return SavedLoginContext(identity: fakeIdentity("com.example.Expense"), appName: "FixtureApp", host: nil, pid: 42)
        }
        ex.loginAuthorize = { reason in
            reasons.append(reason)
            return LoginAuthorization(allowed: true, context: nil)
        }
        ex.loginLookup = { name, ctx in
            lookupContext = ctx
            return fakeLogin("expense-site", bundleID: "com.example.Expense", host: "")
        }
        ex.loginForm = { pid in
            formPIDs.append(pid)
            return LoginFillForm(fillUsername: { values.user.append($0); return true },
                                 fillPassword: { values.pass.append($0); return true }, frames: frames)
        }
        ex.loginFilled = { filledFrames = $0 }
        let out = ex.execute(Command.fillLogin(name: "expense-site"), mapping: nil)
        #expect(out.ok && out.via == "keychain-fill" && out.error == nil)
        #expect(contextPIDs == [42] && formPIDs == [42])
        #expect(reasons.count == 1 && reasons[0].contains("FixtureApp") && reasons[0].contains("expense-site"))
        #expect(values.user == [fakeUser()] && values.pass == [fakePass()])
        #expect(filledFrames == frames)
        #expect(out.observed == ["login": "expense-site"])
        #expect(out.planned.isEmpty && ex.postedCount == 0)  // never presses Return or submits
        let visible = "\(out.observedJSON) \(out.observed) \(out.planned)"
        #expect(!visible.contains(fakeUser()) && !visible.contains(fakePass()) && !out.via.contains("canary"))
    }

    @Test func privateModeFillsOnlyTheBoundProcessAndNeverTheFrontmostApp() {
        let ex = executor(.background)
        ex.targetApp = "FixtureApp"
        ex.privateMode = true
        ex.boundTarget = { nil }
        ex.resolveTargetPID = { _ in 42 }
        ex.loginContext = { _ in Issue.record("private mode without a bound pid looked up another app"); return nil }
        #expect(ex.execute(Command.fillLogin(name: "expense-site"), mapping: nil).error == "login_scope_mismatch")

        ex.boundTarget = { ProcessIdentity(pid: 7, startSec: 1, startUsec: 0) }
        ex.targetApp = nil
        ex.frontmostPID = { Issue.record("private mode without a target app used the frontmost app"); return 99 }
        #expect(ex.execute(Command.fillLogin(name: "expense-site"), mapping: nil).error == "login_scope_mismatch")
        ex.targetApp = "FixtureApp"
        var seen: [pid_t] = []
        ex.loginContext = { pid in
            seen.append(pid)
            return SavedLoginContext(identity: fakeIdentity(), appName: "Chrome", host: "expense.example.com", pid: 7)
        }
        ex.loginAuthorize = { _ in LoginAuthorization(allowed: true) }
        ex.loginLookup = { _, _ in fakeLogin() }
        ex.loginForm = { pid in
            #expect(pid == 7)
            return LoginFillForm(fillUsername: { _ in true }, fillPassword: { _ in true })
        }
        #expect(ex.execute(Command.fillLogin(name: "expense-site"), mapping: nil).ok)
        #expect(seen == [7])
    }

    @Test func scopeAppSignatureSiteAndPresenceAreEnforced() {
        // Wrong page host, wrong team, wrong bundle, or native login on a browser page: all refused.
        for (login, ctx) in [
            (fakeLogin(), browserContext(host: "evil.example.com")),
            (fakeLogin(teamID: "OTHERTEAM1"), browserContext()),
            (fakeLogin(bundleID: "com.apple.Safari"), browserContext()),
            (fakeLogin(host: ""), browserContext()),
            (fakeLogin(), browserContext(host: nil)),
        ] {
            let ex = executor(.background)
            ex.frontmostPID = { 42 }
            ex.loginContext = { _ in ctx }
            ex.loginAuthorize = { _ in LoginAuthorization(allowed: true) }
            ex.loginLookup = { _, _ in login }
            ex.loginForm = { _ in Issue.record("scope mismatch still looked for fields"); return nil }
            #expect(ex.execute(Command.fillLogin(name: "expense-site"), mapping: nil).error == "login_scope_mismatch")
        }

        // Touch ID / account password denied: nothing read from the Keychain, no fields touched.
        let denied = executor(.background)
        var reason = ""
        denied.frontmostPID = { 42 }
        denied.loginContext = { _ in self.browserContext() }
        denied.loginAuthorize = { reason = $0; return LoginAuthorization(allowed: false) }
        denied.loginLookup = { _, _ in Issue.record("denied presence still read the Keychain"); return nil }
        denied.loginForm = { _ in Issue.record("denied presence looked for fields"); return nil }
        let deniedOut = denied.execute(Command.fillLogin(name: "expense-site"), mapping: nil)
        #expect(deniedOut.error == "login_auth_denied")
        #expect(reason.contains("Google Chrome") && reason.contains("expense.example.com"))

        // Missing login, missing fields and refused field writes keep their specific errors.
        let missing = executor(.background)
        missing.frontmostPID = { 42 }
        missing.loginContext = { _ in self.browserContext() }
        missing.loginAuthorize = { _ in LoginAuthorization(allowed: true) }
        missing.loginLookup = { _, _ in nil }
        #expect(missing.execute(Command.fillLogin(name: "missing"), mapping: nil).error == "login_not_found")

        let noFields = executor(.background)
        noFields.frontmostPID = { 42 }
        noFields.loginContext = { _ in self.browserContext() }
        noFields.loginAuthorize = { _ in LoginAuthorization(allowed: true) }
        noFields.loginLookup = { _, _ in fakeLogin() }
        noFields.loginForm = { _ in nil }
        #expect(noFields.execute(Command.fillLogin(name: "expense-site"), mapping: nil).error == "login_fields_not_found")

        let failed = executor(.background)
        failed.frontmostPID = { 42 }
        failed.loginContext = { _ in self.browserContext() }
        failed.loginAuthorize = { _ in LoginAuthorization(allowed: true) }
        failed.loginLookup = { _, _ in fakeLogin() }
        failed.loginForm = { _ in LoginFillForm(fillUsername: { _ in true }, fillPassword: { _ in false }) }
        let failOut = failed.execute(Command.fillLogin(name: "expense-site"), mapping: nil)
        #expect(failOut.error == "login_fill_failed" && !"\(failOut.observedJSON)".contains(fakePass()))
    }

    @Test func escCancelsAFillInProgressAndNeverLeavesAPartialUsername() {
        let pre = executor(.background)
        pre.isCancelled = { true }
        pre.loginContext = { _ in Issue.record("cancelled fill looked up the app"); return nil }
        pre.loginAuthorize = { _ in Issue.record("cancelled fill asked for presence"); return LoginAuthorization(allowed: false) }
        #expect(pre.execute(Command.fillLogin(name: "expense-site"), mapping: nil).error == "login_cancelled")

        let ex = executor(.background)
        var cancelled = false
        var userWrites: [String] = []
        var passWrites: [String] = []
        ex.frontmostPID = { 42 }
        ex.loginContext = { _ in self.browserContext() }
        ex.loginAuthorize = { _ in LoginAuthorization(allowed: true) }
        ex.loginLookup = { _, _ in fakeLogin() }
        ex.loginForm = { _ in
            LoginFillForm(fillUsername: { value in
                userWrites.append(value)
                if value == fakeUser() { cancelled = true }  // Esc arrives between the two fields
                return true
            }, fillPassword: { value in
                passWrites.append(value)
                return true
            })
        }
        ex.isCancelled = { cancelled }
        ex.loginFilled = { _ in Issue.record("cancelled fill still marked fields filled") }
        let out = ex.execute(Command.fillLogin(name: "expense-site"), mapping: nil)
        #expect(out.error == "login_cancelled")
        #expect(userWrites == [fakeUser(), ""])  // partial username is cleared
        #expect(passWrites.isEmpty)

        // Cancellation after the password write also clears both fields.
        var afterPass = false
        var clearedUser: [String] = []
        var clearedPass: [String] = []
        let late = executor(.background)
        late.frontmostPID = { 42 }
        late.loginContext = { _ in self.browserContext() }
        late.loginAuthorize = { _ in LoginAuthorization(allowed: true) }
        late.loginLookup = { _, _ in fakeLogin() }
        late.loginForm = { _ in
            LoginFillForm(fillUsername: { v in clearedUser.append(v); return true }, fillPassword: { v in
                clearedPass.append(v)
                if v == fakePass() { afterPass = true }
                return true
            })
        }
        late.isCancelled = { afterPass }
        let lateOut = late.execute(Command.fillLogin(name: "expense-site"), mapping: nil)
        #expect(lateOut.error == "login_cancelled")
        #expect(clearedUser == [fakeUser(), ""])
        #expect(clearedPass == [fakePass(), ""])

        // The session's stop path invalidates a presence prompt/fill in progress.
        var cfg = SessionConfig()
        cfg.mode = .background
        cfg.captureEnabled = false
        cfg.inputTap = false
        let s = ClientSession(config: cfg)
        var cancelledPrompt = false
        s.executor.cancelLogin = { cancelledPrompt = true }
        s.userStop()
        #expect(cancelledPrompt)
    }

    @MainActor @Test func confirmationPillNamesTargetAppAndSiteAndGuideNeverActs() async throws {
        var cfg = SessionConfig()
        cfg.mode = .background
        cfg.captureEnabled = false
        cfg.inputTap = false
        let s = ClientSession(config: cfg, overlay: OverlayController())
        s.loginConfirmationContext = { [self] in browserContext() }
        s.confirm(ConfirmRequest(confirmID: "c1", cmdID: "1", summary: #"fill login "expense-site""#, countdown: 5))
        #expect(s.overlay?.model.confirm?.summary == #"fill login "expense-site" in Google Chrome on expense.example.com"#)
        s.overlay?.model.answerConfirm(false)
        s.confirm(ConfirmRequest(confirmID: "c2", cmdID: "2", summary: "click 10 10", countdown: 5))
        #expect(s.overlay?.model.confirm?.summary == "click 10 10")
        s.overlay?.model.answerConfirm(false)

        let guide = executor(.guide)
        guide.loginLookup = { _, _ in Issue.record("Guide read a login"); return nil }
        guide.loginAuthorize = { _ in Issue.record("Guide asked for presence"); return LoginAuthorization(allowed: false) }
        let g = guide.execute(Command.fillLogin(name: "expense-site"), mapping: nil)
        #expect(!g.ok && g.error == Executor.guideRefusal)
    }

    @MainActor @Test func filledFieldsAreMaskedInFramesAndSessionTracksRedaction() async throws {
        let unit = Mapping(shotW: 100, shotH: 100,
                           display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 100, heightPt: 100, scale: 1))
        let rects = ScreenCapturer.redactionRects(for: [CGRect(x: 40, y: 40, width: 20, height: 20)], mapping: unit)
        #expect(rects == [CGRect(x: 40, y: 40, width: 20, height: 20)])
        let gray = try #require(ClientSession.grayJPEG(width: 100, height: 100))
        let masked = try #require(ScreenCapturer.redactedJPEG(gray, globalRects: [CGRect(x: 40, y: 40, width: 20, height: 20)],
                                                              mapping: unit, quality: 1.0))
        #expect(masked != gray)
        let before = try #require(NSBitmapImageRep(data: gray))
        let after = try #require(NSBitmapImageRep(data: masked))
        let cBefore = try #require(before.colorAt(x: 50, y: 50))
        let cAfter = try #require(after.colorAt(x: 50, y: 50))
        #expect(cBefore.brightnessComponent > 0.7 && cAfter.brightnessComponent < 0.1)
        let edge = try #require(after.colorAt(x: 5, y: 5))
        #expect(edge.brightnessComponent > 0.7)  // outside the filled fields the frame is unchanged

        var cfg = SessionConfig()
        cfg.mode = .background
        cfg.captureEnabled = false
        cfg.inputTap = false
        let s = ClientSession(config: cfg)
        s.executor.loginFilled([CGRect(x: 10, y: 10, width: 20, height: 20)])
        await Task.yield()
        try? await Task.sleep(nanoseconds: 20_000_000)
        #expect(s.redactedLoginRects == [CGRect(x: 10, y: 10, width: 20, height: 20)])
    }

    @MainActor @Test func escTwiceStopsAFillWaitingForPresenceThroughTheSession() async throws {
        var cfg = SessionConfig()
        cfg.mode = .background
        cfg.captureEnabled = false
        cfg.inputTap = false
        let s = ClientSession(config: cfg)
        let entered = DispatchSemaphore(value: 0)
        let release = DispatchSemaphore(value: 0)
        var fieldsTouched = false
        s.executor.frontmostPID = { 42 }
        s.executor.loginContext = { _ in self.browserContext() }
        s.executor.loginAuthorize = { _ in
            entered.signal()
            _ = release.wait(timeout: .now() + 5)
            return LoginAuthorization(allowed: true)
        }
        s.executor.cancelLogin = { release.signal() }
        s.executor.loginLookup = { _, _ in fakeLogin() }
        s.executor.loginForm = { _ in
            fieldsTouched = true
            return LoginFillForm(fillUsername: { _ in true }, fillPassword: { _ in true })
        }
        var done: [ExecOutcome] = []
        s.events.commandDone = { _, out in done.append(out) }
        s.queue = [WireCommand(cmdID: "c1", line: #"fill login "expense-site""#, frameSeq: nil, mode: "background")]
        s.pump()
        #expect(entered.wait(timeout: .now() + 2) == .success)
        s.userStop()  // Esc twice: cancels the presence prompt/fill and waits for the worker
        #expect(!fieldsTouched)
        try? await Task.sleep(nanoseconds: 50_000_000)
        #expect(done.isEmpty)
    }

    @MainActor @Test func sessionSendsFillLoginThroughDryRunFromTheWire() async throws {
        var cfg = SessionConfig()
        cfg.mode = .dryRun
        cfg.captureEnabled = false
        let s = ClientSession(config: cfg)
        var done: [ExecOutcome] = []
        s.events.commandDone = { _, out in done.append(out) }
        s.queue = [WireCommand(cmdID: "c1", line: #"fill login "expense-site""#, frameSeq: nil, mode: "dry-run")]
        s.pump()
        let end = Date().addingTimeInterval(2)
        while done.isEmpty && Date() < end { try? await Task.sleep(nanoseconds: 5_000_000) }
        let first = try #require(done.first)
        #expect(first.ok && first.via == "dry-run" && first.observed == ["login": "expense-site"])
    }
}
