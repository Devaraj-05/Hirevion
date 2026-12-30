//! The upload loop: one segment at a time, oldest first, each failure on its own backoff.
//!
//! The interview-session token is the interview's, not a segment's (2026-11-25): when it can't
//! be had the whole interview waits one backoff, and when it is refused for good (another
//! account's interview, a deleted one, a signed-out device) the uploader stops and leaves the
//! segments on disk. Before, each segment asked again: the leftovers of three other accounts'
//! interviews made about 12 token requests a second, until the API's per-IP limit refused the
//! candidate's own interview too.

use std::collections::{BTreeMap, HashMap, HashSet};
use std::future::Future;
use std::pin::Pin;
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::time::Duration;

use hv_api_client::{ApiClient, ApiError};
use hv_segment_store::{Segment, SegmentState, SegmentStore, StoreError, Track};
use tokio::sync::{Notify, broadcast, watch};
use tokio::time::Instant;

use crate::backoff::{self, DEFAULT_BASE, DEFAULT_CAP};
use crate::bandwidth::Bandwidth;
use crate::{api, put, time};

/// A boxed future that yields an interview-session token.
pub type TokenFuture<'a> = Pin<Box<dyn Future<Output = Result<String, ApiError>> + Send + 'a>>;

/// What the uploader needs from the app: the DPoP client and the interview-session token.
pub trait RecordingSession: Send + Sync {
    /// The client that signs every call with the device key.
    fn api(&self) -> &ApiClient;
    /// A valid interview-session token for the interview being uploaded.
    fn token(&self) -> TokenFuture<'_>;
}

/// The first segment number each track hasn't used ([`Uploader::next_seqs`]).
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct NextSeqs(BTreeMap<String, u64>);

impl NextSeqs {
    /// The first free number of `track` ("camera", "screen-1"): 0 for one that never recorded.
    #[must_use]
    pub fn of(&self, track: &str) -> u64 {
        self.0.get(track).copied().unwrap_or(0)
    }

    /// Takes note of a number `track` has used.
    fn used(&mut self, track: String, seq: u64) {
        let next = self.0.entry(track).or_default();
        *next = (*next).max(seq + 1);
    }
}

/// Tuning. The defaults follow the contracts README.
#[derive(Debug, Clone)]
pub struct UploaderConfig {
    /// The first retry waits about this long; each retry doubles it.
    pub backoff_base: Duration,
    /// No retry waits longer (except for a server's `Retry-After`).
    pub backoff_cap: Duration,
    /// The PUT body goes out in pieces of at most this size.
    pub chunk_bytes: usize,
    /// Allow `http://` upload URLs to the loopback address (a local blob emulator). Only
    /// debug builds allow it by default.
    pub allow_insecure_loopback: bool,
    /// [`Uploader::run`] looks at the store at least this often, even without a wake-up.
    pub idle_poll: Duration,
}

impl Default for UploaderConfig {
    fn default() -> Self {
        Self {
            backoff_base: DEFAULT_BASE,
            backoff_cap: DEFAULT_CAP,
            chunk_bytes: 64 * 1024,
            allow_insecure_loopback: cfg!(debug_assertions),
            idle_poll: Duration::from_secs(5),
        }
    }
}

/// What happened to segments, for `RECORDING_STATUS` and the candidate's indicator.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UploadEvent {
    /// The server verified the segment; the local copy is deleted.
    Acknowledged { track: Track, seq: u64 },
    /// An attempt failed; the segment waits `delay` and tries again.
    Retrying {
        track: Track,
        seq: u64,
        code: String,
        delay: Duration,
    },
    /// The server refuses the segment for good (`segment-too-large`, `track-not-recorded`).
    Rejected {
        track: Track,
        seq: u64,
        code: String,
    },
    /// `track-not-recorded`: the interview doesn't record this track. Stop recording it.
    TrackRefused { track: Track },
    /// The server holds other footage under this segment's number, so the segment was given
    /// another one and uploads under that. A recorder used a number twice (Q129).
    Renumbered { track: Track, from: u64, to: u64 },
    /// The local file is gone or unreadable; the server will see a gap.
    Lost {
        track: Track,
        seq: u64,
        reason: String,
    },
    /// The recovery listing couldn't be fetched; everything pending is uploaded anyway.
    RecoveryFailed { code: String },
    /// The interview's token is refused for good (`code`): the uploader stops, and its
    /// segments stay on disk for a sign-in that may upload them.
    Stopped { code: String },
}

