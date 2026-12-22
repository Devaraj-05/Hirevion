//! The upload half of the measured network check (Q19, ADR-0110): random bytes to our own API,
//! which counts and drops them. A small piece first, then pieces sized to take about a second and
//! a half at the speed just seen, so a fast line is measured by megabytes and a slow one isn't
//! kept waiting. Three pieces at most, about four seconds in all.

use std::time::{Duration, SystemTime, UNIX_EPOCH};

use hv_api_client::SessionManager;
use serde::Serialize;
use tauri::State;

use super::error::{CommandError, CommandResult};
use super::interview::{SessionTokens, interview_path, session_token};
use super::state::{AppState, Backend};

const FIRST_BYTES: usize = 64 * 1024;
/// The server refuses more (`UPLOAD_MAX_BYTES`).
const MAX_BYTES: usize = 4 * 1024 * 1024;
const GROWTH: usize = 8;
const AIM: Duration = Duration::from_millis(1_500);
/// A piece that took this long says enough about the line.
const ENOUGH: Duration = Duration::from_secs(1);
const TIMEOUT: Duration = Duration::from_secs(6);
const ROUNDS: u32 = 3;

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct UploadSpeedView {
    pub mbps: f64,
    /// The last piece's size and time.
    pub bytes: usize,
    pub elapsed_ms: u64,
}

/// What to send next, from what the pieces so far took.
#[derive(Debug)]
struct Plan {
    round_trip: Duration,
    next: Option<usize>,
    rounds: u32,
    measured: Option<UploadSpeedView>,
}

impl Plan {
    fn new(round_trip: Duration) -> Self {
        Self {
            round_trip,
            next: Some(FIRST_BYTES),
            rounds: 0,
            measured: None,
        }
    }

    fn sent(&mut self, bytes: usize, elapsed: Duration) {
        // The answer's way back isn't the upload's time, but never call a piece free.
        let on_the_line = elapsed
            .saturating_sub(self.round_trip)
            .max(elapsed / 4)
            .max(Duration::from_millis(1));
        #[allow(clippy::cast_precision_loss)] // Far below 2^52.
        let mbps = bytes as f64 * 8.0 / on_the_line.as_secs_f64() / 1_000_000.0;
        self.rounds += 1;
        self.measured = Some(UploadSpeedView {
            mbps,
            bytes,
            elapsed_ms: u64::try_from(elapsed.as_millis()).unwrap_or(u64::MAX),
        });
        #[allow(clippy::cast_possible_truncation, clippy::cast_sign_loss)]
        let aimed = (mbps * 1_000_000.0 / 8.0 * AIM.as_secs_f64()) as usize;
        let next = aimed.clamp(FIRST_BYTES, (bytes * GROWTH).min(MAX_BYTES));
        self.next = (elapsed < ENOUGH && self.rounds < ROUNDS && bytes < MAX_BYTES).then_some(next);
    }

    /// The piece didn't get through in time: the line is no faster than that.
    fn too_slow(&mut self, bytes: usize, after: Duration) {
        self.sent(bytes, after);
        self.next = None;
    }
}

/// Bytes nothing on the way can shrink. Not for secrets.
fn noise(len: usize) -> Vec<u8> {
    let seed = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(1, |now| now.as_nanos());
    #[allow(clippy::cast_possible_truncation)] // Any 64 bits will do.
    let mut state = (seed as u64) | 1;
    let mut bytes = Vec::with_capacity(len + 8);
    while bytes.len() < len {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
        bytes.extend_from_slice(&state.to_le_bytes());
    }
    bytes.truncate(len);
    bytes
}

