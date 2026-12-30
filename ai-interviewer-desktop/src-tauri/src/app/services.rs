//! The services that run while an interview is on (SP-08b part 2): native monitoring and the
//! proctoring queue (SP-11), the recordings (SP-12) and the upload that follows. The webview
//! starts them with `services_start` once it has joined, and ends them with `services_stop`.
//!
//! ```text
//!   start:  proctor session ─▶ EventQueue ─▶ event uploader (+ heartbeats)
//!                                 ▲
//!           Monitor ─▶ pump thread ─▶ DeviceRules      webview face events ─┘
//!           screen Recorder ─▶ SegmentStore ◀─ webview camera/mic segments
//!                                   └──▶ recording uploader (run) ─▶ drain after stop
//! ```
//!
//! Nothing here holds a token for the webview: the session token comes from the app's cache
//! and goes straight into the uploaders.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
#[cfg(windows)]
use std::sync::Weak;
use std::sync::mpsc::{Receiver, RecvTimeoutError};
use std::sync::{Arc, Mutex, MutexGuard, PoisonError};
use std::thread::JoinHandle as ThreadHandle;
use std::time::{Duration, Instant};

use hv_api_client::{ApiClient, SessionManager};
use hv_event_queue::{
    DeviceRules, DeviceStatus, EventDraft, EventName, EventQueue, SessionPolicy, Source,
    UploadState, UploaderConfig as EventUploaderConfig, UploaderHandle, open_session,
};
use hv_monitor::{Clock, Monitor, MonitorConfig, MonitorHandle, Observation};
use hv_security::Vault;
use hv_segment_store::webview::segment_from_headers;
use hv_segment_store::{Codec, Container, NewSegment, SegmentStore, StoreError, Track};
use hv_uploader::{
    BlobClient, NextSeqs, RecordingSession, TokenFuture, UploadEvent,
    Uploader as RecordingUploader, UploaderConfig as RecordingUploaderConfig,
};
use serde::Serialize;
use serde_json::{Value, json};
use tokio::sync::{broadcast, watch};

use super::app_identity::{AboutApp, answer_questions};
use super::error::{CommandError, CommandResult};
use super::interview::{SessionTokens, check_interview_id, session_token};
use super::proctoring::{FaceEvent, StatusSnapshot, device_label, heartbeat_status};
use super::snapshots::{CameraFrames, LiveAnswers, LivePictures, LiveTime, Release, answer_all};
use super::third_eye::{ThirdEyeWatch, watch_third_eye};
use super::upload_limit::UploadLimit;

/// Sent to the webview when the server won't take a camera or microphone track
/// (`track-not-recorded`); the payload is the track name. The webview stops recording it.
pub const TRACK_REFUSED_EVENT: &str = "hv:track-refused";
/// Sent to the webview when the services stop: stop recording the camera and microphone.
pub const STOP_MEDIA_EVENT: &str = "hv:stop-media";

/// Sends an event to the webview.
pub type Notify = Arc<dyn Fn(&str, Value) + Send + Sync>;

/// How long the last events get to reach the server when the interview ends.
const FLUSH_ON_COMPLETE: Duration = Duration::from_secs(5);
const FLUSH_ON_EXIT: Duration = Duration::from_secs(1);
/// How long an interview that ended at the server may take to end on the screen as well.
const LEFT_TO_THE_SCREEN: Duration = Duration::from_secs(5);

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

/// Why the services are stopping.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StopMode {
    /// The interview ended: upload what's left, in the background, until the server has it.
    Complete,
    /// The app is closing: keep everything on disk for the next launch.
    Exit,
}

/// What `services_start` tells the webview.
#[derive(Debug, Clone, Default, PartialEq, Serialize)]
pub struct ServicesStarted {
    /// The proctor session is open and events are being queued.
    pub proctoring: bool,
    /// The native watchers are running.
    pub monitoring: bool,
    /// Recording (the store and the uploader) is ready for camera and microphone segments.
    pub recording: bool,
    /// The screen is being recorded.
    pub screen: bool,
    /// The parts of the proctor policy the on-device camera analysis uses
    /// (`thresholds`, `accommodations`).
    pub policy: Option<Value>,
    /// Parts that didn't start, so the webview can try again.
    pub problems: Vec<Problem>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Problem {
    pub part: &'static str,
    pub code: String,
}

impl Problem {
    fn new(part: &'static str, error: &CommandError) -> Self {
        Self {
            part,
            code: error.code.clone(),
        }
    }
}

/// What `recording_store_segment` answers.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct StoredSegmentView {
    pub track: String,
    pub seq: u64,
    pub bytes: u64,
    pub state: String,
}

/// The numbers the webview's recordings start with: each track goes on after its own.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize)]
pub struct FirstSeqView {
    pub camera: u64,
    pub mic: u64,
}

// ---------------------------------------------------------------------------------------------
// Proctoring

/// The proctor session as the rest of the app sees it.
pub(super) struct ProctoringShared {
    queue: Arc<EventQueue>,
    rules: Mutex<DeviceRules>,
    status: Mutex<StatusSnapshot>,
}

impl ProctoringShared {
    fn new(queue: Arc<EventQueue>, rules: DeviceRules) -> Self {
        Self {
            queue,
            rules: Mutex::new(rules),
            status: Mutex::new(StatusSnapshot::default()),
        }
    }

    fn append(&self, drafts: Vec<EventDraft>) {
        if drafts.is_empty() {
            return;
        }
        if let Err(error) = self.queue.append_all(drafts) {
            eprintln!("proctoring: an event couldn't be queued: {error}");
        }
    }

    /// Turns one monitor observation into queued events and keeps the display count.
    fn observe(&self, observation: &Observation) {
        if let Observation::DisplayChanged(change) = observation {
            lock(&self.status).displays = u32::try_from(change.display_count).unwrap_or(u32::MAX);
        }
        let drafts = lock(&self.rules).observe(observation);
        self.append(drafts);
    }

    /// The device of `kind` the interview uses, for the chaos drills (ADR-0106).
    #[cfg(debug_assertions)]
    fn active_device(&self, kind: hv_monitor::DeviceKind) -> Option<String> {
        lock(&self.rules).active_device(kind).map(str::to_owned)
    }

    fn tick(&self, now_ms: i64) {
        let drafts = lock(&self.rules).tick(now_ms);
        self.append(drafts);
    }

    fn finish(&self, now_ms: i64) {
        let drafts = lock(&self.rules).finish(now_ms);
        self.append(drafts);
    }

    /// Queues a camera event from the webview's face module; returns its `seq`.
    fn enqueue(&self, event: FaceEvent) -> CommandResult<u64> {
        let draft = event.into_draft()?;
        self.queue
            .append(draft)
            .map(|queued| queued.seq)
            .map_err(|error| CommandError::new("proctoring-storage", error.to_string()))
    }

    /// The camera and microphone the interview uses: `None` is "not capturing".
    fn set_devices(&self, camera: Option<String>, mic: Option<String>) -> CommandResult<()> {
        let camera_label = device_label(camera.as_deref())?;
        let mic_label = device_label(mic.as_deref())?;
        // An unnamed device is in use but can't narrow the disconnect rules.
        let named = |label: &Option<String>| label.clone().filter(|name| !name.is_empty());
        lock(&self.rules).set_active_devices(named(&camera_label), named(&mic_label));
        let mut status = lock(&self.status);
        status.camera_on = Some(camera_label.is_some());
        status.mic_on = Some(mic_label.is_some());
        Ok(())
    }

    fn device_status(&self) -> DeviceStatus {
        heartbeat_status(&lock(&self.status))
    }

    fn set_third_eye(&self, value: &'static str) {
        lock(&self.status).third_eye = value;
    }

    fn third_eye(&self) -> &'static str {
        lock(&self.status).third_eye
    }

    fn set_screen_capturing(&self, capturing: bool, displays: Option<u32>) {
        let mut status = lock(&self.status);
        status.screen_capturing = Some(capturing);
        if let Some(displays) = displays {
            status.displays = displays;
        }
    }
}

