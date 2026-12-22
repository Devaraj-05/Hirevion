//! How fast the recordings may upload while an interview runs (Q136, ADR-0110). The recording and
//! the interviewer's voice share the candidate's connection: the webview watches the call and
//! says how much is left for the uploads, and every uploader paces itself by it. It applies only
//! while an interview runs; afterwards what is left uploads as fast as the line allows.

use std::sync::{Mutex, PoisonError};

use hv_uploader::Bandwidth;

/// Until the webview has said anything: what a 5 Mbps connection, the least the interview asks
/// for, leaves beside the voice and the live video (60% of 5000 kbps, less 130 and 660; the same
/// sum as `upload-limit.ts`).
pub const DEFAULT_KBPS: u32 = 2_210;
/// The webview's word is never taken below this: an upload that stops for good fills the disk.
pub const FLOOR_KBPS: u32 = 32;

#[derive(Debug, Default)]
struct State {
    running: bool,
    wanted: Option<u32>,
}

#[derive(Debug, Default)]
pub struct UploadLimit {
    /// Shared by every uploader: this interview's, and those finishing an earlier one's.
    bandwidth: Bandwidth,
    state: Mutex<State>,
}

impl UploadLimit {
    pub fn bandwidth(&self) -> Bandwidth {
        self.bandwidth.clone()
    }

    /// An interview starts recording: the limit holds from its first byte.
    pub fn begin(&self) {
        let mut state = self.state();
        state.running = true;
        let kbps = state.wanted.unwrap_or(DEFAULT_KBPS);
        self.bandwidth.set_limit(Some(bytes_per_second(kbps)));
    }

    /// What the webview sees fit now. Kept for `begin` when no interview records yet.
    pub fn want(&self, kbps: Option<u32>) {
        let mut state = self.state();
        state.wanted = kbps.map(|kbps| kbps.max(FLOOR_KBPS));
        if state.running {
            self.bandwidth.set_limit(state.wanted.map(bytes_per_second));
        }
    }

    /// The interview is over: no limit any more, whatever the webview says late.
    pub fn end(&self) {
        *self.state() = State::default();
        self.bandwidth.set_limit(None);
    }

    /// Holds back the uploads of an earlier interview while the connection is being measured, so
    /// the measurement is the line's and not what they leave of it.
    pub fn hush(&self) -> Hush<'_> {
        if !self.state().running {
            self.bandwidth.set_limit(Some(bytes_per_second(FLOOR_KBPS)));
        }
        Hush(self)
    }

    fn state(&self) -> std::sync::MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(PoisonError::into_inner)
    }
}

/// Lets the uploads go on when dropped.
pub struct Hush<'a>(&'a UploadLimit);

impl Drop for Hush<'_> {
    fn drop(&mut self) {
        if !self.0.state().running {
            self.0.bandwidth.set_limit(None);
        }
    }
}

fn bytes_per_second(kbps: u32) -> u64 {
    u64::from(kbps) * 1_000 / 8
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_interview_is_limited_from_its_first_byte_and_free_when_it_ends() {
        let limit = UploadLimit::default();
        assert_eq!(limit.bandwidth().limit(), None);
        limit.begin();
        assert_eq!(limit.bandwidth().limit(), Some(276_250));
        limit.want(Some(800));
        assert_eq!(limit.bandwidth().limit(), Some(100_000));
        limit.end();
        assert_eq!(limit.bandwidth().limit(), None);
    }

    #[test]
    fn what_was_said_before_recording_started_is_kept_for_it() {
        let limit = UploadLimit::default();
        limit.want(Some(5_000));
        assert_eq!(limit.bandwidth().limit(), None);
        limit.begin();
        assert_eq!(limit.bandwidth().limit(), Some(625_000));
    }

    #[test]
    fn a_late_word_never_limits_the_uploads_after_the_interview() {
        let limit = UploadLimit::default();
        limit.begin();
        limit.end();
        limit.want(Some(64));
        assert_eq!(limit.bandwidth().limit(), None);
    }

    #[test]
    fn the_uploads_never_stop_for_good() {
        let limit = UploadLimit::default();
        limit.begin();
        limit.want(Some(0));
        assert_eq!(limit.bandwidth().limit(), Some(4_000));
        limit.want(None);
        assert_eq!(limit.bandwidth().limit(), None);
    }

    #[test]
    fn earlier_uploads_are_quiet_while_the_connection_is_measured() {
        let limit = UploadLimit::default();
        {
            let _quiet = limit.hush();
            assert_eq!(limit.bandwidth().limit(), Some(4_000));
        }
        assert_eq!(limit.bandwidth().limit(), None);
        // During an interview the limit is the interview's.
        limit.begin();
        drop(limit.hush());
        assert_eq!(limit.bandwidth().limit(), Some(276_250));
    }
}
