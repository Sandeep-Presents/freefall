"""Live trace and refs stay bounded."""




def test_live_trace_and_refs_are_bounded():
    from freefall.live.agent import REFS_MAX, TRACE_MAX, LiveAgent

    a = LiveAgent.__new__(LiveAgent)
    a.trace, a.refs, a._ref_n = [], {}, 0
    for i in range(TRACE_MAX + 50):
        a._trace({"i": i})
    assert len(a.trace) == TRACE_MAX and a.trace[-1]["i"] == TRACE_MAX + 49
    for _ in range(REFS_MAX + 10):
        a._ref(object())
    assert len(a.refs) == REFS_MAX and f"t{REFS_MAX + 10}" in a.refs