/// Deletes a finished proctor session's queue, once nothing else holds it.
fn purge(shared: Arc<ProctoringShared>) {
    let Ok(shared) = Arc::try_unwrap(shared) else {
        eprintln!("proctoring: the queue is still in use, so it stays on disk");
        return;
    };
    match Arc::try_unwrap(shared.queue) {
        Ok(queue) => {
            if let Err(error) = queue.purge() {
                eprintln!("proctoring: the queue couldn't be deleted: {error}");
            }
        }
        Err(_) => eprintln!("proctoring: the queue is still in use, so it stays on disk"),
    }
}

/// The monitor's observations into the queue: one thread, so the rules see them in order.
fn spawn_pump(
    shared: Arc<ProctoringShared>,
    observations: Receiver<Observation>,
    clock: Clock,
) -> std::io::Result<ThreadHandle<()>> {
    std::thread::Builder::new()
        .name("hv-event-pump".into())
        .spawn(move || {
            let mut last_tick = Instant::now();
            loop {
                match observations.recv_timeout(Duration::from_secs(1)) {
                    Ok(observation) => shared.observe(&observation),
                    Err(RecvTimeoutError::Timeout) => {}
                    // Every watcher has stopped.
                    Err(RecvTimeoutError::Disconnected) => break,
                }
                if last_tick.elapsed() >= Duration::from_secs(1) {
                    shared.tick(clock());
                    last_tick = Instant::now();
                }
            }
        })
}

struct ProctoringRun {
    shared: Arc<ProctoringShared>,
    policy: Value,
    uploader: Arc<UploaderHandle>,
    watcher: tauri::async_runtime::JoinHandle<()>,
    /// Answers the server's snapshot requests while the session runs.
    snapshots: Option<tauri::async_runtime::JoinHandle<()>>,
    /// Answers the server's questions what the app is (ADR-0115).
    app_checks: Option<tauri::async_runtime::JoinHandle<()>>,
    /// Keeps the heartbeat's third eye current while the session runs.
    third_eye: tauri::async_runtime::JoinHandle<()>,
    monitor: Option<(MonitorHandle, ThreadHandle<()>)>,
    clock: Clock,
    /// A chaos drill's unplug (debug builds, `HV_CHAOS_UNPLUG`; ADR-0106), cancelled on drop.
    #[cfg(debug_assertions)]
    #[allow(dead_code)]
    chaos: Option<super::chaos::Unplug>,
}

impl ProctoringRun {
    /// Stops the watchers, closes the open periods, sends what's left (unless the server takes
    /// no more events) and stops the uploader. Returns the queue and whether it can go.
    async fn shutdown(self, mode: StopMode, session_closed: bool) -> (Arc<ProctoringShared>, bool) {
        let Self {
            shared,
            uploader,
            watcher,
            snapshots,
            app_checks,
            third_eye,
            monitor,
            clock,
            ..
        } = self;
        watcher.abort();
        let _ = watcher.await;
        // Awaited, so its hold on the queue is gone before the queue is purged.
        third_eye.abort();
        let _ = third_eye.await;
        for answering in [snapshots, app_checks].into_iter().flatten() {
            answering.abort();
        }
        if let Some((handle, pump)) = monitor {
            // Stopping joins the watcher threads; the pump ends when its channel closes.
            let _ = tauri::async_runtime::spawn_blocking(move || {
                handle.stop();
                let _ = pump.join();
            })
            .await;
        }
        let mut delivered = false;
        if !session_closed {
            shared.finish(clock());
            let wait = if mode == StopMode::Exit {
                FLUSH_ON_EXIT
            } else {
                FLUSH_ON_COMPLETE
            };
            delivered = uploader.flush(wait).await;
        }
        stop_event_uploader(uploader).await;
        (shared, session_closed || delivered)
    }
}

/// Waits for `told` to say `true`; `false` when nobody is left to say it.
async fn turned_true(told: &mut watch::Receiver<bool>) -> bool {
    told.wait_for(|yes| *yes).await.is_ok()
}

/// `UploaderHandle::stop` consumes the handle, which the watcher shared until it was aborted.
async fn stop_event_uploader(mut handle: Arc<UploaderHandle>) {
    for _ in 0..50 {
        match Arc::try_unwrap(handle) {
            Ok(handle) => {
                handle.stop().await;
                return;
            }
            Err(shared) => {
                handle = shared;
                tokio::time::sleep(Duration::from_millis(20)).await;
            }
        }
    }
}

// ---------------------------------------------------------------------------------------------
// Recording

/// Lets the uploader sign calls with the app's client and the interview's session token.
struct InterviewSession {
    session: Arc<SessionManager>,
    tokens: Arc<SessionTokens>,
    interview_id: String,
}

impl RecordingSession for InterviewSession {
    fn api(&self) -> &ApiClient {
        self.session.api()
    }

    fn token(&self) -> TokenFuture<'_> {
        Box::pin(
            async move { session_token(&self.session, &self.tokens, &self.interview_id).await },
        )
    }
}

/// Where the webview's camera and microphone segments go while an interview records.
pub(super) struct RecordingIntake {
    interview_id: String,
    store: Arc<SegmentStore>,
    /// The number of this run's first segment on each track.
    first_seqs: NextSeqs,
    /// Wakes the uploader after a segment is stored.
    wake: Arc<dyn Fn() + Send + Sync>,
}

impl RecordingIntake {
    /// Stores one segment the webview described with headers. The interview comes from here,
    /// never from the webview.
    async fn store(
        &self,
        header: impl Fn(&str) -> Option<String>,
        bytes: &[u8],
    ) -> CommandResult<StoredSegmentView> {
        let new = segment_from_headers(&self.interview_id, header).map_err(store_error)?;
        let store = self.store.clone();
        let plain = bytes.to_vec();
        let stored = tauri::async_runtime::spawn_blocking(move || store.put_as_new(new, &plain))
            .await
            .map_err(|error| CommandError::new("storage-failed", error.to_string()))?
            .map_err(store_error)?;
        (self.wake)();
        Ok(StoredSegmentView {
            track: stored.track.to_string(),
            seq: stored.seq,
            bytes: stored.bytes,
            state: stored.state.to_string(),
        })
    }
}

impl RecordingIntake {
    /// The numbers the camera and the microphone go on from when they start to record now: this
    /// run's first, or after what the track has used since.
    fn media_seqs(&self) -> Result<FirstSeqView, StoreError> {
        let next = |track: Track| -> Result<u64, StoreError> {
            let here = self.store.next_seq(&self.interview_id, track)?;
            Ok(here.max(self.first_seqs.of(&track.to_string())))
        };
        Ok(FirstSeqView {
            camera: next(Track::Camera)?,
            mic: next(Track::Mic)?,
        })
    }
}

fn store_error(error: StoreError) -> CommandError {
    match error {
        StoreError::Contract(why) => CommandError::new("invalid-segment", why),
        StoreError::Conflict(why) => CommandError::new("segment-conflict", why),
        other => CommandError::new("storage-failed", other.to_string()),
    }
}

/// A screen segment from the native recorder as the store takes it, or why it can't be.
pub(super) fn screen_segment(
    interview_id: &str,
    track: &str,
    seq: u64,
    started_at_ms: i64,
    duration_ms: u32,
) -> Result<NewSegment, String> {
    let track: Track = track.parse()?;
    if !track.is_screen() {
        return Err(format!("{track} isn't a screen track"));
    }
    Ok(NewSegment {
        interview_id: interview_id.to_owned(),
        track,
        seq,
        started_at_ms,
        duration_ms: duration_ms.max(1),
        container: Container::Mp4,
        codec: Codec::H264,
    })
}

