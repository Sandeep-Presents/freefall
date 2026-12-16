import Foundation
import Testing
@testable import FreefallClient

// Synthetic values built at runtime: never real credentials, never secret-like literals.
private func sampleUser() -> String { ["sample", "user"].joined(separator: "-") }
private func sampleSecret() -> String { ["not", "a", "real", "credential"].joined(separator: "-") }

private func sampleLogin(name: String = "expense-site",
                         bundleID: String = "com.example.Expense",
                         teamID: String = "TEAM123456",
                         host: String = "expense.example.com",
                         user: String = sampleUser(),
                         secret: String = sampleSecret()) -> SavedLogin? {
    SavedLogin(name: name, bundleID: bundleID, teamID: teamID, host: host, username: user, password: secret)
}

@Suite struct SavedLoginsTests {
    @Test func validatesAndNormalizesFields() {
        let login = SavedLogin(name: "  expense-site ", bundleID: " com.example.Expense ", teamID: " TEAM123456 ",
                               host: " Expense.Example.COM ", username: " \(sampleUser()) ", password: " \(sampleSecret()) ")
        #expect(login?.name == "expense-site")
        #expect(login?.bundleID == "com.example.Expense" && login?.teamID == "TEAM123456")
        #expect(login?.host == "expense.example.com")
        #expect(login?.username == sampleUser() && login?.password == " \(sampleSecret()) ")
        #expect(SavedLogin(name: "bank", bundleID: "com.example.Bank", teamID: "TEAM123456",
                          username: sampleUser(), password: sampleSecret())?.host == "")

        for bad in [
            SavedLogin(name: "", bundleID: "com.example.Expense", teamID: "TEAM123456", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: "   ", bundleID: "com.example.Expense", teamID: "TEAM123456", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: String(repeating: "a", count: 65), bundleID: "com.example.Expense", teamID: "TEAM123456", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: "bad\nname", bundleID: "com.example.Expense", teamID: "TEAM123456", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: "ok", bundleID: "", teamID: "TEAM123456", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: "ok", bundleID: "com.example.Expense", teamID: "", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: "ok", bundleID: "com example", teamID: "TEAM123456", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: "ok", bundleID: "com.example.Expense", teamID: "TEAM 123", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: "ok", bundleID: "com.example.Expense", teamID: "TEAM123456", host: "https://example.com", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: "ok", bundleID: "com.example.Expense", teamID: "TEAM123456", host: "example.com/path", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: "ok", bundleID: "com.example.Expense", teamID: "TEAM123456", host: "example.com:443", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: "ok", bundleID: "com.example.Expense", teamID: "TEAM123456", host: "bad..example.com", username: sampleUser(), password: sampleSecret()),
            SavedLogin(name: "ok", bundleID: "com.example.Expense", teamID: "TEAM123456", username: "", password: sampleSecret()),
            SavedLogin(name: "ok", bundleID: "com.example.Expense", teamID: "TEAM123456", username: sampleUser(), password: ""),
        ] {
            #expect(bad == nil)
        }
    }

    @Test func bindsToCodeSignatureIdentityAndExactPageHost() {
        let native = sampleLogin(name: "mail", bundleID: "com.apple.mail", host: "")!
        let identity = AppIdentity(bundleID: "com.apple.mail", teamID: "TEAM123456")!
        #expect(native.matches(identity: identity, host: nil))
        #expect(native.matches(identity: identity, host: ""))
        #expect(!native.matches(identity: identity, host: "anything.example"))  // native login never fills a browser page
        // Same display name, different signing identity or team: refused.
        #expect(!native.matches(identity: AppIdentity(bundleID: "com.evil.mail", teamID: "TEAM123456")!, host: nil))
        #expect(!native.matches(identity: AppIdentity(bundleID: "com.apple.mail", teamID: "OTHERTEAM1")!, host: nil))

        let browser = sampleLogin(name: "expense", bundleID: "com.google.Chrome", host: "Expense.Example.com")!
        let chrome = AppIdentity(bundleID: "com.google.Chrome", teamID: "TEAM123456")!
        #expect(browser.matches(identity: chrome, host: "expense.example.com"))
        #expect(!browser.matches(identity: chrome, host: "evil.example.com"))
        #expect(!browser.matches(identity: chrome, host: nil))
        #expect(!browser.matches(identity: AppIdentity(bundleID: "com.apple.Safari", teamID: "TEAM123456")!, host: "expense.example.com"))
        #expect(!browser.matches(identity: AppIdentity(bundleID: "com.google.Chrome", teamID: "OTHERTEAM1")!, host: "expense.example.com"))
        // A native login (empty host) never matches a browser page.
        let chromeNative = sampleLogin(name: "browser-native", bundleID: "com.google.Chrome", host: "")!
        #expect(!chromeNative.matches(identity: chrome, host: "expense.example.com"))
    }

    @Test func promptNamesTheTargetAppAndSite() {
        let withSite = SavedLogin.prompt(loginName: "expense-site", appName: "Google Chrome", host: "expense.example.com")
        #expect(withSite.contains("expense-site") && withSite.contains("Google Chrome") && withSite.contains("expense.example.com"))
        let native = SavedLogin.prompt(loginName: "mail", appName: "Mail", host: "")
        #expect(native.contains("mail") && native.contains("Mail"))
    }

    @Test func payloadRoundTripsAndNeverExposesValuesInNames() throws {
        let login = try #require(sampleLogin())
        let data = try JSONEncoder().encode(login)
        #expect(try JSONDecoder().decode(SavedLogin.self, from: data) == login)
        #expect(!login.name.contains(sampleUser()) && !login.name.contains(sampleSecret()))
    }
}

