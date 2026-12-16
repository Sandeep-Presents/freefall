//! The command line both client binaries share.
//!
//! ```text
//! freefall-windows --fake [--brain ws://127.0.0.1:8765/v1/session] [--text "..."]
//!                  [--mode dry-run|background|drive] [--private NAME] [--seconds N]
//! ```
//!
//! Dry-run is the default. `--fake` uses the fake backends (fixture frame,
//! scripted accessibility tree, input recorder): nothing on this machine is
//! captured or touched. Without `--fake` the OS backends are used once they
//! exist. A headless client denies every confirmation.

use std::time::{Duration, Instant};

use crate::backend::Backends;
use crate::fakes;
use crate::privacy::{CaptureScope, TargetBinding, private_display};
use crate::protocol::{BrainEvent, DEFAULT_BRAIN_URL, Mode};
use crate::session::{Client, ClientConfig, UserMonitor};
use crate::transport::{Transport, WsTransport};

#[derive(Debug, Clone, PartialEq)]
pub struct Args {
    pub brain: String,
    pub text: Option<String>,
    pub mode: Mode,
    pub private: Option<String>,
    pub fake: bool,
    pub seconds: u64,
}

pub fn parse_args(args: &[String]) -> Result<Args, String> {
    let mut a = Args {
        brain: DEFAULT_BRAIN_URL.into(),
        text: None,
        mode: Mode::DryRun,
        private: None,
        fake: false,
        seconds: 30,
    };
    let mut it = args.iter();
    while let Some(flag) = it.next() {
        let mut value = || it.next().cloned().ok_or(format!("{flag} needs a value"));
        match flag.as_str() {
            "--brain" => a.brain = value()?,
            "--text" => a.text = Some(value()?),
            "--mode" => a.mode = Mode::parse(&value()?).ok_or("mode is dry-run, background, guide or drive")?,
            "--private" => a.private = Some(value()?),
            "--seconds" => a.seconds = value()?.parse().map_err(|_| "seconds must be a number")?,
            "--fake" => a.fake = true,
            "--help" | "-h" => return Err(USAGE.into()),
            other => return Err(format!("unknown argument {other}\n{USAGE}")),
        }
    }
    // TODO(drive): drive stays refused until (1) a consent flow exists and
    // (2) the drive fixes from the #55 review have run on a real Windows
    // desktop: held keys left out of the modifier guard and released on Esc
    // twice, takeover, a cut-short SendInput and exit (plan::Held,
    // Input::release_all, Client's Drop); takeover firing while a batch runs
    // (Client::poll_user before every command); drive points and keys
    // refused outside the target in Private mode (keys::require_on_target).
    // All are built and tested with fakes; none has run on Windows yet.
    if a.mode == Mode::Drive {
        return Err("drive mode needs the app's consent flow, which this headless client does not have".into());
    }
    if a.text.as_ref().is_some_and(|text| text.trim().is_empty()) {
        return Err("--text needs a non-empty request".into());
    }
    Ok(a)
}

pub const USAGE: &str =
    "usage: --fake [--brain URL] [--text TEXT] [--mode dry-run|background|guide] [--private NAME] [--seconds N]";

/// The fake app instance `--private` binds to in fake runs.
pub const FAKE_TARGET: TargetBinding = TargetBinding {
    pid: 4242,
    start_time: 1,
};
const TASK_TIMEOUT: &str = "timed out before the task ended";

/// The binaries' exit code for a run: 0 when the task finished (or there was
/// no task, only a connection check), 1 with the reason on stderr otherwise.
/// Lines already went to stdout, so a failed task still shows its results.
pub fn exit_code(result: Result<(), String>) -> i32 {
    match result {
        Ok(()) => 0,
        Err(e) => {
            eprintln!("error: {e}");
            1
        }
    }
}

pub fn main(client_name: &str, real: fn() -> Result<Backends, String>) -> i32 {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let a = match parse_args(&args) {
        Ok(a) => a,
        Err(e) => {
            eprintln!("{e}");
            return 2;
        }
    };
    let backends = if a.fake {
        fakes::backends(a.private.as_ref().map(|_| FAKE_TARGET)).0
    } else {
        match real() {
            Ok(b) => b,
            Err(e) => {
                eprintln!("{e}");
                return 2;
            }
        }
    };
    exit_code(run_with_output(client_name, &a, backends, RunHooks::fake(), |line| {
        println!("{line}")
    }))
}

/// What an OS binary adds to [`run`]: the real Private-mode target and the
/// user-input monitor (low-level hooks on Windows).
pub struct RunHooks {
    /// The app instance `--private NAME` binds to.
    pub target: TargetBinding,
    /// User input from the OS monitor. The session owns it and polls it
    /// between brain messages and before every command (Esc twice stops
    /// everything, other input takes over).
    pub user_events: UserMonitor,
}

