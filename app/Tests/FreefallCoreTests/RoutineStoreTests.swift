import Foundation
import Testing
@testable import FreefallCore

/// Saved routines + schedules persistence (#140 app slice): 0600 file,
/// pause/delete semantics, first-run clearing, wire payload shape.
@Suite struct RoutineStoreTests {
    func tempStore() -> (RoutineStore, URL) {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("routine-store-tests-\(UUID().uuidString)")
        return (RoutineStore(directory: dir), dir)
    }

    func routine(_ name: String) -> NamedRoutine {
        NamedRoutine(name: name, plan: RoutinePlan(
            request: "Export this week", target: "FixtureApp",
            steps: [RoutineStep(action: "press", role: "AXButton", label: "Export")]))
    }

    @Test func saveAndReloadRoundTrips() {
        let (store, dir) = tempStore()
        #expect(store.save(routine("weekly report")))
        store.setSchedule(RoutineSchedule(routine: "Weekly  Report", time: "09:00", days: [0, 2]))
        let reloaded = RoutineStore(directory: dir)
        #expect(reloaded.contents.routines.map(\.name) == ["weekly report"])
        #expect(reloaded.contents.schedules.count == 1)
        #expect(reloaded.contents.schedules.first?.time == "09:00")
        #expect(reloaded.contents.schedules.first?.first_run_dry_run == nil)  // brain default true applies
        #expect(reloaded.contents.schedules.first?.days == [0, 2])
    }

    @Test func fileIs0600InA0700Folder() throws {
        let (store, dir) = tempStore()
        store.save(routine("x"))
        let fm = FileManager.default
        let fileMode = try fm.attributesOfItem(atPath: store.url.path)[.posixPermissions] as? NSNumber
        let dirMode = try fm.attributesOfItem(atPath: dir.path)[.posixPermissions] as? NSNumber
        #expect(fileMode?.intValue == 0o600)
        #expect(dirMode?.intValue == 0o700)
    }

    @Test func pauseDeleteAndFirstRunClearing() {
        let (store, _) = tempStore()
        store.save(routine("weekly report"))
        store.setSchedule(RoutineSchedule(routine: "weekly report", time: "09:00", days: [0], firstRunDryRun: true))
        store.setPaused(true, routine: "weekly report")
        #expect(store.schedule(for: "WEEKLY REPORT")?.paused == true)
        store.markFirstRunDone(routine: "weekly report")
        #expect(store.schedule(for: "weekly report")?.first_run_dry_run == false)
        store.deleteSchedule(routine: "weekly report")
        #expect(store.schedule(for: "weekly report") == nil)
        store.setSchedule(RoutineSchedule(routine: "weekly report", time: "10:00", days: [1]))
        store.deleteRoutine(named: "weekly report")
        #expect(store.contents.isEmpty)
    }

    @Test func wirePayloadCarriesRoutinesAndSchedules() {
        let (store, _) = tempStore()
        store.save(routine("weekly report"))
        store.setSchedule(RoutineSchedule(routine: "weekly report", time: "09:00", days: [0]))
        let payload = store.wirePayload()
        #expect(payload["routines"]?.array?.count == 1)
        #expect(payload["schedules"]?.array?.count == 1)
        guard case .object(let first) = payload["schedules"]?.array?.first,
              case .string(let name) = first["routine"] else {
            Issue.record("schedule payload shape")
            return
        }
        #expect(name == "weekly report")
    }

    @Test func scheduleForDeletedRoutineIsDropped() {
        let (store, _) = tempStore()
        store.save(routine("a"))
        store.setSchedule(RoutineSchedule(routine: "a", time: "08:00", days: [3]))
        store.deleteRoutine(named: "a")
        #expect(store.contents.schedules.isEmpty)
    }
}
