import FreefallClient
import FreefallCore
import SwiftUI

/// History groups tasks by day and shows where each action spent its time.
struct HistoryView: View {
    @ObservedObject var state: AppState
    @ViewState var selection: String?
    @ViewState var query = ""

    var filtered: [TaskRecord] {
        Self.filter(state.tasks, matching: query)
    }

    private static func searchTerm(_ query: String) -> String {
        query.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func filter(_ tasks: [TaskRecord], matching query: String) -> [TaskRecord] {
        let term = searchTerm(query)
        return term.isEmpty ? tasks : tasks.filter { $0.title.localizedCaseInsensitiveContains(term) }
    }

    var groups: [(String, [TaskRecord])] {
        let cal = Calendar.current
        var today: [TaskRecord] = [], yesterday: [TaskRecord] = [], earlier: [TaskRecord] = []
        for t in filtered {
            if cal.isDateInToday(t.started) { today.append(t) } else if cal.isDateInYesterday(t.started) { yesterday.append(t) } else { earlier.append(t) }
        }
        return [("Today", today), ("Yesterday", yesterday), ("Earlier", earlier)].filter { !$0.1.isEmpty }
    }

    static func detailTask(from tasks: [TaskRecord], matching query: String, selection: String?) -> TaskRecord? {
        let visible = filter(tasks, matching: query)
        return visible.first { $0.id == selection } ?? visible.first { $0.state != "active" } ?? visible.first
    }

    var body: some View {
        NavigationSplitView {
            List(selection: $selection) {
                ForEach(groups, id: \.0) { g in
                    Section(g.0) {
                        ForEach(g.1) { t in row(t).tag(t.id) }
                    }
                }
            }
            .searchable(text: $query, placement: .sidebar, prompt: "Search tasks")
            .navigationSplitViewColumnWidth(min: 190, ideal: 225, max: 270)
        } detail: {
            if let t = Self.detailTask(from: state.tasks, matching: query, selection: selection) {
                detail(t)
                    .id(t.id)
            } else {
                Text(Self.searchTerm(query).isEmpty ? "No tasks yet" : "No tasks match your search").font(T.body).foregroundStyle(P.ink2)
            }
        }
        .tint(P.canopy)
        .onAppear {
            if selection == nil { selection = Self.detailTask(from: state.tasks, matching: query, selection: nil)?.id }
        }
    }

    func row(_ t: TaskRecord) -> some View {
        let status = taskStatus(t)
        return HStack(spacing: 8) {
            StepGlyph(status: status.glyph)
            VStack(alignment: .leading, spacing: 3) {
                Text(t.title).font(T.body).lineLimit(2)
                Text(t.started.formatted(date: .omitted, time: .shortened))
                    .font(T.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if t.ended != nil {
                Text(formatDuration(t.duration))
                    .font(T.mono.monospacedDigit()).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 5)
        .frame(minHeight: 36)
        .accessibilityElement(children: .combine)
        .accessibilityValue(status.label)
    }

    func detail(_ t: TaskRecord) -> some View {
        let scale = t.steps.map(\.totalMs).max() ?? 0
        let waited = t.steps.compactMap(\.waitedMs).reduce(0, +)
        let status = taskStatus(t)
        return ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 5) {
                        StepGlyph(status: status.glyph)
                        Text(status.label).font(T.label).foregroundStyle(P.ink2)
                    }
                    Text(t.title).font(T.display).foregroundStyle(P.ink)
                        .accessibilityAddTraits(.isHeader)
                    Text(meta(t, waited: waited)).font(T.callout).foregroundStyle(P.ink2)
                }
                if !t.notes.isEmpty {
                    Text(t.notes.joined(separator: " ")).font(T.body).foregroundStyle(P.ink2)
                        .padding(12).frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: Theme.Radius.card).fill(P.surfaceSunken))
                }
                if t.steps.isEmpty {
                    Text("No actions recorded").font(T.body).foregroundStyle(P.ink2)
                } else {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Actions").font(T.title).foregroundStyle(P.ink)
                            .accessibilityAddTraits(.isHeader)
                        if scale > 0 { legend(showWait: waited > 0) }
                        VStack(spacing: 0) {
                            ForEach(Array(t.steps.enumerated()), id: \.1.id) { i, step in
                                if i > 0 { Divider() }
                                HistoryActionRow(number: i + 1, step: step, scale: scale)
                            }
                        }
                    }
                }
            }
            .padding(.horizontal, 24)
            .padding(.vertical, 16)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 0) {
                Divider()
                HStack(spacing: 8) {
                    Button("Copy log") {
                        let log = t.steps.map { "\($0.line)\t\(String(format: "%.2f s", $0.totalMs / 1000))" }.joined(separator: "\n")
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(log, forType: .string)
                    }.buttonStyle(SecondaryButton())
                    Spacer()
                    Button("Replay in Dry-run") {
                        state.mode = .dryRun
                        state.ask(t.title, replay: true)  // never remembered: the title may be model text
                    }.buttonStyle(SecondaryButton())
                }
                .padding(.horizontal, 24)
                .padding(.vertical, 10)
            }
            .background(P.surface)
        }
        .background(P.surface)
    }

    private func taskStatus(_ task: TaskRecord) -> (label: String, glyph: Step.Status) {
        switch task.state {
        case "active": return ("Running", .active)
        case "queued": return ("Queued", .todo)
        case "done": return ("Completed", .done)
        case "stopped": return ("Stopped", .failed)
        default: return (task.state.capitalized, .todo)
        }
    }

    func meta(_ t: TaskRecord, waited: Double) -> String {
        let cal = Calendar.current
        let day = cal.isDateInToday(t.started) ? "Today" : cal.isDateInYesterday(t.started) ? "Yesterday"
            : t.started.formatted(.dateTime.day().month(.abbreviated))
        let count = t.steps.count == 1 ? "1 action" : "\(t.steps.count) actions"
        let mode = InputMode(rawValue: t.mode)?.title ?? t.mode.capitalized
        let time = t.started.formatted(date: .omitted, time: .shortened)
        var summary = "\(day) \(time) · \(mode) · \(count)"
        if t.ended != nil {
            summary += String(format: " · %.1f s total", t.duration)
        }
        if waited > 0 {
            summary += String(format: " · %.1f s waiting for you", waited / 1000)
        }
        return summary
    }

    private func legend(showWait: Bool) -> some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 12) { legendItems(showWait: showWait) }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 82), alignment: .leading)], spacing: 5) {
                legendItems(showWait: showWait)
            }
        }
        .accessibilityHidden(true)
    }

    @ViewBuilder
    private func legendItems(showWait: Bool) -> some View {
        ForEach(HistoryClock.all) { clock in
            HStack(spacing: 4) {
                RoundedRectangle(cornerRadius: 2).fill(clock.color).frame(width: 8, height: 8)
                Text(clock.label).font(T.callout).foregroundStyle(P.ink2).fixedSize()
            }
        }
        if showWait {
            HStack(spacing: 4) {
                Hatch().frame(width: 8, height: 8).clipShape(RoundedRectangle(cornerRadius: 2))
                Text("Waiting for you").font(T.callout).foregroundStyle(P.ink2).fixedSize()
            }
        }
    }
}