impl RunHooks {
    /// The hooks of a `--fake` run: the fake target and no user input.
    pub fn fake() -> Self {
        RunHooks {
            target: FAKE_TARGET,
            user_events: Box::new(Vec::new),
        }
    }
}

/// Connect, send one request, answer the brain until the task ends or time is up.
/// A timeout or a task the brain stopped is an error; its lines are dropped
/// (the binaries use [`run_with_output`], which prints them first).
pub fn run(client_name: &str, a: &Args, backends: Backends) -> Result<Vec<String>, String> {
    run_with(client_name, a, backends, RunHooks::fake())
}

/// [`run`] with a real target and a user-input monitor.
pub fn run_with(client_name: &str, a: &Args, backends: Backends, hooks: RunHooks) -> Result<Vec<String>, String> {
    let mut lines = Vec::new();
    run_with_output(client_name, a, backends, hooks, |line| lines.push(line))?;
    Ok(lines)
}

/// [`run_with`] that hands each line to `output` as it comes, so command
/// results and replies stay visible even when the task fails.
pub fn run_with_output(
    client_name: &str,
    a: &Args,
    backends: Backends,
    hooks: RunHooks,
    mut output: impl FnMut(String),
) -> Result<(), String> {
    // Don't submit a task the client would abandon at once.
    if a.text.is_some() && a.seconds == 0 {
        return Err(TASK_TIMEOUT.into());
    }
    let mut cfg = ClientConfig::new(client_name);
    cfg.mode = a.mode;
    if let Some(name) = &a.private {
        // Select once. Capture still checks the bound instance on every frame.
        let display = if cfg.platform.as_deref() == Some("windows") {
            match backends.capture.displays().as_slice() {
                [] => return Err("no display".into()),
                [only] => only.id,
                displays => private_display(hooks.target, displays, &backends.capture.windows())
                    .ok_or_else(|| format!("no visible window of {name:?} on any display"))?,
            }
        } else {
            1
        };
        cfg.scope = CaptureScope::Private {
            display,
            binding: hooks.target,
            name: name.clone(),
        };
    }
    let t = WsTransport::connect(&a.brain, Duration::from_secs(5))?;
    let mut c = Client::new(cfg, t, backends);
    c.set_user_monitor(hooks.user_events);
    let created = c.start(Duration::from_secs(5))?;
    output(format!("session {} with {}", created.session, created.brain));
    c.capture_once()?;
    let outcome = match &a.text {
        None => Ok(()), // a connection check
        Some(text) => {
            c.send_text(text)?;
            let start = Instant::now();
            wait_for_task(&mut c, Duration::from_secs(a.seconds), || start.elapsed())
        }
    };
    // Exit: let go of anything the agent still holds (the Drop does it too,
    // for error paths; this one reports what was released).
    let released = c.release_input();
    for r in &c.results {
        output(format!(
            "{} ok={} {}",
            r.cmd_id,
            r.ok,
            r.error.as_deref().unwrap_or_default()
        ));
    }
    for s in &c.said {
        output(format!("say: {s}"));
    }
    if c.stopped() {
        output("stopped: Esc pressed twice".into());
    }
    if !released.is_empty() {
        output(format!("released: {}", released.join(", ")));
    }
    outcome
}

