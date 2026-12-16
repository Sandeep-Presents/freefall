//! Wayland backends over xdg-desktop-portal (Linux only): ScreenCast capture
//! (frames from PipeWire), RemoteDesktop input for drive mode, and the
//! GlobalShortcuts stop shortcut.
//!
//! Never run on real Linux by its author: cross-checked from macOS. Needs a
//! portal backend (GNOME, KDE, wlroots, Hyprland) and, for frames, the
//! `pipewire` feature.

use std::collections::HashMap;
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::Path;
use std::rc::Rc;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::Sender;
use std::time::Duration;

use freefall_client_core::backend::{Capture, Frame, Input};
use freefall_client_core::plan::PlannedEvent;
use freefall_client_core::privacy::{CapturePlan, TargetBinding, WindowInfo};
use freefall_client_core::protocol::{DisplayInfo, Mode};
use zbus::blocking::Connection;
use zbus::proxy::CacheProperties;
use zbus::zvariant::{ObjectPath, OwnedFd, OwnedObjectPath, OwnedValue, Value};

use crate::input::{self, Op};
use crate::keysyms;
use crate::monitor;
use crate::pixels::{self, Canvas};
use crate::portal::{self, DESTINATION, OBJECT, Stream};

fn e<E: std::fmt::Display>(err: E) -> String {
    format!("portal: {err}")
}

type Options<'a> = HashMap<&'a str, Value<'a>>;

/// One portal session on the session bus (closed when dropped).
pub struct Portal {
    conn: Connection,
    tokens: u32,
}

/// A portal method call itself (not the user's answer) must not hang.
const CALL_TIMEOUT: Duration = Duration::from_secs(10);
/// How long a Response may take: the user may be looking at a picker.
const RESPONSE_TIMEOUT: Duration = Duration::from_secs(120);

impl Portal {
    pub fn connect() -> Result<Portal, String> {
        let conn = zbus::blocking::connection::Builder::session()
            .map_err(e)?
            .method_timeout(CALL_TIMEOUT)
            .build()
            .map_err(e)?;
        Ok(Portal { conn, tokens: 0 })
    }

    fn token(&mut self) -> String {
        self.tokens += 1;
        format!("freefall_{}_{}", std::process::id(), self.tokens)
    }

    /// Call a portal method that answers through a Request object, and wait
    /// for its Response (the user may be looking at a dialog).
    fn request<B>(
        &self,
        iface: &str,
        method: &str,
        token: &str,
        body: &B,
    ) -> Result<HashMap<String, OwnedValue>, String>
    where
        B: serde::Serialize + zbus::zvariant::DynamicType,
    {
        let unique = self
            .conn
            .unique_name()
            .ok_or("no unique name on the session bus")?
            .to_string();
        let path = portal::request_path(&unique, token);
        let proxy = zbus::blocking::proxy::Builder::<zbus::blocking::Proxy>::new(&self.conn)
            .destination(DESTINATION)
            .map_err(e)?
            .path(path)
            .map_err(e)?
            .interface("org.freedesktop.portal.Request")
            .map_err(e)?
            .cache_properties(CacheProperties::No)
            .build()
            .map_err(e)?;
        // Subscribe before the call so the Response can not be missed; wait
        // for it on a helper thread so a portal that never answers times out.
        let mut responses = proxy.receive_signal("Response").map_err(e)?;
        let (answer, answered) = std::sync::mpsc::channel();
        std::thread::Builder::new()
            .name("freefall-portal-response".into())
            .spawn(move || {
                let _ = answer.send(responses.next());
            })
            .map_err(|err| format!("portal thread: {err}"))?;
        self.conn
            .call_method(Some(DESTINATION), OBJECT, Some(iface), method, body)
            .map_err(e)?;
        let msg = match answered.recv_timeout(RESPONSE_TIMEOUT) {
            Ok(Some(msg)) => msg,
            Ok(None) => return Err("the portal went away".into()),
            Err(_) => {
                return Err(format!(
                    "the portal did not answer {method} within {} s",
                    RESPONSE_TIMEOUT.as_secs()
                ));
            }
        };
        let (code, results): (u32, HashMap<String, OwnedValue>) = msg.body().deserialize().map_err(e)?;
        portal::response(code)?;
        Ok(results)
    }

