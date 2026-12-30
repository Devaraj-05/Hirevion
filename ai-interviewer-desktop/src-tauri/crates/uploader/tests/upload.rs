mod common;

use std::time::{Duration, Instant};

use common::{
    Fake, INTERVIEW, TOKEN, TempDir, drain_events, open_store, payload, segment, uploader,
};
use hv_segment_store::{SegmentState, Track, sha256_hex};
use hv_uploader::UploadEvent;

const DRAIN: Duration = Duration::from_secs(10);

async fn drain(uploader: &hv_uploader::Uploader) {
    tokio::time::timeout(DRAIN, uploader.drain(INTERVIEW))
        .await
        .expect("drained in time")
        .expect("drain");
}

#[tokio::test]
async fn uploads_a_segment_and_deletes_it_only_after_the_ack() {
    let fake = Fake::start().await;
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let plain = payload(0, 200_000);
    let stored = store
        .put(segment(Track::Screen(1), 0), &plain)
        .expect("put");
    let file = store.segment_path(&stored);
    let uploader = uploader(&fake.uri(), &store);
    let mut events = uploader.subscribe();

    drain(&uploader).await;

    // The URL request: DPoP-bound, with the contract's fields.
    let urls = fake.requests("POST", "/api/v1/recordings/segments").await;
    let url_request = urls
        .iter()
        .find(|r| r.url.path() == "/api/v1/recordings/segments")
        .expect("URL requested");
    assert_eq!(
        url_request.headers.get("authorization").expect("auth"),
        &format!("DPoP {TOKEN}")
    );
    assert!(url_request.headers.get("dpop").is_some());
    let body: serde_json::Value = serde_json::from_slice(&url_request.body).expect("json");
    assert_eq!(
        body,
        serde_json::json!({
            "interview_id": INTERVIEW,
            "track": "screen-1",
            "seq": 0,
            "started_at": "2023-11-14T22:13:20.123Z",
            "duration_ms": 10_000,
            "bytes": 200_000,
            "sha256": sha256_hex(&plain),
            "container": "mp4",
            "codec": "h264",
        })
    );

    // The PUT: the plaintext, the server's headers, a length, and no token.
    let puts = fake.requests("PUT", "/blob/").await;
    assert_eq!(puts.len(), 1);
    let put = &puts[0];
    assert_eq!(put.url.query(), Some("sv=2025&sig=write-only"));
    assert_eq!(put.body, plain);
    assert_eq!(
        put.headers.get("x-ms-blob-type").expect("blob type"),
        "BlockBlob"
    );
    assert_eq!(put.headers.get("content-type").expect("type"), "video/mp4");
    assert_eq!(put.headers.get("content-length").expect("length"), "200000");
    assert!(put.headers.get("authorization").is_none());
    assert!(put.headers.get("dpop").is_none());

    // The ack carries the plaintext hash; only then is the file gone.
    let acks = fake
        .requests("POST", "/api/v1/recordings/segments/screen-1-0/ack")
        .await;
    assert_eq!(acks.len(), 1);
    let ack: serde_json::Value = serde_json::from_slice(&acks[0].body).expect("json");
    assert_eq!(ack, serde_json::json!({ "sha256": sha256_hex(&plain) }));
    let row = store.get(stored.id).expect("get").expect("row");
    assert_eq!(row.state, SegmentState::Purged);
    assert!(!file.exists());
    assert!(
        drain_events(&mut events).contains(&UploadEvent::Acknowledged {
            track: Track::Screen(1),
            seq: 0
        })
    );
}

#[tokio::test]
async fn an_already_acknowledged_segment_is_deleted_without_uploading() {
    let fake = Fake::start().await;
    fake.holds("camera", 3, b"camera");
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let stored = store
        .put(segment(Track::Camera, 3), b"camera")
        .expect("put");
    let uploader = uploader(&fake.uri(), &store);

    drain(&uploader).await;

    assert!(fake.requests("PUT", "/blob/").await.is_empty());
    let row = store.get(stored.id).expect("get").expect("row");
    assert_eq!(row.state, SegmentState::Purged);
}

