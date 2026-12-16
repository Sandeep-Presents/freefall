//! The user-input monitor: WH_KEYBOARD_LL and WH_MOUSE_LL on a thread of its
//! own with a message loop. Every event is passed on (CallNextHookEx); a copy
//! goes to the session through a channel, via [`crate::hooks`]. Esc twice
//! stops everything; other user input while the agent works takes over.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::sync::{Arc, Mutex, OnceLock};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use freefall_client_core::safety::UserEvent;
use windows::Win32::Foundation::{HINSTANCE, LPARAM, LRESULT, WPARAM};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::System::Threading::GetCurrentThreadId;
use windows::Win32::UI::WindowsAndMessaging::{
    CallNextHookEx, DispatchMessageW, GetMessageW, HC_ACTION, KBDLLHOOKSTRUCT, MSG, MSLLHOOKSTRUCT, PM_NOREMOVE,
    PeekMessageW, PostThreadMessageW, SetWindowsHookExW, TranslateMessage, UnhookWindowsHookEx, WH_KEYBOARD_LL,
    WH_MOUSE_LL, WM_QUIT,
};

use crate::hooks::{self, Pumped};

static SINK: OnceLock<Mutex<Option<Sender<UserEvent>>>> = OnceLock::new();
static CLOCK: OnceLock<Instant> = OnceLock::new();

fn now() -> f64 {
    CLOCK.get_or_init(Instant::now).elapsed().as_secs_f64()
}

fn clear_sink() {
    if let Some(sink) = SINK.get()
        && let Ok(mut g) = sink.lock()
    {
        *g = None;
    }
}

fn forward(e: Option<UserEvent>) {
    if let (Some(e), Some(sink)) = (e, SINK.get())
        && let Ok(guard) = sink.lock()
        && let Some(tx) = guard.as_ref()
    {
        let _ = tx.send(e);
    }
}

unsafe extern "system" fn keyboard(code: i32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if code == HC_ACTION as i32 {
        // SAFETY: for HC_ACTION, lparam points to a KBDLLHOOKSTRUCT.
        let k = unsafe { &*(lparam.0 as *const KBDLLHOOKSTRUCT) };
        forward(hooks::keyboard(wparam.0 as u32, k.vkCode, k.dwExtraInfo, now()));
    }
    // SAFETY: always pass the event on; the monitor never swallows input.
    unsafe { CallNextHookEx(None, code, wparam, lparam) }
}

unsafe extern "system" fn mouse(code: i32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if code == HC_ACTION as i32 {
        // SAFETY: for HC_ACTION, lparam points to an MSLLHOOKSTRUCT.
        let m = unsafe { &*(lparam.0 as *const MSLLHOOKSTRUCT) };
        forward(hooks::mouse(wparam.0 as u32, m.dwExtraInfo, now()));
    }
    // SAFETY: as above.
    unsafe { CallNextHookEx(None, code, wparam, lparam) }
}

pub struct Monitor {
    rx: Receiver<UserEvent>,
    thread: u32,
    stopping: Arc<AtomicBool>,
    /// Set when the hook loop exits without `Drop` requesting shutdown (hooks are gone).
    lost: Arc<AtomicBool>,
    handle: Option<JoinHandle<()>>,
}

impl Monitor {
    /// Install both hooks. One monitor per process.
    pub fn start() -> Result<Monitor, String> {
        let (tx, rx) = channel();
        let sink = SINK.get_or_init(|| Mutex::new(None));
        *sink.lock().map_err(|_| "monitor: poisoned")? = Some(tx);
        now();
        let stopping = Arc::new(AtomicBool::new(false));
        let lost = Arc::new(AtomicBool::new(false));
        let thread_stopping = stopping.clone();
        let thread_lost = lost.clone();
        let (ready_tx, ready_rx) = channel::<Result<u32, String>>();
        let handle = match std::thread::Builder::new()
            .name("freefall-input-monitor".into())
            .spawn(move || {
                // SAFETY: hooks are installed and removed on this thread, which
                // runs the message loop they need.
                unsafe {
                    let mut msg = MSG::default();
                    // Create this thread's message queue before another thread can post WM_QUIT.
                    let _ = PeekMessageW(&mut msg, None, 0, 0, PM_NOREMOVE);
                    let module = GetModuleHandleW(None).ok().map(|m| HINSTANCE(m.0));
                    let kb = SetWindowsHookExW(WH_KEYBOARD_LL, Some(keyboard), module, 0);
                    let ms = SetWindowsHookExW(WH_MOUSE_LL, Some(mouse), module, 0);
                    let (kb, ms) = match (kb, ms) {
                        (Ok(kb), Ok(ms)) => (kb, ms),
                        (kb, ms) => {
                            if let Ok(h) = kb {
                                let _ = UnhookWindowsHookEx(h);
                            }
                            if let Ok(h) = ms {
                                let _ = UnhookWindowsHookEx(h);
                            }
                            let _ = ready_tx.send(Err("monitor: cannot install the low-level hooks".into()));
                            return;
                        }
                    };
                    if ready_tx.send(Ok(GetCurrentThreadId())).is_err() {
                        // Caller timed out before taking ownership: unhook and exit
                        // instead of leaving an orphaned message loop running.
                        let _ = UnhookWindowsHookEx(kb);
                        let _ = UnhookWindowsHookEx(ms);
                        return;
                    }
                    loop {
                        let step = hooks::pumped(GetMessageW(&mut msg, None, 0, 0).0);
                        match step {
                            Pumped::Message => {
                                let _ = TranslateMessage(&msg);
                                DispatchMessageW(&msg);
                            }
                            Pumped::Quit | Pumped::Failed => {
                                // Never spin on -1, and fail safe if the loop ends
                                // without Monitor::drop requesting shutdown.
                                if hooks::loop_lost(step, thread_stopping.load(Ordering::SeqCst)) {
                                    thread_lost.store(true, Ordering::SeqCst);
                                }
                                break;
                            }
                        }
                    }
                    let _ = UnhookWindowsHookEx(kb);
                    let _ = UnhookWindowsHookEx(ms);
                }
            }) {
            Ok(handle) => handle,
            Err(e) => {
                clear_sink();
                return Err(format!("monitor: {e}"));
            }
        };
        let thread = match ready_rx.recv_timeout(Duration::from_secs(5)) {
            Ok(Ok(thread)) => thread,
            Ok(Err(e)) => {
                clear_sink();
                let _ = handle.join();
                return Err(e);
            }
            Err(_) => {
                clear_sink();
                return Err("monitor: hook thread did not start".into());
            }
        };
        Ok(Monitor {
            rx,
            thread,
            stopping,
            lost,
            handle: Some(handle),
        })
    }