private struct HistoryClock: Identifiable {
    let label: String
    let value: KeyPath<Step, Double?>
    let color: Color
    var id: String { label }

    static let all = [
        Self(label: "See", value: \.see, color: P.ink3),
        Self(label: "Send", value: \.send, color: P.ink3.opacity(0.5)),
        Self(label: "Think", value: \.think, color: P.canopy),
        Self(label: "Act", value: \.act, color: P.canopyHi.opacity(0.6)),
        Self(label: "App", value: \.app, color: P.sky),
        Self(label: "Check", value: \.check, color: P.sky.opacity(0.45)),
    ]
}

private struct HistoryActionRow: View {
    let number: Int
    let step: Step
    let scale: Double
    @ViewState private var showsTiming = false

    private var hasTiming: Bool { HistoryClock.all.contains { step[keyPath: $0.value] != nil } }
    private var elapsed: String { String(format: "%.2f s", step.totalMs / 1000) }
    private var wait: Double { max(0, step.waitedMs ?? 0) }

    private var statusLabel: String {
        switch step.status {
        case .done: return "Completed"
        case .active: return "Running"
        case .waiting: return "Waiting for you"
        case .todo: return "Pending"
        case .failed: return "Failed"
        }
    }

    var body: some View {
        HStack(alignment: .top, spacing: 9) {
            StepGlyph(status: step.status).padding(.top, 4)
            VStack(alignment: .leading, spacing: 4) {
                HStack(alignment: .top, spacing: 10) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(step.text.isEmpty ? step.line : step.text)
                            .font(T.headline).foregroundStyle(P.ink)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityLabel("Action \(number), \(step.text.isEmpty ? step.line : step.text), \(statusLabel)")
                        if !step.text.isEmpty && step.text != step.line {
                            Text(step.line).font(T.mono).foregroundStyle(P.ink2)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    if hasTiming { timingButton }
                }
                if step.totalMs > 0 { timingBar.padding(.top, 2) }
                if step.status != .done {
                    Text(statusLabel).font(T.callout).foregroundStyle(P.ink2)
                        .accessibilityHidden(true)
                }
                if wait > 0 {
                    Label(String(format: "%.1f s waiting for you", wait / 1000), systemImage: "hourglass")
                        .font(T.callout).foregroundStyle(P.ink2)
                }
            }
        }
        .padding(.vertical, 8)
    }

