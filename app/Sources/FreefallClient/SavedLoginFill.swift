import AppKit
import Foundation
import FreefallCore

/// The target app's code-signing identity, display name and (for browsers)
/// the real page host read from the browser's address field.
public struct SavedLoginContext: Equatable, Sendable {
    public var identity: AppIdentity
    public var appName: String
    /// The real page host for a browser; nil for a native app.
    public var host: String?
    public var pid: pid_t

    public init(identity: AppIdentity, appName: String, host: String? = nil, pid: pid_t) {
        self.identity = identity
        self.appName = appName
        self.host = host
        self.pid = pid
    }

    /// The context for `pid`, or the frontmost app when nil.
    public static func current(pid: pid_t? = nil) -> SavedLoginContext? {
        let app: NSRunningApplication?
        if let pid {
            app = NSRunningApplication(processIdentifier: pid)
        } else {
            app = Apps.frontmost
        }
        guard let app, let identity = AppSigning.identity(pid: app.processIdentifier) else { return nil }
        let name = app.localizedName ?? app.bundleIdentifier ?? identity.bundleID
        let host = SavedLoginFill.browserBundleIDs.contains(identity.bundleID)
            ? SavedLoginFill.addressHost(pid: app.processIdentifier)
            : nil
        return SavedLoginContext(identity: identity, appName: name, host: host, pid: app.processIdentifier)
    }
}

/// A node of the accessibility tree used to find one login form. Snapshotting
/// never reads a value; a secure field's subtree is not walked.
struct LoginFieldNode {
    var role: String
    var pid: pid_t
    var enabled: Bool
    var frame: CGRect?
    var isSecure: Bool
    var settable: Bool
    var name: String
    var children: [LoginFieldNode]
    var setValue: (String) -> Bool
}

/// Pure login-form locator over a field tree. The username field must be in
/// the nearest form-like container that also holds the secure field; a whole
/// window/webpage is never searched for "some other" text field.
enum LoginFieldLocator {
    static func snapshot(_ n: AXNode, pid: pid_t, depth: Int = 0, budget: inout Int) -> LoginFieldNode? {
        guard depth < 32, budget > 0 else { return nil }
        budget -= 1
        let role = n.role
        let secure = n.isSecure
        let samePID = n.pid == pid
        let settable = samePID && n.isSettable(kAXValueAttribute)
        let name = [n.title, n.label, n.string("AXPlaceholderValue") ?? "", n.identifier]
            .filter { !$0.isEmpty }.joined(separator: " ")
        let frame = samePID ? n.frame : nil
        var children: [LoginFieldNode] = []
        if !secure, !AXNode.textRoles.contains(role) {
            for c in n.children {
                if let s = snapshot(c, pid: pid, depth: depth + 1, budget: &budget) { children.append(s) }
            }
        }
        return LoginFieldNode(
            role: role, pid: n.pid, enabled: n.enabled, frame: frame, isSecure: secure,
            settable: settable, name: name, children: children,
            setValue: { value in n.pid == pid && n.set(kAXValueAttribute, value as CFString) }
        )
    }

    /// Every settable, enabled, non-secure text field under `node`.
    static func textFields(in node: LoginFieldNode, pid: pid_t) -> [LoginFieldNode] {
        if node.isSecure { return [] }
        if AXNode.textRoles.contains(node.role) {
            guard node.pid == pid, node.enabled, node.frame != nil, node.settable else { return [] }
            return [node]
        }
        return node.children.flatMap { textFields(in: $0, pid: pid) }
    }

    /// Secure settable fields with their ancestor chain (nearest parent last).
    static func secureFields(in node: LoginFieldNode, pid: pid_t, ancestors: [LoginFieldNode] = [])
        -> [(LoginFieldNode, [LoginFieldNode])]
    {
        if node.isSecure {
            guard node.pid == pid, node.enabled, node.frame != nil, node.settable else { return [] }
            return [(node, ancestors)]
        }
        var out: [(LoginFieldNode, [LoginFieldNode])] = []
        let path = ancestors + [node]
        for c in node.children { out += secureFields(in: c, pid: pid, ancestors: path) }
        return out
    }

    static func username(for pass: LoginFieldNode, ancestors: [LoginFieldNode], pid: pid_t) -> LoginFieldNode? {
        guard let pf = pass.frame else { return nil }
        let pcenter = CGPoint(x: pf.midX, y: pf.midY)
        for ancestor in ancestors.reversed() {
            if ancestor.role == "AXApplication" || ancestor.role == "AXWebArea" { return nil }
            let fields = textFields(in: ancestor, pid: pid)
            guard !fields.isEmpty else { continue }
            if ["AXWindow", "AXSheet", "AXDialog"].contains(ancestor.role) {
                // A window-wide fallback is only safe when it has a single text field.
                return fields.count == 1 ? fields[0] : nil
            }
            // Prefer a field above the password in the same container (the usual
            // username position), then the nearest to it.
            let above = fields.filter { ($0.frame?.midY ?? .infinity) <= pcenter.y }
            let candidates = above.isEmpty ? fields : above
            return candidates.min { a, b in
                let fa = a.frame ?? .null, fb = b.frame ?? .null
                let da = hypot(fa.midX - pcenter.x, fa.midY - pcenter.y)
                let db = hypot(fb.midX - pcenter.x, fb.midY - pcenter.y)
                return da < db
            }
        }
        return nil
    }

