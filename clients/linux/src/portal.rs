//! xdg-desktop-portal rules for Wayland, pure so they are tested on any OS.
//! The D-Bus calls are in `portal_dbus` (Linux only).
//!
//! - ScreenCast: full screen is a monitor source; Private mode a window
//!   source, so the compositor streams that one window and nothing else.
//!   The user picks the source in the compositor's dialog.
//! - RemoteDesktop (drive mode): keyboard and pointer, in the same session
//!   as the screencast so absolute pointer positions map to the stream.
//! - GlobalShortcuts: the stop shortcut (see `monitor`).

use std::path::PathBuf;
use std::time::Duration;

use freefall_client_core::privacy::{TargetBinding, WindowInfo};

pub const DESTINATION: &str = "org.freedesktop.portal.Desktop";
pub const OBJECT: &str = "/org/freedesktop/portal/desktop";

/// ScreenCast source types.
pub const SOURCE_MONITOR: u32 = 1;
pub const SOURCE_WINDOW: u32 = 2;
/// RemoteDesktop device types.
pub const DEVICE_KEYBOARD: u32 = 1;
pub const DEVICE_POINTER: u32 = 2;
/// ScreenCast cursor mode: drawn into the frames (so the model sees it).
pub const CURSOR_EMBEDDED: u32 = 2;
/// ScreenCast persist_mode: remember the choice until the user revokes it.
pub const PERSIST_UNTIL_REVOKED: u32 = 2;
/// Upper bound for a saved portal restore token.
pub const MAX_RESTORE_TOKEN_LEN: usize = 4096;
/// How long a started stream may take to deliver its first frame.
pub const FIRST_FRAME_TIMEOUT: Duration = Duration::from_secs(5);
/// How long an active capture may wait for a replacement frame after a resize.
pub const REFRESH_FRAME_TIMEOUT: Duration = Duration::from_secs(2);

pub fn source_type(private: bool) -> u32 {
    if private { SOURCE_WINDOW } else { SOURCE_MONITOR }
}

/// Only full-screen non-drive sessions may persist or reuse a portal restore
/// token. Private mode must never silently restore another app's window, and
/// Drive mode always requires fresh interactive consent.
pub fn allow_restore_token(private: bool, remote: bool) -> bool {
    !private && !remote
}

/// ScreenCast v4 added `persist_mode` and `restore_token` to SelectSources.
pub fn supports_persist_mode(version: u32) -> bool {
    version >= 4
}

/// ScreenCast v2 added `AvailableCursorModes`; check the embedded cursor bit.
pub fn supports_embedded_cursor(cursor_modes: u32) -> bool {
    (cursor_modes & CURSOR_EMBEDDED) != 0
}

/// Clean a restore token read from disk or returned by the portal. Rejects
/// empty values, control characters, and oversized strings.
pub fn sanitize_restore_token(raw: &str) -> Option<String> {
    let token = raw.trim();
    if token.is_empty() || token.len() > MAX_RESTORE_TOKEN_LEN || token.chars().any(char::is_control) {
        return None;
    }
    Some(token.to_string())
}

/// Where the full-screen ScreenCast restore token is stored on Linux:
/// `$XDG_STATE_HOME/freefall/screencast-restore-token`, or
/// `$HOME/.local/state/freefall/screencast-restore-token`.
/// Disabled when `FREEFALL_NO_RESTORE_TOKEN` is `1` or `true`.
pub fn restore_token_path(env: &dyn Fn(&str) -> Option<String>) -> Option<PathBuf> {
    if let Some(v) = env("FREEFALL_NO_RESTORE_TOKEN")
        && matches!(v.trim().to_ascii_lowercase().as_str(), "1" | "true")
    {
        return None;
    }
    if let Some(state_home) = env("XDG_STATE_HOME") {
        let p = PathBuf::from(&state_home);
        if !state_home.is_empty() && p.is_absolute() {
            return Some(p.join("freefall").join("screencast-restore-token"));
        }
    }
    if let Some(home) = env("HOME") {
        let p = PathBuf::from(&home);
        if !home.is_empty() && p.is_absolute() {
            return Some(
                p.join(".local")
                    .join("state")
                    .join("freefall")
                    .join("screencast-restore-token"),
            );
        }
    }
    None
}

/// The Request object a portal call will answer on: the sender's unique
/// name without ':' and with '.' as '_', then the handle token.
pub fn request_path(unique_name: &str, token: &str) -> String {
    let sender = unique_name.trim_start_matches(':').replace('.', "_");
    format!("{OBJECT}/request/{sender}/{token}")
}

/// Request.Response codes.
pub fn response(code: u32) -> Result<(), String> {
    match code {
        0 => Ok(()),
        1 => Err("the user cancelled the portal dialog (permission denied)".into()),
        other => Err(format!(
            "the portal request failed (code {other}); check portal permissions and try again"
        )),
    }
}

/// Private mode requires a confirmed window stream. Never accept a monitor
/// source or an unidentified source.
pub fn validate_private_source(stream: &Stream) -> Result<(), String> {
    match stream.source_type {
        Some(SOURCE_WINDOW) => Ok(()),
        Some(SOURCE_MONITOR) => Err("Private mode needs a window, and a whole screen was picked".into()),
        Some(other) => Err(format!(
            "Private mode needs a window, and the portal returned source type {other}"
        )),
        None => {
            Err("Private mode requires a confirmed window stream, but the portal did not identify the source".into())
        }
    }
}

