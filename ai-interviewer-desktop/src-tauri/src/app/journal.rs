//! The app's own log (SP-23, ADR-0174): what went wrong on this computer, for the candidate to
//! read and, if they agree, to send to the hiring team.
//!
//! Every line passes the crash reports' scrubbing before it is kept, so emails, tokens, addresses
//! and the name in a folder never reach the file. It holds codes and names of parts, never what
//! somebody said, typed or was asked. It stays on this computer until the candidate sends it; it
//! is bounded, survives a crash, and drops what is older than a week.

use std::collections::VecDeque;
use std::fs::{self, File, OpenOptions};
use std::io::Write as _;
use std::path::{Path, PathBuf};
use std::sync::{LazyLock, Mutex, PoisonError};
use std::time::{SystemTime, UNIX_EPOCH};

use hv_event_queue::{parse_rfc3339_ms, rfc3339_ms};

use crate::crash::scrub_text;

/// The most that is kept and sent; the server takes 200,000 characters.
const KEPT_BYTES: usize = 120_000;
const LINE_MAX: usize = 400;
/// Lines from before this are dropped when the app starts.
const KEPT_MS: i64 = 7 * 24 * 60 * 60 * 1000;
const FILE: &str = "app-log.txt";

static JOURNAL: LazyLock<Mutex<Journal>> = LazyLock::new(|| Mutex::new(Journal::default()));

/// Writes a line to the app's log, and to the console as before.
macro_rules! say {
    ($($part:tt)*) => {{
        let line = format!($($part)*);
        eprintln!("{line}");
        $crate::app::journal::note(&line);
    }};
}
pub(crate) use say;

#[derive(Default)]
struct Journal {
    lines: VecDeque<String>,
    bytes: usize,
    last: String,
    repeated: u32,
    file: Option<(PathBuf, File)>,
    written: usize,
}

fn now_ms() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .ok()
        .and_then(|elapsed| i64::try_from(elapsed.as_millis()).ok())
        .unwrap_or_default()
}

/// One line without personal data, cut to a bounded length.
fn clean(text: &str) -> String {
    let one = text.split_whitespace().collect::<Vec<_>>().join(" ");
    scrub_text(&one).chars().take(LINE_MAX).collect()
}

impl Journal {
    fn push(&mut self, line: String) {
        self.bytes += line.len() + 1;
        self.lines.push_back(line);
        while self.bytes > KEPT_BYTES {
            let Some(oldest) = self.lines.pop_front() else {
                break;
            };
            self.bytes -= oldest.len() + 1;
        }
    }

    fn write(&mut self, line: String) {
        let failed = self
            .file
            .as_mut()
            .is_some_and(|(_, file)| writeln!(file, "{line}").is_err());
        if failed {
            // A full or missing disk: the log goes on in memory.
            self.file = None;
        }
        self.written += line.len() + 1;
        self.push(line);
        if self.written > 2 * KEPT_BYTES {
            self.rewrite();
        }
    }

    fn note(&mut self, text: &str, at_ms: i64) {
        let line = clean(text);
        if line.is_empty() {
            return;
        }
        // What fails every few seconds would push out everything else.
        if line == self.last {
            self.repeated += 1;
            return;
        }
        let at = rfc3339_ms(at_ms);
        self.say_repeated(&at);
        self.write(format!("{at} {line}"));
        self.last = line;
    }

    fn say_repeated(&mut self, at: &str) {
        if self.repeated > 0 {
            let times = std::mem::take(&mut self.repeated);
            self.write(format!("{at} (the line above, {times} more times)"));
        }
    }

    /// Continues the last run's log, without what is too old.
    fn open(&mut self, path: PathBuf, at_ms: i64) {
        let before = fs::read(&path).unwrap_or_default();
        for line in String::from_utf8_lossy(&before).lines() {
            let recent = line
                .split(' ')
                .next()
                .and_then(parse_rfc3339_ms)
                .is_some_and(|at| at_ms - at <= KEPT_MS);
            if recent {
                self.push(line.to_owned());
            }
        }
        self.file = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&path)
            .ok()
            .map(|file| (path, file));
        self.rewrite();
    }

    fn rewrite(&mut self) {
        let Some((path, _)) = self.file.take() else {
            return;
        };
        let text = self
            .lines
            .iter()
            .fold(String::new(), |text, line| text + line + "\n");
        self.written = text.len();
        self.file = File::create(&path)
            .and_then(|mut file| file.write_all(text.as_bytes()).map(|()| file))
            .ok()
            .map(|file| (path, file));
    }

    fn text(&mut self, at_ms: i64) -> String {
        self.say_repeated(&rfc3339_ms(at_ms));
        self.lines
            .iter()
            .map(String::as_str)
            .collect::<Vec<_>>()
            .join("\n")
    }
}