/// `SCREEN_CAPTURE_STOPPED`: a display stopped recording.
pub(super) fn screen_stopped(track: &str, why: &str, now_ms: i64) -> EventDraft {
    EventDraft::new(EventName::ScreenCaptureStopped, Source::Screen, now_ms)
        .details(json!({ "track": track, "reason": why }))
}

/// What the app does about an upload event.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) enum Reaction {
    /// Tell the webview to stop recording this camera or microphone track.
    StopTrack(String),
    /// The cached session token was rejected; fetch a new one.
    ForgetToken,
    Nothing,
}

pub(super) fn react_to(event: &UploadEvent) -> Reaction {
    match event {
        UploadEvent::TrackRefused { track } if !track.is_screen() => {
            Reaction::StopTrack(track.to_string())
        }
        UploadEvent::Retrying { code, .. } if code == "token-invalid" => Reaction::ForgetToken,
        _ => Reaction::Nothing,
    }
}

/// Footage whose number was already taken is worth a line: it says a recorder counted wrong.
fn log_renumbered(event: &UploadEvent) {
    if let UploadEvent::Renumbered { track, from, to } = event {
        eprintln!("recording: {track} segment {from} was taken; it uploads as {to}");
    }
}

fn spawn_upload_watcher(
    mut events: broadcast::Receiver<UploadEvent>,
    tokens: Arc<SessionTokens>,
    interview_id: String,
    notify: Notify,
) -> tauri::async_runtime::JoinHandle<()> {
    tauri::async_runtime::spawn(async move {
        loop {
            match events.recv().await {
                Ok(event) => {
                    log_renumbered(&event);
                    match react_to(&event) {
                        Reaction::StopTrack(track) => notify(TRACK_REFUSED_EVENT, json!(track)),
                        Reaction::ForgetToken => tokens.forget(&interview_id),
                        Reaction::Nothing => {}
                    }
                }
                Err(broadcast::error::RecvError::Lagged(_)) => {}
                Err(broadcast::error::RecvError::Closed) => break,
            }
        }
    })
}

/// Stores each finished screen segment, encrypted, and wakes the uploader.
#[cfg(windows)]
struct ScreenSink {
    interview_id: String,
    store: Arc<SegmentStore>,
    /// Added to the recorder's own numbers, which start at 0 on each display.
    first_seqs: NextSeqs,
    wake: Arc<dyn Fn() + Send + Sync>,
    proctoring: Weak<ProctoringShared>,
    clock: Clock,
}

#[cfg(windows)]
impl hv_recorder::recorder::SegmentSink for ScreenSink {
    fn segment(&self, segment: hv_recorder::recorder::RecordedSegment) {
        // This runs on the recorder's finalizer thread, which `Recorder::stop` joins, so the
        // last segment is durable by the time the screen recorder has stopped.
        let seq = self.first_seqs.of(&segment.track) + segment.seq;
        let new = match screen_segment(
            &self.interview_id,
            &segment.track,
            seq,
            segment.started_at_ms,
            segment.duration_ms,
        ) {
            Ok(new) => new,
            Err(why) => {
                eprintln!("recording: a screen segment was dropped: {why}");
                return;
            }
        };
        match self.store.put_as_new(new, &segment.bytes) {
            Ok(_) => (self.wake)(),
            Err(error) => eprintln!(
                "recording: {} segment {seq} couldn't be stored: {error}",
                segment.track,
            ),
        }
    }

    fn display_failed(&self, track: &str, error: &str) {
        eprintln!("recording: {track} stopped: {error}");
        if let Some(shared) = self.proctoring.upgrade() {
            shared.set_screen_capturing(false, None);
            shared.append(vec![screen_stopped(
                track,
                "capture_failed",
                (self.clock)(),
            )]);
        }
    }
}

struct RecordingRun {
    uploader: Arc<RecordingUploader>,
    stop: watch::Sender<bool>,
    run: tauri::async_runtime::JoinHandle<()>,
    watcher: tauri::async_runtime::JoinHandle<()>,
    #[cfg(windows)]
    screen: Option<hv_recorder::recorder::Recorder>,
}

impl RecordingRun {
    fn recording_screen(&self) -> bool {
        #[cfg(windows)]
        {
            self.screen.is_some()
        }
        #[cfg(not(windows))]
        {
            false
        }
    }
}

// ---------------------------------------------------------------------------------------------
// The service

struct Live {
    about: Arc<AboutApp>,
    session: Arc<SessionManager>,
    tokens: Arc<SessionTokens>,
    /// `None` when the store couldn't be opened: recording is then unavailable.
    store: Option<Arc<SegmentStore>>,
    proctoring_root: PathBuf,
}

struct Active {
    interview_id: String,
    notify: Notify,
    proctoring: Option<ProctoringRun>,
    recording: Option<RecordingRun>,
}

impl Active {
    fn view(&self) -> ServicesStarted {
        ServicesStarted {
            proctoring: self.proctoring.is_some(),
            monitoring: self
                .proctoring
                .as_ref()
                .is_some_and(|run| run.monitor.is_some()),
            recording: self.recording.is_some(),
            screen: self
                .recording
                .as_ref()
                .is_some_and(RecordingRun::recording_screen),
            policy: self.proctoring.as_ref().map(|run| run.policy.clone()),
            problems: Vec::new(),
        }
    }
}

struct Inner {
    live: Option<Live>,
    /// Held while starting or stopping, so two calls (React runs effects twice in development)
    /// can't start two of everything.
    active: tokio::sync::Mutex<Option<Active>>,
    /// The hot paths (face events, segments) don't wait for `active`.
    proctoring: Mutex<Option<Arc<ProctoringShared>>>,
    recording: Mutex<Option<Arc<RecordingIntake>>>,
    /// Interviews whose leftover segments are uploading.
    draining: Arc<Drains>,
    /// Ends every background upload (sign-out, exit). Replaced by a fresh channel when it fires,
    /// so uploads started afterwards aren't born stopped.
    background_stop: Mutex<watch::Sender<bool>>,
    /// Camera frames the webview owes the snapshot answerer.
    camera_frames: Arc<CameraFrames>,
    /// The cap every recording upload shares (Q136).
    uploads: UploadLimit,
}

/// How to stop a running upload, and how to know it has ended.
type RunningDrain = (watch::Sender<bool>, watch::Receiver<()>);

/// The leftover uploads running in the background, at most one per interview. One is stopped,
/// and waited for, before its interview records again (a rejoin after a restart): two uploaders
/// on the same segments trip over each other and both end.
#[derive(Default)]
struct Drains {
    running: Mutex<HashMap<String, RunningDrain>>,
}

/// One background upload: `stop` turns true when it must end; dropping it says it has.
struct Drain {
    drains: Arc<Drains>,
    interview_id: String,
    stop: watch::Receiver<bool>,
    _done: watch::Sender<()>,
}

impl Drop for Drain {
    fn drop(&mut self) {
        lock(&self.drains.running).remove(&self.interview_id);
    }
}

impl Drains {
    /// `None` while one already runs for the interview.
    fn begin(self: &Arc<Self>, interview_id: &str) -> Option<Drain> {
        let mut running = lock(&self.running);
        if running.contains_key(interview_id) {
            return None;
        }
        let (stop_sender, stop) = watch::channel(false);
        let (done, done_receiver) = watch::channel(());
        running.insert(interview_id.to_owned(), (stop_sender, done_receiver));
        Some(Drain {
            drains: self.clone(),
            interview_id: interview_id.to_owned(),
            stop,
            _done: done,
        })
    }

    fn any(&self) -> bool {
        !lock(&self.running).is_empty()
    }

    /// Stops the interview's upload, if one runs, and returns once it has ended.
    async fn end(&self, interview_id: &str) {
        let done = lock(&self.running).get(interview_id).map(|(stop, done)| {
            let _ = stop.send(true);
            done.clone()
        });
        if let Some(mut done) = done {
            // Nothing is ever sent: this returns when the other side is dropped.
            let _ = done.changed().await;
        }
    }
}