/// What [`Uploader::recover`] found.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct RecoverySummary {
    /// Local segments the server already acknowledged, now deleted.
    pub already_acknowledged: usize,
    /// Local segments still to upload.
    pub to_upload: usize,
}

/// Why the uploader stopped: the store failed, the uploader couldn't be built, or the
/// interview's token was refused for good (`Api`, after an [`UploadEvent::Stopped`]). Network
/// failures and other server answers are retried, never returned.
#[derive(Debug, thiserror::Error)]
pub enum UploadError {
    #[error(transparent)]
    Store(#[from] StoreError),
    #[error(transparent)]
    Api(#[from] ApiError),
    #[error("uploader setup: {0}")]
    Setup(String),
}

enum Step {
    Worked,
    Empty,
    Wait(Instant),
}

enum Outcome {
    Done,
    Retry(Duration),
}

/// Why no token: wait (the interview's backoff), or stop (refused for good).
enum TokenWait {
    Later { code: String, delay: Duration },
    Stop(ApiError),
}

/// Uploads one interview's segments from the [`SegmentStore`] (recordings contract):
/// upload URL → throttled PUT → hash-verified ack → delete the local copy.
pub struct Uploader {
    session: Arc<dyn RecordingSession>,
    store: Arc<SegmentStore>,
    config: UploaderConfig,
    http: reqwest::Client,
    bandwidth: Bandwidth,
    wake: Notify,
    events: broadcast::Sender<UploadEvent>,
    refused: Mutex<HashSet<(String, Track)>>,
    not_before: Mutex<HashMap<i64, Instant>>,
    /// Failed token asks in a row, and when the next may be made.
    token_wait: Mutex<(u32, Option<Instant>)>,
}

/// The session-token refusals that retrying can't change for this sign-in (candidate-auth
/// contract): another account's or a deleted interview, one closed or expired, one taken on
/// another device or with its reconnect spent. `interview-not-open` and `dpop-invalid` pass.
const REFUSED_FOR_GOOD: &[&str] = &[
    "interview-not-found",
    "interview-not-available",
    "interview-expired",
    "interview-other-device",
    "resume-limit-reached",
];

fn refused_for_good(error: &ApiError) -> bool {
    matches!(error, ApiError::SignedOut)
        || REFUSED_FOR_GOOD.iter().any(|code| error.is_problem(code))
}

impl std::fmt::Debug for Uploader {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Uploader")
            .field("store", &self.store)
            .field("config", &self.config)
            .field("bandwidth", &self.bandwidth.limit())
            .finish_non_exhaustive()
    }
}

impl Uploader {
    pub fn new(
        session: Arc<dyn RecordingSession>,
        store: Arc<SegmentStore>,
        config: UploaderConfig,
    ) -> Result<Self, UploadError> {
        Self::with_bandwidth(session, store, config, Bandwidth::unlimited())
    }

    /// An uploader under a cap shared with others: they pace themselves together.
    pub fn with_bandwidth(
        session: Arc<dyn RecordingSession>,
        store: Arc<SegmentStore>,
        config: UploaderConfig,
        bandwidth: Bandwidth,
    ) -> Result<Self, UploadError> {
        let http = put::http_client().map_err(UploadError::Setup)?;
        Ok(Self {
            session,
            store,
            config,
            http,
            bandwidth,
            wake: Notify::new(),
            events: broadcast::channel(256).0,
            refused: Mutex::new(HashSet::new()),
            not_before: Mutex::new(HashMap::new()),
            token_wait: Mutex::new((0, None)),
        })
    }

    /// The upload cap: lower it while live media needs the link, lift it afterwards.
    pub fn bandwidth(&self) -> &Bandwidth {
        &self.bandwidth
    }

    /// Call after storing a segment, so a waiting uploader starts at once.
    pub fn wake(&self) {
        self.wake.notify_one();
    }

