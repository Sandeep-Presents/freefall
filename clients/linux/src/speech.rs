//! Spoken `say` replies on Linux through the system speech service.
//!
//! `speech-dispatcher` is preferred when `spd-say` is installed and the
//! daemon socket is reachable; `espeak-ng` is the fallback. With neither
//! available the factory returns `None` and replies print only. Lines queue
//! in order and one line this client owns speaks at a time.
//!
//! For speech-dispatcher we keep one SSIP connection and speak through it,
//! so `stop` can send `CANCEL self` on that connection: it cancels only our
//! own utterance and queue, never every application's speech (unlike
//! `spd-say --stop`/`--cancel`). Killing a `spd-say` child is not enough,
//! because the daemon keeps speaking a message after its client exits.
//! For `espeak-ng` we own the child process itself and kill that child.
//! Spoken text is never passed through a shell or turned into an option.

use std::cell::RefCell;
use std::collections::VecDeque;
use std::ffi::OsStr;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};

use freefall_client_core::backend::Speech;

/// Minimal SSIP client for speech-dispatcher. It is compiled on every target
/// (TCP is always available); Unix sockets are used on Unix.
mod speechd {
    use std::env;
    use std::io::{self, Read, Write};
    use std::net::TcpStream;
    #[cfg(unix)]
    use std::os::unix::net::UnixStream;
    #[cfg(unix)]
    use std::path::PathBuf;
    use std::time::Duration;

    const COMMAND_TIMEOUT: Duration = Duration::from_secs(2);
    const POLL_TIMEOUT: Duration = Duration::from_millis(1);

    enum Stream {
        #[cfg(unix)]
        Unix(UnixStream),
        Tcp(TcpStream),
    }

    impl Stream {
        fn set_read_timeout(&self, timeout: Option<Duration>) -> io::Result<()> {
            match self {
                #[cfg(unix)]
                Stream::Unix(stream) => stream.set_read_timeout(timeout),
                Stream::Tcp(stream) => stream.set_read_timeout(timeout),
            }
        }

        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            match self {
                #[cfg(unix)]
                Stream::Unix(stream) => stream.read(buf),
                Stream::Tcp(stream) => stream.read(buf),
            }
        }