/// The interview services. Cheap to clone.
#[derive(Clone)]
pub struct Services {
    inner: Arc<Inner>,
}

impl Services {
    fn with(live: Option<Live>) -> Self {
        Self {
            inner: Arc::new(Inner {
                live,
                active: tokio::sync::Mutex::new(None),
                proctoring: Mutex::new(None),
                recording: Mutex::new(None),
                draining: Arc::default(),
                background_stop: Mutex::new(watch::channel(false).0),
                camera_frames: Arc::new(CameraFrames::default()),
                uploads: UploadLimit::default(),
            }),
        }
    }

    /// The cap on the recordings' uploads: the interview's while one runs.
    pub fn uploads(&self) -> &UploadLimit {
        &self.inner.uploads
    }

    /// An uploader under the shared cap: this interview's, or one finishing an earlier one's.
    fn recording_uploader(
        &self,
        session: Arc<dyn RecordingSession>,
        store: Arc<SegmentStore>,
    ) -> Result<Arc<RecordingUploader>, String> {
        RecordingUploader::with_bandwidth(
            session,
            store,
            RecordingUploaderConfig::default(),
            self.inner.uploads.bandwidth(),
        )
        .map(Arc::new)
        .map_err(|error| error.to_string())
    }

    /// For the stub: every call succeeds and nothing starts.
    pub fn disabled() -> Self {
        Self::with(None)
    }

    /// Opens the segment store (and logs what a crash left behind to repair).
    pub fn live(
        about: Arc<AboutApp>,
        data_dir: &Path,
        session: Arc<SessionManager>,
        tokens: Arc<SessionTokens>,
    ) -> Self {
        let store = match SegmentStore::open(
            data_dir.join("recordings"),
            Vault::new(data_dir.join("vault")),
        ) {
            Ok((store, recovery)) => {
                if recovery != hv_segment_store::Recovery::default() {
                    eprintln!("recording: the store recovered after a crash: {recovery:?}");
                }
                Some(Arc::new(store))
            }
            Err(error) => {
                eprintln!("recording: the segment store couldn't be opened: {error}");
                None
            }
        };
        Self::with(Some(Live {
            about,
            session,
            tokens,
            store,
            proctoring_root: data_dir.join("proctoring"),
        }))
    }

    /// Starts whatever isn't running yet for `interview_id`: the proctor session with its
    /// monitor, and recording. Safe to call again (it fills in what failed before).
    pub async fn start(
        &self,
        notify: Notify,
        interview_id: &str,
        startup_integrity: Vec<(String, Option<String>)>,
        third_eye: ThirdEyeWatch,
        records_screen: bool,
    ) -> CommandResult<ServicesStarted> {
        check_interview_id(interview_id)?;
        let Some(live) = self.inner.live.as_ref() else {
            return Ok(ServicesStarted::default());
        };
        let mut guard = self.inner.active.lock().await;
        if guard
            .as_ref()
            .is_some_and(|active| active.interview_id != interview_id)
        {
            return Err(CommandError::new("services-busy", None));
        }
        let token = session_token(&live.session, &live.tokens, interview_id).await?;
        let active = guard.get_or_insert_with(|| Active {
            interview_id: interview_id.to_owned(),
            notify: notify.clone(),
            proctoring: None,
            recording: None,
        });
        active.notify = notify;
        let mut problems = Vec::new();

        if active.proctoring.is_none() {
            match self
                .start_proctoring(
                    live,
                    interview_id,
                    &token,
                    startup_integrity,
                    active.notify.clone(),
                    third_eye,
                )
                .await
            {
                Ok(run) => {
                    *lock(&self.inner.proctoring) = Some(run.shared.clone());
                    active.proctoring = Some(run);
                }
                Err(error) => problems.push(Problem::new("proctoring", &error)),
            }
        }
        if active.recording.is_none() {
            let shared = active.proctoring.as_ref().map(|run| run.shared.clone());
            match self
                .start_recording(
                    live,
                    interview_id,
                    active.notify.clone(),
                    shared,
                    records_screen,
                )
                .await
            {
                Ok(run) => active.recording = Some(run),
                Err(error) => problems.push(Problem::new("recording", &error)),
            }
        }
        let mut view = active.view();
        view.problems = problems;
        Ok(view)
    }

    async fn start_proctoring(
        &self,
        live: &Live,
        interview_id: &str,
        token: &str,
        startup_integrity: Vec<(String, Option<String>)>,
        notify: Notify,
        third_eye: ThirdEyeWatch,
    ) -> CommandResult<ProctoringRun> {
        let policy: SessionPolicy =
            open_session(live.session.api(), token, interview_id, &live.about.version).await?;
        let queue = EventQueue::open(&live.proctoring_root, &policy.proctor_session_id)
            .map_err(|error| CommandError::new("proctoring-storage", error.to_string()))?;
        if let Some(acked_through) = policy.acked_through
            && let Err(error) = queue.record_ack(acked_through)
        {
            eprintln!("proctoring: the server's acknowledgement couldn't be saved: {error}");
        }
        let shared = Arc::new(ProctoringShared::new(
            Arc::new(queue),
            DeviceRules::from_policy(&policy),
        ));

        let status = {
            let shared = shared.clone();
            Arc::new(move || shared.device_status())
        };
        let uploader = Arc::new(hv_event_queue::Uploader::spawn(
            live.session.clone(),
            shared.queue.clone(),
            policy.proctor_session_id.clone(),
            token.to_owned(),
            status,
            EventUploaderConfig::from_policy(&policy),
        ));

        let clock: Clock = {
            let session = live.session.clone();
            Arc::new(move || session.api().server_now_ms())
        };
        let config = MonitorConfig {
            watch: policy.monitor_watch(),
            clock: clock.clone(),
            startup_integrity,
            ..MonitorConfig::default()
        };
        let monitor = match Monitor::start(config) {
            Ok((handle, observations)) => {
                match spawn_pump(shared.clone(), observations, clock.clone()) {
                    Ok(pump) => Some((handle, pump)),
                    Err(error) => {
                        eprintln!("proctoring: the event pump couldn't start: {error}");
                        handle.stop();
                        None
                    }
                }
            }
            Err(error) => {
                eprintln!("proctoring: native monitoring couldn't start: {error}");
                None
            }
        };

        let snapshots = self.spawn_snapshot_answerer(
            live,
            interview_id,
            &policy.proctor_session_id,
            &uploader,
            notify,
        );
        let app_checks = uploader.app_checks().map(|questions| {
            tauri::async_runtime::spawn(answer_questions(
                questions,
                live.session.clone(),
                live.tokens.clone(),
                live.about.clone(),
                interview_id.to_owned(),
            ))
        });
        let third_eye = {
            let shared = shared.clone();
            tauri::async_runtime::spawn(watch_third_eye(
                live.session.clone(),
                live.tokens.clone(),
                interview_id.to_owned(),
                third_eye,
                move |value| shared.set_third_eye(value),
            ))
        };
        let watcher = self.spawn_session_watcher(live, interview_id, uploader.clone());
        #[cfg(debug_assertions)]
        let chaos = super::chaos::plan_from_env().and_then(|plan| {
            let (observer, active, clock) = (shared.clone(), shared.clone(), clock.clone());
            super::chaos::spawn(
                plan,
                move || clock(),
                move |kind| active.active_device(kind),
                move |observation| observer.observe(observation),
            )
        });
        Ok(ProctoringRun {
            #[cfg(debug_assertions)]
            chaos,
            shared,
            // The checks switch the camera's gaze and phone looks on (B4b-3, ADR-0054).
            policy: json!({
                "thresholds": policy.thresholds,
                "accommodations": policy.accommodations,
                "checks": policy.checks,
            }),
            uploader,
            watcher,
            snapshots,
            app_checks,
            third_eye,
            monitor,
            clock,
        })
    }

