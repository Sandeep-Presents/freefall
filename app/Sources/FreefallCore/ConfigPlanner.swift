import Foundation

extension BrainLaunch {
    /// The effective planner the app-managed brain will read from
    /// `~/.config/freefall/config.toml` (and the process environment).
    public struct ConfigPlanner: Equatable, Sendable {
        public let path: String
        public let providerSpec: String
        public let vendor: String
        public let model: String
        public let baseURL: String
        /// True when the endpoint came from [base_urls] or the environment
        /// rather than a provider's built-in default.
        public let configuredBaseURL: Bool
        public let gatewayHost: String?
        public let isLoopbackGateway: Bool

        public init(path: String, providerSpec: String, vendor: String, model: String, baseURL: String,
                    configuredBaseURL: Bool, gatewayHost: String?, isLoopbackGateway: Bool) {
            self.path = path
            self.providerSpec = providerSpec
            self.vendor = vendor
            self.model = model
            self.baseURL = baseURL
            self.configuredBaseURL = configuredBaseURL
            self.gatewayHost = gatewayHost
            self.isLoopbackGateway = isLoopbackGateway
        }

        /// The recipient named in consent and the menu bar. A loopback
        /// gateway is still named: it may forward frames to a remote model.
        public var recipient: String? {
            let v = vendor.lowercased()
            if v == "fake" { return nil }
            if ["ollama", "lmstudio", "vllm"].contains(v), isLoopbackGateway {
                return nil // a local model server: the model stays on this Mac
            }
            let company = Disclosure.company(vendor: vendor)
            let routed = Disclosure.modelCompany(model)
            let planner: String? = company.map { c in
                if let routed, routed != c { return "\(c) (\(routed) model)" }
                return c
            }
            let gateway: String? = {
                if v == "ollama" {
                    return "the Ollama server at \(gatewayHost ?? baseURL)"
                }
                if configuredBaseURL || company == nil {
                    return "the gateway at \(baseURL)"
                }
                return nil
            }()
            if let planner, let gateway { return "\(planner) via \(gateway)" }
            if let gateway { return gateway }
            if let planner { return planner }
            return baseURL.isEmpty ? nil : "the gateway at \(baseURL)"
        }

        public var endpointLabel: String { baseURL.isEmpty ? "provider default" : baseURL }
    }

    /// The result of resolving the planner config before any session opens.
    public enum ConfigPlan: Equatable, Sendable {
        case ready(ConfigPlanner)
        case missing(path: String)
        case invalid(path: String, reason: String)

        public var planner: ConfigPlanner? {
            if case .ready(let p) = self { return p }
            return nil
        }

        public var errorMessage: String? {
            switch self {
            case .ready:
                return nil
            case .missing(let path):
                return "No planner config at \(path). Create it with a provider and [base_urls], or pick a model in Settings > Models."
            case .invalid(let path, let reason):
                return "Planner config \(path) is invalid: \(reason). Fix the file and restart the brain, or pick a model in Settings > Models."
            }
        }
    }