        fn write_all(&mut self, buf: &[u8]) -> io::Result<()> {
            match self {
                #[cfg(unix)]
                Stream::Unix(stream) => stream.write_all(buf),
                Stream::Tcp(stream) => stream.write_all(buf),
            }
        }
    }

    /// Where speech-dispatcher listens (SPEECHD_ADDRESS or the user's
    /// runtime socket, matching libspeechd).
    #[derive(Debug, Clone)]
    pub enum Address {
        #[cfg(unix)]
        Unix(PathBuf),
        Tcp(String, u16),
    }

    impl Address {
        pub fn from_env() -> Self {
            env::var("SPEECHD_ADDRESS")
                .ok()
                .and_then(|value| Self::parse(&value))
                .unwrap_or_else(Self::default_address)
        }

        pub fn parse(value: &str) -> Option<Self> {
            let value = value.trim();
            if value.is_empty() {
                return Some(Self::default_address());
            }
            #[cfg(unix)]
            if value == "unix_socket" {
                return Some(Self::default_address());
            }
            #[cfg(unix)]
            if let Some(path) = value.strip_prefix("unix_socket:") {
                let path = path.trim();
                return Some(if path.is_empty() {
                    Self::default_address()
                } else {
                    Address::Unix(PathBuf::from(path))
                });
            }
            if value == "inet_socket" {
                return Some(Address::Tcp("localhost".into(), 6560));
            }
            if let Some(rest) = value.strip_prefix("inet_socket:") {
                let (host, port) = match rest.rsplit_once(':') {
                    Some((host, port)) if !host.is_empty() => match port.parse::<u16>() {
                        Ok(port) => (host.to_string(), port),
                        Err(_) => (rest.to_string(), 6560),
                    },
                    _ => (rest.to_string(), 6560),
                };
                let host = if host.is_empty() { "localhost".into() } else { host };
                return Some(Address::Tcp(host, port));
            }
            None
        }

        fn default_address() -> Self {
            #[cfg(unix)]
            {
                let base = env::var_os("XDG_RUNTIME_DIR")
                    .map(PathBuf::from)
                    .or_else(|| env::var_os("HOME").map(|home| PathBuf::from(home).join(".cache")))
                    .unwrap_or_else(|| PathBuf::from("/tmp"));
                Address::Unix(base.join("speech-dispatcher/speechd.sock"))
            }
            #[cfg(not(unix))]
            {
                Address::Tcp("localhost".into(), 6560)
            }
        }

        fn connect(&self) -> io::Result<Stream> {
            match self {
                #[cfg(unix)]
                Address::Unix(path) => UnixStream::connect(path).map(Stream::Unix),
                Address::Tcp(host, port) => TcpStream::connect((host.as_str(), *port)).map(Stream::Tcp),
            }
        }
    }

    struct Message {
        lines: Vec<String>,
        code: u16,
    }

    impl Message {
        fn id(&self) -> Option<u32> {
            self.lines.first()?.get(4..)?.trim().parse().ok()
        }

        fn summary(&self) -> String {
            self.lines.last().cloned().unwrap_or_default()
        }
    }

    struct Conn {
        stream: Stream,
        buffer: Vec<u8>,
    }

    impl Conn {
        fn new(stream: Stream) -> Self {
            let _ = stream.set_read_timeout(Some(COMMAND_TIMEOUT));
            Conn {
                stream,
                buffer: Vec::new(),
            }
        }

        fn write_line(&mut self, line: &str) -> Result<(), String> {
            let mut data = Vec::with_capacity(line.len() + 2);
            data.extend_from_slice(line.as_bytes());
            data.extend_from_slice(b"\r\n");
            self.write_raw(&data)
        }

        fn write_raw(&mut self, data: &[u8]) -> Result<(), String> {
            self.stream
                .write_all(data)
                .map_err(|err| format!("speech-dispatcher: {err}"))
        }

        fn take_message(&mut self) -> Result<Option<Message>, String> {
            let mut offset = 0;
            let mut lines = Vec::new();
            loop {
                let Some(relative) = self.buffer[offset..].iter().position(|&byte| byte == b'\n') else {
                    return Ok(None);
                };
                let end = offset + relative;
                let line = String::from_utf8_lossy(&self.buffer[offset..end])
                    .trim_end_matches('\r')
                    .to_string();
                let Some(code) = line.get(..3).and_then(|code| code.parse::<u16>().ok()) else {
                    offset = end + 1;
                    continue;
                };
                let final_line = line.as_bytes().get(3) != Some(&b'-');
                lines.push(line);
                offset = end + 1;
                if final_line {
                    self.buffer.drain(..offset);
                    return Ok(Some(Message { lines, code }));
                }
            }
        }

        fn read_more(&mut self, timeout: Duration) -> Result<bool, String> {
            self.stream
                .set_read_timeout(Some(timeout))
                .map_err(|err| format!("speech-dispatcher: {err}"))?;
            let mut buf = [0u8; 4096];
            match self.stream.read(&mut buf) {
                Ok(0) => Err("speech-dispatcher closed the connection".into()),
                Ok(n) => {
                    self.buffer.extend_from_slice(&buf[..n]);
                    Ok(true)
                }
                Err(err)
                    if matches!(
                        err.kind(),
                        io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut | io::ErrorKind::Interrupted
                    ) =>
                {
                    Ok(false)
                }
                Err(err) => Err(format!("speech-dispatcher: {err}")),
            }
        }

        fn read_message(&mut self, timeout: Duration) -> Result<Message, String> {
            loop {
                if let Some(message) = self.take_message()? {
                    return Ok(message);
                }
                if !self.read_more(timeout)? {
                    return Err("speech-dispatcher: timed out".into());
                }
            }
        }

        fn poll_messages(&mut self) -> Result<Vec<Message>, String> {
            let mut messages = Vec::new();
            loop {
                while let Some(message) = self.take_message()? {
                    messages.push(message);
                }
                if !self.read_more(POLL_TIMEOUT)? {
                    return Ok(messages);
                }
            }
        }

        fn request(&mut self, command: &str) -> Result<(Message, Vec<Message>), String> {
            self.write_line(command)?;
            self.response()
        }

        fn response(&mut self) -> Result<(Message, Vec<Message>), String> {
            let mut events = Vec::new();
            loop {
                let message = self.read_message(COMMAND_TIMEOUT)?;
                if is_event(message.code) {
                    events.push(message);
                } else {
                    return Ok((message, events));
                }
            }
        }
    }

    fn is_event(code: u16) -> bool {
        (700..800).contains(&code)
    }

    fn expect_ok(message: Message) -> Result<Message, String> {
        if (200..300).contains(&message.code) {
            Ok(message)
        } else {
            Err(format!("speech-dispatcher: {}", message.summary()))
        }
    }

    /// Dot-stuff the message body and terminate it for SSIP's SPEAK command.
    pub(super) fn encode_text(text: &str) -> String {
        let mut data = String::new();
        for raw_line in text.split('\n') {
            let line = raw_line.strip_suffix('\r').unwrap_or(raw_line);
            if line.starts_with('.') {
                data.push('.');
            }
            data.push_str(line);
            data.push_str("\r\n");
        }
        data.push_str(".\r\n");
        data
    }

    pub struct Client {
        conn: Conn,
        current: Option<u32>,
    }

    impl Client {
        pub fn connect(address: &Address) -> Result<Self, String> {
            let stream = address.connect().map_err(|err| format!("speech-dispatcher: {err}"))?;
            let mut client = Client {
                conn: Conn::new(stream),
                current: None,
            };
            client.command_ok("SET SELF CLIENT_NAME freefall:freefall:main")?;
            client.command_ok("SET SELF NOTIFICATION END on")?;
            client.command_ok("SET SELF NOTIFICATION CANCEL on")?;
            Ok(client)
        }

        fn command_ok(&mut self, command: &str) -> Result<Message, String> {
            let (reply, events) = self.conn.request(command)?;
            self.observe(events);
            expect_ok(reply)
        }

        fn observe(&mut self, events: Vec<Message>) {
            for event in events {
                if matches!(event.code, 702 | 703) && event.id() == self.current {
                    self.current = None;
                }
            }
        }

        pub fn speak(&mut self, text: &str) -> Result<(), String> {
            let (reply, events) = self.conn.request("SPEAK")?;
            self.observe(events);
            let reply = expect_ok(reply)?;
            if reply.code != 230 {
                return Err(format!("speech-dispatcher: {}", reply.summary()));
            }
            self.conn.write_raw(encode_text(text).as_bytes())?;
            let (reply, events) = self.conn.response()?;
            self.observe(events);
            let reply = expect_ok(reply)?;
            let id = reply
                .id()
                .ok_or_else(|| format!("speech-dispatcher: missing message id in {}", reply.summary()))?;
            self.current = Some(id);
            Ok(())
        }

        pub fn refresh(&mut self) -> Result<(), String> {
            let messages = self.conn.poll_messages()?;
            self.observe(messages);
            Ok(())
        }

        pub fn cancel(&mut self) -> Result<(), String> {
            let (reply, events) = self.conn.request("CANCEL self")?;
            self.observe(events);
            self.current = None;
            expect_ok(reply).map(|_| ())
        }

        pub fn quit(&mut self) {
            let _ = self.conn.write_line("QUIT");
        }

        pub fn speaking(&self) -> bool {
            self.current.is_some()
        }
    }
}