#[tokio::test]
async fn a_hash_mismatch_uploads_again_with_a_new_url() {
    let fake = Fake::start().await;
    fake.with(|s| s.corrupt_next = 1);
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let stored = store
        .put(segment(Track::Mic, 0), &payload(1, 5_000))
        .expect("put");
    let uploader = uploader(&fake.uri(), &store);
    let mut events = uploader.subscribe();

    drain(&uploader).await;

    assert_eq!(fake.requests("PUT", "/blob/").await.len(), 2);
    let row = store.get(stored.id).expect("get").expect("row");
    assert_eq!(row.state, SegmentState::Purged);
    assert_eq!(row.attempts, 1);
    assert_eq!(row.last_error.as_deref(), Some("hash-mismatch"));
    assert!(drain_events(&mut events).iter().any(|e| matches!(
        e,
        UploadEvent::Retrying { code, .. } if code == "hash-mismatch"
    )));
}

#[tokio::test]
async fn a_missing_blob_uploads_again() {
    let fake = Fake::start().await;
    fake.with(|s| s.lose_next = 1);
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let stored = store
        .put(segment(Track::Camera, 0), b"frames")
        .expect("put");
    let uploader = uploader(&fake.uri(), &store);

    drain(&uploader).await;

    assert_eq!(fake.requests("PUT", "/blob/").await.len(), 2);
    let row = store.get(stored.id).expect("get").expect("row");
    assert_eq!(row.state, SegmentState::Purged);
    assert_eq!(row.last_error.as_deref(), Some("blob-missing"));
}

#[tokio::test]
async fn a_failing_ack_keeps_the_local_file_and_retries_only_the_ack() {
    let fake = Fake::start().await;
    fake.with(|s| s.fail_acks = usize::MAX);
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let stored = store
        .put(segment(Track::Screen(1), 0), b"bytes")
        .expect("put");
    let file = store.segment_path(&stored);
    let uploader = uploader(&fake.uri(), &store);

    // Generous: CI runners are slow; the assertion is that the ack is retried, not how fast.
    let drained =
        tokio::time::timeout(Duration::from_millis(3_000), uploader.drain(INTERVIEW)).await;

    assert!(drained.is_err(), "can't finish without an ack");
    let row = store.get(stored.id).expect("get").expect("row");
    assert_eq!(row.state, SegmentState::Uploaded);
    assert!(row.attempts >= 2, "ack retried: {}", row.attempts);
    assert!(file.exists(), "never deleted before the ack");
    assert_eq!(
        fake.requests("PUT", "/blob/").await.len(),
        1,
        "no re-upload"
    );
}

#[tokio::test]
async fn a_track_the_interview_does_not_record_is_stopped() {
    let fake = Fake::start().await;
    fake.with(|s| s.not_recorded.insert("camera".into()));
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let first = store.put(segment(Track::Camera, 0), b"zero").expect("put");
    let second = store.put(segment(Track::Camera, 1), b"one").expect("put");
    let screen = store
        .put(segment(Track::Screen(1), 0), b"screen")
        .expect("put");
    let uploader = uploader(&fake.uri(), &store);
    let mut events = uploader.subscribe();

    drain(&uploader).await;

    let state = |id| store.get(id).expect("get").expect("row").state;
    assert_eq!(state(first.id), SegmentState::Rejected);
    assert_eq!(state(second.id), SegmentState::Rejected);
    assert_eq!(state(screen.id), SegmentState::Purged);
    let camera_requests = fake
        .requests("POST", "/api/v1/recordings/segments")
        .await
        .into_iter()
        .filter(|r| r.url.path() == "/api/v1/recordings/segments")
        .filter(|r| String::from_utf8_lossy(&r.body).contains("\"camera\""))
        .count();
    assert_eq!(camera_requests, 1, "not retried, and the track is stopped");
    assert!(
        drain_events(&mut events).contains(&UploadEvent::TrackRefused {
            track: Track::Camera
        })
    );
    // Later segments of a refused track are rejected without asking again.
    let later = store.put(segment(Track::Camera, 2), b"two").expect("put");
    drain(&uploader).await;
    assert_eq!(state(later.id), SegmentState::Rejected);
}

#[tokio::test]
async fn a_segment_that_is_too_large_is_rejected() {
    let fake = Fake::start().await;
    fake.with(|s| s.max_bytes = Some(10));
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let stored = store
        .put(segment(Track::Screen(1), 0), &payload(0, 11))
        .expect("put");
    let uploader = uploader(&fake.uri(), &store);
    let mut events = uploader.subscribe();

    drain(&uploader).await;

    let row = store.get(stored.id).expect("get").expect("row");
    assert_eq!(row.state, SegmentState::Rejected);
    assert_eq!(row.last_error.as_deref(), Some("segment-too-large"));
    assert!(drain_events(&mut events).iter().any(|e| matches!(
        e,
        UploadEvent::Rejected { code, .. } if code == "segment-too-large"
    )));
}