async fn measure(
    session: &SessionManager,
    tokens: &SessionTokens,
    interview_id: &str,
) -> CommandResult<UploadSpeedView> {
    let path = interview_path(interview_id, "network-check/upload")?;
    let round_trip = session
        .api()
        .clock()
        .map_or(0, |sample| sample.round_trip_ms);
    let mut plan = Plan::new(Duration::from_millis(
        u64::try_from(round_trip).unwrap_or(0),
    ));
    let mut renewed = false;
    while let Some(bytes) = plan.next {
        let token = session_token(session, tokens, interview_id).await?;
        let (elapsed, answer) = session
            .api()
            .send_bytes(&path, noise(bytes), Some(&token), TIMEOUT)
            .await;
        match answer {
            Ok(_) => plan.sent(bytes, elapsed),
            Err(error) if !renewed && error.is_problem("token-invalid") => {
                renewed = true;
                tokens.forget(interview_id);
            }
            Err(_) if elapsed >= TIMEOUT => plan.too_slow(bytes, elapsed),
            // A later piece that failed (a limit, a dropped line) leaves the earlier measurement.
            Err(_) if plan.measured.is_some() => break,
            Err(error) => return Err(error.into()),
        }
    }
    plan.measured
        .ok_or_else(|| CommandError::new("network", None))
}

/// Measures the upload speed with random bytes. Uploads of an earlier interview wait meanwhile.
#[tauri::command]
pub async fn network_upload(
    state: State<'_, AppState>,
    interview_id: String,
) -> CommandResult<UploadSpeedView> {
    match &state.backend {
        Backend::Stub(_) => Ok(UploadSpeedView {
            mbps: 24.0,
            bytes: MAX_BYTES,
            elapsed_ms: 1_400,
        }),
        Backend::Live(session) => {
            let _quiet = state.services.uploads().hush();
            measure(session, &state.session_tokens, &interview_id).await
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Runs the plan on a line of `mbps` that answers in `round_trip`; every piece's size.
    fn run(mbps: f64, round_trip: Duration) -> (Vec<usize>, UploadSpeedView, Duration) {
        let mut plan = Plan::new(round_trip);
        let (mut sizes, mut total) = (Vec::new(), Duration::ZERO);
        while let Some(bytes) = plan.next {
            #[allow(clippy::cast_precision_loss)]
            let elapsed =
                Duration::from_secs_f64(bytes as f64 * 8.0 / (mbps * 1_000_000.0)) + round_trip;
            sizes.push(bytes);
            if elapsed >= TIMEOUT {
                total += TIMEOUT;
                plan.too_slow(bytes, TIMEOUT);
            } else {
                total += elapsed;
                plan.sent(bytes, elapsed);
            }
        }
        (sizes, plan.measured.expect("measured"), total)
    }

    #[test]
    fn a_line_is_measured_within_a_tenth_whatever_its_speed() {
        for mbps in [0.5, 1.0, 4.9, 5.1, 9.8, 25.0, 100.0] {
            for round_trip in [5, 40, 250] {
                let (_, view, _) = run(mbps, Duration::from_millis(round_trip));
                assert!(
                    (view.mbps - mbps).abs() / mbps < 0.1,
                    "{mbps} Mbps at {round_trip} ms read as {}",
                    view.mbps
                );
            }
        }
    }

    #[test]
    fn it_takes_a_few_seconds_and_never_more_than_the_server_takes() {
        for mbps in [0.05, 0.3, 1.0, 5.0, 10.0, 50.0, 500.0] {
            let (sizes, _, total) = run(mbps, Duration::from_millis(60));
            assert!(sizes.iter().all(|&size| size <= MAX_BYTES));
            assert!(sizes.len() <= ROUNDS as usize);
            assert!(total <= Duration::from_secs(8), "{mbps}: {total:?}");
        }
    }

    #[test]
    fn a_line_too_slow_for_the_first_piece_is_called_no_faster_than_that() {
        let (sizes, view, _) = run(0.05, Duration::from_millis(60));
        assert_eq!(sizes, [FIRST_BYTES]);
        assert!(view.mbps < 0.1, "{}", view.mbps);
    }

    #[test]
    fn the_bytes_are_different_every_time_and_do_not_repeat() {
        let bytes = noise(4_099);
        assert_eq!(bytes.len(), 4_099);
        let distinct: std::collections::HashSet<_> = bytes.chunks(8).collect();
        assert!(distinct.len() > 500);
    }
}
