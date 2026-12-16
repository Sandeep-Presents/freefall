//! Frames of a portal ScreenCast stream from PipeWire (Linux, `pipewire`
//! feature). The PipeWire loop runs on its own thread and keeps the newest
//! frame in a [`FrameSlot`]; capture takes a copy when it needs one.
//!
//! Only shared-memory buffers in 32-bit RGB layouts are asked for (no DMA-BUF
//! modifiers), and `SPA_PARAM_Buffers` explicitly advertises `MemFd | MemPtr`
//! once a format is negotiated so compositors and WirePlumber activate the link
//! with CPU-readable buffers.
//!
//! PipeWire is connected without `MAP_BUFFERS`: wlroots-based portals can send
//! `MemFd` buffers without `SPA_DATA_FLAG_READABLE`, which causes PipeWire's
//! automatic mapping to fault on read. [`copy_from_fd`] reads each `MemFd`
//! chunk via `pread` after validating the file bounds, avoiding both read-flag
//! faults and `SIGBUS` on truncation.

use std::os::fd::{BorrowedFd, RawFd};
use std::os::unix::fs::FileExt;
use std::sync::Arc;
use std::time::Duration;

use pipewire as pw;
use pw::properties::properties;
use pw::spa;
use pw::spa::param::video::VideoFormat;
use pw::spa::pod::Pod;
use pw::stream::StreamState;

use crate::frames::{FrameSlot, RawFrame, Skip};
use crate::pixels::{self, PixelFormat};
use crate::portal_dbus::FrameSource;

pub struct PipeWireFrames {
    slot: Arc<FrameSlot>,
    stop: pw::channel::Sender<()>,
}

impl FrameSource for PipeWireFrames {
    fn latest(&self) -> Result<Option<RawFrame>, String> {
        self.slot.latest()
    }

    fn latest_size(&self) -> Result<Option<[u32; 2]>, String> {
        self.slot.latest_size()
    }

    fn wait_frame(&self, timeout: Duration) -> Result<RawFrame, String> {
        self.slot.wait_frame(timeout)
    }
}

impl Drop for PipeWireFrames {
    fn drop(&mut self) {
        let _ = self.stop.send(());
    }
}

fn layout(f: VideoFormat) -> Option<PixelFormat> {
    // Little-endian 32-bit words: BGRx bytes are B, G, R, x.
    match f {
        VideoFormat::BGRx | VideoFormat::BGRA => Some(PixelFormat::BGRX),
        VideoFormat::RGBx | VideoFormat::RGBA => Some(PixelFormat::RGBX),
        _ => None,
    }
}

/// Copies `len` bytes at `start` from a borrowed `memfd` using `pread`.
/// Duplicates the descriptor via `F_DUPFD_CLOEXEC` before constructing a `File`
/// so the caller's descriptor ownership is respected and never closed here.
/// Refuses zero lengths or ranges past the end of the file without mapping
/// memory that could `SIGBUS`.
pub fn copy_from_fd(fd: BorrowedFd<'_>, start: usize, len: usize) -> Option<Vec<u8>> {
    if len == 0 {
        return None;
    }
    let offset = u64::try_from(start).ok()?;
    let file = std::fs::File::from(fd.try_clone_to_owned().ok()?);
    let file_len = file.metadata().ok()?.len();
    pixels::span_in(start, len, file_len)?;
    let mut out = vec![0u8; len];
    file.read_exact_at(&mut out, offset).ok()?;
    Some(out)
}

/// Read `len` bytes starting at `offset` from a PipeWire buffer data block.
fn read_buffer(d: &mut spa::buffer::Data, offset: usize, len: usize) -> Result<Vec<u8>, Skip> {
    match d.type_() {
        spa::buffer::DataType::MemPtr => {
            let bytes = d.data().ok_or(Skip::NotMapped)?;
            let end = offset.checked_add(len).ok_or(Skip::ShortBuffer)?;
            bytes.get(offset..end).map(<[u8]>::to_vec).ok_or(Skip::ShortBuffer)
        }
        spa::buffer::DataType::MemFd => {
            let raw = d.as_raw();
            let fd = RawFd::try_from(raw.fd)
                .ok()
                .filter(|&fd| fd >= 0)
                .ok_or(Skip::ShortBuffer)?;
            let start = pixels::buffer_start(raw.mapoffset, raw.maxsize, offset, len).ok_or(Skip::ShortBuffer)?;
            // SAFETY: PipeWire keeps `raw.fd` open for the duration of this dequeued buffer.
            let borrowed = unsafe { BorrowedFd::borrow_raw(fd) };
            copy_from_fd(borrowed, start, len).ok_or(Skip::ShortBuffer)
        }
        _ => Err(Skip::NotMapped),
    }
}