/// Which system speech command speaks, in preference order.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Engine {
    SpdSay,
    EspeakNg,
}

impl Engine {
    fn program(self) -> &'static str {
        match self {
            Engine::SpdSay => "spd-say",
            Engine::EspeakNg => "espeak-ng",
        }
    }
}

fn espeak_args(text: &str) -> [&str; 2] {
    ["--", text]
}

fn find_in_path(name: &str, path: &OsStr) -> Option<PathBuf> {
    std::env::split_paths(path)
        .map(|dir| dir.join(name))
        .find(|candidate| is_executable(candidate))
}

#[cfg(unix)]
fn is_executable(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    std::fs::metadata(path).is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
}

#[cfg(not(unix))]
fn is_executable(path: &Path) -> bool {
    path.is_file()
}

/// The system voice for this machine. State sits in a `RefCell` because
/// `Speech::speaking(&self)` also advances a finished line to the next queued
/// one while the runner drains playback after the task ended.
pub struct SystemSpeech {
    engine: Engine,
    program: PathBuf,
    address: speechd::Address,
    state: RefCell<Playback>,
}

#[derive(Default)]
struct Playback {
    child: Option<Child>,
    spd: Option<speechd::Client>,
    queue: VecDeque<String>,
}

impl SystemSpeech {
    /// The factory the runner calls only when this run should speak.
    pub fn system() -> Option<Box<dyn Speech>> {
        Self::detect_with(
            std::env::var_os("PATH").as_deref().unwrap_or_default(),
            speechd::Address::from_env(),
        )
        .map(|speech| Box::new(speech) as Box<dyn Speech>)
    }