    fn session_handle(results: &HashMap<String, OwnedValue>) -> Result<OwnedObjectPath, String> {
        let v = results.get("session_handle").ok_or("no session handle")?;
        let s: String = match &**v {
            Value::Str(s) => s.to_string(),
            Value::ObjectPath(p) => p.to_string(),
            _ => return Err("bad session handle".into()),
        };
        OwnedObjectPath::try_from(s).map_err(e)
    }

    fn create_session(&mut self, iface: &str) -> Result<OwnedObjectPath, String> {
        let token = self.token();
        let session_token = self.token();
        let mut o = Options::new();
        o.insert("handle_token", Value::from(token.as_str()));
        o.insert("session_handle_token", Value::from(session_token.as_str()));
        let r = self.request(iface, "CreateSession", &token, &(o,))?;
        Self::session_handle(&r)
    }

    fn screencast_caps(&self) -> (u32, u32) {
        let Ok(msg) = self.conn.call_method(
            Some(DESTINATION),
            OBJECT,
            Some("org.freedesktop.DBus.Properties"),
            "GetAll",
            &("org.freedesktop.portal.ScreenCast",),
        ) else {
            return (0, 0);
        };
        let Ok(props): Result<HashMap<String, OwnedValue>, _> = msg.body().deserialize() else {
            return (0, 0);
        };
        let version = props.get("version").and_then(|v| parse_u32(v)).unwrap_or(0);
        let cursor_modes = props
            .get("AvailableCursorModes")
            .and_then(|v| parse_u32(v))
            .unwrap_or(0);
        (version, cursor_modes)
    }

    fn select_sources(
        &mut self,
        handle: &ObjectPath<'_>,
        private: bool,
        cursor: bool,
        persist: bool,
        restore_token: Option<&str>,
    ) -> Result<(), String> {
        const SC: &str = "org.freedesktop.portal.ScreenCast";
        let token = self.token();
        let mut o = Options::new();
        o.insert("handle_token", Value::from(token.as_str()));
        o.insert("types", Value::from(portal::source_type(private)));
        o.insert("multiple", Value::from(false));
        if cursor {
            o.insert("cursor_mode", Value::from(portal::CURSOR_EMBEDDED));
        }
        if persist {
            o.insert("persist_mode", Value::from(portal::PERSIST_UNTIL_REVOKED));
            if let Some(saved) = restore_token {
                o.insert("restore_token", Value::from(saved));
            }
        }
        self.request(SC, "SelectSources", &token, &(handle, o)).map(|_| ())
    }