    /// Events from now on.
    pub fn subscribe(&self) -> broadcast::Receiver<UploadEvent> {
        self.events.subscribe()
    }

    /// Asks the server what it already holds (`GET …/segments`): the local segments whose bytes
    /// it has are settled and deleted, everything else is queued.
    pub async fn recover(&self, interview_id: &str) -> Result<RecoverySummary, UploadError> {
        let token = self.session.token().await?;
        let listing = api::listing(self.session.api(), &token, interview_id).await?;
        let mut summary = RecoverySummary::default();
        for segment in self.store.pending(interview_id)? {
            let held = listing
                .tracks
                .get(&segment.track.to_string())
                .is_some_and(|progress| progress.has(segment.seq));
            // The listing knows numbers, not bytes: ask with the hash before deleting anything.
            if held && self.settle_if_held(&segment, &token).await? {
                summary.already_acknowledged += 1;
            } else {
                let segment = self.store.get(segment.id)?;
                if let Some(segment) = segment.filter(|s| s.state == SegmentState::Captured) {
                    self.store.enqueue(segment.id)?;
                }
                summary.to_upload += 1;
            }
        }
        Ok(summary)
    }

    /// The first number each track hasn't used, for a recording that starts (0) or goes on
    /// after the app was restarted: numbers only ever increase, and a used one is refused. Each
    /// track has its own, since the tracks don't close their segments together: a number one of
    /// them skipped would be a missing segment to the server. This PC's store knows what it
    /// recorded, uploaded or not; the server is asked too, for up to five seconds, since the
    /// store may be gone.
    pub async fn next_seqs(&self, interview_id: &str) -> Result<NextSeqs, UploadError> {
        let mut next = NextSeqs::default();
        for segment in self.store.all(interview_id)? {
            next.used(segment.track.to_string(), segment.seq);
        }
        let held = async {
            let token = self.session.token().await?;
            api::listing(self.session.api(), &token, interview_id).await
        };
        if let Ok(Ok(listing)) = tokio::time::timeout(Duration::from_secs(5), held).await {
            for (track, progress) in listing.tracks {
                if let Some(Ok(through)) = progress.acknowledged_through.map(u64::try_from) {
                    next.used(track, through);
                }
            }
        }
        Ok(next)
    }

    /// Recovers, then uploads until nothing of the interview is pending (waiting out
    /// backoffs). For the end of an interview and the next launch after a crash.
    pub async fn drain(&self, interview_id: &str) -> Result<(), UploadError> {
        self.recover_or_report(interview_id).await;
        loop {
            match self.step(interview_id).await? {
                Step::Worked => {}
                Step::Empty => return Ok(()),
                Step::Wait(until) => self.wait(until).await,
            }
        }
    }

    /// Recovers, then uploads as segments arrive until `stop` turns true. A segment cut off
    /// by the stop stays on disk and is resumed by the next [`Uploader::drain`] or `run`.
    pub async fn run(
        &self,
        interview_id: &str,
        mut stop: watch::Receiver<bool>,
    ) -> Result<(), UploadError> {
        tokio::select! {
            () = self.recover_or_report(interview_id) => {}
            _ = stop.wait_for(|stopped| *stopped) => return Ok(()),
        }
        loop {
            if *stop.borrow() {
                return Ok(());
            }
            let step = tokio::select! {
                step = self.step(interview_id) => step?,
                _ = stop.wait_for(|stopped| *stopped) => return Ok(()),
            };
            let idle = Instant::now() + self.config.idle_poll;
            let until = match step {
                Step::Worked => continue,
                Step::Empty => idle,
                Step::Wait(until) => until.min(idle),
            };
            tokio::select! {
                () = self.wait(until) => {}
                _ = stop.wait_for(|stopped| *stopped) => return Ok(()),
            }
        }
    }

    async fn recover_or_report(&self, interview_id: &str) {
        if let Err(error) = self.recover(interview_id).await {
            let code = match &error {
                UploadError::Api(api) => api.code().to_owned(),
                other => other.to_string(),
            };
            self.emit(UploadEvent::RecoveryFailed { code });
        }
    }

    async fn wait(&self, until: Instant) {
        tokio::select! {
            () = tokio::time::sleep_until(until) => {}
            () = self.wake.notified() => {}
        }
    }

