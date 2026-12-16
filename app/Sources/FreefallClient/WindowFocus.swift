import AppKit
import ApplicationServices
import FreefallCore

/// Resolve spoken titles on the Mac that owns the windows. Only a result code goes on the wire.
enum WindowFocus {
    struct Candidate {
        let title: String
        let raise: (_ isCurrent: () -> Bool) -> Bool
    }

    static func words(_ text: String) -> [String] {
        let plain = text.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: Locale(identifier: "en_US_POSIX"))
        return plain.split { !$0.isLetter && !$0.isNumber }.map(String.init)
    }

    /// One insertion, deletion or substitution in a word long enough to distinguish a title.
    static func close(_ a: String, _ b: String) -> Bool {
        guard min(a.count, b.count) >= 4, abs(a.count - b.count) <= 1 else { return false }
        var left = a[...], right = b[...]
        while let first = left.first, first == right.first { left.removeFirst(); right.removeFirst() }
        while let last = left.last, last == right.last { left.removeLast(); right.removeLast() }
        return left.count <= 1 && right.count <= 1
    }

    static func score(_ query: [String], title: String) -> Int {
        guard !query.isEmpty else { return 1 } // just an app name: ask if it owns several windows
        let title = words(String(title.prefix(512)))
        if title == query { return 100 }
        if title.joined(separator: " ").containsWords(query) { return 90 }
        var exact = 0
        for word in query {
            if title.contains(word) { exact += 1 }
            else if !title.contains(where: { close(word, $0) }) { return 0 }
        }
        return 50 + 30 * exact / query.count
    }

    /// An explicit "in APP" always limits the search. Also recognize a spoken app suffix.
    static func scope(_ text: String, appNames: [[String]]) -> (query: [String], app: [String]?) {
        var query = words(text)
        // VS Code's bundle is named Visual Studio Code; macOS may display it as Code.
        if query.suffix(2) == ["vs", "code"] { query = Array(query.dropLast(2)) + ["visual", "studio", "code"] }
        if query.last == "vscode" { query = Array(query.dropLast()) + ["visual", "studio", "code"] }
        if let i = query.lastIndex(of: "in"), i + 1 < query.count {
            return (Array(query[..<i]), Array(query[(i + 1)...]))
        }
        let suffix = appNames.filter { !$0.isEmpty && query.suffix($0.count).elementsEqual($0) }
            .max { $0.count < $1.count }
        return (suffix.map { Array(query.dropLast($0.count)) } ?? query, suffix)
    }

    static func run(_ text: String, mode: InputMode, targetApp: String?, clock: SessionClock, isCurrent: () -> Bool) -> ExecOutcome {
        guard mode == .drive || mode == .dryRun else {
            return ExecOutcome(ok: false, error: mode == .guide ? Executor.guideRefusal : "window_requires_drive", via: "none")
        }
        if mode == .drive && !AXPermission.trusted {
            return ExecOutcome(ok: false, error: "window_accessibility", via: "none")
        }
        let apps: [NSRunningApplication]
        if let targetApp { apps = Apps.find(targetApp).map { [$0] } ?? [] }
        else { apps = NSWorkspace.shared.runningApplications.filter { $0.activationPolicy == .regular } }
        let named = apps.filter { $0.processIdentifier != ProcessInfo.processInfo.processIdentifier }.map { app in
            (app, [app.localizedName, app.bundleURL?.deletingPathExtension().lastPathComponent].compactMap { $0 }.map(words))
        }
        let request = scope(text, appNames: named.flatMap { $0.1 } + [["visual", "studio", "code"]])
        // Electron can omit windows on another Space from AXWindows. WindowServer
        // still lists their titles, and the app's Window menu can raise them.
        let rows = CGWindowListCopyWindowInfo(.excludeDesktopElements, kCGNullWindowID) as? [[String: Any]] ?? []
        var candidates: [Candidate] = []
        for (app, names) in named where request.app.map(names.contains) ?? true {
            guard isCurrent() else { return ExecOutcome(ok: false, error: "stopped", via: "none") }
            let root = AXNode.application(pid: app.processIdentifier)
            AXUIElementSetMessagingTimeout(root.element, 0.2)
            var accessible: [String] = []
            for window in root.allWindows {
                guard isCurrent() else { return ExecOutcome(ok: false, error: "stopped", via: "none") }
                guard window.subrole == kAXStandardWindowSubrole else { continue }
                let title = window.title
                guard !title.isEmpty else { continue }
                accessible.append(title)
                candidates.append(Candidate(title: title) { raise(window, in: app, root: root, title: title, isCurrent: $0) })
            }
            for row in rows where row[kCGWindowOwnerPID as String] as? pid_t == app.processIdentifier {
                guard row[kCGWindowLayer as String] as? Int == 0,
                      let title = row[kCGWindowName as String] as? String, !title.isEmpty else { continue }
                if let i = accessible.firstIndex(of: title) {
                    accessible.remove(at: i)
                } else {
                    candidates.append(Candidate(title: title) { raiseFromMenu(title, in: app, root: root, isCurrent: $0) })
                }
            }
        }
        return choose(request.query, from: candidates, mode: mode, clock: clock, isCurrent: isCurrent)
    }

    static func choose(_ query: [String], from candidates: [Candidate], mode: InputMode, clock: SessionClock,
                       isCurrent: () -> Bool = { true }) -> ExecOutcome {
        let ranked = candidates.map { ($0, score(query, title: $0.title)) }
        guard let best = ranked.map({ $0.1 }).max(), best > 0 else {
            return ExecOutcome(ok: false, error: "window_not_found", via: "none")
        }
        let matches = ranked.filter { $0.1 == best }
        guard matches.count == 1 else { return ExecOutcome(ok: false, error: "window_ambiguous", via: "none") }
        if mode == .dryRun { return ExecOutcome(ok: true, via: "dry-run", observed: ["open": "window"]) }
        guard isCurrent() else { return ExecOutcome(ok: false, error: "stopped", via: "none") }
        let raised = mode == .drive && matches[0].0.raise(isCurrent)
        guard isCurrent() else { return ExecOutcome(ok: false, error: "stopped", via: "none") }
        guard raised else { return ExecOutcome(ok: false, error: "window_focus_failed", via: "none") }
        return ExecOutcome(ok: true, via: "ax-focus", postedAt: clock.now(), observed: ["open": "window"])
    }

    private static func raiseFromMenu(_ title: String, in app: NSRunningApplication, root: AXNode, isCurrent: () -> Bool) -> Bool {
        let windowMenu = Bundle(for: NSApplication.self).localizedString(forKey: "Window", value: "Window", table: nil)
        guard !app.isTerminated, let bar = root.node(kAXMenuBarAttribute),
              let item = bar.children.first(where: { $0.title == windowMenu || $0.title == "Window" }),
              let menu = item.children.first(where: { $0.role == kAXMenuRole }) else { return false }
        let entries = menu.children.filter { $0.role == kAXMenuItemRole && $0.title == title && $0.enabled }
        guard entries.count == 1, isCurrent(), app.activate(), isCurrent(), entries[0].perform(kAXPressAction) else { return false }
        return waitForFocus(isCurrent: isCurrent) { focusedWindow(in: app, root: root)?.title == title }
    }

    private static func focusedWindow(in app: NSRunningApplication, root: AXNode) -> AXNode? {
        guard AXNode.systemWide.node(kAXFocusedApplicationAttribute)?.pid == app.processIdentifier else { return nil }
        return root.node(kAXFocusedWindowAttribute)
    }

    // Stop waits for the input queue. Leave it as soon as the generation changes,
    // even if the target window is still moving between Spaces.
    static func waitForFocus(isCurrent: () -> Bool, matches: () -> Bool) -> Bool {
        let deadline = ContinuousClock.now + .seconds(1)
        while isCurrent(), ContinuousClock.now < deadline {
            if matches() { return isCurrent() }
            Thread.sleep(forTimeInterval: 0.02)
        }
        return false
    }

    private static func raise(_ window: AXNode, in app: NSRunningApplication, root: AXNode, title: String, isCurrent: () -> Bool) -> Bool {
        guard !app.isTerminated, window.title == title, window.pid == app.processIdentifier, isCurrent() else { return false }
        if (window.attr(kAXMinimizedAttribute) as? Bool) == true && !window.set(kAXMinimizedAttribute, kCFBooleanFalse) { return false }
        guard isCurrent(), app.activate(), isCurrent(), window.perform(kAXRaiseAction) else { return false }
        if window.isSettable(kAXMainAttribute), isCurrent() { _ = window.set(kAXMainAttribute, kCFBooleanTrue) }
        return waitForFocus(isCurrent: isCurrent) {
            guard let focused = focusedWindow(in: app, root: root) else { return false }
            return CFEqual(focused.element, window.element)
        }
    }
}

private extension String {
    func containsWords(_ words: [String]) -> Bool {
        (" " + self + " ").contains(" " + words.joined(separator: " ") + " ")
    }
}