/// Advertise `SPA_PARAM_Buffers` (`MemFd | MemPtr`, 1 block, 1..=8 buffers)
/// after format negotiation so compositors allocate CPU-readable buffers.
fn negotiate_buffers(stream: &pw::stream::Stream) {
    let data_types: i32 = (1 << spa::buffer::DataType::MemFd.as_raw()) | (1 << spa::buffer::DataType::MemPtr.as_raw());
    let buf_obj = spa::pod::Object {
        type_: spa::utils::SpaTypes::ObjectParamBuffers.as_raw(),
        id: spa::param::ParamType::Buffers.as_raw(),
        properties: vec![
            spa::pod::Property {
                key: spa::sys::SPA_PARAM_BUFFERS_buffers,
                flags: spa::pod::PropertyFlags::empty(),
                value: spa::pod::Value::Choice(spa::pod::ChoiceValue::Int(spa::utils::Choice(
                    spa::utils::ChoiceFlags::empty(),
                    spa::utils::ChoiceEnum::Range {
                        default: 2,
                        min: 1,
                        max: 8,
                    },
                ))),
            },
            spa::pod::Property {
                key: spa::sys::SPA_PARAM_BUFFERS_blocks,
                flags: spa::pod::PropertyFlags::empty(),
                value: spa::pod::Value::Int(1),
            },
            spa::pod::Property {
                key: spa::sys::SPA_PARAM_BUFFERS_dataType,
                flags: spa::pod::PropertyFlags::empty(),
                value: spa::pod::Value::Choice(spa::pod::ChoiceValue::Int(spa::utils::Choice(
                    spa::utils::ChoiceFlags::empty(),
                    spa::utils::ChoiceEnum::Flags {
                        default: data_types,
                        flags: vec![data_types],
                    },
                ))),
            },
        ],
    };
    if let Ok((cursor, _)) = spa::pod::serialize::PodSerializer::serialize(
        std::io::Cursor::new(Vec::new()),
        &spa::pod::Value::Object(buf_obj),
    ) {
        let bytes = cursor.into_inner();
        if let Some(pod) = Pod::from_bytes(&bytes) {
            let _ = stream.update_params(&mut [pod]);
        }
    }
}

struct Negotiated {
    format: Option<PixelFormat>,
    size: [u32; 2],
    active: bool,
}

