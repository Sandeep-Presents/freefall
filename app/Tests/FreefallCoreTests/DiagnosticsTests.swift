import Foundation
import Testing
@testable import FreefallCore

@Suite struct DiagnosticsTests {
    @Test func bundleEntriesAreTheListedPartsAndNothingElse() {
        #expect(Diagnostics.entries == ["versions.txt", "doctor.txt", "permissions.txt", "brain.log", "last-run.txt"])
        let summary = Diagnostics.contentsSummary.lowercased()
        for word in ["versions", "doctor report", "permission", "brain log", "last run"] {
            #expect(summary.contains(word))
        }
        #expect(Diagnostics.contentsSummary.contains("Nothing is uploaded"))
    }

    @Test func bundleFilenameIsTimestampedZip() {
        let name = Diagnostics.bundleFilename(now: Date(timeIntervalSince1970: 1_700_000_000))
        #expect(name.hasPrefix("freefall-diagnostics-"))
        #expect(name.hasSuffix(".zip"))
        #expect(name.count == "freefall-diagnostics-YYYYMMDD-HHMMSS.zip".count)
    }

    @Test func commandPrefersRecordedPythonAndPassesOnlyTheDestination() throws {
        let dest = URL(fileURLWithPath: "/tmp/freefall-diagnostics-test.zip")
        let cmd = try Diagnostics.command(
            install: BrainLaunch.Install(python: "/venv/bin/python", root: "/repo"),
            bundlePath: "/repo/app/build/Freefall.app", uvCandidates: ["/opt/homebrew/bin/uv"],
            destination: dest) { path in
            path == "/pyproject.toml" || path == "/repo/pyproject.toml" || path == "/venv/bin/python"
        }
        #expect(cmd.executable == "/venv/bin/python")
        #expect(cmd.arguments == ["-m", "freefall.cli", "doctor", "--bundle", "/tmp/freefall-diagnostics-test.zip"])
        #expect(!cmd.arguments.joined(separator: " ").contains("KEY"))
    }

    @Test func commandFallsBackToVenvNextToTheAppThenUv() throws {
        let dest = URL(fileURLWithPath: "/tmp/out.zip")
        let app = "/repo/app/build/Freefall.app"
        let venvSide = try Diagnostics.command(
            install: nil, bundlePath: app, uvCandidates: ["/opt/homebrew/bin/uv"], destination: dest) { path in
            path == "/repo/pyproject.toml" || path == "/repo/.venv/bin/python"
        }
        #expect(venvSide.executable == "/repo/.venv/bin/python")

        let uvSide = try Diagnostics.command(
            install: BrainLaunch.Install(python: nil, root: "/repo"), bundlePath: app,
            uvCandidates: ["/opt/homebrew/bin/uv"], destination: dest) { path in
            path == "/repo/pyproject.toml" || path == "/opt/homebrew/bin/uv"
        }
        #expect(uvSide.executable == "/opt/homebrew/bin/uv")
        #expect(uvSide.arguments.prefix(5) == ["run", "--quiet", "--project", "/repo", "python"])
        #expect(uvSide.arguments.suffix(3) == ["doctor", "--bundle", "/tmp/out.zip"])
    }

    @Test func commandThrowsWhenNoBrainIsInstalled() {
        let dest = URL(fileURLWithPath: "/tmp/out.zip")
        #expect(throws: BrainLaunch.LaunchError.notInstalled) {
            try Diagnostics.command(install: nil, bundlePath: "/x/Freefall.app", uvCandidates: [],
                                    destination: dest) { _ in false }
        }
    }

    @Test func commandPrefersBundledPythonAndPassesRunsDir() throws {
        let dest = URL(fileURLWithPath: "/tmp/out.zip")
        let app = "/built/Freefall.app"
        let bundled = app + "/Contents/Resources/brain/python/bin/python3"
        let cmd = try Diagnostics.command(
            install: nil, bundlePath: app, uvCandidates: [], destination: dest, runsDir: "/repo/runs") { path in
            path == bundled
        }
        #expect(cmd.executable == bundled)
        #expect(cmd.bundled)
        #expect(cmd.arguments == BrainLaunch.bundledFlags
            + ["-m", "freefall.cli", "doctor", "--bundle", "/tmp/out.zip", "--runs-dir", "/repo/runs"])
    }

    @Test func runsDirResolvesNextToTheRecordedBrain() {
        let app = "/repo/app/build/Freefall.app"
        let found = Diagnostics.runsDir(
            install: BrainLaunch.Install(python: nil, root: "/recorded"), bundlePath: app) { path in
            path == "/recorded/pyproject.toml"
        }
        #expect(found == "/recorded/runs")
        let missing = Diagnostics.runsDir(install: nil, bundlePath: app) { _ in false }
        #expect(missing == nil)
    }
}