    /// Works on the oldest segment that isn't waiting out a backoff.
    async fn step(&self, interview_id: &str) -> Result<Step, UploadError> {
        let pending = self.store.pending(interview_id)?;
        if pending.is_empty() {
            return Ok(Step::Empty);
        }
        let now = Instant::now();
        if let Some(until) = self.token_until()
            && until > now
        {
            return Ok(Step::Wait(until));
        }
        let mut earliest: Option<Instant> = None;
        for segment in pending {
            if self.is_refused(&segment) {
                self.reject(&segment, "track-not-recorded")?;
                return Ok(Step::Worked);
            }
            if let Some(&until) = self.backoffs().get(&segment.id)
                && until > now
            {
                earliest = Some(earliest.map_or(until, |e| e.min(until)));
                continue;
            }
            let id = segment.id;
            match self.process(segment).await? {
                Outcome::Done => {
                    self.backoffs().remove(&id);
                }
                Outcome::Retry(delay) => {
                    self.backoffs().insert(id, Instant::now() + delay);
                }
            }
            return Ok(Step::Worked);
        }
        Ok(earliest.map_or(Step::Worked, Step::Wait))
    }

    async fn process(&self, segment: Segment) -> Result<Outcome, UploadError> {
        let mut segment = segment;
        match segment.state {
            SegmentState::Captured => segment = self.store.enqueue(segment.id)?,
            // Cut off earlier in this run (a stop); the upload starts over.
            SegmentState::Uploading => {
                segment = self.store.transition(segment.id, SegmentState::Queued)?;
            }
            SegmentState::Uploaded => match segment.segment_id.clone() {
                Some(segment_id) => return self.ack(&segment, &segment_id).await,
                None => segment = self.store.transition(segment.id, SegmentState::Queued)?,
            },
            _ => {}
        }

        let token = match self.token().await {
            Ok(token) => token,
            Err(wait) => return self.token_wait(&segment, wait),
        };
        let api = self.session.api();
        let ticket = match api::request_upload(api, &token, &segment).await {
            Ok(ticket) => ticket,
            Err(error) if error.is_problem("segment-acknowledged") => {
                return self.number_taken(&segment, &token, &error).await;
            }
            Err(error) if error.is_problem("track-not-recorded") => {
                self.refuse_track(&segment)?;
                return Ok(Outcome::Done);
            }
            Err(error) if error.is_problem("segment-too-large") || error.status() == Some(413) => {
                self.reject(&segment, "segment-too-large")?;
                return Ok(Outcome::Done);
            }
            Err(error) => return self.failed(&segment, error.code(), error.retry_after()),
        };
        let url =
            match put::check_upload_url(&ticket.upload_url, self.config.allow_insecure_loopback) {
                Ok(url) => url,
                Err(error) => return self.failed(&segment, &error.code(), None),
            };
        let expired = ticket
            .expires_at
            .as_deref()
            .and_then(time::parse_ms)
            .is_some_and(|expires| expires <= api.server_now_ms());
        if expired {
            return self.failed(&segment, "upload-url-expired", None);
        }

        let segment = self.store.start_upload(segment.id, &ticket.segment_id)?;
        let plain = match self.store.read(segment.id) {
            Ok(plain) => plain,
            Err(error) => {
                self.lost(&segment, error)?;
                return Ok(Outcome::Done);
            }
        };
        if let Err(error) = put::put(
            &self.http,
            url,
            &ticket.headers,
            plain,
            &self.bandwidth,
            self.config.chunk_bytes,
        )
        .await
        {
            return self.failed(&segment, &error.code(), None);
        }
        let segment = self.store.transition(segment.id, SegmentState::Uploaded)?;
        self.ack(&segment, &ticket.segment_id).await
    }