/// Answer the brain until the task ends. `Ok` when it is done or the user
/// pressed Esc twice (their own stop, reported as a line); an error when the
/// brain stopped it or `budget` ran out. Polls take the remaining budget, so a
/// huge `--seconds` never overflows an `Instant`.
fn wait_for_task<T: Transport>(
    c: &mut Client<T>,
    budget: Duration,
    mut elapsed: impl FnMut() -> Duration,
) -> Result<(), String> {
    // Allow one repaint at the 4 fps cadence of the Swift and Python clients.
    const REPAINT: Duration = Duration::from_millis(250);
    const PERIOD: Duration = Duration::from_secs(1);
    let mut response: Option<Duration> = None;
    let mut regular = PERIOD;
    let mut last_frame = Duration::ZERO;
    loop {
        let now = elapsed();
        let remaining = budget.saturating_sub(now);
        if remaining.is_zero() {
            break;
        }
        c.poll_user()?;
        if c.stopped() {
            return Ok(());
        }
        // Coalesce a burst after its latest action. Let the regular check wait
        // at most one repaint, and never capture two frames back to back.
        let due = |response: Option<Duration>| {
            response
                .unwrap_or(regular)
                .min(regular.saturating_add(REPAINT))
                .max(last_frame.saturating_add(REPAINT))
        };
        let timeout = remaining.min(due(response).saturating_sub(now));
        let event = c.pump(timeout.min(Duration::from_millis(100)))?;
        if c.stopped() {
            return Ok(()); // Esc twice while a batch ran
        }
        if let Some(BrainEvent::TaskUpdated(t)) = event {
            match t.state.as_str() {
                "done" => return Ok(()),
                "stopped" => return Err("task stopped".into()),
                _ => {}
            }
        }
        // A read can cross both the refresh interval and the task timeout.
        let now = elapsed();
        if now >= budget {
            break;
        }
        let actions = c.take_background_actions();
        if actions != 0 {
            // In a burst the first visible change can belong to the preceding
            // command. Give the last one a second frame interval to show up.
            let delay = if actions > 1 || response.is_some() {
                REPAINT * 2
            } else {
                REPAINT
            };
            response = Some(now.saturating_add(delay));
        }
        if now >= due(response) {
            c.poll_user()?;
            if c.stopped() {
                return Ok(());
            }
            c.capture_once()?;
            // A regular capture may have preceded the last action's repaint.
            response = response.filter(|at| *at > now);
            last_frame = elapsed();
            if now >= regular {
                regular = last_frame.saturating_add(PERIOD);
            }
        }
    }
    Err(TASK_TIMEOUT.into())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn s(v: &[&str]) -> Vec<String> {
        v.iter().map(|x| x.to_string()).collect()
    }

    #[test]
    fn refresh_only_while_the_task_is_pending() {
        use crate::protocol::{encode, ev};
        use crate::transport::mem_pair;
        use serde_json::json;

        let check = |states: &[&str], seconds, expected, frames| {
            let (transport, mut brain) = mem_pair();
            let (backends, h) = fakes::backends(Some(FAKE_TARGET));
            let mut cfg = ClientConfig::new("test");
            cfg.scope = CaptureScope::Private {
                display: 1,
                binding: FAKE_TARGET,
                name: "Fixture".into(),
            };
            let mut c = Client::new(cfg, transport, backends);
            let created = json!({"session": "s_1", "brain": "test"});
            brain
                .send_text(encode(ev::SESSION_CREATED, Some("s_1"), 0.0, 1, &created))
                .unwrap();
            c.start(Duration::from_secs(1)).unwrap();
            c.capture_once().unwrap();
            for (i, state) in states.iter().enumerate() {
                let task = json!({"task_id": 1, "state": state, "title": "test"});
                brain
                    .send_text(encode(ev::TASK_UPDATED, Some("s_1"), 1.0, i as u64 + 2, &task))
                    .unwrap();
            }
            // The first read reaches the one-second refresh boundary.
            let budget = Duration::from_secs(seconds);
            let mut clock = [0, 1, 1, 1].into_iter().map(Duration::from_secs);
            let outcome = wait_for_task(&mut c, budget, || clock.next().unwrap_or(budget));
            assert_eq!(outcome, expected);
            assert_eq!(*h.grabs.borrow(), frames);
            assert_eq!(h.ax_reads.borrow().len(), frames as usize);
        };
        check(&["done"], u64::MAX, Ok(()), 1);
        check(&["stopped"], 2, Err("task stopped".into()), 1);
        check(&["active"], 1, Err(TASK_TIMEOUT.into()), 1);
        check(&["active", "done"], 2, Ok(()), 2);
    }

    // A transport on the runner's clock. A read advances to the next event
    // or its timeout, so a second of idle time needs no wall-clock sleep.
    fn frame_times(mode: Mode, batches: &[(u64, &[&str])], done: u64) -> Vec<u128> {
        use crate::privacy::AxNode;
        use crate::protocol::{encode, ev};
        use crate::transport::Incoming;
        use serde_json::json;
        use std::cell::Cell;
        use std::collections::VecDeque;

        struct Script<'a> {
            now: &'a Cell<Duration>,
            events: VecDeque<(Duration, String)>,
            frames: &'a mut Vec<u128>,
        }
        impl Transport for Script<'_> {
            fn send_text(&mut self, _: String) -> Result<(), String> {
                Ok(())
            }
            fn send_binary(&mut self, _: Vec<u8>) -> Result<(), String> {
                self.frames.push(self.now.get().as_millis());
                Ok(())
            }
            fn recv(&mut self, timeout: Duration) -> Result<Option<Incoming>, String> {
                let until = self.now.get() + timeout;
                if self.events.front().is_some_and(|(at, _)| *at <= until) {
                    let (at, event) = self.events.pop_front().unwrap();
                    self.now.set(at);
                    return Ok(Some(Incoming::Text(event)));
                }
                self.now.set(until);
                Ok(None)
            }
        }

        let now = Cell::new(Duration::ZERO);
        let mut frames = Vec::new();
        let mut events = VecDeque::new();
        let mut queue = |ms, kind, data| {
            let event = encode(kind, Some("s_1"), 0.0, events.len() as u64 + 1, &data);
            events.push_back((Duration::from_millis(ms), event));
        };
        queue(0, ev::SESSION_CREATED, json!({"session":"s_1","brain":"test"}));
        for (ms, lines) in batches {
            let cmds: Vec<_> = lines
                .iter()
                .enumerate()
                .map(|(i, line)| {
                    let mut cmd = json!({"cmd_id":format!("c_{ms}_{i}"), "line":line, "frame_seq":1});
                    if *line == "press #1" {
                        cmd["element"] = json!({"table":"t1", "n":1});
                    }
                    cmd
                })
                .collect();
            queue(*ms, ev::COMMANDS, json!({"cmds":cmds}));
        }
        queue(
            done,
            ev::TASK_UPDATED,
            json!({"task_id":1, "state":"done", "title":"test"}),
        );
        let (backends, h) = fakes::backends(Some(FAKE_TARGET));
        h.tree.borrow_mut().push(AxNode {
            role: "button".into(),
            title: Some("Test".into()),
            owner: Some(FAKE_TARGET),
            rect: [30, 30, 100, 50],
            enabled: true,
            ..Default::default()
        });
        let mut cfg = ClientConfig::new("test");
        cfg.mode = mode;
        cfg.scope = CaptureScope::Private {
            display: 1,
            binding: FAKE_TARGET,
            name: "Fixture".into(),
        };
        let t = Script {
            now: &now,
            events,
            frames: &mut frames,
        };
        let mut c = Client::new(cfg, t, backends);
        c.start(Duration::from_secs(1)).unwrap();
        c.capture_once().unwrap();
        wait_for_task(&mut c, Duration::from_secs(2), || now.get()).unwrap();
        drop(c);
        frames
    }

    #[test]
    fn background_refresh_follows_the_last_action_and_keeps_the_regular_check() {
        let run = |batches: &[(u64, &[&str])]| frame_times(Mode::Background, batches, 1150);
        assert_eq!(run(&[(50, &["click 44 44", "done", "invalid"])]), [0, 300, 1000]);
        assert_eq!(run(&[(50, &["press #1"])]), [0, 300, 1000]);
        assert_eq!(run(&[(0, &["press tab"]), (50, &["press #1"])]), [0, 550, 1000]);
        assert_eq!(run(&[(50, &["press #1", "press tab"])]), [0, 550, 1000]);
        assert_eq!(run(&[(850, &["press tab"])]), [0, 1100]);
        // A sustained burst cannot starve the regular check. Its last post
        // still gets a chance to repaint if that check fires a millisecond later.
        let burst: &[(u64, &[&str])] = &[(990, &["press x"]), (1190, &["press y"]), (1249, &["press z"])];
        assert_eq!(frame_times(Mode::Background, burst, 1800), [0, 1250, 1749]);
    }

    #[test]
    fn no_extra_frame_for_finished_refused_or_simulated_actions() {
        let click = &[(0, &["click 44 44"][..])];
        assert_eq!(frame_times(Mode::Background, click, 250), [0]);
        for mode in [Mode::DryRun, Mode::Guide] {
            assert_eq!(frame_times(mode, click, 1100), [0, 1000]);
        }
        let lines = &[
            "invalid",
            "click -1 -1",
            "move 5 5",
            "scroll 5 5 0 0",
            "release all",
            "wait 5",
            "done",
        ];
        assert_eq!(frame_times(Mode::Background, &[(0, lines)], 1100), [0, 1000]);
    }

    #[test]
    fn dry_run_is_the_default_and_drive_is_refused() {
        let a = parse_args(&s(&["--fake", "--text", "hi"])).unwrap();
        assert_eq!(
            (a.mode, a.fake, a.brain.as_str()),
            (Mode::DryRun, true, DEFAULT_BRAIN_URL)
        );
        assert!(parse_args(&s(&["--text", "  "])).is_err());
        assert!(parse_args(&s(&["--mode", "drive"])).is_err());
        assert!(parse_args(&s(&["--mode"])).is_err());
        assert!(parse_args(&s(&["--bogus"])).is_err());
        assert_eq!(
            parse_args(&s(&["--mode", "background", "--private", "FixtureApp"]))
                .unwrap()
                .private
                .as_deref(),
            Some("FixtureApp")
        );
    }
}
