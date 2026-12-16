import Foundation
import LocalAuthentication
import Security

/// The code-signing identity a saved login is bound to: the bundle identifier
/// and Apple Developer team identifier read from the app's signature. Names
/// can be copied; these cannot.
public struct AppIdentity: Codable, Equatable, Sendable {
    public var bundleID: String
    public var teamID: String

    public static let maxBundleID = 200
    public static let maxTeamID = 64

    public init?(bundleID: String, teamID: String) {
        let b = bundleID.trimmingCharacters(in: .whitespacesAndNewlines)
        let t = teamID.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !b.isEmpty, b.count <= Self.maxBundleID, Self.plain(b),
              !t.isEmpty, t.count <= Self.maxTeamID, Self.plain(t),
              !b.contains(where: { $0.isWhitespace }), !t.contains(where: { $0.isWhitespace }) else { return nil }
        self.bundleID = b
        self.teamID = t
    }

    private static func plain(_ s: String) -> Bool {
        !s.unicodeScalars.contains { CharacterSet.controlCharacters.contains($0) }
    }

    /// True when two identities are exactly the same signed app.
    public func matches(_ other: AppIdentity) -> Bool {
        bundleID == other.bundleID && teamID == other.teamID
    }
}

/// Reads an app's bundle identifier and team identifier from its code signature.
public enum AppSigning {
    public static func identity(pid: pid_t) -> AppIdentity? {
        var code: SecCode?
        let attrs = [kSecGuestAttributePid: NSNumber(value: pid)] as CFDictionary
        guard SecCodeCopyGuestWithAttributes(nil, attrs, [], &code) == errSecSuccess, let code else { return nil }
        var staticCode: SecStaticCode?
        guard SecCodeCopyStaticCode(code, [], &staticCode) == errSecSuccess, let staticCode else { return nil }
        var info: CFDictionary?
        guard SecCodeCopySigningInformation(staticCode, SecCSFlags(rawValue: kSecCSSigningInformation), &info) == errSecSuccess,
              let d = info as? [String: Any],
              let bundle = d[kSecCodeInfoIdentifier as String] as? String,
              let team = d[kSecCodeInfoTeamIdentifier as String] as? String else { return nil }
        return AppIdentity(bundleID: bundle, teamID: team)
    }
}

/// One saved login. Username and password live only in a login-Keychain item
/// protected by user presence; the saved scope binds it to an app's signing
/// identity and (for browsers) a site host. Never log this value or send it to
/// the brain or model.
public struct SavedLogin: Codable, Equatable, Sendable {
    public var name: String
    public var bundleID: String
    public var teamID: String
    /// Exact lowercased site host for a browser login; empty for a native app.
    public var host: String
    public var username: String
    public var password: String

    public static let maxName = 64
    public static let maxHost = 253
    public static let maxUsername = 200
    public static let maxPassword = 1024

    public var identity: AppIdentity? { AppIdentity(bundleID: bundleID, teamID: teamID) }

    public init?(name: String, bundleID: String, teamID: String, host: String = "",
                 username: String, password: String) {
        let n = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let u = username.trimmingCharacters(in: .whitespacesAndNewlines)
        let h = Self.normalizeHost(host)
        guard !n.isEmpty, n.count <= Self.maxName, Self.plain(n),
              let identity = AppIdentity(bundleID: bundleID, teamID: teamID),
              let h, h.count <= Self.maxHost, h.isEmpty || Self.validHost(h),
              !u.isEmpty, u.count <= Self.maxUsername, Self.plain(u),
              !password.isEmpty, password.count <= Self.maxPassword else { return nil }
        self.name = n
        self.bundleID = identity.bundleID
        self.teamID = identity.teamID
        self.host = h
        self.username = u
        self.password = password
    }

    private static func plain(_ s: String) -> Bool {
        !s.unicodeScalars.contains { CharacterSet.controlCharacters.contains($0) }
    }

    private static func validHost(_ h: String) -> Bool {
        guard !h.contains("/"), !h.contains(":"), !h.contains("@"), !h.contains(" ") else { return false }
        var c = URLComponents()
        c.scheme = "https"
        c.host = h
        guard let url = c.url, url.host?.lowercased() == h, url.path.isEmpty, url.port == nil,
              url.user == nil, url.password == nil else { return false }
        return h.split(separator: ".", omittingEmptySubsequences: false).allSatisfy { !$0.isEmpty }
    }