impl PipeWireFrames {
    pub fn start(fd: zbus::zvariant::OwnedFd, node: u32) -> Result<PipeWireFrames, String> {
        let fd: std::os::fd::OwnedFd = fd.into();
        let slot = Arc::new(FrameSlot::new());
        let (stop, stop_rx) = pw::channel::channel::<()>();
        let (ready_tx, ready_rx) = std::sync::mpsc::channel::<Result<(), String>>();
        let state_slot = slot.clone();
        let param_slot = slot.clone();
        let proc_slot = slot.clone();
        let exit_slot = slot.clone();
        std::thread::Builder::new()
            .name("freefall-pipewire".into())
            .spawn(move || {
                let fail = |tx: &std::sync::mpsc::Sender<Result<(), String>>, e: pw::Error| {
                    let _ = tx.send(Err(format!("pipewire: {e}")));
                };
                pw::init();
                let mainloop = match pw::main_loop::MainLoopRc::new(None) {
                    Ok(m) => m,
                    Err(e) => return fail(&ready_tx, e),
                };
                let context = match pw::context::ContextRc::new(&mainloop, None) {
                    Ok(c) => c,
                    Err(e) => return fail(&ready_tx, e),
                };
                let core = match context.connect_fd_rc(fd, None) {
                    Ok(c) => c,
                    Err(e) => return fail(&ready_tx, e),
                };
                let stream = match pw::stream::StreamBox::new(
                    &core,
                    "freefall-capture",
                    properties! {
                        *pw::keys::MEDIA_TYPE => "Video",
                        *pw::keys::MEDIA_CATEGORY => "Capture",
                        *pw::keys::MEDIA_ROLE => "Screen",
                    },
                ) {
                    Ok(s) => s,
                    Err(e) => return fail(&ready_tx, e),
                };
                let state_quit = mainloop.clone();
                let listener = stream
                    .add_local_listener_with_user_data(Negotiated {
                        format: None,
                        size: [0, 0],
                        active: false,
                    })
                    .state_changed(move |_, n, _, new| match new {
                        StreamState::Error(msg) => {
                            state_slot.fail(format!("pipewire stream error: {msg}"));
                            state_quit.quit();
                        }
                        StreamState::Unconnected if n.active => {
                            state_slot
                                .fail("the compositor ended the screen-capture stream; run again to pick a new source");
                            state_quit.quit();
                        }
                        StreamState::Connecting | StreamState::Paused | StreamState::Streaming => {
                            n.active = true;
                        }
                        StreamState::Unconnected => {}
                    })
                    .param_changed(move |stream, n, id, param| {
                        if id != spa::param::ParamType::Format.as_raw() {
                            return;
                        }
                        let Some(param) = param else {
                            n.format = None;
                            n.size = [0, 0];
                            param_slot.clear_frame();
                            return;
                        };
                        let mut info = spa::param::video::VideoInfoRaw::default();
                        if info.parse(param).is_err() {
                            n.format = None;
                            n.size = [0, 0];
                            param_slot.clear_frame();
                            param_slot.skip(Skip::NoFormat);
                            return;
                        }
                        let next_format = layout(info.format());
                        let next_size = [info.size().width, info.size().height];
                        if next_format.is_none() {
                            n.format = None;
                            n.size = [0, 0];
                            param_slot.clear_frame();
                            param_slot.skip(Skip::NoFormat);
                            return;
                        }
                        if n.format != next_format || n.size != next_size {
                            param_slot.clear_frame();
                        }
                        n.format = next_format;
                        n.size = next_size;
                        negotiate_buffers(stream);
                    })
                    .process(move |stream, n| {
                        // Always dequeue first: leaving a buffer queued can stall the stream.
                        let Some(mut buffer) = stream.dequeue_buffer() else {
                            return;
                        };
                        let Some(format) = n.format else {
                            proc_slot.skip(Skip::NoFormat);
                            return;
                        };
                        let datas = buffer.datas_mut();
                        let Some(d) = datas.first_mut() else {
                            proc_slot.skip(Skip::ShortBuffer);
                            return;
                        };
                        let (offset, size, stride, corrupted) = {
                            let c = d.chunk();
                            (
                                c.offset() as usize,
                                c.size() as usize,
                                c.stride(),
                                c.flags().contains(spa::buffer::ChunkFlags::CORRUPTED),
                            )
                        };
                        if corrupted {
                            proc_slot.skip(Skip::Corrupted);
                            return;
                        }
                        let [w, h] = n.size;
                        let Some(stride) = (if stride > 0 {
                            Some(stride as usize)
                        } else {
                            (w as usize).checked_mul(4)
                        }) else {
                            proc_slot.skip(Skip::ShortBuffer);
                            return;
                        };
                        let Some(need) = pixels::frame_bytes(w as usize, h as usize, stride) else {
                            proc_slot.skip(Skip::ShortBuffer);
                            return;
                        };
                        if size < need {
                            proc_slot.skip(Skip::ShortBuffer);
                            return;
                        }
                        match read_buffer(d, offset, need) {
                            Ok(data) => proc_slot.put(RawFrame {
                                width: w,
                                height: h,
                                stride,
                                format,
                                data,
                            }),
                            Err(why) => proc_slot.skip(why),
                        }
                    })
                    .register();
                let _listener = match listener {
                    Ok(l) => l,
                    Err(e) => return fail(&ready_tx, e),
                };
                let obj = spa::pod::object!(
                    spa::utils::SpaTypes::ObjectParamFormat,
                    spa::param::ParamType::EnumFormat,
                    spa::pod::property!(
                        spa::param::format::FormatProperties::MediaType,
                        Id,
                        spa::param::format::MediaType::Video
                    ),
                    spa::pod::property!(
                        spa::param::format::FormatProperties::MediaSubtype,
                        Id,
                        spa::param::format::MediaSubtype::Raw
                    ),
                    spa::pod::property!(
                        spa::param::format::FormatProperties::VideoFormat,
                        Choice,
                        Enum,
                        Id,
                        VideoFormat::BGRx,
                        VideoFormat::BGRx,
                        VideoFormat::BGRA,
                        VideoFormat::RGBx,
                        VideoFormat::RGBA
                    ),
                    spa::pod::property!(
                        spa::param::format::FormatProperties::VideoSize,
                        Choice,
                        Range,
                        Rectangle,
                        spa::utils::Rectangle {
                            width: 1920,
                            height: 1080
                        },
                        spa::utils::Rectangle { width: 1, height: 1 },
                        spa::utils::Rectangle {
                            width: 8192,
                            height: 8192
                        }
                    ),
                    spa::pod::property!(
                        spa::param::format::FormatProperties::VideoFramerate,
                        Choice,
                        Range,
                        Fraction,
                        spa::utils::Fraction { num: 5, denom: 1 },
                        spa::utils::Fraction { num: 0, denom: 1 },
                        spa::utils::Fraction { num: 30, denom: 1 }
                    ),
                );
                let values: Vec<u8> = match spa::pod::serialize::PodSerializer::serialize(
                    std::io::Cursor::new(Vec::new()),
                    &spa::pod::Value::Object(obj),
                ) {
                    Ok(v) => v.0.into_inner(),
                    Err(_) => {
                        let _ = ready_tx.send(Err("pipewire: format pod".into()));
                        return;
                    }
                };
                let Some(pod) = Pod::from_bytes(&values) else {
                    let _ = ready_tx.send(Err("pipewire: format pod".into()));
                    return;
                };
                let mut params = [pod];
                if let Err(e) = stream.connect(
                    spa::utils::Direction::Input,
                    Some(node),
                    pw::stream::StreamFlags::AUTOCONNECT,
                    &mut params,
                ) {
                    return fail(&ready_tx, e);
                }
                let quit = mainloop.clone();
                let _stop = stop_rx.attach(mainloop.loop_(), move |_| quit.quit());
                let _ = ready_tx.send(Ok(()));
                mainloop.run();
                exit_slot.fail("the screen-capture stream stopped");
            })
            .map_err(|e| format!("pipewire thread: {e}"))?;
        ready_rx.recv().map_err(|_| "pipewire thread ended".to_string())??;
        Ok(PipeWireFrames { slot, stop })
    }
}

#[cfg(test)]
mod tests {
    use std::io::Write;
    use std::os::fd::AsFd;

    use super::*;

    #[test]
    fn copies_fd_ranges_safely_without_closing_descriptor() {
        let path = std::env::temp_dir().join(format!("freefall-pw-test-{}", std::process::id()));
        std::fs::File::create(&path)
            .unwrap()
            .write_all(&(0u8..100).collect::<Vec<_>>())
            .unwrap();
        let f = std::fs::File::open(&path).unwrap();
        let fd = f.as_fd();
        assert_eq!(copy_from_fd(fd, 10, 5), Some(vec![10, 11, 12, 13, 14]));
        // Reading again proves the borrowed fd was not closed and offset was untouched.
        assert_eq!(copy_from_fd(fd, 95, 5), Some(vec![95, 96, 97, 98, 99]));
        // Past the end of the file or empty length: safely refused.
        assert_eq!(copy_from_fd(fd, 98, 5), None);
        assert_eq!(copy_from_fd(fd, 0, 0), None);
        drop(f);
        let _ = std::fs::remove_file(&path);
    }
}