    /// Start a screencast (and, for drive mode, remote input in the same
    /// session). Shows the compositor's picker unless a saved restore token is
    /// accepted for full-screen capture.
    pub fn start(mut self, private: bool, remote: bool) -> Result<PortalSession, String> {
        const SC: &str = "org.freedesktop.portal.ScreenCast";
        const RD: &str = "org.freedesktop.portal.RemoteDesktop";
        let session = self.create_session(if remote { RD } else { SC })?;
        let handle = ObjectPath::from(&session);
        if remote {
            let token = self.token();
            let mut o = Options::new();
            o.insert("handle_token", Value::from(token.as_str()));
            o.insert("types", Value::from(portal::DEVICE_KEYBOARD | portal::DEVICE_POINTER));
            self.request(RD, "SelectDevices", &token, &(&handle, o))?;
        }
        let (sc_version, cursor_modes) = self.screencast_caps();
        let cursor = portal::supports_embedded_cursor(cursor_modes);
        let token_path = portal::allow_restore_token(private, remote)
            .then(|| portal::restore_token_path(&|k| std::env::var(k).ok()))
            .flatten();
        let persist = token_path.is_some() && portal::supports_persist_mode(sc_version);
        let saved_token = persist
            .then(|| token_path.as_deref().and_then(load_restore_token))
            .flatten();
        self.select_sources(&handle, private, cursor, persist, saved_token.as_deref())?;
        let token = self.token();
        let mut o = Options::new();
        o.insert("handle_token", Value::from(token.as_str()));
        let results = self.request(if remote { RD } else { SC }, "Start", &token, &(&handle, "", o))?;
        let streams = results.get("streams").map(|v| parse_streams(v)).unwrap_or_default();
        let stream = streams.into_iter().next().ok_or("the portal started no stream")?;
        if private {
            portal::validate_private_source(&stream)?;
        }
        if persist && let Some(path) = token_path.as_deref() {
            match parse_restore_token(&results) {
                Some(new_token) => save_restore_token(path, &new_token),
                None => clear_restore_token(path),
            }
        }
        let fd: OwnedFd = self
            .conn
            .call_method(
                Some(DESTINATION),
                OBJECT,
                Some(SC),
                "OpenPipeWireRemote",
                &(&handle, Options::new()),
            )
            .map_err(e)?
            .body()
            .deserialize()
            .map_err(e)?;
        Ok(PortalSession {
            conn: self.conn,
            handle: session,
            stream,
            fd: Some(fd),
        })
    }
}

fn parse_u32(v: &Value) -> Option<u32> {
    let v = if let Value::Value(inner) = v { &**inner } else { v };
    match v {
        Value::U32(n) => Some(*n),
        _ => None,
    }
}

fn parse_restore_token(results: &HashMap<String, OwnedValue>) -> Option<String> {
    let raw = results.get("restore_token")?;
    let val = if let Value::Value(inner) = &**raw {
        &**inner
    } else {
        &**raw
    };
    match val {
        Value::Str(s) => portal::sanitize_restore_token(s.as_str()),
        _ => None,
    }
}

fn is_real_dir(dir: &Path) -> bool {
    fs::symlink_metadata(dir)
        .map(|m| m.file_type().is_dir())
        .unwrap_or(false)
}

fn load_restore_token(path: &Path) -> Option<String> {
    let parent = path.parent()?;
    if !is_real_dir(parent) {
        return None;
    }
    let meta = fs::symlink_metadata(path).ok()?;
    let max_bytes = (portal::MAX_RESTORE_TOKEN_LEN + 64) as u64;
    if !meta.file_type().is_file() || meta.len() > max_bytes {
        return None;
    }
    let file = File::open(path).ok()?;
    let opened = file.metadata().ok()?;
    if !opened.file_type().is_file()
        || opened.dev() != meta.dev()
        || opened.ino() != meta.ino()
        || opened.len() > max_bytes
    {
        return None;
    }
    let mut raw = String::new();
    file.take(max_bytes + 1).read_to_string(&mut raw).ok()?;
    if raw.len() as u64 > max_bytes {
        return None;
    }
    portal::sanitize_restore_token(&raw)
}

fn save_restore_token(path: &Path, token: &str) {
    static NEXT_TMP: AtomicU64 = AtomicU64::new(0);
    let Some(token) = portal::sanitize_restore_token(token) else {
        return;
    };
    let Some(parent) = path.parent() else {
        return;
    };
    match fs::symlink_metadata(parent) {
        Ok(meta) if meta.file_type().is_dir() => {}
        Ok(_) => return,
        Err(_) => {
            if DirBuilder::new().recursive(true).mode(0o700).create(parent).is_err() {
                return;
            }
            if !is_real_dir(parent) {
                return;
            }
        }
    }
    let _ = fs::set_permissions(parent, fs::Permissions::from_mode(0o700));
    let seq = NEXT_TMP.fetch_add(1, Ordering::Relaxed);
    let tmp = parent.join(format!(".screencast-restore-token.{}.{seq}.tmp", std::process::id()));
    let write_ok = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&tmp)
        .and_then(|mut f| {
            f.write_all(token.as_bytes())?;
            f.sync_all()
        })
        .is_ok();
    if !write_ok || fs::rename(&tmp, path).is_err() {
        let _ = fs::remove_file(&tmp);
    }
}