    private var timingButton: some View {
        Button {
            showsTiming.toggle()
        } label: {
            HStack(spacing: 5) {
                Text(elapsed).font(T.monoStrong.monospacedDigit())
                Image(systemName: "chevron.down").font(.system(size: 8, weight: .semibold))
            }
            .padding(.vertical, 2)
        }
        .buttonStyle(.bordered)
        .fixedSize()
        .help("Show timing breakdown")
        .accessibilityLabel("Timing breakdown for action \(number)")
        .accessibilityValue(elapsed)
        .popover(isPresented: $showsTiming, arrowEdge: .bottom) {
            VStack(alignment: .leading, spacing: 7) {
                HStack {
                    Text("Timing breakdown").font(T.headline)
                        .accessibilityAddTraits(.isHeader)
                    Spacer()
                    Text(elapsed).font(T.monoStrong.monospacedDigit())
                }
                Divider()
                ForEach(HistoryClock.all) { clock in
                    timingLine(clock.label, milliseconds: step[keyPath: clock.value])
                }
                if wait > 0 {
                    timingLine("Wait, included in Act", milliseconds: wait)
                }
            }
            .padding(14)
            .frame(width: 264)
        }
    }

    private func timingLine(_ label: String, milliseconds: Double?) -> some View {
        HStack {
            Text(label).font(T.callout).foregroundStyle(P.ink2)
            Spacer()
            Text(milliseconds.map { String(format: "%.0f ms", $0) } ?? "Unrecorded")
                .font(T.mono.monospacedDigit()).foregroundStyle(P.ink)
        }
        .accessibilityElement(children: .combine)
    }

    private var timingBar: some View {
        GeometryReader { geometry in
            let pointsPerMillisecond = geometry.size.width / scale
            HStack(spacing: 0) {
                ForEach(HistoryClock.all) { clock in
                    let milliseconds = step[keyPath: clock.value] ?? 0
                    if milliseconds > 0 {
                        let confirmation = clock.value == \.act ? min(wait, milliseconds) : 0
                        Rectangle().fill(clock.color)
                            .frame(width: (milliseconds - confirmation) * pointsPerMillisecond)
                        if confirmation > 0 {
                            Hatch().frame(width: confirmation * pointsPerMillisecond)
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(P.surfaceSunken)
            .clipShape(Capsule())
        }
        .frame(height: 6)
        .accessibilityHidden(true)
    }
}

/// Amber diagonal stripes for time spent waiting on a confirmation.
private struct Hatch: View {
    var body: some View {
        Canvas { ctx, size in
            ctx.fill(Path(CGRect(origin: .zero, size: size)), with: .color(P.hold.opacity(0.25)))
            var x: CGFloat = -size.height
            while x < size.width {
                var p = Path()
                p.move(to: CGPoint(x: x, y: size.height))
                p.addLine(to: CGPoint(x: x + size.height, y: 0))
                ctx.stroke(p, with: .color(P.hold), lineWidth: 1.6)
                x += 4
            }
        }
    }
}