/// Storage tests use in-memory fake Keychain items (no real Keychain, no real
/// credentials) and restore the production closures afterwards.
@Suite(.serialized) struct SavedLoginsStorageTests {
    @Test func fakeKeychainRoundTripListsNamesOnlyAndDeletes() throws {
        var items: [String: Data] = [:]
        let old = (SavedLogins.saveItem, SavedLogins.loadItem, SavedLogins.deleteItem, SavedLogins.listNames)
        defer {
            (SavedLogins.saveItem, SavedLogins.loadItem, SavedLogins.deleteItem, SavedLogins.listNames) = old
        }
        SavedLogins.saveItem = { data, account in items[account] = data; return true }
        SavedLogins.loadItem = { account, _ in items[account] }
        SavedLogins.deleteItem = { account in items.removeValue(forKey: account) != nil }
        SavedLogins.listNames = { Array(items.keys) }

        #expect(SavedLogins.names().isEmpty)
        let login = try #require(sampleLogin())
        #expect(SavedLogins.save(login))
        #expect(SavedLogins.names() == ["expense-site"])
        #expect(SavedLogins.load(name: "expense-site") == login)
        #expect(SavedLogins.load(name: "missing") == nil)
        let replaced = try #require(sampleLogin(bundleID: "com.example.Other", host: "other.example.com"))
        #expect(SavedLogins.save(replaced))
        #expect(SavedLogins.load(name: "expense-site") == replaced)
        #expect(SavedLogins.names() == ["expense-site"])
        #expect(SavedLogins.delete(name: "expense-site"))
        #expect(SavedLogins.names().isEmpty && SavedLogins.load(name: "expense-site") == nil)
        #expect(!SavedLogins.delete(name: "missing"))
    }

    @Test func corruptOrMismatchedFakeItemsAreIgnored() {
        let old = (SavedLogins.saveItem, SavedLogins.loadItem, SavedLogins.deleteItem, SavedLogins.listNames)
        defer {
            (SavedLogins.saveItem, SavedLogins.loadItem, SavedLogins.deleteItem, SavedLogins.listNames) = old
        }
        SavedLogins.loadItem = { _, _ in Data("not json".utf8) }
        #expect(SavedLogins.load(name: "anything") == nil)
        // An item stored under a different account name is not loaded.
        let login = sampleLogin()!
        SavedLogins.loadItem = { _, _ in try? JSONEncoder().encode(login) }
        #expect(SavedLogins.load(name: "other") == nil)
        #expect(SavedLogins.load(name: "expense-site") == login)
    }
}