    /// The heartbeat's third eye while a proctor session runs.
    pub fn third_eye_value(&self) -> Option<&'static str> {
        lock(&self.inner.proctoring)
            .as_ref()
            .map(|shared| shared.third_eye())
    }

    /// Answers the server's snapshot requests (screen here, camera from the webview) for as
    /// long as the proctor session runs; `None` when the blob client couldn't be built.
    fn spawn_snapshot_answerer(
        &self,
        live: &Live,
        interview_id: &str,
        proctor_session_id: &str,
        uploader: &Arc<UploaderHandle>,
        notify: Notify,
    ) -> Option<tauri::async_runtime::JoinHandle<()>> {
        let requests = uploader.snapshot_requests()?;
        // Plain HTTP only to a loopback blob emulator, and only in debug builds.
        let blob = match BlobClient::new(cfg!(debug_assertions)) {
            Ok(blob) => blob,
            Err(error) => {
                eprintln!("proctoring: snapshots are off: {error}");
                return None;
            }
        };
        let pictures = Arc::new(LivePictures {
            notify,
            frames: self.inner.camera_frames.clone(),
        });
        let answers = Arc::new(LiveAnswers {
            session: live.session.clone(),
            tokens: live.tokens.clone(),
            interview_id: interview_id.to_owned(),
            proctor_session_id: proctor_session_id.to_owned(),
            blob,
        });
        let time = Arc::new(LiveTime {
            session: live.session.clone(),
        });
        let release: Release = {
            let uploader = uploader.clone();
            Arc::new(move |request_id: &str| uploader.release_snapshot(request_id))
        };
        Some(tauri::async_runtime::spawn(answer_all(
            requests, pictures, answers, time, release,
        )))
    }

    /// The webview's camera frame for a snapshot request Rust made.
    pub fn deliver_snapshot(&self, request_id: &str, jpeg: &[u8]) -> CommandResult<()> {
        self.inner
            .camera_frames
            .deliver(request_id, jpeg)
            .map_err(|code| CommandError::new(code, None))
    }

    /// Follows the event uploader: a rejected session token is replaced, and an interview that is
    /// over at the server (409) ends the monitoring.
    fn spawn_session_watcher(
        &self,
        live: &Live,
        interview_id: &str,
        uploader: Arc<UploaderHandle>,
    ) -> tauri::async_runtime::JoinHandle<()> {
        let services = self.clone();
        let session = live.session.clone();
        let tokens = live.tokens.clone();
        let interview_id = interview_id.to_owned();
        let mut state = uploader.subscribe();
        let mut over = uploader.session_over();
        tauri::async_runtime::spawn(async move {
            loop {
                tokio::select! {
                    changed = state.changed() => if changed.is_err() { return },
                    true = turned_true(&mut over) => {
                        if *state.borrow() != UploadState::Closed {
                            // The interview's screen is told as well, and stops everything in
                            // order, with the camera's last events.
                            tokio::time::sleep(LEFT_TO_THE_SCREEN).await;
                        }
                        let refused = *state.borrow() == UploadState::Closed;
                        // Not awaited here: shutting down aborts this very task.
                        tauri::async_runtime::spawn(async move {
                            services.proctoring_over(refused).await;
                        });
                        return;
                    }
                }
                let current = state.borrow_and_update().clone();
                match current {
                    UploadState::Retrying { code, .. } if code == "token-invalid" => {
                        tokens.forget(&interview_id);
                        if let Ok(token) = session_token(&session, &tokens, &interview_id).await {
                            uploader.set_token(token);
                        }
                    }
                    _ => {}
                }
            }
        })
    }

    /// The interview is over at the server: stop watching, send the last events unless they are
    /// `refused` as well, and delete the queue. What couldn't be sent stays on disk.
    async fn proctoring_over(&self, refused: bool) {
        let mut guard = self.inner.active.lock().await;
        let Some(run) = guard.as_mut().and_then(|active| active.proctoring.take()) else {
            return;
        };
        *lock(&self.inner.proctoring) = None;
        let (shared, done) = run.shutdown(StopMode::Complete, refused).await;
        if done {
            purge(shared);
        }
    }

    async fn start_recording(
        &self,
        live: &Live,
        interview_id: &str,
        notify: Notify,
        proctoring: Option<Arc<ProctoringShared>>,
        records_screen: bool,
    ) -> CommandResult<RecordingRun> {
        let store = live
            .store
            .clone()
            .ok_or_else(|| CommandError::new("recording-unavailable", None))?;
        let session = Arc::new(InterviewSession {
            session: live.session.clone(),
            tokens: live.tokens.clone(),
            interview_id: interview_id.to_owned(),
        });
        let uploader = self
            .recording_uploader(session, store.clone())
            .map_err(|error| CommandError::new("recording-unavailable", error))?;
        // Back in an interview whose earlier part still uploads: this run's uploader takes that
        // over. Left alone, it would drop the interview's key once it is done.
        self.inner.draining.end(interview_id).await;
        self.inner.uploads.begin();
        let wake: Arc<dyn Fn() + Send + Sync> = {
            let uploader = uploader.clone();
            Arc::new(move || uploader.wake())
        };
        // Before the recorders start: a rejoined interview goes on after its used numbers.
        let first_seqs = uploader
            .next_seqs(interview_id)
            .await
            .map_err(|error| CommandError::new("recording-unavailable", error.to_string()))?;

        // Subscribe before the loop starts, so no event is missed.
        let watcher = spawn_upload_watcher(
            uploader.subscribe(),
            live.tokens.clone(),
            interview_id.to_owned(),
            notify,
        );
        let (stop, stop_receiver) = watch::channel(false);
        let run = {
            let uploader = uploader.clone();
            let interview_id = interview_id.to_owned();
            tauri::async_runtime::spawn(async move {
                if let Err(error) = uploader.run(&interview_id, stop_receiver).await {
                    eprintln!("recording: the uploader stopped: {error}");
                }
            })
        };

        #[cfg(windows)]
        let screen = if records_screen {
            self.start_screen(
                live,
                interview_id,
                &store,
                (first_seqs.clone(), wake.clone()),
                proctoring.as_ref(),
            )
            .await
        } else {
            None
        };
        #[cfg(not(windows))]
        let _ = (&proctoring, records_screen);

        *lock(&self.inner.recording) = Some(Arc::new(RecordingIntake {
            interview_id: interview_id.to_owned(),
            store,
            first_seqs,
            wake,
        }));
        Ok(RecordingRun {
            uploader,
            stop,
            run,
            watcher,
            #[cfg(windows)]
            screen,
        })
    }

    /// Starts recording every display. A failure is reported as `SCREEN_CAPTURE_STOPPED`; the
    /// camera and microphone still record.
    #[cfg(windows)]
    async fn start_screen(
        &self,
        live: &Live,
        interview_id: &str,
        store: &Arc<SegmentStore>,
        (first_seqs, wake): (NextSeqs, Arc<dyn Fn() + Send + Sync>),
        proctoring: Option<&Arc<ProctoringShared>>,
    ) -> Option<hv_recorder::recorder::Recorder> {
        let clock: Clock = {
            let session = live.session.clone();
            Arc::new(move || session.api().server_now_ms())
        };
        let sink = Arc::new(ScreenSink {
            interview_id: interview_id.to_owned(),
            store: store.clone(),
            first_seqs,
            wake,
            proctoring: proctoring.map_or_else(Weak::new, Arc::downgrade),
            clock: clock.clone(),
        });
        let started = tauri::async_runtime::spawn_blocking(move || {
            hv_recorder::recorder::Recorder::start(
                hv_recorder::recorder::RecorderConfig::default(),
                sink,
                clock,
            )
            .map_err(|error| error.to_string())
        })
        .await;
        let failure = match started {
            Ok(Ok(recorder)) => {
                if let Some(shared) = proctoring {
                    let displays = u32::try_from(recorder.tracks().len()).ok();
                    shared.set_screen_capturing(true, displays);
                }
                return Some(recorder);
            }
            Ok(Err(error)) => error,
            Err(error) => error.to_string(),
        };
        eprintln!("recording: the screen recorder couldn't start: {failure}");
        if let Some(shared) = proctoring {
            shared.set_screen_capturing(false, None);
            shared.append(vec![screen_stopped(
                "screen-1",
                "start_failed",
                live.session.api().server_now_ms(),
            )]);
        }
        None
    }

    /// Ends the services for the running interview: the monitor and the event queue first (so
    /// the last events go out while the proctor session is open), then the screen recorder.
    /// The remaining segments upload in the background, or at the next launch (PRD §51).
    pub async fn stop(&self, mode: StopMode) {
        let mut guard = self.inner.active.lock().await;
        let Some(active) = guard.take() else {
            return;
        };
        let Active {
            interview_id,
            notify,
            proctoring,
            recording,
        } = active;
        // The webview normally stopped its camera and microphone recording before asking.
        notify(STOP_MEDIA_EVENT, Value::Null);
        *lock(&self.inner.proctoring) = None;

        // The screen stops being recorded at once: ending the monitoring can take a minute on a
        // slow connection, and nothing after the interview is ours to record.
        #[cfg(windows)]
        let recording = match recording {
            Some(mut run) => {
                if let Some(recorder) = run.screen.take() {
                    // Joins the display threads: the last segments are stored when it returns.
                    let _ = tauri::async_runtime::spawn_blocking(move || recorder.stop()).await;
                }
                Some(run)
            }
            None => None,
        };
        let mut remains = None;
        if let Some(run) = proctoring {
            remains = Some(run.shutdown(mode, false).await);
        }
        if let Some(run) = recording {
            self.stop_recording(&interview_id, run, mode).await;
        }
        if let Some((shared, true)) = remains {
            purge(shared);
        }
    }

    async fn stop_recording(&self, interview_id: &str, run: RecordingRun, mode: StopMode) {
        let RecordingRun {
            uploader,
            stop,
            run: loop_handle,
            watcher,
            #[cfg(windows)]
            screen,
        } = run;
        #[cfg(windows)]
        if let Some(recorder) = screen {
            // Joins the display threads: the last screen segments are stored when it returns.
            let _ = tauri::async_runtime::spawn_blocking(move || recorder.stop()).await;
        }
        // The conversation is over: what is left uploads at full speed.
        self.inner.uploads.end();
        let _ = stop.send(true);
        let _ = loop_handle.await;
        watcher.abort();
        let _ = watcher.await;
        // Late segments from the webview are refused from here on.
        *lock(&self.inner.recording) = None;
        if mode == StopMode::Complete {
            self.spawn_drain(interview_id, uploader);
        }
    }

    /// Whether an ended interview is still being stopped or uploaded.
    fn finishing(&self) -> bool {
        // The lock is held while the services stop; the upload starts at the end of that.
        self.inner.active.try_lock().is_err() || self.inner.draining.any()
    }

    /// Keeps the app running, out of sight, until what is left has been uploaded, for at most
    /// `limit`: a candidate who closes the app after the interview rarely opens it again.
    /// `None` when there is nothing to wait for.
    pub fn finish_uploads(&self, limit: Duration) -> Option<impl Future<Output = ()> + use<>> {
        if !self.finishing() {
            return None;
        }
        let services = self.clone();
        Some(async move {
            let _ = tokio::time::timeout(limit, async {
                while services.finishing() {
                    tokio::time::sleep(Duration::from_millis(500)).await;
                }
            })
            .await;
        })
    }

    /// Uploads everything of `interview_id` that's still pending, then forgets its key.
    fn spawn_drain(&self, interview_id: &str, uploader: Arc<RecordingUploader>) {
        let Some(live) = self.inner.live.as_ref() else {
            return;
        };
        let Some(mut drain) = self.inner.draining.begin(interview_id) else {
            return;
        };
        let inner = self.inner.clone();
        let store = live.store.clone();
        let tokens = live.tokens.clone();
        let interview_id = interview_id.to_owned();
        let mut stop = lock(&self.inner.background_stop).subscribe();
        let mut events = uploader.subscribe();
        tauri::async_runtime::spawn(async move {
            tokio::select! {
                result = uploader.drain(&interview_id) => match result {
                    Ok(()) => {
                        let records_again = lock(&inner.recording)
                            .as_ref()
                            .is_some_and(|intake| intake.interview_id == interview_id);
                        if let Some(store) = store.filter(|_| !records_again) {
                            match store.forget_interview(&interview_id) {
                                Ok(_) => tokens.forget(&interview_id),
                                Err(error) => eprintln!("recording: the key couldn't be dropped: {error}"),
                            }
                        }
                    }
                    Err(error) => eprintln!("recording: the upload stopped: {error}"),
                },
                _ = stop.wait_for(|stopped| *stopped) => {}
                _ = drain.stop.wait_for(|stopped| *stopped) => {}
            }
            while let Ok(event) = events.try_recv() {
                log_renumbered(&event);
            }
            drop(drain);
        });
    }

    /// After sign-in: uploads what an earlier run (a crash, a closed laptop) left behind.
    pub fn resume_pending(&self) {
        let Some(live) = self.inner.live.as_ref() else {
            return;
        };
        let Some(store) = live.store.as_ref() else {
            return;
        };
        let pending = match store.interviews_with_pending() {
            Ok(pending) => pending,
            Err(error) => {
                eprintln!("recording: the pending interviews couldn't be listed: {error}");
                return;
            }
        };
        let running = lock(&self.inner.recording)
            .as_ref()
            .map(|intake| intake.interview_id.clone());
        for interview_id in pending {
            if running.as_deref() == Some(interview_id.as_str()) {
                continue;
            }
            let session = Arc::new(InterviewSession {
                session: live.session.clone(),
                tokens: live.tokens.clone(),
                interview_id: interview_id.clone(),
            });
            match self.recording_uploader(session, store.clone()) {
                Ok(uploader) => self.spawn_drain(&interview_id, uploader),
                Err(error) => eprintln!("recording: the uploader couldn't be built: {error}"),
            }
        }
    }

    /// Ends the background uploads (sign-out). The segments stay on disk for the next sign-in.
    pub fn cancel_background(&self) {
        let fired = std::mem::replace(
            &mut *lock(&self.inner.background_stop),
            watch::channel(false).0,
        );
        let _ = fired.send(true);
    }

    pub fn enqueue_face_event(&self, event: FaceEvent) -> CommandResult<u64> {
        let shared = lock(&self.inner.proctoring)
            .clone()
            .ok_or_else(|| CommandError::new("proctoring-inactive", None))?;
        shared.enqueue(event)
    }

    /// The camera and microphone in use. Nothing to do while proctoring isn't running.
    pub fn set_devices(&self, camera: Option<String>, mic: Option<String>) -> CommandResult<()> {
        let shared = lock(&self.inner.proctoring).clone();
        match shared {
            Some(shared) => shared.set_devices(camera, mic),
            None => Ok(()),
        }
    }

    /// Server time minus this PC's time, for stamping camera and microphone segments.
    pub async fn clock_offset_ms(&self) -> i64 {
        let Some(live) = self.inner.live.as_ref() else {
            return 0;
        };
        let api = live.session.api();
        if api.clock().is_none() {
            let _ = api.sync_clock().await;
        }
        api.clock().map_or(0, |sample| sample.offset_ms)
    }

    /// The numbers the webview's next recordings start with (0 while nothing records). Asked each
    /// time they start, so one that starts twice in a run doesn't count from the same number.
    pub fn first_media_seqs(&self) -> CommandResult<FirstSeqView> {
        lock(&self.inner.recording)
            .clone()
            .map_or(Ok(FirstSeqView::default()), |intake| intake.media_seqs())
            .map_err(store_error)
    }

    /// Stores a camera or microphone segment from the webview.
    pub async fn store_segment(
        &self,
        header: impl Fn(&str) -> Option<String>,
        bytes: &[u8],
    ) -> CommandResult<StoredSegmentView> {
        let intake = lock(&self.inner.recording)
            .clone()
            .ok_or_else(|| CommandError::new("recording-inactive", None))?;
        intake.store(header, bytes).await
    }

    /// When the app exits: stop everything quickly; what's pending uploads at the next launch.
    pub fn stop_for_exit(&self) {
        self.cancel_background();
        // `block_on` panics on a thread that already drives a runtime, and this is also called
        // from one (the updater's before-exit hook), so wait for the stop on a thread of its own.
        std::thread::scope(|scope| {
            let _ = scope
                .spawn(|| tauri::async_runtime::block_on(self.stop(StopMode::Exit)))
                .join();
        });
    }
}