    public static var userConfigPath: String {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".config/freefall/config.toml").path
    }

    /// Resolve the config file the app-managed brain will read. Missing and
    /// invalid files are errors instead of silently falling back to a model
    /// the user did not pick.
    public static func resolveConfigFile(path: String = userConfigPath,
                                         environment: [String: String] = ProcessInfo.processInfo.environment) -> ConfigPlan {
        guard FileManager.default.fileExists(atPath: path) else { return .missing(path: path) }
        guard let text = try? String(contentsOfFile: path, encoding: .utf8) else {
            return .invalid(path: path, reason: "cannot read the file as UTF-8")
        }
        return resolveConfigText(text, path: path, environment: environment)
    }

    /// Pure parser for the planner fields of config.toml: `provider`,
    /// `[base_urls]` / `base_urls.<vendor>`, and the FREEFALL_PROVIDER /
    /// FREEFALL_<VENDOR>_BASE_URL environment overrides the brain applies.
    public static func resolveConfigText(_ text: String, path: String,
                                          environment: [String: String] = [:]) -> ConfigPlan {
        let parsed: ParsedConfig
        do {
            parsed = try parseConfigPlanner(text)
        } catch let e as ConfigPlannerError {
            return .invalid(path: path, reason: e.reason)
        } catch {
            return .invalid(path: path, reason: "could not read the file")
        }

        var spec = parsed.provider ?? defaultProviderSpec
        if let env = environment["FREEFALL_PROVIDER"] { spec = env }
        spec = spec.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let colon = spec.firstIndex(of: ":") else {
            return .invalid(path: path, reason: "provider must be vendor:model, got \(spec)")
        }
        let vendor = spec[..<colon].trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let model = spec[spec.index(after: colon)...].trimmingCharacters(in: .whitespacesAndNewlines)
        guard !vendor.isEmpty, !model.isEmpty else {
            return .invalid(path: path, reason: "provider must be vendor:model, got \(spec)")
        }
        let normalizedSpec = "\(vendor):\(model)"

        let envName = "FREEFALL_\(vendor.uppercased().replacingOccurrences(of: "-", with: "_"))_BASE_URL"
        let envURL = environment[envName]?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let configURL = parsed.baseURLs[vendor] ?? ""
        let defaultURL = defaultBaseURLs[vendor] ?? ""
        let rawURL: String
        let configured: Bool
        if !envURL.isEmpty {
            rawURL = envURL
            configured = true
        } else if !configURL.isEmpty {
            rawURL = configURL
            configured = true
        } else {
            rawURL = defaultURL
            configured = false
        }
        let baseURL = rawURL.trimmingCharacters(in: .whitespacesAndNewlines)
        var gatewayHost: String?
        var loopback = false
        if !baseURL.isEmpty {
            do {
                let normalized = try checkPlannerBaseURL(vendor: vendor, url: baseURL, environment: environment)
                let components = URLComponents(string: normalized)
                let host = components?.host
                gatewayHost = host.map { host in
                    if let port = components?.port { return "\(host):\(port)" }
                    return host
                }
                loopback = host.map(Disclosure.isLoopback(host:)) ?? false
                return .ready(ConfigPlanner(
                    path: path, providerSpec: normalizedSpec, vendor: vendor, model: model,
                    baseURL: normalized, configuredBaseURL: configured, gatewayHost: gatewayHost,
                    isLoopbackGateway: loopback))
            } catch let e as ConfigPlannerError {
                return .invalid(path: path, reason: e.reason)
            } catch {
                return .invalid(path: path, reason: "base URL for \(vendor) is not valid")
            }
        }
        return .ready(ConfigPlanner(
            path: path, providerSpec: normalizedSpec, vendor: vendor, model: model,
            baseURL: "", configuredBaseURL: configured, gatewayHost: nil, isLoopbackGateway: false))
    }

    static let defaultProviderSpec = "openrouter:google/gemini-3.1-flash-lite"

    static let defaultBaseURLs: [String: String] = [
        "openai": "https://api.openai.com/v1",
        "anthropic": "https://api.anthropic.com/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta",
        "openrouter": "https://openrouter.ai/api/v1",
        "deepseek": "https://api.deepseek.com",
        "vercel": "https://ai-gateway.vercel.sh/v1",
        "ollama": "http://localhost:11434/v1",
        "lmstudio": "http://localhost:1234/v1",
        "vllm": "http://localhost:8000/v1",
        "openai-compatible": "http://localhost:8000/v1",
        "whisper-local": "http://127.0.0.1:8178/v1",
    ]

    struct ConfigPlannerError: Error {
        let reason: String
        init(_ reason: String) { self.reason = reason }
    }

    struct ParsedConfig {
        var provider: String?
        var baseURLs: [String: String] = [:]
    }

    static func checkPlannerBaseURL(vendor: String, url: String, environment: [String: String]) throws -> String {
        let trimmed = url.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let c = URLComponents(string: trimmed), let scheme = c.scheme?.lowercased(),
              ["http", "https"].contains(scheme), let host = c.host, !host.isEmpty,
              c.user == nil, c.password == nil, !trimmed.contains("://") || c.port.map({ (1...65535).contains($0) }) ?? true
        else {
            throw ConfigPlannerError("base URL for \(vendor) is not a valid http:// or https:// URL")
        }
        if c.user != nil || c.password != nil {
            throw ConfigPlannerError("base URL for \(vendor) must not contain credentials")
        }
        if scheme == "http" && !Disclosure.isLoopback(host: host)
            && environment["FREEFALL_ALLOW_CLEARTEXT_BASE_URL"] != "1" {
            throw ConfigPlannerError(
                "base URL for \(vendor) uses cleartext http:// to \(host), which would send keys and screenshots unencrypted; use https://, an SSH tunnel to a local port, or set FREEFALL_ALLOW_CLEARTEXT_BASE_URL=1")
        }
        return trimmed.hasSuffix("/") ? String(trimmed.reversed().drop { $0 == "/" }.reversed()) : trimmed
    }

    static func parseConfigPlanner(_ text: String) throws -> ParsedConfig {
        // Swift treats CRLF as one grapheme, so split after normalizing both
        // CRLF and bare CR line endings to LF.
        let normalized = text.replacingOccurrences(of: "\r\n", with: "\n")
            .replacingOccurrences(of: "\r", with: "\n")
        let cleaned = normalized.hasPrefix("\u{FEFF}") ? String(normalized.dropFirst()) : normalized
        var out = ParsedConfig()
        var section = ""
        var pendingBrackets = 0  // multiline arrays/inline tables in unknown keys
        var pendingQuote: Character?
        let lines = cleaned.split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
        for (i, rawLine) in lines.enumerated() {
            let lineNo = i + 1
            let raw = rawLine.hasSuffix("\r") ? String(rawLine.dropLast()) : rawLine
            if pendingBrackets > 0 || pendingQuote != nil {
                updateContinuation(raw, brackets: &pendingBrackets, quote: &pendingQuote)
                continue
            }
            guard let withoutComment = stripTOMLComment(raw) else {
                throw ConfigPlannerError("line \(lineNo): unterminated string")
            }
            let trimmed = withoutComment.trimmingCharacters(in: .whitespaces)
            if trimmed.isEmpty { continue }
            if trimmed.hasPrefix("[") {
                if trimmed.hasPrefix("[[") && trimmed.hasSuffix("]]") {
                    section = "__array__"
                    continue
                }
                guard trimmed.hasSuffix("]"), trimmed.count >= 2 else {
                    throw ConfigPlannerError("line \(lineNo): malformed table header")
                }
                let inner = String(trimmed.dropFirst().dropLast()).trimmingCharacters(in: .whitespaces)
                guard !inner.isEmpty else { throw ConfigPlannerError("line \(lineNo): malformed table header") }
                section = inner.replacingOccurrences(of: "\"", with: "").replacingOccurrences(of: "'", with: "")
                continue
            }
            guard let eq = firstUnquotedIndex(of: "=", in: trimmed) else {
                throw ConfigPlannerError("line \(lineNo): expected key = value")
            }
            let rawKey = String(trimmed[..<eq]).trimmingCharacters(in: .whitespaces)
            let rawValue = String(trimmed[trimmed.index(after: eq)...]).trimmingCharacters(in: .whitespaces)
            guard !rawKey.isEmpty else { throw ConfigPlannerError("line \(lineNo): expected key = value") }
            let parts = splitDottedKey(rawKey)
            let valueForArray = rawValue
            if section == "" && parts.isEmpty {
                throw ConfigPlannerError("line \(lineNo): invalid key")
            }
            if section == "base_urls" && parts.count == 1 {
                guard let value = parseTOMLString(rawValue) else {
                    throw ConfigPlannerError("line \(lineNo): base_urls.\(parts[0]) must be a string")
                }
                if out.baseURLs[parts[0]] != nil {
                    throw ConfigPlannerError("line \(lineNo): duplicate base_urls.\(parts[0])")
                }
                out.baseURLs[parts[0]] = value
            } else if section == "" && parts == ["provider"] {
                guard let value = parseTOMLString(rawValue) else {
                    throw ConfigPlannerError("line \(lineNo): provider must be a string")
                }
                if out.provider != nil { throw ConfigPlannerError("line \(lineNo): duplicate provider") }
                out.provider = value
            } else if section == "" && parts.count == 2 && parts[0] == "base_urls" {
                guard let value = parseTOMLString(rawValue) else {
                    throw ConfigPlannerError("line \(lineNo): base_urls.\(parts[1]) must be a string")
                }
                if out.baseURLs[parts[1]] != nil {
                    throw ConfigPlannerError("line \(lineNo): duplicate base_urls.\(parts[1])")
                }
                out.baseURLs[parts[1]] = value
            } else {
                let probe = rawValue.hasPrefix("\"\"\"") || rawValue.hasPrefix("'''")
                    ? "" : valueForArray
                updateContinuation(probe, brackets: &pendingBrackets, quote: &pendingQuote)
            }
        }
        if pendingQuote != nil { throw ConfigPlannerError("unterminated string") }
        return out
    }

    static func stripTOMLComment(_ line: String) -> String? {
        var quote: Character?
        var escaped = false
        var out = ""
        for ch in line {
            if let q = quote {
                out.append(ch)
                if q == "\"" && escaped {
                    escaped = false
                } else if q == "\"" && ch == "\\" {
                    escaped = true
                } else if ch == q {
                    quote = nil
                }
                continue
            }
            if ch == "\"" || ch == "'" {
                quote = ch
                out.append(ch)
            } else if ch == "#" {
                break
            } else {
                out.append(ch)
            }
        }
        if quote != nil { return nil }
        return out
    }

    static func firstUnquotedIndex(of needle: Character, in text: String) -> String.Index? {
        var quote: Character?
        var escaped = false
        var i = text.startIndex
        while i < text.endIndex {
            let ch = text[i]
            if let q = quote {
                if q == "\"" && escaped {
                    escaped = false
                } else if q == "\"" && ch == "\\" {
                    escaped = true
                } else if ch == q {
                    quote = nil
                }
            } else if ch == "\"" || ch == "'" {
                quote = ch
            } else if ch == needle {
                return i
            }
            i = text.index(after: i)
        }
        return nil
    }

    static func splitDottedKey(_ key: String) -> [String] {
        var out: [String] = []
        var current = ""
        var quote: Character?
        var escaped = false
        for ch in key {
            if let q = quote {
                if q == "\"" && escaped {
                    current.append(ch)
                    escaped = false
                } else if q == "\"" && ch == "\\" {
                    escaped = true
                } else if ch == q {
                    quote = nil
                } else {
                    current.append(ch)
                }
            } else if ch == "\"" || ch == "'" {
                quote = ch
            } else if ch == "." {
                out.append(current.trimmingCharacters(in: .whitespaces))
                current = ""
            } else {
                current.append(ch)
            }
        }
        out.append(current.trimmingCharacters(in: .whitespaces))
        return out.isEmpty ? [key] : out
    }

    static func parseTOMLString(_ raw: String) -> String? {
        let s = raw.trimmingCharacters(in: .whitespaces)
        guard !s.isEmpty else { return nil }
        if s.hasPrefix("\"\"\"") || s.hasPrefix("'''") { return nil }
        let quote = s.first!
        guard quote == "\"" || quote == "'" else { return nil }
        var i = s.index(after: s.startIndex)
        var out = ""
        var escaped = false
        while i < s.endIndex {
            let ch = s[i]
            if quote == "'" {
                if ch == "'" {
                    let rest = s[s.index(after: i)...].trimmingCharacters(in: .whitespaces)
                    return rest.isEmpty ? out : nil
                }
                out.append(ch)
            } else if escaped {
                switch ch {
                case "\"": out.append("\"")
                case "\\": out.append("\\")
                case "n": out.append("\n")
                case "r": out.append("\r")
                case "t": out.append("\t")
                case "b": out.append("\u{08}")
                case "f": out.append("\u{0C}")
                case "u", "U":
                    let n = ch == "u" ? 4 : 8
                    let start = s.index(after: i)
                    guard let end = s.index(start, offsetBy: n, limitedBy: s.endIndex),
                          let scalar = UInt32(s[start..<end], radix: 16),
                          let us = UnicodeScalar(scalar) else { return nil }
                    out.unicodeScalars.append(us)
                    i = end
                    escaped = false
                    continue
                default: return nil
                }
                escaped = false
            } else if ch == "\\" {
                escaped = true
            } else if ch == "\"" {
                let rest = s[s.index(after: i)...].trimmingCharacters(in: .whitespaces)
                return rest.isEmpty ? out : nil
            } else {
                out.append(ch)
            }
            i = s.index(after: i)
        }
        return nil
    }

    static func updateContinuation(_ text: String, brackets: inout Int, quote: inout Character?) {
        var escaped = false
        for ch in text {
            if let q = quote {
                if q == "\"" && escaped {
                    escaped = false
                } else if q == "\"" && ch == "\\" {
                    escaped = true
                } else if ch == q {
                    quote = nil
                }
                continue
            }
            if ch == "\"" || ch == "'" {
                quote = ch
            } else if ch == "[" || ch == "{" {
                brackets += 1
            } else if ch == "]" || ch == "}" {
                brackets = max(0, brackets - 1)
            }
        }
    }
}