    async fn ack(&self, segment: &Segment, segment_id: &str) -> Result<Outcome, UploadError> {
        let token = match self.token().await {
            Ok(token) => token,
            Err(wait) => return self.token_wait(segment, wait),
        };
        match api::acknowledge(self.session.api(), &token, segment_id, &segment.sha256).await {
            Ok(()) => {
                self.settle(segment)?;
                Ok(Outcome::Done)
            }
            Err(error)
                if error.is_problem("hash-mismatch")
                    || error.is_problem("blob-missing")
                    || error.is_problem("segment-acknowledged") =>
            {
                // Upload again, with a new URL. When the server holds other footage under this
                // number, that request says so.
                let requeued = self.store.retry(segment.id, error.code())?;
                Ok(self.retrying(&requeued, error.code(), None))
            }
            Err(error) => self.failed(segment, error.code(), error.retry_after()),
        }
    }

    /// The server already has this segment's number. The segment is done only when the server
    /// has its bytes too, which acknowledging it again with its own hash tells
    /// (`hash-mismatch` otherwise). Other bytes mean the number was used twice: this footage
    /// goes up under a new one instead of being taken for the other.
    async fn number_taken(
        &self,
        segment: &Segment,
        token: &str,
        refusal: &ApiError,
    ) -> Result<Outcome, UploadError> {
        let api = self.session.api();
        let Some(held) = refusal.extension("segment_id") else {
            // Without it nothing can be compared, and nothing is deleted on a guess.
            return self.failed(segment, "segment-unconfirmed", None);
        };
        match api::acknowledge(api, token, held, &segment.sha256).await {
            Ok(()) => {
                self.settle(segment)?;
                Ok(Outcome::Done)
            }
            Err(error) if error.is_problem("hash-mismatch") => {
                let listing = match api::listing(api, token, &segment.interview_id).await {
                    Ok(listing) => listing,
                    Err(error) => return self.failed(segment, error.code(), error.retry_after()),
                };
                let through = listing
                    .tracks
                    .get(&segment.track.to_string())
                    .and_then(|progress| progress.acknowledged_through)
                    .and_then(|through| u64::try_from(through).ok());
                let moved = match self.store.renumber(segment.id, through) {
                    Ok(moved) => moved,
                    Err(error) => {
                        self.lost(segment, error)?;
                        return Ok(Outcome::Done);
                    }
                };
                self.emit(UploadEvent::Renumbered {
                    track: segment.track,
                    from: segment.seq,
                    to: moved.seq,
                });
                Ok(Outcome::Done)
            }
            Err(error) => self.failed(segment, error.code(), error.retry_after()),
        }
    }

    /// Settles a segment whose number the recovery listing names, once the server confirms its
    /// bytes. False when it still has to be uploaded, under this number or another.
    async fn settle_if_held(&self, segment: &Segment, token: &str) -> Result<bool, UploadError> {
        match api::request_upload(self.session.api(), token, segment).await {
            Err(error) if error.is_problem("segment-acknowledged") => {
                self.number_taken(segment, token, &error).await?;
                let row = self.store.get(segment.id)?;
                let moved = self.store.copy_of(segment)?.is_some();
                Ok(!moved && row.is_some_and(|row| row.state == SegmentState::Purged))
            }
            // Anything else is the upload loop's to deal with.
            _ => Ok(false),
        }
    }

    /// The interview's token. `Err(TokenWait)` when it can't be had now (the interview waits a
    /// backoff); an error when it is refused for good (the uploader stops).
    async fn token(&self) -> Result<String, TokenWait> {
        match self.session.token().await {
            Ok(token) => {
                *self.token_state() = (0, None);
                Ok(token)
            }
            Err(error) if refused_for_good(&error) => Err(TokenWait::Stop(error)),
            Err(error) => {
                let mut state = self.token_state();
                let delay = backoff::retry_delay(
                    error.retry_after(),
                    state.0,
                    self.config.backoff_base,
                    self.config.backoff_cap,
                    backoff::jitter(),
                );
                *state = (state.0.saturating_add(1), Some(Instant::now() + delay));
                Err(TokenWait::Later {
                    code: error.code().to_owned(),
                    delay,
                })
            }
        }
    }

    /// Tells subscribers why the segment waits (`Retrying`) or why the uploader stops
    /// (`Stopped`), then gives the step's answer.
    fn token_wait(&self, segment: &Segment, wait: TokenWait) -> Result<Outcome, UploadError> {
        match wait {
            TokenWait::Later { code, delay } => {
                self.emit(UploadEvent::Retrying {
                    track: segment.track,
                    seq: segment.seq,
                    code,
                    delay,
                });
                Ok(Outcome::Retry(delay))
            }
            TokenWait::Stop(error) => {
                self.emit(UploadEvent::Stopped {
                    code: error.code().to_owned(),
                });
                Err(UploadError::Api(error))
            }
        }
    }