fn clear_restore_token(path: &Path) {
    if path.parent().is_some_and(is_real_dir) {
        let _ = fs::remove_file(path);
    }
}

fn parse_streams(v: &Value) -> Vec<Stream> {
    let v = if let Value::Value(inner) = v { &**inner } else { v };
    let Value::Array(items) = v else { return Vec::new() };
    let mut out = Vec::new();
    for item in items.iter() {
        let item = if let Value::Value(inner) = item { &**inner } else { item };
        let Value::Structure(s) = item else { continue };
        let (Some(Value::U32(node)), Some(Value::Dict(props))) = (s.fields().first(), s.fields().get(1)) else {
            continue;
        };
        let mut stream = Stream {
            node: *node,
            ..Default::default()
        };
        for (k, val) in props.iter() {
            let val = if let Value::Value(inner) = val { &**inner } else { val };
            let pair = |v: &Value| match v {
                Value::Structure(p) => match p.fields() {
                    [Value::I32(a), Value::I32(b)] => Some([*a, *b]),
                    _ => None,
                },
                _ => None,
            };
            match (k, val) {
                (Value::Str(k), v) if k.as_str() == "position" => stream.position = pair(v),
                (Value::Str(k), v) if k.as_str() == "size" => stream.size = pair(v),
                (Value::Str(k), Value::U32(t)) if k.as_str() == "source_type" => stream.source_type = Some(*t),
                _ => {}
            }
        }
        out.push(stream);
    }
    out
}

/// BindShortcuts results: `shortcuts` is `a(sa{sv})`; each id with its
/// `trigger_description` (empty when the compositor gives none).
fn parse_shortcuts(v: &Value) -> Vec<(String, String)> {
    let v = if let Value::Value(inner) = v { &**inner } else { v };
    let Value::Array(items) = v else { return Vec::new() };
    let mut out = Vec::new();
    for item in items.iter() {
        let item = if let Value::Value(inner) = item { &**inner } else { item };
        let Value::Structure(s) = item else { continue };
        let (Some(Value::Str(id)), Some(Value::Dict(props))) = (s.fields().first(), s.fields().get(1)) else {
            continue;
        };
        let mut trigger = String::new();
        for (k, val) in props.iter() {
            let val = if let Value::Value(inner) = val { &**inner } else { val };
            if let (Value::Str(k), Value::Str(t)) = (k, val)
                && k.as_str() == "trigger_description"
            {
                trigger = t.to_string();
            }
        }
        out.push((id.to_string(), trigger));
    }
    out
}

/// A started screencast (and remote desktop) session.
pub struct PortalSession {
    conn: Connection,
    handle: OwnedObjectPath,
    pub stream: Stream,
    /// The PipeWire remote; taken by the frame source.
    pub fd: Option<OwnedFd>,
}

impl PortalSession {
    fn notify<B>(&self, method: &str, body: &B) -> Result<(), String>
    where
        B: serde::Serialize + zbus::zvariant::DynamicType,
    {
        self.conn
            .call_method(
                Some(DESTINATION),
                OBJECT,
                Some("org.freedesktop.portal.RemoteDesktop"),
                method,
                body,
            )
            .map(|_| ())
            .map_err(e)
    }
}

impl Drop for PortalSession {
    fn drop(&mut self) {
        let _ = self.conn.call_method(
            Some(DESTINATION),
            &self.handle,
            Some("org.freedesktop.portal.Session"),
            "Close",
            &(),
        );
    }
}

// ------------------------------------------------------------------ frames

pub use crate::frames::RawFrame;