#[tokio::test]
async fn recovery_skips_what_the_server_already_holds() {
    let fake = Fake::start().await;
    // acknowledged_through 2, missing [1]
    fake.holds("screen-1", 0, &payload(0, 100));
    fake.holds("screen-1", 2, &payload(2, 100));
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let ids: Vec<i64> = (0..4)
        .map(|seq| {
            store
                .put(segment(Track::Screen(1), seq), &payload(seq, 100))
                .expect("put")
                .id
        })
        .collect();
    let uploader = uploader(&fake.uri(), &store);

    let summary = uploader.recover(INTERVIEW).await.expect("recover");
    assert_eq!(summary.already_acknowledged, 2);
    assert_eq!(summary.to_upload, 2);
    let state = |id| store.get(id).expect("get").expect("row").state;
    assert_eq!(state(ids[0]), SegmentState::Purged);
    assert_eq!(state(ids[2]), SegmentState::Purged);
    assert_eq!(state(ids[1]), SegmentState::Queued);

    drain(&uploader).await;

    // Only the two the server lacked were sent; it was asked about the others by their hash.
    let sent: Vec<String> = fake
        .requests("PUT", "/blob/")
        .await
        .into_iter()
        .map(|r| r.url.path().to_owned())
        .collect();
    assert_eq!(sent, ["/blob/screen-1-1", "/blob/screen-1-3"]);
    assert!(ids.iter().all(|&id| state(id) == SegmentState::Purged));
}

/// The footage of a second run that began again from number 0 (Q129): the server has the first
/// run's bytes under those numbers.
#[tokio::test]
async fn footage_under_a_number_the_server_used_for_other_footage_is_uploaded_not_deleted() {
    let fake = Fake::start().await;
    for seq in 0..3 {
        fake.holds("camera", seq, &payload(seq, 100));
    }
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let second_run = payload(90, 120);
    store
        .put(segment(Track::Camera, 1), &second_run)
        .expect("put");
    let uploader = uploader(&fake.uri(), &store);
    let mut events = uploader.subscribe();

    drain(&uploader).await;

    // It arrived, whole, under the next free number, and the first run's is untouched.
    assert_eq!(
        fake.with(|s| s.blobs.get("camera-3").cloned()),
        Some(second_run)
    );
    assert_eq!(
        fake.with(|s| s.blobs.get("camera-1").cloned()),
        Some(payload(1, 100))
    );
    assert!(fake.with(|s| s.acknowledged.contains(&("camera".to_owned(), 3))));
    assert!(store.pending(INTERVIEW).expect("pending").is_empty());
    let seen = drain_events(&mut events);
    let track = Track::Camera;
    assert!(
        seen.contains(&UploadEvent::Renumbered {
            track,
            from: 1,
            to: 3
        }),
        "{seen:?}"
    );
    assert!(!seen.contains(&UploadEvent::Acknowledged { track, seq: 1 }));
}

/// The same while the interview runs, where no recovery comes first: the clash shows when the
/// upload address is asked for.
#[tokio::test]
async fn a_clash_found_while_uploading_is_renumbered_too() {
    let fake = Fake::start().await;
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let uploader = uploader(&fake.uri(), &store);
    drain(&uploader).await;
    fake.holds("mic", 0, b"first run");
    let stored = store
        .put(segment(Track::Mic, 0), b"second run")
        .expect("put");
    // The recovery at the start knew nothing of it.
    fake.server
        .register(
            wiremock::Mock::given(wiremock::matchers::method("GET"))
                .respond_with(
                    wiremock::ResponseTemplate::new(200)
                        .set_body_json(serde_json::json!({ "tracks": {} })),
                )
                .up_to_n_times(1)
                .with_priority(1),
        )
        .await;

    drain(&uploader).await;

    assert_eq!(
        fake.with(|s| s.blobs.get("mic-1").cloned()),
        Some(b"second run".to_vec())
    );
    let old = store.get(stored.id).expect("get").expect("row");
    assert_eq!(old.state, SegmentState::Purged);
}

#[tokio::test]
async fn an_unreadable_segment_under_a_taken_number_is_reported_and_the_rest_goes_on() {
    let fake = Fake::start().await;
    fake.holds("camera", 0, b"first run");
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let broken = store
        .put(segment(Track::Camera, 0), b"second run")
        .expect("put");
    store.put(segment(Track::Mic, 0), b"mic").expect("put");
    std::fs::remove_file(store.segment_path(&broken)).expect("removed");
    let uploader = uploader(&fake.uri(), &store);
    let mut events = uploader.subscribe();

    drain(&uploader).await;

    assert!(drain_events(&mut events).iter().any(|event| matches!(
        event,
        UploadEvent::Lost {
            track: Track::Camera,
            seq: 0,
            ..
        }
    )));
    assert!(fake.with(|s| s.acknowledged.contains(&("mic".to_owned(), 0))));
}