    fn token_until(&self) -> Option<Instant> {
        self.token_state().1
    }

    fn token_state(&self) -> MutexGuard<'_, (u32, Option<Instant>)> {
        self.token_wait
            .lock()
            .unwrap_or_else(PoisonError::into_inner)
    }

    /// Counts a failed attempt and schedules the retry. An uploaded segment keeps its upload
    /// (only the ack is retried); anything else goes back to the queue.
    fn failed(
        &self,
        segment: &Segment,
        code: &str,
        retry_after: Option<u64>,
    ) -> Result<Outcome, UploadError> {
        let updated = if segment.state == SegmentState::Uploaded {
            self.store.record_failure(segment.id, code)?
        } else {
            self.store.retry(segment.id, code)?
        };
        Ok(self.retrying(&updated, code, retry_after))
    }

    fn retrying(&self, segment: &Segment, code: &str, retry_after: Option<u64>) -> Outcome {
        let delay = backoff::retry_delay(
            retry_after,
            segment.attempts.saturating_sub(1),
            self.config.backoff_base,
            self.config.backoff_cap,
            backoff::jitter(),
        );
        self.emit(UploadEvent::Retrying {
            track: segment.track,
            seq: segment.seq,
            code: code.to_owned(),
            delay,
        });
        Outcome::Retry(delay)
    }

    /// The local file can't be read any more: the server will see a gap. Any other error of the
    /// store is the caller's.
    fn lost(&self, segment: &Segment, error: StoreError) -> Result<(), UploadError> {
        if !matches!(
            error,
            StoreError::Corrupt(_) | StoreError::FileMissing(_) | StoreError::KeyMissing(_)
        ) {
            return Err(error.into());
        }
        let reason = error.to_string();
        self.store.mark_lost(segment.id, &reason)?;
        self.emit(UploadEvent::Lost {
            track: segment.track,
            seq: segment.seq,
            reason,
        });
        Ok(())
    }

    /// Acknowledged by the server: mark it, delete the local copy.
    fn settle(&self, segment: &Segment) -> Result<(), UploadError> {
        self.store.acknowledge(segment.id)?;
        self.store.purge(segment.id)?;
        self.emit(UploadEvent::Acknowledged {
            track: segment.track,
            seq: segment.seq,
        });
        Ok(())
    }

    fn reject(&self, segment: &Segment, code: &str) -> Result<(), UploadError> {
        self.store.reject(segment.id, code)?;
        self.emit(UploadEvent::Rejected {
            track: segment.track,
            seq: segment.seq,
            code: code.to_owned(),
        });
        Ok(())
    }

    /// `track-not-recorded`: reject everything pending on the track and tell the app to stop
    /// recording it. Later segments of the track are rejected without asking again.
    fn refuse_track(&self, segment: &Segment) -> Result<(), UploadError> {
        self.refused_tracks()
            .insert((segment.interview_id.clone(), segment.track));
        for pending in self.store.pending(&segment.interview_id)? {
            if pending.track == segment.track {
                self.reject(&pending, "track-not-recorded")?;
            }
        }
        self.emit(UploadEvent::TrackRefused {
            track: segment.track,
        });
        Ok(())
    }

    fn is_refused(&self, segment: &Segment) -> bool {
        self.refused_tracks()
            .contains(&(segment.interview_id.clone(), segment.track))
    }

    fn emit(&self, event: UploadEvent) {
        // No subscriber is fine.
        let _ = self.events.send(event);
    }

    fn backoffs(&self) -> MutexGuard<'_, HashMap<i64, Instant>> {
        self.not_before
            .lock()
            .unwrap_or_else(PoisonError::into_inner)
    }

    fn refused_tracks(&self) -> MutexGuard<'_, HashSet<(String, Track)>> {
        self.refused.lock().unwrap_or_else(PoisonError::into_inner)
    }
}
