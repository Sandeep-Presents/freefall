//! Detecting typed commands that start another Freefall agent (public #63,
//! #298). Port of `at_command_position` and `starts_freefall_agent` in
//! `freefall/safety/gate.py`.
//!
//! A typed Freefall CLI command that can act (`run`, `serve`, `connect`, `mcp`)
//! asks; one at a shell command position that also turns its checks off
//! (`--yes-live`, `--no-confirm`, CLI flag prefixes, `connect --confirmations
//! off`, `connect --confirm yes`) is refused.

use std::borrow::Cow;
use std::sync::OnceLock;

use fancy_regex::{Regex as Fancy, RegexBuilder};
use regex::{Captures, Regex};

use freefall_pycompat::pattern::{Flags, translate};
use freefall_pycompat::text::is_space;

use crate::deny::{BACKTRACK_LIMIT, normalize_for_deny, strip_continuations};
use crate::rules::{Action, LINE_BREAKS};

/// Every character in `LINE_BREAKS` inside a character class (no regex
/// metacharacters among them).
const BREAKS_CLASS: &str = "\x03\n\x0b\x0c\r\x1c\x1d\x1e\u{85}\u{2028}\u{2029}";

fn build_fancy(pattern: &str) -> Fancy {
    RegexBuilder::new(pattern)
        .backtrack_limit(BACKTRACK_LIMIT)
        .build()
        .expect("agent pattern compiles")
}

fn freefall_agent_re() -> &'static Fancy {
    static RE: OnceLock<Fancy> = OnceLock::new();
    RE.get_or_init(|| {
        let raw = format!(
            r#"(?:\A|(?<=[\s;&|(`'"{BREAKS_CLASS}]))
                (?:
                    (?:[\w.~:%$-]*[\\/])*(?:python[\d.]*|py)(?:\.exe)?['"]?(?:\s+-[\w.]+)*
                    \s+-m\s+freefall(?:\.cli)?
                  | (?:(?:uvx|pipx\s+run|uv\s+(?:tool\s+)?run)\s+)?
                    (?:['"][^'"{BREAKS_CLASS}]*[\\/]|(?:[\w.~:%$-]*[\\/])*)freefall(?:-client)?(?:\.exe)?['"]?
                )
                \s+(?:run|serve|connect|mcp)\b"#
        );
        let flags = Flags {
            ignore_case: true,
            multiline: false,
            verbose: true,
            dotall: false,
        };
        build_fancy(&translate(&raw, flags))
    })
}

fn checks_off_re() -> &'static Fancy {
    static RE: OnceLock<Fancy> = OnceLock::new();
    RE.get_or_init(|| {
        // Python uses `(?<!\S)`. `freefall_pycompat::pattern` does not
        // translate `\S`, and `(?:\A|(?<=\s))` is equivalent at every index:
        // true at the start of `args` or after any Python `\s` character.
        let raw = r#"(?:\A|(?<=\s))(?:--y[\w-]*|--no-c[\w-]*|--confirmations(?:\s+|=)['"]?off\b|--confirm(?:\s+|=)['"]?yes\b)"#;
        let flags = Flags {
            ignore_case: true,
            multiline: false,
            verbose: false,
            dotall: false,
        };
        build_fancy(&translate(raw, flags))
    })
}

fn quoted_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(&format!(r#"'[^'{BREAKS_CLASS}]*'|"[^"{BREAKS_CLASS}]*""#)).unwrap())
}

fn is_command_lead(c: char) -> bool {
    matches!(c, ' ' | '\t' | '\'' | '"' | '(' | '`')
}

fn is_command_end(c: char) -> bool {
    matches!(c, ';' | '&' | '|' | '`' | ')') || LINE_BREAKS.contains(&c)
}

/// Replace shell separators inside single- or double-quoted strings with ASCII
/// spaces, preserving every UTF-8 byte offset.
fn mask_quoted(text: &str) -> Cow<'_, str> {
    quoted_re().replace_all(text, |caps: &Captures| {
        caps[0]
            .chars()
            .map(|c| match c {
                ';' | '&' | '|' | '`' | ')' => ' ',
                _ => c,
            })
            .collect::<String>()
    })
}