pub trait FrameSource {
    fn latest(&self) -> Result<Option<RawFrame>, String>;
    fn latest_size(&self) -> Result<Option<[u32; 2]>, String>;
    fn wait_frame(&self, timeout: Duration) -> Result<RawFrame, String>;
}

/// Capture over a portal stream.
pub struct PortalCapture {
    session: Rc<PortalSession>,
    frames: Box<dyn FrameSource>,
    /// Private mode: the app instance the user picked the window for.
    target: Option<TargetBinding>,
    /// Last known valid frame dimensions, so `display_bounds` remains defined
    /// during a resize or after stream termination and `grab` surfaces the real
    /// stream error instead of `"unknown display"`.
    last_size: [u32; 2],
    /// Frame snapshot captured by [`Capture::refresh`] so `display_bounds`,
    /// `windows`, and `grab` all observe the same frame dimensions in one cycle.
    pending: Option<Result<RawFrame, String>>,
}

impl PortalCapture {
    /// Wait for the stream's first valid frame so display dimensions and scale
    /// are known before the session starts.
    pub fn new(
        session: Rc<PortalSession>,
        frames: Box<dyn FrameSource>,
        target: Option<TargetBinding>,
    ) -> Result<Self, String> {
        let first = frames.wait_frame(portal::FIRST_FRAME_TIMEOUT)?;
        Ok(PortalCapture {
            session,
            frames,
            target,
            last_size: [first.width, first.height],
            pending: None,
        })
    }

    fn frame_size(&self) -> [u32; 2] {
        if let Some(Ok(ref f)) = self.pending {
            return [f.width, f.height];
        }
        self.frames.latest_size().ok().flatten().unwrap_or(self.last_size)
    }

    fn bounds_for(&self, size: [u32; 2]) -> Option<[f64; 4]> {
        let b = self.session.stream.bounds(Some(size))?;
        // A window stream is its own display: origin at 0,0.
        Some(if self.target.is_some() {
            [0.0, 0.0, b[2], b[3]]
        } else {
            b
        })
    }

    fn bounds(&self) -> Option<[f64; 4]> {
        self.bounds_for(self.frame_size())
    }
}

impl Capture for PortalCapture {
    fn refresh(&mut self) {
        let next = self.frames.wait_frame(portal::REFRESH_FRAME_TIMEOUT);
        if let Ok(ref frame) = next {
            self.last_size = [frame.width, frame.height];
        }
        self.pending = Some(next);
    }

    fn displays(&self) -> Vec<DisplayInfo> {
        let size = self.frame_size();
        let Some(b) = self.bounds_for(size) else {
            return Vec::new();
        };
        let scale = size[0] as f64 / b[2];
        vec![DisplayInfo {
            id: 1,
            width_pt: b[2],
            height_pt: b[3],
            scale,
            origin: [b[0], b[1]],
        }]
    }

    fn display_bounds(&self, display: u32) -> Option<[f64; 4]> {
        (display == 1).then(|| self.bounds()).flatten()
    }

    fn windows(&self) -> Vec<WindowInfo> {
        match self.target {
            Some(t) => portal::private_window(&self.session.stream, t, Some(self.frame_size())),
            None => Vec::new(),
        }
    }

