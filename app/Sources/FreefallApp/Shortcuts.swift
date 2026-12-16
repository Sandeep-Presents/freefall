import AppIntents
import FreefallCore

/// Mode chosen in the Shortcut. Dry-run is the default; acting modes must be
/// picked explicitly in the Shortcut (Drive still needs Drive consent in Freefall).
enum ShortcutMode: String, AppEnum {
    case dryRun = "dry-run"
    case background
    case drive

    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Mode"
    static let caseDisplayRepresentations: [ShortcutMode: DisplayRepresentation] = [
        .dryRun: "Dry-run (plan only)",
        .background: "Background",
        .drive: "Drive (needs consent in Freefall)",
    ]

    var inputMode: InputMode {
        switch self {
        case .dryRun: return .dryRun
        case .background: return .background
        case .drive: return .drive
        }
    }
}

struct AskFreefallIntent: AppIntent {
    static let title: LocalizedStringResource = "Ask Freefall"
    static let description = IntentDescription(
        "Send a request to Freefall and return its final answer. Starts in Dry-run unless another mode is chosen."
    )
    static let openAppWhenRun = false

    @Parameter(title: "Request", requestValueDialog: IntentDialog("What should Freefall do?"))
    var request: String

    @Parameter(title: "Mode", default: .dryRun)
    var mode: ShortcutMode

    static var parameterSummary: some ParameterSummary {
        Summary("Ask Freefall to \(\.$request) in \(\.$mode)")
    }

    func perform() async throws -> some IntentResult & ReturnsValue<String> {
        let answer = await AppState.shared.shortcutAsk(request, mode: mode.inputMode)
        return .result(value: answer)
    }
}

struct StopFreefallIntent: AppIntent {
    static let title: LocalizedStringResource = "Stop Freefall"
    static let description = IntentDescription("Stop the current Freefall task and release any held input.")
    static let openAppWhenRun = false

    func perform() async throws -> some IntentResult {
        await AppState.shared.shortcutStop()
        return .result()
    }
}

struct FreefallShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: AskFreefallIntent(),
            phrases: ["Ask \(.applicationName) to do something", "Ask \(.applicationName)"],
            shortTitle: "Ask Freefall",
            systemImageName: "sparkles"
        )
        AppShortcut(
            intent: StopFreefallIntent(),
            phrases: ["Stop \(.applicationName)"],
            shortTitle: "Stop Freefall",
            systemImageName: "stop.circle"
        )
    }
}
