import AppKit
import Testing
@testable import FreefallApp

@Test func statusIconIsColoredNotATemplate() {
    let idle = StatusIcon.image(running: false)
    let running = StatusIcon.image(running: true)
    #expect(!idle.isTemplate)
    #expect(!running.isTemplate)
    #expect(idle.size == NSSize(width: 18, height: 18))
    #expect(running.size == NSSize(width: 18, height: 18))
}

@Test func statusIconDrawsBrandDropAndRunningIndicator() {
    guard let idle = stats(StatusIcon.image(running: false)),
          let running = stats(StatusIcon.image(running: true)) else {
        Issue.record("could not rasterize status icon")
        return
    }
    #expect(idle.opaque > 0)
    #expect(idle.colored > 20)
    #expect(idle.white > 0)
    #expect(idle.gold == 0)
    #expect(running.opaque > 0)
    #expect(running.colored > 20)
    #expect(running.white > 0)
    #expect(running.gold > 0)
    #expect(running.gold > idle.gold)
}

private struct IconStats {
    var opaque = 0
    var colored = 0
    var white = 0
    var gold = 0
}

private func stats(_ image: NSImage) -> IconStats? {
    guard let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff) else { return nil }
    var s = IconStats()
    for y in 0..<rep.pixelsHigh {
        for x in 0..<rep.pixelsWide {
            guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB), c.alphaComponent > 0.5 else { continue }
            s.opaque += 1
            let r = c.redComponent, g = c.greenComponent, b = c.blueComponent
            if max(r, g, b) - min(r, g, b) > 0.15 { s.colored += 1 }
            if r > 0.9 && g > 0.9 && b > 0.9 { s.white += 1 }
            if r > 0.9 && g > 0.65 && b < 0.45 { s.gold += 1 }
        }
    }
    return s
}