    /// Detect from a given `PATH` value (tests point it at stubs).
    pub fn detect_in(path: &OsStr) -> Option<Self> {
        Self::detect_with(path, speechd::Address::from_env())
    }

    fn detect_with(path: &OsStr, address: speechd::Address) -> Option<Self> {
        if find_in_path(Engine::SpdSay.program(), path).is_some()
            && let Ok(client) = speechd::Client::connect(&address)
        {
            return Some(SystemSpeech {
                engine: Engine::SpdSay,
                program: PathBuf::new(),
                address,
                state: RefCell::new(Playback {
                    spd: Some(client),
                    ..Playback::default()
                }),
            });
        }
        find_in_path(Engine::EspeakNg.program(), path).map(|program| SystemSpeech {
            engine: Engine::EspeakNg,
            program,
            address,
            state: RefCell::new(Playback::default()),
        })
    }

    pub fn engine(&self) -> Engine {
        self.engine
    }

    /// Reap a finished line and start the next queued one. A line whose engine
    /// cannot start is dropped and the queue moves on; an error surfaces only
    /// when nothing ended up playing or queued.
    fn advance(&self) -> Result<(), String> {
        let mut state = self.state.borrow_mut();
        match self.engine {
            Engine::EspeakNg => self.advance_espeak(&mut state),
            Engine::SpdSay => self.advance_spd(&mut state),
        }
    }

    fn advance_espeak(&self, state: &mut Playback) -> Result<(), String> {
        if let Some(child) = &mut state.child
            && child.try_wait().is_ok_and(|status| status.is_some())
        {
            state.child = None;
        }
        let mut first_error = None;
        while state.child.is_none() {
            let Some(text) = state.queue.pop_front() else {
                break;
            };
            match Command::new(&self.program)
                .args(espeak_args(&text))
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .spawn()
            {
                Ok(child) => state.child = Some(child),
                Err(err) => {
                    first_error.get_or_insert_with(|| format!("{}: {err}", self.program.display()));
                }
            }
        }
        match first_error {
            Some(err) if state.child.is_none() && state.queue.is_empty() => Err(err),
            _ => Ok(()),
        }
    }

    fn advance_spd(&self, state: &mut Playback) -> Result<(), String> {
        if let Some(client) = &mut state.spd
            && client.refresh().is_err()
        {
            // A dead connection can no longer cancel; drop it so the next
            // queued line can reconnect.
            state.spd = None;
        }
        let mut first_error = None;
        loop {
            if state.spd.as_ref().is_some_and(speechd::Client::speaking) {
                break;
            }
            let Some(text) = state.queue.pop_front() else {
                break;
            };
            if state.spd.is_none() {
                match speechd::Client::connect(&self.address) {
                    Ok(client) => state.spd = Some(client),
                    Err(err) => {
                        first_error.get_or_insert(err);
                        continue;
                    }
                }
            }
            let client = state.spd.as_mut().expect("speech-dispatcher client connected");
            if let Err(err) = client.speak(&text) {
                // Best effort: if the connection still works, cancel anything
                // the failed exchange may have queued before dropping it.
                let _ = client.cancel();
                state.spd = None;
                first_error.get_or_insert(err);
            }
        }
        match first_error {
            Some(err) if !state.spd.as_ref().is_some_and(speechd::Client::speaking) && state.queue.is_empty() => {
                Err(err)
            }
            _ => Ok(()),
        }
    }
}