    static func form(in root: LoginFieldNode, pid: pid_t) -> LoginFillForm? {
        for (pass, ancestors) in secureFields(in: root, pid: pid) {
            guard let user = username(for: pass, ancestors: ancestors, pid: pid),
                  let uf = user.frame, let pf = pass.frame else { continue }
            return LoginFillForm(
                fillUsername: { v in user.pid == pid && user.setValue(v) },
                fillPassword: { v in pass.pid == pid && pass.setValue(v) },
                frames: [uf, pf]
            )
        }
        return nil
    }
}

/// Fillable username and password fields of one form.
public struct LoginFillForm {
    public var fillUsername: (String) -> Bool
    public var fillPassword: (String) -> Bool
    /// Global field rectangles that must be redacted from frames sent to the model.
    public var frames: [CGRect]

    public init(fillUsername: @escaping (String) -> Bool, fillPassword: @escaping (String) -> Bool, frames: [CGRect] = []) {
        self.fillUsername = fillUsername
        self.fillPassword = fillPassword
        self.frames = frames
    }

    /// Find one form's secure field and its username field. Never reads either
    /// field's value; a secure field's subtree is never listed or read.
    public static func live(pid: pid_t) -> LoginFillForm? {
        var budget = 3000
        guard let root = LoginFieldLocator.snapshot(AXNode.application(pid: pid), pid: pid, budget: &budget) else { return nil }
        return LoginFieldLocator.form(in: root, pid: pid)
    }
}

public enum SavedLoginFill {
    /// Browser bundle IDs whose address field holds the real page URL.
    public static let browserBundleIDs: Set<String> = [
        "com.apple.Safari", "com.apple.SafariTechnologyPreview",
        "com.google.Chrome", "com.google.Chrome.canary", "com.google.Chrome.beta",
        "com.microsoft.edgemac", "com.brave.Browser", "company.thebrowser.Browser",
        "org.mozilla.firefox", "com.vivaldi.Vivaldi", "com.operasoftware.Opera",
    ]

    /// Extract a site host from a browser address field value (`https://a/b` or `a/b`).
    public static func host(fromAddress raw: String?) -> String? {
        guard let text = raw?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { return nil }
        let candidate = text.contains("://") ? text : "https://\(text)"
        guard let comps = URLComponents(string: candidate),
              let scheme = comps.scheme?.lowercased(), scheme == "http" || scheme == "https",
              let host = comps.host?.lowercased(), !host.isEmpty,
              SavedLogin.normalizeHost(host) == host else { return nil }
        return host
    }

    /// Read the real page host from a browser's own address field (never the
    /// window title, page text, or anything the model reported). Page content
    /// (AXWebArea) is skipped; other text fields must look like an address bar.
    public static func addressHost(pid: pid_t) -> String? {
        let root = AXNode.application(pid: pid)
        var stack = root.windows.reversed().map { $0 }
        var seen = 0
        while let n = stack.popLast(), seen < 2500 {
            seen += 1
            if n.isSecure { continue }
            let role = n.role
            if role == "AXWebArea" { continue }  // never page content
            if role == "AXTextField" || role == "AXComboBox" {
                let marks = [n.identifier, n.label, n.title, n.string(kAXHelpAttribute) ?? ""]
                    .joined(separator: " ").lowercased()
                let addressLike = ["address", "url", "location", "omnibox", "enter address", "search with"]
                    .contains { marks.contains($0) }
                if addressLike, let host = host(fromAddress: n.value) { return host }
                continue
            }
            stack.append(contentsOf: n.children.reversed())
        }
        return nil
    }

    /// Enrich the fill confirmation with the local target app and real page
    /// host, without sending either to the brain or model. Nil for other lines.
    public static func confirmationSummary(_ summary: String, context: SavedLoginContext?) -> String? {
        guard let context, let parsed = CommandParser.parse(summary), case .fillLogin = parsed.command else { return nil }
        let site = context.host?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let app = context.appName.trimmingCharacters(in: .whitespacesAndNewlines)
        let where_ = site.isEmpty ? app : "\(app) on \(site)"
        return where_.isEmpty ? summary : "\(summary) in \(where_)"
    }
}