    fn grab(&mut self, _display: u32, plan: &CapturePlan) -> Result<Frame, String> {
        let f = match self.pending.take() {
            Some(res) => res?,
            None => self.frames.wait_frame(portal::REFRESH_FRAME_TIMEOUT)?,
        };
        self.last_size = [f.width, f.height];
        let bounds = self.bounds_for([f.width, f.height]).ok_or("unknown stream size")?;
        let rgb = pixels::to_rgb(&f.data, f.width, f.height, f.stride, f.format)?;
        let full = Canvas {
            width: f.width,
            height: f.height,
            rgb,
        };
        // The plan's region in buffer pixels (HiDPI buffers are larger than points).
        let region = [
            plan.region[0] - bounds[0],
            plan.region[1] - bounds[1],
            plan.region[2],
            plan.region[3],
        ];
        let r = pixels::to_canvas(region, [0.0, 0.0, bounds[2], bounds[3]], [f.width, f.height]);
        let mut canvas = Canvas::black(r[2].max(1) as u32, r[3].max(1) as u32);
        canvas.paste(&full.rgb, full.width, full.height, -r[0], -r[1], [0, 0, r[2], r[3]]);
        let owner = match (plan.keep.is_some(), self.target) {
            (false, _) => None,
            // The compositor streams only the picked window.
            (true, Some(t)) if self.session.stream.source_type == Some(portal::SOURCE_WINDOW) => Some(t),
            (true, _) => return Err("Private mode without a window stream".into()),
        };
        let canvas = canvas.fit_width(pixels::MAX_FRAME_WIDTH);
        Ok(Frame {
            jpeg: canvas.jpeg(pixels::JPEG_QUALITY)?,
            width: canvas.width,
            height: canvas.height,
            owner,
        })
    }
}

// ------------------------------------------------------------------ drive-mode input

/// RemoteDesktop portal input for drive mode (the user allowed it in the
/// compositor's dialog).
pub struct RemoteInput {
    session: Rc<PortalSession>,
}

impl RemoteInput {
    pub fn new(session: Rc<PortalSession>) -> Self {
        RemoteInput { session }
    }
}

impl Input for RemoteInput {
    fn name(&self) -> &'static str {
        "portal-remote-desktop"
    }

    fn post(
        &mut self,
        events: &[PlannedEvent],
        mode: Mode,
        target: Option<TargetBinding>,
    ) -> Result<&'static str, String> {
        if mode != Mode::Drive {
            return input::ElementsOnly.post(events, mode, target);
        }
        let s = &self.session;
        let handle = ObjectPath::from(&s.handle);
        let origin = s.stream.position.unwrap_or([0, 0]);
        for op in input::ops(events)? {
            match op {
                Op::Motion { x, y } => s.notify(
                    "NotifyPointerMotionAbsolute",
                    &(
                        &handle,
                        Options::new(),
                        s.stream.node,
                        x - origin[0] as f64,
                        y - origin[1] as f64,
                    ),
                )?,
                Op::Button { button, press } => s.notify(
                    "NotifyPointerButton",
                    &(&handle, Options::new(), keysyms::evdev_button(button), press as u32),
                )?,
                Op::Scroll { x_button, count } => {
                    let axis: u32 = if x_button >= 6 { 1 } else { 0 };
                    let steps = if x_button == 4 || x_button == 6 {
                        -(count as i32)
                    } else {
                        count as i32
                    };
                    s.notify("NotifyPointerAxisDiscrete", &(&handle, Options::new(), axis, steps))?
                }
                Op::Key { keysym, press } => s.notify(
                    "NotifyKeyboardKeysym",
                    &(&handle, Options::new(), keysym as i32, press as u32),
                )?,
                Op::Sleep { ms } => std::thread::sleep(std::time::Duration::from_millis(ms)),
            }
        }
        Ok("hid-events")
    }
}

// ------------------------------------------------------------------ stop shortcut