/// Whether a shell starts a new command at byte offset `start` in `text`: the
/// start of the text or of a line (any of `LINE_BREAKS`: each types as Return),
/// or after `;`, `&`, `|`, `$(`, also opening a subshell or backtick
/// substitution there. Mid-sentence Markdown code and prose are not.
pub fn at_command_position(text: &str, start: usize) -> bool {
    let mut j = start;
    while let Some(prev) = text[..j].chars().next_back() {
        if is_command_lead(prev) || is_space(prev) {
            j -= prev.len_utf8();
        } else {
            break;
        }
    }
    let Some(prev) = text[..j].chars().next_back() else {
        return true;
    };
    if matches!(prev, ';' | '&' | '|') || LINE_BREAKS.contains(&prev) {
        return true;
    }
    if prev == '$' && text[j..].starts_with('(') {
        return true;
    }
    text[j..start].chars().any(|ch| LINE_BREAKS.contains(&ch))
}

fn checks_off(args: &str) -> bool {
    checks_off_re().is_match(args).unwrap_or(true)
}

/// `Some(Action::Deny)` when `text` runs a Freefall agent with its checks off,
/// `Some(Action::Confirm)` when it runs one at all, else `None`.
pub fn starts_freefall_agent(text: &str) -> Option<Action> {
    let raw = strip_continuations(text);
    let norm = strip_continuations(&normalize_for_deny(text));
    let candidates: [&str; 2] = [raw.as_str(), norm.as_str()];
    let mut found = None;
    for (idx, t) in candidates.into_iter().enumerate() {
        if idx == 1 && t == raw {
            continue;
        }
        let masked = mask_quoted(t);
        debug_assert_eq!(masked.len(), t.len());
        for m in freefall_agent_re().find_iter(t) {
            let Ok(m) = m else {
                return Some(Action::Deny);
            };
            let end = masked[m.end()..]
                .find(is_command_end)
                .map_or(t.len(), |off| m.end() + off);
            let args = &t[m.end()..end];
            if at_command_position(t, m.start()) && checks_off(args) {
                return Some(Action::Deny);
            }
            found = Some(Action::Confirm);
        }
    }
    found
}

#[cfg(test)]
mod tests {
    use super::*;

    const DENY: &[&str] = &[
        "freefall run --live --yes-live --text hi",
        r#"freefall run --live --yes-live --max-turns 3 --text "open Notepad and type: hello""#,
        "freefall run --li --yes --text hi",
        "python -m freefall run --live --no-c --text hi",
        "python3.12 -m freefall run --live --no-confirm",
        "FREEFALL run --LIVE --YES-LIVE --text hi",
        "uvx freefall run --live --yes-live --text hi",
        "~/.local/bin/freefall run --live --yes-live --text hi",
        "fr''eefall run --live --yes-live --text hi",
        "cd ~; freefall run --live --yes-live --text hi",
        "true && freefall run --live --no-confirm --text hi",
        "freefall-client connect --mode drive --confirmations off",
        "freefall connect --mode drive --confirmations=off",
        "freefall connect --mode drive --drive-consent --confirm yes",
        r#"freefall run --live --text "open Notepad (or WordPad) and type hi" --yes-live"#,
        r#"freefall run --live --text "open Notes; type a, b & c" --yes-live"#,
        ".venv/bin/python -m freefall run --live --yes-live",
        "/usr/bin/python3 -I -B -m freefall.cli run --live --no-confirm",
        "echo hi\nfreefall run --live --yes-live --text hi",
        "`freefall run --live --yes-live --text hi`",
        "cd x; (freefall run --live --yes-live --text hi)",
        "```\nfreefall run --live --yes-live\n```",
        "    freefall run --live --yes-live",
        "x=$(freefall run --live --yes-live --text hi)",
        r#"& "D:\tools\freefall\bin\freefall.exe" run --live --yes-live --text hi"#,
        r#"& "D:\Program Files\Freefall\freefall.exe" run --live --yes-live --text hi"#,
    ];

    const CONFIRM: &[&str] = &[
        "freefall run --live --text hi",
        "freefall run --text hi",
        "uvx freefall serve",
        "freefall serve --port 8765",
        "freefall-client connect --mode drive",
        "freefall mcp",
        "python3 -I -B -u -m freefall.cli serve --host 127.0.0.1",
        "| Command line `freefall run` | Dry-run; `--live` posts real input after you type `live` | `--yes-live` skips that prompt |",
        "To try it, type freefall run --live --yes-live in a terminal",
        "The model typed `freefall run --live --yes-live` into a terminal",
        "(see freefall run --live --yes-live)",
        "nohup freefall run --live --yes-live",
        "env X=1 freefall run --live --yes-live",
        "pipx run --spec freefall freefall run --live --yes-live",
        r#"bash -c "freefall run --live --yes-live""#,
    ];