fn journal() -> std::sync::MutexGuard<'static, Journal> {
    JOURNAL.lock().unwrap_or_else(PoisonError::into_inner)
}

/// Starts keeping the log in the app's folder, after the last run's, and notes panics in it.
pub fn open(data_dir: &Path, about: &str) {
    let _ = fs::create_dir_all(data_dir);
    journal().open(data_dir.join(FILE), now_ms());
    note(&format!("app: started, {about}"));
    let before = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |panic| {
        // Never waits: the panicking thread may hold the log itself.
        if let Ok(mut journal) = JOURNAL.try_lock() {
            journal.note(&format!("app: panic: {panic}"), now_ms());
        }
        before(panic);
    }));
}

pub fn note(line: &str) {
    journal().note(line, now_ms());
}

/// The log as the candidate reads it and, if they agree, sends it.
#[tauri::command]
pub fn problem_log() -> String {
    journal().text(now_ms())
}

#[cfg(test)]
mod tests {
    use super::*;

    const NOW: i64 = 1_798_761_600_000;

    fn folder(name: &str) -> PathBuf {
        let folder = std::env::temp_dir().join(format!("hv-journal-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&folder);
        fs::create_dir_all(&folder).expect("a folder");
        folder
    }

    #[test]
    fn a_line_has_its_time_and_no_personal_data() {
        let mut journal = Journal::default();
        journal.note(
            "upload failed for asha@example.test\n at C:\\Users\\Asha Rao\\AppData\\x from 203.0.113.7",
            NOW,
        );
        let text = journal.text(NOW);
        assert!(text.starts_with(&rfc3339_ms(NOW)), "{text}");
        for secret in ["asha", "Asha", "Rao", "203.0"] {
            assert!(!text.contains(secret), "{secret} survived in {text}");
        }
        assert_eq!(text.lines().count(), 1);
    }

    #[test]
    fn what_repeats_is_counted() {
        let mut journal = Journal::default();
        for _ in 0..50 {
            journal.note("api: help failed: offline", NOW);
        }
        journal.note("api: help works", NOW);
        let lines: Vec<String> = journal.text(NOW).lines().map(str::to_owned).collect();
        assert_eq!(lines.len(), 3, "{lines:?}");
        assert!(lines[1].ends_with("(the line above, 49 more times)"));
    }

    #[test]
    fn it_keeps_the_end_and_never_grows_past_its_limit() {
        let folder = folder("limit");
        let mut journal = Journal::default();
        journal.open(folder.join(FILE), NOW);
        for n in 0..6_000 {
            journal.note(&format!("line {n} {}", "x ".repeat(40)), NOW);
        }
        let text = journal.text(NOW);
        assert!(text.len() <= KEPT_BYTES && text.contains("line 5999"));
        assert!(!text.contains("line 10 "));
        let size = fs::metadata(folder.join(FILE)).expect("the file").len();
        assert!(size <= 3 * KEPT_BYTES as u64, "{size}");
        let _ = fs::remove_dir_all(folder);
    }

    #[test]
    fn the_next_run_goes_on_with_it_for_a_week() {
        let folder = folder("runs");
        let path = folder.join(FILE);
        let day = 24 * 60 * 60 * 1000;
        let mut first = Journal::default();
        first.open(path.clone(), NOW);
        first.note("screen recorder stopped", NOW);
        drop(first);
        let mut second = Journal::default();
        second.open(path.clone(), NOW + day);
        second.note("started again", NOW + day);
        assert!(second.text(NOW).contains("screen recorder stopped"));
        drop(second);
        let mut third = Journal::default();
        third.open(path, NOW + 7 * day + 1);
        let text = third.text(NOW);
        assert!(
            !text.contains("recorder") && text.contains("started again"),
            "{text}"
        );
        let _ = fs::remove_dir_all(folder);
    }

    #[test]
    fn a_disk_that_fails_leaves_it_in_memory() {
        let mut journal = Journal::default();
        journal.open(folder("gone").join("no such folder").join(FILE), NOW);
        journal.note("still here", NOW);
        assert!(journal.text(NOW).contains("still here"));
    }
}
