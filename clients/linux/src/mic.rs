//! Push-to-talk audio on Linux through PipeWire's own tools.
//!
//! Capture is `pw-cat --record --raw` (part of pipewire, like `pw-record`):
//! raw PCM16 24 kHz mono on stdout, the brain's AudioIn format. Playback
//! of the agent's spoken replies is the same tool in reverse. No new
//! audio dependency: a missing tool is a named error, not a silent mute.

use std::io::{Read, Write};
use std::process::{Child, ChildStdout, Command, Stdio};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, SyncSender};
use std::time::Duration;

use freefall_client_core::backend::AudioCapture;

/// 100 ms of PCM16 24 kHz mono.
const CHUNK: usize = 24_000 * 2 / 10;

/// Records for a fixed talk window, then ends the utterance. The child
/// starts on the first chunk, so session setup never eats talk time.
pub struct PwCatCapture {
    chunks_left: usize,
    target: Option<String>,
    child: Option<Child>,
    out: Option<ChildStdout>,
}

impl PwCatCapture {
    pub fn new(talk_seconds: u64, target: Option<String>) -> Self {
        PwCatCapture {
            chunks_left: (talk_seconds.max(1) * 10) as usize,
            target,
            child: None,
            out: None,
        }
    }

    fn start(&mut self) -> Result<(), String> {
        let (child, out) = spawn_record(self.target.as_deref())?;
        self.child = Some(child);
        self.out = Some(out);
        Ok(())
    }
}

impl AudioCapture for PwCatCapture {
    fn next_chunk(&mut self) -> Result<Option<Vec<u8>>, String> {
        if self.chunks_left == 0 {
            return Ok(None);
        }
        if self.child.is_none() {
            self.start()?;
        }
        let mut buf = vec![0u8; CHUNK];
        match self.out.as_mut().unwrap().read_exact(&mut buf) {
            Ok(()) => {
                self.chunks_left -= 1;
                Ok(Some(buf))
            }
            Err(e) if e.kind() == std::io::ErrorKind::UnexpectedEof => Ok(None),
            Err(e) => Err(format!("microphone read failed: {e}")),
        }
    }
}

impl Drop for PwCatCapture {
    fn drop(&mut self) {
        if let Some(mut child) = self.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn spawn_record(target: Option<&str>) -> Result<(Child, ChildStdout), String> {
    let mut cmd = Command::new("pw-cat");
    cmd.args(["--record", "--raw", "--format=s16", "--rate=24000", "--channels=1"]);
    if let Some(target) = target {
        cmd.arg(format!("--target={target}"));
    }
    cmd.arg("-");
    let mut child = cmd
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("microphone needs pw-cat (pipewire): {e}"))?;
    let out = child.stdout.take().ok_or("pw-cat gave no stdout")?;
    Ok((child, out))
}

/// Hold-to-talk capture for resident mode. `begin` starts the microphone
/// at key-press time and buffers chunks on a reader thread, so speech
/// during session setup is not lost; the utterance ends when the shared
/// `released` flag is set (key released) and the buffer has drained, or
/// at the 60 s safety cap.
pub struct GatedCapture {
    released: Arc<AtomicBool>,
    chunks_left: usize,
    target: Option<String>,
    child: Option<Child>,
    rx: Option<Receiver<Vec<u8>>>,
}

impl GatedCapture {
    /// Safety cap: 60 s of 100 ms chunks.
    const CAP: usize = 600;

    pub fn new(released: Arc<AtomicBool>, target: Option<String>) -> Self {
        GatedCapture {
            released,
            chunks_left: Self::CAP,
            target,
            child: None,
            rx: None,
        }
    }

    /// Open the microphone now (the key was just pressed).
    pub fn begin(&mut self) -> Result<(), String> {
        let (child, mut out) = spawn_record(self.target.as_deref())?;
        let (tx, rx) = mpsc::sync_channel::<Vec<u8>>(Self::CAP);
        std::thread::spawn(move || {
            let mut buf = vec![0u8; CHUNK];
            while out.read_exact(&mut buf).is_ok() {
                if tx.send(buf.clone()).is_err() {
                    break;
                }
            }
        });
        self.child = Some(child);
        self.rx = Some(rx);
        Ok(())
    }
}

impl AudioCapture for GatedCapture {
    fn next_chunk(&mut self) -> Result<Option<Vec<u8>>, String> {
        if self.chunks_left == 0 {
            return Ok(None);
        }
        let rx = self.rx.as_ref().ok_or("gated capture not begun")?;
        match rx.recv_timeout(Duration::from_millis(100)) {
            Ok(pcm) => {
                self.chunks_left -= 1;
                Ok(Some(pcm))
            }
            Err(RecvTimeoutError::Disconnected) => Ok(None),
            Err(RecvTimeoutError::Timeout) => {
                if self.released.load(Ordering::SeqCst) {
                    // Key is up and nothing is buffered: the utterance is over.
                    match rx.try_recv() {
                        Ok(pcm) => {
                            self.chunks_left -= 1;
                            Ok(Some(pcm))
                        }
                        Err(_) => Ok(None),
                    }
                } else {
                    // Still holding, no chunk yet: hand back an empty chunk so
                    // the caller keeps pumping brain messages and stop checks.
                    Ok(Some(Vec::new()))
                }
            }
        }
    }
}

impl Drop for GatedCapture {
    fn drop(&mut self) {
        if let Some(mut child) = self.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

/// Playback for the brain's spoken replies: PCM chunks in, sound out.
/// Returns the channel the session forwards VoiceOut payloads to; the
/// writer thread owns the `pw-cat --playback` child and exits with it
/// when the channel closes. A missing player only loses the voice.
pub fn voice_playback() -> SyncSender<Vec<u8>> {
    let (tx, rx) = mpsc::sync_channel::<Vec<u8>>(64);
    std::thread::spawn(move || {
        let mut child = match Command::new("pw-cat")
            .args([
                "--playback",
                "--raw",
                "--format=s16",
                "--rate=24000",
                "--channels=1",
                "-",
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
        {
            Ok(c) => c,
            Err(_) => return,
        };
        if let Some(mut stdin) = child.stdin.take() {
            while let Ok(pcm) = rx.recv() {
                if stdin.write_all(&pcm).is_err() {
                    break;
                }
            }
        }
        let _ = child.kill();
        let _ = child.wait();
    });
    tx
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn chunk_is_100ms_of_pcm16_24k_mono() {
        assert_eq!(CHUNK, 4800);
        let cap = PwCatCapture::new(3, None);
        assert_eq!(cap.chunks_left, 30);
    }

    #[test]
    fn gated_capture_drains_buffer_then_ends_on_release() {
        let released = Arc::new(AtomicBool::new(true));
        let mut cap = GatedCapture::new(released, None);
        let (tx, rx) = mpsc::sync_channel::<Vec<u8>>(4);
        tx.send(vec![1u8; CHUNK]).unwrap();
        cap.rx = Some(rx);
        drop(tx);
        // Buffered speech (captured during session setup) still goes out.
        assert_eq!(cap.next_chunk().unwrap().map(|c| c.len()), Some(CHUNK));
        // Released and drained: the utterance ends.
        assert_eq!(cap.next_chunk().unwrap(), None);
    }
}
