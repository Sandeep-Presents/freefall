from freefall.audio.vad import EnergyVAD


def test_short_frames_keep_the_entire_speech_onset():
    vad = EnergyVAD(rate=1000)
    # Five milliseconds per frame needs eighteen consecutive frames to open.
    chunks = [bytes((sample, 32)) * 5 for sample in range(18)]
    for chunk in chunks[:-1]:
        assert vad.feed(chunk) == []
    start, = vad.feed(chunks[-1])
    assert (start.kind, start.t) == ("start", 0.09)
    end, = vad.flush()
    assert end.pcm == b"".join(chunks)
