//! Push-to-talk plumbing over the in-memory transport: mic chunks leave
//! as AudioIn media frames followed by `input.audio.end`, and the
//! brain's VoiceOut frames reach the playback sink instead of the floor.

use std::sync::mpsc;
use std::time::Duration;

use freefall_client_core::fakes;
use freefall_client_core::media::{self, MediaKind};
use freefall_client_core::protocol::{encode, ev};
use freefall_client_core::transport::{Incoming, Transport, mem_pair};
use freefall_client_core::{Client, ClientConfig};
use serde_json::json;

#[test]
fn mic_chunks_and_voice_playback_cross_the_wire() {
    let (transport, mut brain) = mem_pair();
    let mut c = Client::new(ClientConfig::new("test"), transport, fakes::backends(None).0);
    let (tx, rx) = mpsc::sync_channel::<Vec<u8>>(4);
    c.set_voice_sink(tx);

    c.send_audio_chunk(&[1, 2, 3, 4]).unwrap();
    c.send_audio_chunk(&[5, 6]).unwrap();
    c.send_audio_end().unwrap();

    for (seq, payload) in [(1u32, &[1u8, 2, 3, 4][..]), (2, &[5u8, 6][..])] {
        match brain.recv(Duration::from_secs(1)).unwrap() {
            Some(Incoming::Binary(frame)) => {
                let (kind, _, got_seq, got) = media::decode(&frame).unwrap();
                assert_eq!((kind, got_seq, got), (MediaKind::AudioIn, seq, payload));
            }
            other => panic!("expected an audio frame, got {other:?}"),
        }
    }
    match brain.recv(Duration::from_secs(1)).unwrap() {
        Some(Incoming::Text(text)) => {
            assert!(text.contains(ev::INPUT_AUDIO_END), "{text}")
        }
        other => panic!("expected input.audio.end, got {other:?}"),
    }

    // The brain speaks: the payload lands in the sink, untouched.
    brain
        .send_binary(media::encode(MediaKind::VoiceOut, 0.0, 1, &[9, 8, 7]))
        .unwrap();
    c.pump(Duration::from_secs(1)).unwrap();
    assert_eq!(rx.recv_timeout(Duration::from_secs(1)).unwrap(), vec![9, 8, 7]);

    // Session traffic still parses after binary frames.
    let created = json!({"session": "s_1", "brain": "test"});
    brain
        .send_text(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 1, &created))
        .unwrap();
    assert!(c.pump(Duration::from_secs(1)).unwrap().is_some());
}