impl Speech for SystemSpeech {
    fn speak(&mut self, text: &str) -> Result<(), String> {
        if text.trim().is_empty() {
            return Ok(());
        }
        self.state.borrow_mut().queue.push_back(text.to_string());
        self.advance()
    }

    fn stop(&mut self) {
        let mut state = self.state.borrow_mut();
        state.queue.clear();
        if let Some(mut child) = state.child.take() {
            // Our child only; killing it stops espeak-ng immediately.
            let _ = child.kill();
            let _ = child.wait();
        }
        if let Some(client) = &mut state.spd
            && client.speaking()
        {
            // Cancel only the message from this SSIP connection, never `all`.
            let _ = client.cancel();
        }
    }

    fn speaking(&self) -> bool {
        let _ = self.advance();
        let state = self.state.borrow();
        state.child.is_some() || state.spd.as_ref().is_some_and(speechd::Client::speaking) || !state.queue.is_empty()
    }
}

impl Drop for SystemSpeech {
    fn drop(&mut self) {
        self.stop();
        if let Some(client) = &mut self.state.borrow_mut().spd {
            client.quit();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[cfg(unix)]
    use std::sync::atomic::{AtomicBool, Ordering};
    #[cfg(unix)]
    use std::sync::{Arc, Mutex};
    #[cfg(unix)]
    use std::time::Duration;

    #[test]
    fn espeak_argv_never_lets_text_become_an_option() {
        assert_eq!(espeak_args("--help"), ["--", "--help"]);
        assert_eq!(espeak_args("-rf / is not an option"), ["--", "-rf / is not an option"]);
    }

    #[test]
    fn ssip_text_is_dot_stuffed_and_never_an_option() {
        assert_eq!(
            speechd::encode_text("-leading dash reply"),
            "-leading dash reply\r\n.\r\n"
        );
        assert_eq!(
            speechd::encode_text("line one\n.leading dot\r\nline three"),
            "line one\r\n..leading dot\r\nline three\r\n.\r\n"
        );
    }

    #[test]
    fn speechd_address_parsing() {
        #[cfg(unix)]
        assert!(matches!(
            speechd::Address::parse("unix_socket:/tmp/private.sock"),
            Some(speechd::Address::Unix(path)) if path == Path::new("/tmp/private.sock")
        ));
        assert!(matches!(
            speechd::Address::parse("inet_socket:127.0.0.1:6561"),
            Some(speechd::Address::Tcp(host, 6561)) if host == "127.0.0.1"
        ));
        assert!(matches!(
            speechd::Address::parse("inet_socket"),
            Some(speechd::Address::Tcp(host, 6560)) if host == "localhost"
        ));
    }

    #[test]
    fn no_backend_means_no_voice_to_attach() {
        assert!(SystemSpeech::detect_in(OsStr::new("")).is_none());
        assert!(SystemSpeech::detect_in(OsStr::new("/definitely/not/a/path")).is_none());
    }

    #[cfg(unix)]
    fn stub(dir: &Path, name: &str, sleep: bool) -> PathBuf {
        use std::os::unix::fs::PermissionsExt;
        let log = dir.join(format!("{name}.log"));
        let script = dir.join(name);
        std::fs::write(
            &script,
            format!(
                "#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{}'\n{}\n",
                log.display(),
                if sleep { "exec sleep 30" } else { "exit 0" }
            ),
        )
        .unwrap();
        std::fs::set_permissions(&script, std::fs::Permissions::from_mode(0o755)).unwrap();
        log
    }

    #[cfg(unix)]
    fn wait_for_log(log: &Path, lines: usize) -> String {
        for _ in 0..200 {
            if let Ok(text) = std::fs::read_to_string(log)
                && text.lines().count() >= lines
            {
                return text;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        panic!("stub log {log:?} never reached {lines} lines");
    }

    #[cfg(unix)]
    struct FakeSpd {
        dir: PathBuf,
        socket: PathBuf,
        log: Arc<Mutex<Vec<String>>>,
        stop: Arc<AtomicBool>,
        thread: Option<std::thread::JoinHandle<()>>,
    }

    #[cfg(unix)]
    impl FakeSpd {
        fn start(name: &str, auto_end: bool) -> Self {
            use std::io::{BufRead, BufReader, Write};
            use std::os::unix::net::UnixListener;

            let dir = std::env::temp_dir().join(format!("freefall-speech-{name}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(&dir).unwrap();
            let socket = dir.join("speechd.sock");
            let listener = UnixListener::bind(&socket).unwrap();
            listener.set_nonblocking(true).unwrap();
            let log: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
            let stop = Arc::new(AtomicBool::new(false));
            let thread_log = Arc::clone(&log);
            let thread_stop = Arc::clone(&stop);
            let thread = std::thread::spawn(move || {
                let (stream, _) = loop {
                    if thread_stop.load(Ordering::SeqCst) {
                        return;
                    }
                    match listener.accept() {
                        Ok(pair) => break pair,
                        Err(err) if err.kind() == std::io::ErrorKind::WouldBlock => {
                            std::thread::sleep(Duration::from_millis(5));
                        }
                        Err(_) => return,
                    }
                };
                stream.set_read_timeout(Some(Duration::from_millis(50))).unwrap();
                let mut writer = stream.try_clone().unwrap();
                let mut reader = BufReader::new(stream);
                let mut line = String::new();
                let mut in_body = false;
                let mut body = Vec::new();
                let mut next_id = 0u32;
                let send = |writer: &mut std::os::unix::net::UnixStream, text: &str| {
                    let _ = writer.write_all(text.as_bytes());
                    let _ = writer.flush();
                };
                loop {
                    if thread_stop.load(Ordering::SeqCst) {
                        break;
                    }
                    line.clear();
                    match reader.read_line(&mut line) {
                        Ok(0) => break,
                        Ok(_) => {
                            let trimmed = line.trim_end_matches(['\r', '\n']).to_string();
                            if in_body {
                                if trimmed == "." {
                                    in_body = false;
                                    next_id += 1;
                                    thread_log.lock().unwrap().push(format!("SPEAK {}", body.join("\\n")));
                                    body.clear();
                                    send(&mut writer, &format!("225-{next_id}\r\n225 OK MESSAGE QUEUED\r\n"));
                                    if auto_end {
                                        send(&mut writer, &format!("702-{next_id}\r\n702-1\r\n702 END\r\n"));
                                    }
                                } else {
                                    let unstuffed = trimmed.strip_prefix('.').unwrap_or(&trimmed);
                                    body.push(unstuffed.to_string());
                                }
                                continue;
                            }
                            thread_log.lock().unwrap().push(trimmed.clone());
                            match trimmed.as_str() {
                                "SPEAK" => {
                                    in_body = true;
                                    send(&mut writer, "230 OK RECEIVING DATA\r\n");
                                }
                                "CANCEL self" => send(&mut writer, "213 OK CANCELED\r\n"),
                                "QUIT" => {
                                    send(&mut writer, "231 HAPPY HACKING\r\n");
                                    break;
                                }
                                command if command.starts_with("SET SELF CLIENT_NAME ") => {
                                    send(&mut writer, "208 OK CLIENT NAME SET\r\n");
                                }
                                command if command.starts_with("SET SELF NOTIFICATION ") => {
                                    send(&mut writer, "220 OK NOTIFICATION SET\r\n");
                                }
                                _ => send(&mut writer, "200 OK\r\n"),
                            }
                        }
                        Err(err)
                            if matches!(
                                err.kind(),
                                std::io::ErrorKind::WouldBlock
                                    | std::io::ErrorKind::TimedOut
                                    | std::io::ErrorKind::Interrupted
                            ) => {}
                        Err(_) => break,
                    }
                }
            });
            FakeSpd {
                dir,
                socket,
                log,
                stop,
                thread: Some(thread),
            }
        }

        fn address(&self) -> speechd::Address {
            speechd::Address::Unix(self.socket.clone())
        }

        fn log(&self) -> Vec<String> {
            self.log.lock().unwrap().clone()
        }

        fn wait_for(&self, text: &str) -> Vec<String> {
            for _ in 0..500 {
                let log = self.log();
                if log.iter().any(|line| line == text) {
                    return log;
                }
                std::thread::sleep(Duration::from_millis(10));
            }
            panic!("fake speech-dispatcher never saw {text:?}: {:?}", self.log());
        }
    }

    #[cfg(unix)]
    impl Drop for FakeSpd {
        fn drop(&mut self) {
            self.stop.store(true, Ordering::SeqCst);
            if let Some(thread) = self.thread.take() {
                let _ = thread.join();
            }
            let _ = std::fs::remove_dir_all(&self.dir);
        }
    }

    #[cfg(unix)]
    #[test]
    fn spd_stop_cancels_only_our_connection_and_discards_queue() {
        let fake = FakeSpd::start("stop", false);
        let bin = fake.dir.join("bin");
        std::fs::create_dir_all(&bin).unwrap();
        stub(&bin, "spd-say", true);
        let espeak_log = stub(&bin, "espeak-ng", true);

        let mut speech = SystemSpeech::detect_with(bin.as_os_str(), fake.address()).unwrap();
        assert_eq!(speech.engine(), Engine::SpdSay);
        assert!(!speech.speaking());

        speech.speak("-leading dash reply").unwrap();
        fake.wait_for("SPEAK -leading dash reply");
        assert!(speech.speaking());
        assert!(
            fake.log()
                .contains(&"SET SELF CLIENT_NAME freefall:freefall:main".to_string())
        );

        speech.speak("second reply").unwrap();
        std::thread::sleep(Duration::from_millis(50));
        assert_eq!(
            fake.log().iter().filter(|line| line.starts_with("SPEAK ")).count(),
            1,
            "the queued line waits for the first to finish"
        );

        speech.stop();
        fake.wait_for("CANCEL self");
        assert!(!speech.speaking());
        speech.stop();
        std::thread::sleep(Duration::from_millis(50));
        let log = fake.log();
        assert_eq!(
            log.iter().filter(|line| line.starts_with("SPEAK ")).count(),
            1,
            "the queued line never started"
        );
        assert!(
            !log.iter()
                .any(|line| line.contains("CANCEL all") || line.contains("STOP all")),
            "stop must never cancel other applications' speech: {log:?}"
        );
        assert!(!espeak_log.exists(), "espeak-ng is only the fallback");

        speech.speak("   ").unwrap();
        assert!(!speech.speaking());
    }

    #[cfg(unix)]
    #[test]
    fn spd_lines_queue_in_order_and_drain_on_end_events() {
        let fake = FakeSpd::start("drain", true);
        let bin = fake.dir.join("bin");
        std::fs::create_dir_all(&bin).unwrap();
        stub(&bin, "spd-say", false);

        let mut speech = SystemSpeech::detect_with(bin.as_os_str(), fake.address()).unwrap();
        speech.speak("first line").unwrap();
        speech.speak("second line").unwrap();
        for _ in 0..200 {
            if !speech.speaking() {
                break;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        assert!(!speech.speaking());
        let speaks: Vec<String> = fake
            .log()
            .into_iter()
            .filter(|line| line.starts_with("SPEAK "))
            .collect();
        assert_eq!(speaks, ["SPEAK first line", "SPEAK second line"]);
    }

    #[cfg(unix)]
    #[test]
    fn espeak_is_the_fallback_and_stop_kills_its_child() {
        let dir = std::env::temp_dir().join(format!("freefall-speech-fallback-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        stub(&dir, "spd-say", true);
        let espeak_log = stub(&dir, "espeak-ng", true);
        let no_socket = speechd::Address::Unix(dir.join("missing.sock"));

        let mut fallback = SystemSpeech::detect_with(dir.as_os_str(), no_socket).unwrap();
        assert_eq!(fallback.engine(), Engine::EspeakNg);
        fallback.speak("fallback reply").unwrap();
        assert_eq!(wait_for_log(&espeak_log, 1), "-- fallback reply\n");
        assert!(fallback.speaking());
        fallback.stop();
        assert!(!fallback.speaking());

        let _ = std::fs::remove_dir_all(&dir);
    }
}