#[cfg(test)]
mod tests {
    use std::sync::atomic::{AtomicUsize, Ordering};

    use hv_segment_store::SegmentState;
    use serde_json::json;

    use super::*;

    const INTERVIEW: &str = "0192f3a4-5b6c-7d8e-9fa0-b1c2d3e4f5a6";

    /// A fresh directory under the system temp dir, removed on drop.
    struct TempDir(PathBuf);

    impl TempDir {
        fn new() -> Self {
            static NEXT: AtomicUsize = AtomicUsize::new(0);
            let dir = std::env::temp_dir().join(format!(
                "hv-app-test-{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            std::fs::create_dir_all(&dir).expect("temp dir");
            Self(dir)
        }
    }

    impl Drop for TempDir {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn open_store(dir: &TempDir) -> Arc<SegmentStore> {
        let (store, _) =
            SegmentStore::open(dir.0.join("recordings"), Vault::new(dir.0.join("vault")))
                .expect("store opens");
        Arc::new(store)
    }

    fn shared(dir: &TempDir) -> Arc<ProctoringShared> {
        let queue = EventQueue::open(&dir.0.join("proctoring"), "session-1").expect("queue");
        let policy: SessionPolicy = serde_json::from_value(json!({
            "proctor_session_id": "session-1", "policy_version": 1
        }))
        .expect("policy");
        Arc::new(ProctoringShared::new(
            Arc::new(queue),
            DeviceRules::from_policy(&policy),
        ))
    }

    fn face_event() -> FaceEvent {
        serde_json::from_value(json!({
            "event": "FACE_ABSENT", "source": "camera",
            "started_at": "2026-10-12T05:01:02.120Z", "duration_ms": 5000,
            "confidence": 0.9, "details": { "phase": "started" }
        }))
        .expect("event")
    }

    fn camera_headers(seq: &str) -> impl Fn(&str) -> Option<String> + use<> {
        let seq = seq.to_owned();
        move |name| {
            Some(match name {
                "x-hv-track" => "camera".to_owned(),
                "x-hv-seq" => seq.clone(),
                "x-hv-started-at-ms" => "1760245400123".to_owned(),
                "x-hv-duration-ms" => "10000".to_owned(),
                "x-hv-container" => "mp4".to_owned(),
                "x-hv-codec" => "h264".to_owned(),
                _ => return None,
            })
        }
    }

    #[test]
    fn a_face_event_is_queued_with_the_next_seq() {
        let dir = TempDir::new();
        let shared = shared(&dir);
        assert_eq!(shared.enqueue(face_event()).expect("queued"), 1);
        assert_eq!(shared.enqueue(face_event()).expect("queued"), 2);
        let queued = shared.queue.pending(0, 10);
        assert_eq!(queued.len(), 2);
        assert_eq!(queued[0].event, EventName::FaceAbsent);
        assert_eq!(queued[0].started_at, "2026-10-12T05:01:02.120Z");
    }

    #[test]
    fn reported_devices_feed_the_heartbeat() {
        let dir = TempDir::new();
        let shared = shared(&dir);
        assert_eq!(shared.device_status().camera, "starting");
        shared
            .set_devices(Some("Integrated Camera".into()), Some(String::new()))
            .expect("devices");
        let status = shared.device_status();
        assert_eq!((status.camera.as_str(), status.mic.as_str()), ("on", "on"));
        shared.set_devices(None, None).expect("devices");
        assert_eq!(shared.device_status().camera, "off");
        assert_eq!(
            shared
                .set_devices(Some("bad\nlabel".into()), None)
                .unwrap_err()
                .code,
            "invalid-device"
        );
    }

    #[tokio::test]
    async fn a_leftover_upload_ends_before_its_interview_records_again() {
        let drains = Arc::new(Drains::default());
        let mut drain = drains.begin(INTERVIEW).expect("the first");
        assert!(drains.begin(INTERVIEW).is_none(), "one per interview");
        let ended = Arc::new(AtomicUsize::new(0));
        let task = {
            let ended = ended.clone();
            tokio::spawn(async move {
                let _ = drain.stop.wait_for(|stopped| *stopped).await;
                tokio::time::sleep(std::time::Duration::from_millis(20)).await;
                ended.fetch_add(1, Ordering::SeqCst);
                drop(drain);
            })
        };
        assert!(drains.any());
        drains.end(INTERVIEW).await;
        assert!(!drains.any());
        assert_eq!(ended.load(Ordering::SeqCst), 1, "waited for it");
        drains.end(INTERVIEW).await; // nothing runs: returns at once
        assert!(drains.begin(INTERVIEW).is_some());
        task.await.expect("the upload");
    }

    #[test]
    fn a_stopped_screen_shows_in_the_heartbeat() {
        let dir = TempDir::new();
        let shared = shared(&dir);
        assert_eq!(shared.device_status().screen, "starting");
        shared.set_screen_capturing(true, Some(2));
        let status = shared.device_status();
        assert_eq!((status.screen.as_str(), status.displays), ("capturing", 2));
        shared.set_screen_capturing(false, None);
        assert_eq!(shared.device_status().screen, "stopped");
    }

    #[test]
    fn a_closed_sessions_queue_is_deleted() {
        let dir = TempDir::new();
        let shared = shared(&dir);
        shared.enqueue(face_event()).expect("queued");
        let queue_dir = shared.queue.dir().to_owned();
        assert!(queue_dir.exists());
        purge(shared);
        assert!(!queue_dir.exists());
    }

    #[test]
    fn a_queue_still_in_use_is_left_alone() {
        let dir = TempDir::new();
        let shared = shared(&dir);
        let queue_dir = shared.queue.dir().to_owned();
        let other = shared.clone();
        purge(shared);
        assert!(queue_dir.exists());
        drop(other);
    }

    #[test]
    fn a_display_failure_is_a_screen_capture_stopped_event() {
        let draft = screen_stopped("screen-2", "capture_failed", 1_760_245_400_123);
        assert_eq!(draft.event, EventName::ScreenCaptureStopped);
        assert_eq!(draft.source, Source::Screen);
        assert_eq!(draft.started_at_ms, 1_760_245_400_123);
        assert_eq!(draft.details["track"], "screen-2");
    }

    #[test]
    fn screen_segments_become_mp4_h264_rows() {
        let new = screen_segment(INTERVIEW, "screen-2", 7, 1_760_245_400_123, 10_000).expect("ok");
        assert_eq!(new.track, Track::Screen(2));
        assert_eq!((new.container, new.codec), (Container::Mp4, Codec::H264));
        assert_eq!((new.seq, new.duration_ms), (7, 10_000));
        assert!(screen_segment(INTERVIEW, "camera", 0, 0, 1).is_err());
        assert!(screen_segment(INTERVIEW, "screen-0", 0, 0, 1).is_err());
        // A zero-length segment is stored as one millisecond, which the contract allows.
        assert_eq!(
            screen_segment(INTERVIEW, "screen-1", 0, 0, 0)
                .expect("ok")
                .duration_ms,
            1
        );
    }

    #[test]
    fn upload_events_are_mapped_to_what_the_app_does() {
        assert_eq!(
            react_to(&UploadEvent::TrackRefused {
                track: Track::Camera
            }),
            Reaction::StopTrack("camera".into())
        );
        // The screen is the native recorder's; there is no webview track to stop.
        assert_eq!(
            react_to(&UploadEvent::TrackRefused {
                track: Track::Screen(1)
            }),
            Reaction::Nothing
        );
        assert_eq!(
            react_to(&UploadEvent::Retrying {
                track: Track::Mic,
                seq: 3,
                code: "token-invalid".into(),
                delay: Duration::from_secs(1),
            }),
            Reaction::ForgetToken
        );
        assert_eq!(
            react_to(&UploadEvent::Acknowledged {
                track: Track::Mic,
                seq: 3
            }),
            Reaction::Nothing
        );
    }

    /// An uploader's session that never has a token: these tests only look at its cap.
    struct NoSession;

    impl RecordingSession for NoSession {
        fn api(&self) -> &hv_api_client::ApiClient {
            unreachable!("nothing is uploaded")
        }

        fn token(&self) -> TokenFuture<'_> {
            unreachable!("nothing is uploaded")
        }
    }

    #[test]
    fn what_the_webview_says_reaches_every_uploader_while_the_interview_runs() {
        let dir = TempDir::new();
        let store = open_store(&dir);
        let services = Services::disabled();
        let uploader = || {
            services
                .recording_uploader(Arc::new(NoSession), store.clone())
                .expect("uploader")
        };
        // One finishing yesterday's interview, and this interview's.
        let (earlier, now) = (uploader(), uploader());
        assert_eq!(earlier.bandwidth().limit(), None);
        services.uploads().begin();
        services.uploads().want(Some(1_600));
        assert_eq!(earlier.bandwidth().limit(), Some(200_000));
        assert_eq!(now.bandwidth().limit(), Some(200_000));
        services.uploads().end();
        assert_eq!(now.bandwidth().limit(), None);
    }

    #[tokio::test]
    async fn a_camera_segment_is_stored_for_the_interview_rust_knows() {
        let dir = TempDir::new();
        let store = open_store(&dir);
        let woken = Arc::new(AtomicUsize::new(0));
        let intake = RecordingIntake {
            interview_id: INTERVIEW.to_owned(),
            store: store.clone(),
            first_seqs: NextSeqs::default(),
            wake: {
                let woken = woken.clone();
                Arc::new(move || {
                    woken.fetch_add(1, Ordering::Relaxed);
                })
            },
        };

        let stored = intake
            .store(camera_headers("4"), b"webm-or-mp4 bytes")
            .await
            .expect("stored");

        assert_eq!(stored.track, "camera");
        assert_eq!((stored.seq, stored.bytes), (4, 17));
        assert_eq!(stored.state, SegmentState::Captured.to_string());
        assert_eq!(woken.load(Ordering::Relaxed), 1);
        assert_eq!(store.pending(INTERVIEW).expect("pending").len(), 1);
    }

    #[tokio::test]
    async fn bad_segments_are_refused_with_codes_the_webview_knows() {
        let dir = TempDir::new();
        let intake = RecordingIntake {
            interview_id: INTERVIEW.to_owned(),
            store: open_store(&dir),
            first_seqs: NextSeqs::default(),
            wake: Arc::new(|| {}),
        };
        let wrong_track = |name: &str| {
            Some(match name {
                "x-hv-track" => "screen-1".to_owned(),
                other => camera_headers("0")(other)?,
            })
        };
        assert_eq!(
            intake.store(wrong_track, b"x").await.unwrap_err().code,
            "invalid-segment"
        );
        assert_eq!(
            intake
                .store(camera_headers("0"), b"")
                .await
                .unwrap_err()
                .code,
            "invalid-segment"
        );
    }

    fn headers(
        track: &'static str,
        seq: u64,
        started_at_ms: i64,
    ) -> impl Fn(&str) -> Option<String> {
        move |name| {
            Some(match name {
                "x-hv-track" => track.to_owned(),
                "x-hv-seq" => seq.to_string(),
                "x-hv-started-at-ms" => started_at_ms.to_string(),
                "x-hv-codec" if track == "mic" => "opus".to_owned(),
                "x-hv-container" if track == "mic" => "webm".to_owned(),
                other => return camera_headers("0")(other),
            })
        }
    }

    /// The app closed and opened again in the middle of an interview (Q129).
    #[tokio::test]
    async fn a_recording_that_starts_again_uses_no_number_twice() {
        const START: i64 = 1_760_245_400_000;
        let dir = TempDir::new();
        let intake = |store, first_seqs| RecordingIntake {
            interview_id: INTERVIEW.to_owned(),
            store,
            first_seqs,
            wake: Arc::new(|| {}),
        };
        let screen = |seq: u64, at: i64| {
            screen_segment(INTERVIEW, "screen-1", seq, at, 10_000).expect("screen")
        };
        {
            let store = open_store(&dir);
            let first = intake(store.clone(), NextSeqs::default());
            assert_eq!(first.media_seqs().expect("first"), FirstSeqView::default());
            for seq in 0..3u64 {
                let at = START + i64::try_from(seq).expect("seq") * 10_000;
                for track in ["camera", "mic"] {
                    let bytes = format!("{track} {seq}, first run");
                    first
                        .store(headers(track, seq, at), bytes.as_bytes())
                        .await
                        .expect("stored");
                }
                store
                    .put(screen(seq, at), format!("screen {seq}").as_bytes())
                    .expect("stored");
            }
        }
        // The microphone was closed a segment before the camera: it skips no number for that.
        let store = open_store(&dir);
        let again = START + 60_000;
        let second = intake(store.clone(), NextSeqs::default());
        second
            .store(headers("camera", 3, START + 30_000), b"camera 3, first run")
            .await
            .expect("stored");
        assert_eq!(
            second.media_seqs().expect("again"),
            FirstSeqView { camera: 4, mic: 3 }
        );
        // A webview that counts from 0 all the same loses nothing.
        for (track, seq) in [("camera", 4), ("mic", 3)] {
            let kept = second
                .store(headers(track, 0, again), b"second run")
                .await
                .expect("kept");
            assert_eq!(kept.seq, seq, "{track}");
        }
        assert_eq!(store.pending(INTERVIEW).expect("pending").len(), 12);
    }

    #[tokio::test]
    async fn stopping_for_exit_is_safe_inside_a_runtime() {
        // The updater's before-exit hook runs on an async worker; block_on there must not panic.
        Services::disabled().stop_for_exit();
    }

    #[tokio::test]
    async fn the_stub_services_do_nothing_and_succeed() {
        let services = Services::disabled();
        let notify: Notify = Arc::new(|_, _| {});
        let started = services
            .start(
                notify,
                INTERVIEW,
                Vec::new(),
                ThirdEyeWatch {
                    mode: "off".into(),
                    pairing_id: None,
                },
                true,
            )
            .await
            .expect("start");
        assert_eq!(started, ServicesStarted::default());
        services.stop(StopMode::Complete).await;
        assert!(services.set_devices(Some("cam".into()), None).is_ok());
        assert_eq!(
            services
                .store_segment(camera_headers("0"), b"x")
                .await
                .unwrap_err()
                .code,
            "recording-inactive"
        );
        assert_eq!(
            services.enqueue_face_event(face_event()).unwrap_err().code,
            "proctoring-inactive"
        );
        assert_eq!(services.clock_offset_ms().await, 0);
        assert_eq!(
            services.first_media_seqs().expect("first"),
            FirstSeqView::default()
        );
    }

    #[tokio::test]
    async fn a_bad_interview_id_never_starts_anything() {
        let services = Services::disabled();
        let notify: Notify = Arc::new(|_, _| {});
        let error = services
            .start(
                notify,
                "../etc",
                Vec::new(),
                ThirdEyeWatch {
                    mode: "off".into(),
                    pairing_id: None,
                },
                true,
            )
            .await
            .unwrap_err();
        assert_eq!(error.code, "invalid-interview");
    }
}
