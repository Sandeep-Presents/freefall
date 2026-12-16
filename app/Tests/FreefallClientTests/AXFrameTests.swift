import AppKit
import ApplicationServices
import Testing
@testable import FreefallClient

@Suite struct AXFrameTests {
    func position(_ x: CGFloat = 10, _ y: CGFloat = 20) -> CFTypeRef {
        var p = CGPoint(x: x, y: y)
        return AXValueCreate(.cgPoint, &p)!
    }

    func size(_ w: CGFloat = 80, _ h: CGFloat = 24) -> CFTypeRef {
        var s = CGSize(width: w, height: h)
        return AXValueCreate(.cgSize, &s)!
    }

    @Test func batchesOnlyGeometryAndDoesNotFallBackOnSuccess() {
        var batches = 0
        var singles: [String] = []
        let frame = AXNode.readFrame(copyMultiple: { names in
            batches += 1
            #expect(names == [kAXPositionAttribute, kAXSizeAttribute])
            return [position(), size()]
        }, copySingle: { name in singles.append(name); return nil })
        #expect(frame == CGRect(x: 10, y: 20, width: 80, height: 24))
        #expect(batches == 1 && singles.isEmpty)
    }

    @Test func unsupportedBatchUsesTheOriginalReadOrder() {
        var singles: [String] = []
        let frame = AXNode.readFrame(copyMultiple: { _ in nil }, copySingle: { name in
            singles.append(name)
            return name == kAXPositionAttribute ? position() : size()
        })
        #expect(frame == CGRect(x: 10, y: 20, width: 80, height: 24))
        #expect(singles == [kAXPositionAttribute, kAXSizeAttribute])
    }

    @Test(arguments: [0, 1, 3]) func malformedBatchFallsBackWithoutIndexingIt(_ count: Int) {
        var singles = 0
        let frame = AXNode.readFrame(copyMultiple: { _ in Array(repeating: position(), count: count) }, copySingle: { name in
            singles += 1
            return name == kAXPositionAttribute ? position() : size()
        })
        #expect(frame == CGRect(x: 10, y: 20, width: 80, height: 24))
        #expect(singles == 2)
    }

    @Test func missingFallbackPositionDoesNotReadSize() {
        var singles: [String] = []
        #expect(AXNode.readFrame(copyMultiple: { _ in nil }, copySingle: { name in
            singles.append(name)
            return nil
        }) == nil)
        #expect(singles == [kAXPositionAttribute])
    }

    @Test func missingFallbackSizeReturnsNoFrame() {
        #expect(AXNode.readFrame(copyMultiple: { _ in nil }, copySingle: { name in
            name == kAXPositionAttribute ? position() : nil
        }) == nil)
    }

    @Test func errorNullAndWrongTypeSlotsAreNotRetriedOrCompacted() {
        var error = AXError.noValue
        let axError = AXValueCreate(.axError, &error)!
        let invalid: [CFTypeRef] = [axError, kCFNull!, "not geometry" as CFString, kCFBooleanTrue!]
        var singles = 0
        for bad in invalid {
            for pair: [CFTypeRef] in [[bad, size()], [position(), bad]] {
                #expect(AXNode.readFrame(copyMultiple: { _ in pair }, copySingle: { _ in
                    singles += 1
                    return nil
                }) == nil)
            }
        }
        #expect(singles == 0)
    }

    @Test func wrongAXValueKindsReturnNoFrameOnEitherPath() {
        for pair in [[size(), size()], [position(), position()], [size(), position()]] {
            #expect(AXNode.readFrame(copyMultiple: { _ in pair }, copySingle: { _ in nil }) == nil)
            #expect(AXNode.readFrame(copyMultiple: { _ in nil }, copySingle: { name in
                pair[name == kAXPositionAttribute ? 0 : 1]
            }) == nil)
        }
    }

    @Test func rereadsGeometryOnEveryCall() {
        var batches = 0
        func read() -> CGRect? {
            AXNode.readFrame(copyMultiple: { _ in
                batches += 1
                return [position(CGFloat(batches), 20), size()]
            }, copySingle: { _ in nil })
        }
        #expect(read()?.minX == 1)
        #expect(read()?.minX == 2)
        #expect(batches == 2)
    }

    @Test func fractionalNegativeOriginsAndZeroSizesArePreserved() {
        let frame = AXNode.readFrame(copyMultiple: { _ in [position(-1920.5, -30.25), size(0, 0)] }, copySingle: { _ in nil })
        #expect(frame == CGRect(x: -1920.5, y: -30.25, width: 0, height: 0))
    }
}