    /// Trim and lowercase a site host; "" is allowed for native apps, nil means invalid.
    public static func normalizeHost(_ raw: String) -> String? {
        let h = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return h.isEmpty || validHost(h) ? h : nil
    }

    /// True only when the active app's code-signing identity and the real page
    /// host (for browser logins) match the saved scope exactly.
    public func matches(identity: AppIdentity, host: String?) -> Bool {
        guard self.identity == identity else { return false }
        let actual = host?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() ?? ""
        return actual == self.host
    }

    /// Prompt shown before Touch ID / account password and in the confirmation pill.
    public static func prompt(loginName: String, appName: String, host: String?) -> String {
        let app = appName.trimmingCharacters(in: .whitespacesAndNewlines)
        let site = host?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let where_ = site.isEmpty ? app : "\(app) on \(site)"
        return "Fill saved login \"\(loginName)\" in \(where_)"
    }
}

/// User-presence check (Touch ID or the account password) for filling a saved
/// login. The LAContext reason names the target app and site.
public struct LoginAuthorization: Sendable {
    public var allowed: Bool
    public var context: LAContext?
    public init(allowed: Bool, context: LAContext? = nil) {
        self.allowed = allowed
        self.context = context
    }
}

public enum LoginPresence {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var active: LAContext?

    public static func authorize(reason: String) -> LoginAuthorization {
        let ctx = LAContext()
        lock.lock()
        active = ctx
        lock.unlock()
        defer {
            lock.lock()
            if active === ctx { active = nil }
            lock.unlock()
        }
        var error: NSError?
        guard ctx.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error) else {
            return LoginAuthorization(allowed: false)
        }
        let done = DispatchSemaphore(value: 0)
        var ok = false
        ctx.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason) { success, _ in
            ok = success
            done.signal()
        }
        if done.wait(timeout: .now() + 120) == .timedOut {
            ctx.invalidate()
            return LoginAuthorization(allowed: false)
        }
        return ok ? LoginAuthorization(allowed: true, context: ctx) : LoginAuthorization(allowed: false)
    }

    /// Esc twice or another stop invalidates a prompt in progress.
    public static func cancel() {
        lock.lock()
        let ctx = active
        lock.unlock()
        ctx?.invalidate()
    }
}

/// Keychain-only storage for saved logins, one generic-password item per name
/// under a dedicated service derived from `KeychainStore.service`. Items are
/// protected by user presence and the closures below can be replaced with
/// in-memory fakes in tests (no real Keychain or credentials).
public enum SavedLogins {
    public static var service: String { "\(KeychainStore.service).logins" }

    public static var saveItem: (Data, String) -> Bool = { data, account in
        KeychainStore.saveProtectedData(data, account: account, service: SavedLogins.service)
    }
    public static var loadItem: (String, LAContext?) -> Data? = { account, context in
        KeychainStore.readData(account: account, service: SavedLogins.service, context: context)
    }
    public static var deleteItem: (String) -> Bool = { account in
        KeychainStore.deleteData(account: account, service: SavedLogins.service)
    }
    public static var listNames: () -> [String] = {
        KeychainStore.accounts(service: SavedLogins.service)
    }

    /// Names only; never reads the secret payload.
    public static func names() -> [String] {
        Array(Set(listNames().filter { !$0.isEmpty && $0.count <= SavedLogin.maxName })).sorted()
    }

    /// Values for the client executor only; Settings never calls this.
    public static func load(name: String, context: LAContext? = nil) -> SavedLogin? {
        let n = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !n.isEmpty, let data = loadItem(n, context), let raw = try? JSONDecoder().decode(SavedLogin.self, from: data),
              let login = SavedLogin(name: raw.name, bundleID: raw.bundleID, teamID: raw.teamID, host: raw.host,
                                     username: raw.username, password: raw.password),
              login == raw, login.name == n else { return nil }
        return login
    }

    @discardableResult
    public static func save(_ login: SavedLogin) -> Bool {
        guard let clean = SavedLogin(name: login.name, bundleID: login.bundleID, teamID: login.teamID, host: login.host,
                                     username: login.username, password: login.password),
              let data = try? JSONEncoder().encode(clean) else { return false }
        return saveItem(data, clean.name)
    }

    @discardableResult
    public static func delete(name: String) -> Bool {
        deleteItem(name)
    }
}