    /// Everything the user did since the last call. If the hook thread died,
    /// Esc twice can no longer be seen: report it as pressed (fail-safe).
    pub fn drain(&self) -> Vec<UserEvent> {
        let mut events: Vec<UserEvent> = self.rx.try_iter().collect();
        if self.lost.swap(false, Ordering::SeqCst) {
            events.extend(hooks::hooks_lost(now()));
        }
        events
    }
}

impl Drop for Monitor {
    fn drop(&mut self) {
        clear_sink();
        self.stopping.store(true, Ordering::SeqCst);
        // SAFETY: ends the hook thread's message loop; it unhooks itself.
        unsafe {
            let _ = PostThreadMessageW(self.thread, WM_QUIT, WPARAM(0), LPARAM(0));
        }
        if let Some(handle) = self.handle.take()
            && handle.thread().id() != std::thread::current().id()
        {
            let _ = handle.join();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use freefall_client_core::safety::{Decision, InputArbiter};

    static TEST_LOCK: Mutex<()> = Mutex::new(());

    #[test]
    fn unexpected_quit_fails_safe_and_next_monitor_starts_clean() {
        let _guard = TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let monitor = Monitor::start().unwrap();
        // Simulate an unexpected WM_QUIT ending the hook message loop while the
        // session is still alive: Esc twice can no longer be seen, so drain()
        // must fail safe with KillAll.
        // SAFETY: posts WM_QUIT to our own live hook thread.
        unsafe {
            PostThreadMessageW(monitor.thread, WM_QUIT, WPARAM(0), LPARAM(0)).unwrap();
        }
        let deadline = Instant::now() + Duration::from_secs(2);
        let mut arbiter = InputArbiter::new();
        let mut killed = false;
        while Instant::now() < deadline {
            let decisions: Vec<Decision> = monitor.drain().into_iter().map(|e| arbiter.observe(e, false)).collect();
            if decisions.contains(&Decision::KillAll) {
                killed = true;
                break;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        assert!(killed, "unexpected WM_QUIT must trigger fail-safe KillAll");
        drop(monitor);

        // Even an undrained lost monitor must not poison the next one.
        let undrained = Monitor::start().unwrap();
        // SAFETY: posts WM_QUIT to our own live hook thread.
        unsafe {
            PostThreadMessageW(undrained.thread, WM_QUIT, WPARAM(0), LPARAM(0)).unwrap();
        }
        let deadline = Instant::now() + Duration::from_secs(2);
        while !undrained.lost.load(Ordering::SeqCst) {
            assert!(Instant::now() < deadline, "hook thread did not record lost flag");
            std::thread::sleep(Duration::from_millis(10));
        }
        drop(undrained);

        let fresh = Monitor::start().unwrap();
        let mut arbiter = InputArbiter::new();
        let decisions: Vec<Decision> = fresh.drain().into_iter().map(|e| arbiter.observe(e, false)).collect();
        assert!(!decisions.contains(&Decision::KillAll), "{decisions:?}");
    }

    #[test]
    fn rapid_start_and_drop_joins_hook_thread_cleanly() {
        let _guard = TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        for _ in 0..20 {
            let monitor = Monitor::start().unwrap();
            assert!(!monitor.lost.load(Ordering::SeqCst));
            drop(monitor);
        }
    }
}