/// One PipeWire stream the portal started.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Stream {
    pub node: u32,
    /// Position in the compositor's logical space (monitor sources).
    pub position: Option<[i32; 2]>,
    pub size: Option<[i32; 2]>,
    pub source_type: Option<u32>,
}

impl Stream {
    /// `[x, y, w, h]` in logical points, from the stream properties (or the
    /// frame size when the compositor gives none, or an empty 0x0 size).
    pub fn bounds(&self, frame: Option<[u32; 2]>) -> Option<[f64; 4]> {
        let [x, y] = self.position.unwrap_or([0, 0]);
        let [w, h] = match (self.size, frame) {
            (Some(s), _) if s[0] > 0 && s[1] > 0 => s,
            (_, Some(f)) => [f[0] as i32, f[1] as i32],
            (_, None) => return None,
        };
        (w > 0 && h > 0).then_some([x as f64, y as f64, w as f64, h as f64])
    }
}

/// The window list a Wayland session can offer: in Private mode the one
/// window the user picked for the target, filling the stream. Wayland does
/// not say which process owns that window; the binding is the user's pick.
pub fn private_window(stream: &Stream, target: TargetBinding, frame: Option<[u32; 2]>) -> Vec<WindowInfo> {
    match (stream.source_type, stream.bounds(frame)) {
        (Some(SOURCE_WINDOW), Some(b)) => vec![WindowInfo {
            owner: target,
            rect: [0.0, 0.0, b[2], b[3]],
            on_screen: true,
        }],
        _ => Vec::new(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paths_codes_and_streams() {
        assert_eq!(
            request_path(":1.42", "ff_1"),
            "/org/freedesktop/portal/desktop/request/1_42/ff_1"
        );
        assert!(response(0).is_ok());
        assert!(response(1).unwrap_err().contains("cancelled"));
        assert!(response(2).is_err());
        assert_eq!(source_type(true), SOURCE_WINDOW);
        let monitor = Stream {
            node: 40,
            position: Some([1920, 0]),
            size: Some([2560, 1440]),
            source_type: Some(SOURCE_MONITOR),
        };
        assert_eq!(monitor.bounds(None), Some([1920.0, 0.0, 2560.0, 1440.0]));
        let t = TargetBinding { pid: 5, start_time: 6 };
        assert!(
            private_window(&monitor, t, None).is_empty(),
            "a monitor stream is never a Private-mode window"
        );
        let window = Stream {
            node: 41,
            position: None,
            size: None,
            source_type: Some(SOURCE_WINDOW),
        };
        assert_eq!(window.bounds(None), None);
        let empty = Stream {
            size: Some([0, 0]),
            ..window.clone()
        };
        assert_eq!(empty.bounds(None), None, "a 0x0 stream size is empty");
        assert_eq!(empty.bounds(Some([800, 600])), Some([0.0, 0.0, 800.0, 600.0]));
        assert!(validate_private_source(&window).is_ok());
        assert!(validate_private_source(&monitor).unwrap_err().contains("whole screen"));
        let unknown = Stream {
            source_type: None,
            ..window.clone()
        };
        assert!(
            validate_private_source(&unknown)
                .unwrap_err()
                .contains("did not identify")
        );
        let w = private_window(&window, t, Some([800, 600]));
        assert_eq!(
            w,
            vec![WindowInfo {
                owner: t,
                rect: [0.0, 0.0, 800.0, 600.0],
                on_screen: true
            }]
        );
    }

    #[test]
    fn restore_token_rules_and_paths() {
        assert!(allow_restore_token(false, false));
        assert!(!allow_restore_token(true, false));
        assert!(!allow_restore_token(false, true));
        assert!(!allow_restore_token(true, true));
        assert!(!supports_persist_mode(0));
        assert!(!supports_persist_mode(3));
        assert!(supports_persist_mode(4));
        assert!(supports_persist_mode(6));
        assert!(!supports_embedded_cursor(0));
        assert!(!supports_embedded_cursor(1));
        assert!(supports_embedded_cursor(2));
        assert!(supports_embedded_cursor(3));

        assert_eq!(sanitize_restore_token("  tok-123\n"), Some("tok-123".into()));
        assert_eq!(sanitize_restore_token("   "), None);
        assert_eq!(sanitize_restore_token("tok\nline2"), None);
        assert_eq!(sanitize_restore_token("tok\0null"), None);
        assert_eq!(sanitize_restore_token(&"a".repeat(MAX_RESTORE_TOKEN_LEN + 1)), None);

        let from = |pairs: &'static [(&'static str, &'static str)]| {
            move |k: &str| pairs.iter().find(|(n, _)| *n == k).map(|(_, v)| (*v).to_string())
        };
        let xdg_root = std::env::temp_dir().join("freefall-xdg-state");
        let xdg_str = xdg_root.to_string_lossy().into_owned();
        let xdg_env = |k: &str| (k == "XDG_STATE_HOME").then(|| xdg_str.clone());
        assert_eq!(
            restore_token_path(&xdg_env),
            Some(xdg_root.join("freefall").join("screencast-restore-token"))
        );
        assert_eq!(restore_token_path(&from(&[("XDG_STATE_HOME", "relative/path")])), None);
        let opt_out = |k: &str| match k {
            "FREEFALL_NO_RESTORE_TOKEN" => Some("1".into()),
            "XDG_STATE_HOME" => Some(xdg_str.clone()),
            _ => None,
        };
        assert_eq!(restore_token_path(&opt_out), None);
    }
}