#[tokio::test]
async fn nothing_is_deleted_when_the_server_cannot_say_what_it_holds() {
    let fake = Fake::start().await;
    fake.holds("camera", 0, b"unknown");
    fake.with(|s| s.hide_segment_id = true);
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let stored = store
        .put(segment(Track::Camera, 0), b"camera")
        .expect("put");
    let uploader = uploader(&fake.uri(), &store);

    let drained = tokio::time::timeout(Duration::from_millis(200), uploader.drain(INTERVIEW)).await;

    assert!(drained.is_err(), "it keeps asking");
    assert!(store.segment_path(&stored).exists());
}

#[tokio::test]
async fn an_insecure_upload_url_is_never_used() {
    let fake = Fake::start().await;
    fake.with(|s| s.upload_origin = Some("http://blob.example.test".into()));
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let stored = store
        .put(segment(Track::Screen(1), 0), b"bytes")
        .expect("put");
    let uploader = uploader(&fake.uri(), &store);

    let drained = tokio::time::timeout(Duration::from_millis(200), uploader.drain(INTERVIEW)).await;

    assert!(drained.is_err(), "nothing can be uploaded");
    let row = store.get(stored.id).expect("get").expect("row");
    assert_eq!(row.state, SegmentState::Queued);
    assert_eq!(row.last_error.as_deref(), Some("insecure-upload-url"));
    assert!(row.segment_id.is_none());
}

#[tokio::test]
async fn the_bandwidth_cap_paces_the_upload_and_can_be_lifted() {
    let fake = Fake::start().await;
    let dir = TempDir::new();
    let store = open_store(dir.path());
    store
        .put(segment(Track::Screen(1), 0), &payload(0, 100_000))
        .expect("put");
    let uploader = uploader(&fake.uri(), &store);
    uploader.bandwidth().set_limit(Some(100_000));

    let started = Instant::now();
    drain(&uploader).await;
    let capped = started.elapsed();
    // 100 kB at 100 kB/s with a 25 kB burst: at least 0.75 s.
    assert!(capped >= Duration::from_millis(700), "{capped:?}");

    uploader.bandwidth().set_limit(None);
    store
        .put(segment(Track::Screen(1), 1), &payload(1, 100_000))
        .expect("put");
    let started = Instant::now();
    drain(&uploader).await;
    let uncapped = started.elapsed();
    // Relative, not absolute: a slow CI runner still uploads faster without the cap.
    assert!(
        uncapped < capped,
        "uncapped {uncapped:?}, capped {capped:?}"
    );
}

#[tokio::test]
async fn numbering_goes_on_after_what_this_pc_and_the_server_hold() {
    let fake = Fake::start().await;
    let dir = TempDir::new();
    let store = open_store(dir.path());
    let uploader = uploader(&fake.uri(), &store);
    let screen = "screen-1";
    let fresh = uploader.next_seqs(INTERVIEW).await.expect("fresh");
    assert_eq!((fresh.of("camera"), fresh.of(screen)), (0, 0));

    // Left by the app before it was killed. Each track goes on after its own numbers: one that
    // was a segment behind the others must not skip a number, which the server would report as
    // a missing segment. A display that hasn't recorded yet starts at 0.
    store
        .put(segment(Track::Camera, 3), &payload(3, 100))
        .expect("put");
    store
        .put(segment(Track::Screen(1), 2), &payload(2, 100))
        .expect("put");
    let local = uploader.next_seqs(INTERVIEW).await.expect("local");
    assert_eq!((local.of("camera"), local.of(screen)), (4, 3));
    assert_eq!((local.of("mic"), local.of("screen-2")), (0, 0));
    // Uploaded and deleted here, its number stays taken.
    drain(&uploader).await;
    let purged = uploader.next_seqs(INTERVIEW).await.expect("purged");
    assert_eq!((purged.of("camera"), purged.of(screen)), (4, 3));

    // The server holds more than this PC does.
    fake.with(|s| {
        s.acknowledged.insert(("mic".into(), 7));
    });
    let server = uploader.next_seqs(INTERVIEW).await.expect("server");
    assert_eq!((server.of("mic"), server.of("camera")), (8, 4));
    assert_eq!(server.of(screen), 3);
}