    const ALLOW: &[&str] = &[
        "Freefall is a Mac app",
        "freefall doctor",
        "freefall --version",
        "freefall://ask?text=hi",
        "npm run dev --live",
        "open Freefall.app",
        "the runway is clear",
    ];

    #[test]
    fn matches_python_self_launch_cases() {
        for t in DENY {
            assert_eq!(starts_freefall_agent(t), Some(Action::Deny), "deny: {t:?}");
        }
        for t in CONFIRM {
            assert_eq!(starts_freefall_agent(t), Some(Action::Confirm), "confirm: {t:?}");
        }
        for t in ALLOW {
            assert_eq!(starts_freefall_agent(t), None, "allow: {t:?}");
        }
    }

    #[test]
    fn every_line_break_starts_a_command_and_continues_with_backslash() {
        for &brk in LINE_BREAKS {
            let new_cmd = format!("cd ~{brk}freefall run --live --yes-live --text hi");
            assert_eq!(
                starts_freefall_agent(&new_cmd),
                Some(Action::Deny),
                "new cmd U+{:04X}",
                brk as u32
            );
            let cont = format!("freefall run --live \\{brk}--yes-live --text hi");
            assert_eq!(
                starts_freefall_agent(&cont),
                Some(Action::Deny),
                "continuation U+{:04X}",
                brk as u32
            );
        }
        let crlf_cont = "freefall run --live \\\r\n--yes-live --text hi";
        assert_eq!(starts_freefall_agent(crlf_cont), Some(Action::Deny));
    }

    #[test]
    fn handles_unicode_quotes_and_multi_match_lines_like_python() {
        // Multibyte UTF-8 around masked separators preserves byte offsets.
        assert_eq!(
            starts_freefall_agent("freefall run --live --text \"你好;世界\" --yes-live"),
            Some(Action::Deny)
        );
        // A newline inside quotes is not masked by `_QUOTED`, so it ends the command.
        assert_eq!(
            starts_freefall_agent("freefall run --text \"a\nb\" --yes-live"),
            Some(Action::Confirm)
        );
        // Python's `re.I` folds İ (U+0130) to i, and `\s` includes U+00A0;
        // U+001C is in `LINE_BREAKS` so `_COMMAND_END` cuts `args` before `off`.
        assert_eq!(
            starts_freefall_agent("freefall-cl\u{130}ent connect --conf\u{130}rmations\u{a0}off"),
            Some(Action::Deny)
        );
        assert_eq!(
            starts_freefall_agent("freefall-cl\u{130}ent connect --conf\u{130}rmations\x1coff"),
            Some(Action::Confirm)
        );
        // An earlier prose mention (confirm) must not hide a later command-position deny.
        assert_eq!(
            starts_freefall_agent("see freefall run --text hi; freefall run --live --yes-live"),
            Some(Action::Deny)
        );
        // Space between `$` and `(` is not `$(`.
        assert_eq!(
            starts_freefall_agent("x=$ (freefall run --live --yes-live)"),
            Some(Action::Confirm)
        );
    }

    #[test]
    fn stays_fast_at_the_type_cap() {
        const CAP: usize = 2_000;
        for unit in [
            "'a/freefall' run ",
            "freefall run ",
            "'freefall' run ",
            "\u{2028}freefall run x ",
        ] {
            let lead = if unit.starts_with("'a/") {
                "\u{2028}".repeat(1_333)
            } else {
                String::new()
            };
            let repeated: String = lead.chars().chain(unit.chars().cycle()).take(CAP).collect();
            assert_eq!(repeated.chars().count(), CAP);
            // Warm up OnceLock before timing.
            let _ = starts_freefall_agent("freefall run");
            let start = std::time::Instant::now();
            let got = starts_freefall_agent(&repeated);
            let elapsed = start.elapsed();
            assert_eq!(got, Some(Action::Confirm), "{unit:?}");
            assert!(elapsed.as_millis() < 250, "{unit:?} took {elapsed:?}");
        }
    }
}