/// Bind the stop shortcut through the GlobalShortcuts portal and report its
/// activations from a thread. Fails when the portal backend lacks it.
pub fn start_shortcut_monitor(tx: Sender<monitor::Signal>) -> Result<(), String> {
    const GS: &str = "org.freedesktop.portal.GlobalShortcuts";
    let mut p = Portal::connect()?;
    let session = p.create_session(GS)?;
    let token = p.token();
    let mut o = Options::new();
    o.insert("handle_token", Value::from(token.as_str()));
    let mut props: HashMap<&str, Value> = HashMap::new();
    props.insert("description", Value::from("Stop Freefall (everything it is doing)"));
    props.insert("preferred_trigger", Value::from(monitor::STOP_SHORTCUT_TRIGGER));
    let shortcuts = vec![(monitor::STOP_SHORTCUT_ID, props)];
    let results = p.request(
        GS,
        "BindShortcuts",
        &token,
        &(ObjectPath::from(&session), shortcuts, "", o),
    )?;
    // Only a shortcut the compositor bound to real keys can stop the agent.
    let bound = results.get("shortcuts").map(|v| parse_shortcuts(v)).unwrap_or_default();
    monitor::bound_trigger(&bound)?;
    let proxy = zbus::blocking::proxy::Builder::<zbus::blocking::Proxy>::new(&p.conn)
        .destination(DESTINATION)
        .map_err(e)?
        .path(OBJECT)
        .map_err(e)?
        .interface(GS)
        .map_err(e)?
        .cache_properties(CacheProperties::No)
        .build()
        .map_err(e)?;
    let activated = proxy.receive_signal("Activated").map_err(e)?;
    std::thread::Builder::new()
        .name("freefall-stop-shortcut".into())
        .spawn(move || {
            let _keep = (p, session.clone());
            for msg in activated {
                let Ok((handle, id, _ts, _o)) = msg
                    .body()
                    .deserialize::<(OwnedObjectPath, String, u64, HashMap<String, OwnedValue>)>()
                else {
                    continue;
                };
                if handle != session {
                    continue;
                }
                if let Some(ev) = monitor::shortcut_activated(&id)
                    && tx.send(ev).is_err()
                {
                    return;
                }
            }
        })
        .map_err(|err| format!("shortcut thread: {err}"))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn saves_loads_replaces_and_clears_restore_token_safely() {
        let root = std::env::temp_dir().join(format!("freefall-portal-token-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        let dir = root.join("freefall");
        let path = dir.join("screencast-restore-token");

        assert_eq!(load_restore_token(&path), None);
        save_restore_token(&path, "token-one");
        assert_eq!(load_restore_token(&path), Some("token-one".into()));
        assert_eq!(fs::metadata(&dir).unwrap().permissions().mode() & 0o777, 0o700);
        assert_eq!(fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);

        // Atomic replacement updates the token.
        save_restore_token(&path, "token-two");
        assert_eq!(load_restore_token(&path), Some("token-two".into()));

        // Symlinks are refused when reading.
        let link = dir.join("token-link");
        std::os::unix::fs::symlink(&path, &link).unwrap();
        assert_eq!(load_restore_token(&link), None);

        // Symlinked parent directories are refused for both save and load.
        let real_target = root.join("real-target");
        fs::create_dir_all(&real_target).unwrap();
        fs::set_permissions(&real_target, fs::Permissions::from_mode(0o755)).unwrap();
        let sym_parent = root.join("sym-freefall");
        std::os::unix::fs::symlink(&real_target, &sym_parent).unwrap();
        let sym_token = sym_parent.join("screencast-restore-token");
        save_restore_token(&sym_token, "token-sym");
        assert!(!real_target.join("screencast-restore-token").exists());
        assert_eq!(fs::metadata(&real_target).unwrap().permissions().mode() & 0o777, 0o755);
        fs::write(real_target.join("screencast-restore-token"), "token-sym").unwrap();
        assert_eq!(load_restore_token(&sym_token), None);

        // Clearing removes the file cleanly.
        clear_restore_token(&path);
        assert_eq!(load_restore_token(&path), None);

        // Parsing portal response results accepts valid strings and rejects bad ones.
        assert_eq!(parse_u32(&Value::U32(6)), Some(6));
        assert_eq!(parse_u32(&Value::from("6")), None);
        let mut results = HashMap::new();
        results.insert(
            "restore_token".to_string(),
            OwnedValue::try_from(Value::from("abc-123")).unwrap(),
        );
        assert_eq!(parse_restore_token(&results), Some("abc-123".into()));
        results.insert(
            "restore_token".to_string(),
            OwnedValue::try_from(Value::from("bad\ntoken")).unwrap(),
        );
        assert_eq!(parse_restore_token(&results), None);

        let _ = fs::remove_dir_all(&root);
    }
}
