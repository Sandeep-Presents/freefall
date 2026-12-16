import Foundation

/// Pure helpers for Help > Save Diagnostics: what goes in the zip, the
/// default file name, and the brain command that builds it. The zip itself
/// is written by the brain (`freefall doctor --bundle`), so the redaction
/// rules live in one place. No keys are ever passed to that child.
public enum Diagnostics {
    /// Zip entries, in the order the brain writes them.
    public static let entries: [String] = [
        "versions.txt", "doctor.txt", "permissions.txt", "brain.log", "last-run.txt",
    ]

    /// One plain summary for the save panel, so the user sees what will be
    /// inside before choosing where to save it.
    public static let contentsSummary =
        "Includes versions, the doctor report, permission states, the last 200 brain log lines, "
        + "and the last run timing table. Keys and typed text are removed. Nothing is uploaded."

    /// Timestamped default name for the save panel.
    public static func bundleFilename(now: Date = Date()) -> String {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyyMMdd-HHmmss"
        return "freefall-diagnostics-\(f.string(from: now)).zip"
    }

    /// The command that runs `freefall doctor --bundle <destination>` with
    /// the brain's Python, resolved exactly like every other brain tool
    /// (bundled app Python first, then the recorded venv, then `uv run`).
    /// `runsDir` is the serving brain's run log folder, when known, so the
    /// bundle's last-run table comes from the same place the brain wrote it.
    public static func command(install: BrainLaunch.Install?, bundlePath: String, uvCandidates: [String],
                               destination: URL, runsDir: String? = nil,
                               exists: (String) -> Bool) throws -> BrainLaunch.Command {
        var arguments = ["doctor", "--bundle", destination.path]
        if let runsDir, !runsDir.isEmpty { arguments += ["--runs-dir", runsDir] }
        return try BrainLaunch.tool(install: install, bundlePath: bundlePath, uvCandidates: uvCandidates,
                                    arguments: arguments, exists: exists)
    }

    /// The run log folder next to the recorded brain (the folder the app's
    /// brain writes to), or nil when no install root is known.
    public static func runsDir(install: BrainLaunch.Install?, bundlePath: String,
                               exists: (String) -> Bool) -> String? {
        let nearRoot = BrainLaunch.rootNextTo(bundlePath: bundlePath)
        for root in [install?.root, nearRoot].compactMap({ $0 }) where exists(root + "/pyproject.toml") {
            return root + "/runs"
        }
        return nil
    }
}
