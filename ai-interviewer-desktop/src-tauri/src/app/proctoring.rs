//! The pure parts of proctoring in the app (SP-11 wiring): what the webview may hand in, how
//! the heartbeat's device status is worked out, and what the monitor starts with.

use hv_event_queue::{DeviceStatus, EventDraft, EventName, Source, parse_rfc3339_ms};
use serde::Deserialize;
use serde_json::{Map, Value};

use super::error::{CommandError, CommandResult};
use std::time::{Duration, Instant};

/// The most a face event's `details` may weigh once serialised. The face module sends a few
/// numbers; anything bigger isn't from it.
const MAX_DETAILS_BYTES: usize = 4096;
/// The longest device name taken from the webview.
const MAX_LABEL_CHARS: usize = 200;

/// A camera event as the face module emits it (`CameraEvent`, no `seq`). Fields it has that
/// the native side doesn't take (`evidence`: snapshots are uploaded natively) are ignored.
#[derive(Debug, Clone, Deserialize)]
pub struct FaceEvent {
    pub event: EventName,
    pub source: Source,
    /// Server time, RFC 3339 (`toISOString()` shifted by the recording clock's offset).
    pub started_at: String,
    #[serde(default)]
    pub duration_ms: Option<u64>,
    #[serde(default = "full_confidence")]
    pub confidence: f64,
    #[serde(default)]
    pub details: Map<String, Value>,
}

fn full_confidence() -> f64 {
    1.0
}

/// The events the webview's camera analysis may raise. The webview is not trusted with the
/// native events (processes, focus, devices…): those come from the monitor.
fn is_camera_event(event: EventName) -> bool {
    matches!(
        event,
        EventName::FaceAbsent
            | EventName::MultipleFaces
            | EventName::FaceTooFar
            | EventName::FaceTooClose
            | EventName::GazeDeviation
            | EventName::CameraObstructed
            | EventName::PhoneDetected
            | EventName::UnexpectedPersonDetected
            // The eye check before Start (C8-16), sent once when the session opens.
            | EventName::GazeCalibrated
            | EventName::GazeCalibrationFailed
    )
}

impl FaceEvent {
    /// The draft the queue numbers, or `invalid-event`.
    pub fn into_draft(self) -> CommandResult<EventDraft> {
        let invalid = |why: &str| CommandError::new("invalid-event", why.to_owned());
        if !is_camera_event(self.event) || self.source != Source::Camera {
            return Err(invalid("not a camera event"));
        }
        let started_at_ms =
            parse_rfc3339_ms(&self.started_at).ok_or_else(|| invalid("bad started_at"))?;
        if !self.confidence.is_finite() {
            return Err(invalid("bad confidence"));
        }
        let details = Value::Object(self.details);
        if details.to_string().len() > MAX_DETAILS_BYTES {
            return Err(invalid("details too large"));
        }
        let mut draft = EventDraft::new(self.event, Source::Camera, started_at_ms)
            .confidence(self.confidence)
            .details(details);
        if let Some(duration_ms) = self.duration_ms {
            draft = draft.duration_ms(duration_ms);
        }
        Ok(draft)
    }
}

/// What the app found before the monitor started, as the monitor takes it:
/// `("webview_environment", Some("WEBVIEW2_…"))` per override and `("debugger_attached", None)`.
pub fn startup_integrity(
    webview_variables: &[String],
    debugger_present: bool,
) -> Vec<(String, Option<String>)> {
    let mut findings: Vec<(String, Option<String>)> = webview_variables
        .iter()
        .map(|name| ("webview_environment".to_owned(), Some(name.clone())))
        .collect();
    if debugger_present {
        findings.push(("debugger_attached".to_owned(), None));
    }
    findings
}

/// The camera or microphone the webview reports as in use: its label, trimmed and bounded. An
/// empty label (WebView2 hid it) means the device is in use but unnamed.
pub fn device_label(reported: Option<&str>) -> CommandResult<Option<String>> {
    let Some(label) = reported else {
        return Ok(None);
    };
    if label.chars().any(char::is_control) {
        return Err(CommandError::new(
            "invalid-device",
            "control characters".to_owned(),
        ));
    }
    let label = label.trim();
    if label.chars().count() > MAX_LABEL_CHARS {
        return Err(CommandError::new(
            "invalid-device",
            "label too long".to_owned(),
        ));
    }
    Ok(Some(label.to_owned()))
}

/// What the heartbeat reports, kept current by the webview (camera, mic), the screen recorder
/// and the monitor (displays).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StatusSnapshot {
    /// Whether the camera captures; `None` until the webview has said.
    pub camera_on: Option<bool>,
    pub mic_on: Option<bool>,
    /// When the session opened: devices not reported within `DEVICES_GRACE` are off.
    pub opened: Instant,
    /// Whether the screen is recorded; `None` until the recorder has started or failed.
    pub screen_capturing: Option<bool>,
    pub displays: u32,
    /// The heartbeat's third eye: `not_required`, `not_paired`, `connecting`, `connected` or
    /// `disconnected`, kept current by the interview's third-eye watcher.
    pub third_eye: &'static str,
}

impl Default for StatusSnapshot {
    fn default() -> Self {
        Self {
            camera_on: None,
            mic_on: None,
            opened: Instant::now(),
            screen_capturing: None,
            displays: 1,
            third_eye: "not_required",
        }
    }
}

/// How long the camera and microphone may take to open at the start of the session. Until then
/// the heartbeat says "starting", which the server takes as unknown: saying "off" raised a
/// disconnection for every candidate whose services took a few seconds (B5).
pub const DEVICES_GRACE: Duration = Duration::from_secs(20);

/// The heartbeat body's device fields (`proctoring.md`).
pub fn heartbeat_status(snapshot: &StatusSnapshot) -> DeviceStatus {
    let starting = snapshot.opened.elapsed() < DEVICES_GRACE;
    let on_off = |on| {
        match on {
            Some(true) => "on",
            None if starting => "starting",
            Some(false) | None => "off",
        }
        .to_owned()
    };
    DeviceStatus {
        camera: on_off(snapshot.camera_on),
        mic: on_off(snapshot.mic_on),
        screen: match snapshot.screen_capturing {
            Some(true) => "capturing",
            None if starting => "starting",
            Some(false) | None => "stopped",
        }
        .to_owned(),
        third_eye: snapshot.third_eye.to_owned(),
        displays: snapshot.displays,
        cpu_percent: None,
        vision_fps: None,
    }
}

#[cfg(test)]
mod tests {
    use hv_event_queue::rfc3339_ms;
    use serde_json::json;

    use super::*;

    fn face(value: Value) -> CommandResult<EventDraft> {
        serde_json::from_value::<FaceEvent>(value)
            .expect("shape")
            .into_draft()
    }

    fn absent() -> Value {
        json!({
            "event": "FACE_ABSENT", "source": "camera",
            "started_at": "2026-10-12T05:01:02.120Z",
            "duration_ms": 5000, "confidence": 0.9, "evidence": [],
            "details": { "phase": "started", "level": "warning", "frames": 40 }
        })
    }

    #[test]
    fn a_face_event_becomes_a_draft() {
        let draft = face(absent()).expect("valid");
        assert_eq!(draft.event, EventName::FaceAbsent);
        assert_eq!(draft.source, Source::Camera);
        assert_eq!(rfc3339_ms(draft.started_at_ms), "2026-10-12T05:01:02.120Z");
        assert_eq!(draft.duration_ms, Some(5000));
        assert!((draft.confidence - 0.9).abs() < f64::EPSILON);
        assert!(draft.evidence.is_empty());
        assert_eq!(draft.details["phase"], "started");
        assert_eq!(draft.details["frames"], 40);
    }

    #[test]
    fn the_eye_checks_result_is_a_camera_event() {
        // The owner's run of 2026-12-04: the eye check's event was refused here and never sent.
        for name in ["GAZE_CALIBRATED", "GAZE_CALIBRATION_FAILED"] {
            let draft = face(json!({
                "event": name, "source": "camera",
                "started_at": "2026-12-04T04:50:00Z", "duration_ms": 0,
                "details": { "reason": null, "taken_at": "2026-12-04T04:49:10Z" }
            }))
            .expect("the eye check's event is the webview's to send");
            assert_eq!(draft.event.as_str(), name);
        }
    }

    #[test]
    fn a_missing_duration_and_confidence_take_the_defaults() {
        let draft = face(json!({
            "event": "MULTIPLE_FACES", "source": "camera",
            "started_at": "2026-10-12T05:01:02Z"
        }))
        .expect("valid");
        assert_eq!(draft.duration_ms, None);
        assert!((draft.confidence - 1.0).abs() < f64::EPSILON);
    }

    #[test]
    fn the_webview_cannot_raise_native_events() {
        for event in [
            "BLOCKED_PROCESS_DETECTED",
            "SCREEN_CAPTURE_STOPPED",
            "VM_DETECTED",
        ] {
            let mut value = absent();
            value["event"] = json!(event);
            assert_eq!(face(value).unwrap_err().code, "invalid-event", "{event}");
        }
        let mut value = absent();
        value["source"] = json!("native");
        assert_eq!(face(value).unwrap_err().code, "invalid-event");
    }

    #[test]
    fn unknown_event_names_do_not_parse() {
        let mut value = absent();
        value["event"] = json!("KEY_PRESSED");
        assert!(serde_json::from_value::<FaceEvent>(value).is_err());
    }

    #[test]
    fn bad_times_and_oversized_details_are_refused() {
        for started_at in [
            "",
            "yesterday",
            "2026-13-01T00:00:00Z",
            "2026-02-30T00:00:00Z",
        ] {
            let mut value = absent();
            value["started_at"] = json!(started_at);
            assert_eq!(
                face(value).unwrap_err().code,
                "invalid-event",
                "{started_at}"
            );
        }
        let mut value = absent();
        value["details"] = json!({ "blob": "x".repeat(MAX_DETAILS_BYTES) });
        assert_eq!(face(value).unwrap_err().code, "invalid-event");
    }

    #[test]
    fn timestamps_round_trip_with_the_queues_formatter() {
        for ms in [
            0,
            1,
            951_782_400_000,   // 2000-02-29
            1_760_245_400_123, // 2025-10
            1_791_000_000_999,
            4_102_444_799_000, // 2099-12-31T23:59:59
        ] {
            assert_eq!(parse_rfc3339_ms(&rfc3339_ms(ms)), Some(ms), "{ms}");
        }
    }

    #[test]
    fn offsets_fractions_and_garbage() {
        assert_eq!(parse_rfc3339_ms("1970-01-01T00:00:00Z"), Some(0));
        assert_eq!(parse_rfc3339_ms("1970-01-01T01:00:00+01:00"), Some(0));
        assert_eq!(parse_rfc3339_ms("1969-12-31T19:00:00-05:00"), Some(0));
        assert_eq!(parse_rfc3339_ms("1970-01-01T00:00:00.5Z"), Some(500));
        assert_eq!(parse_rfc3339_ms("1970-01-01T00:00:00.123456Z"), Some(123));
        for bad in [
            "1970-01-01T00:00:00",
            "1970-01-01 00:00:00Z",
            "1970-01-01T00:00:00.Z",
            "1970-01-01T24:00:00Z",
            "1970-01-01T00:00:00Zjunk",
            "1970-1-1T00:00:00Z",
            "1900-02-29T00:00:00Z",
        ] {
            assert_eq!(parse_rfc3339_ms(bad), None, "{bad}");
        }
    }

    #[test]
    fn startup_findings_become_monitor_integrity_inputs() {
        let findings = startup_integrity(&["WEBVIEW2_BROWSER_EXECUTABLE_FOLDER".to_owned()], true);
        assert_eq!(
            findings,
            vec![
                (
                    "webview_environment".to_owned(),
                    Some("WEBVIEW2_BROWSER_EXECUTABLE_FOLDER".to_owned())
                ),
                ("debugger_attached".to_owned(), None),
            ]
        );
        assert!(startup_integrity(&[], false).is_empty());
    }

    #[test]
    fn device_labels_are_trimmed_and_bounded() {
        assert_eq!(device_label(None).expect("ok"), None);
        assert_eq!(
            device_label(Some("  Integrated Camera ")).expect("ok"),
            Some("Integrated Camera".to_owned())
        );
        assert_eq!(device_label(Some("")).expect("ok"), Some(String::new()));
        assert_eq!(
            device_label(Some("a\nb")).unwrap_err().code,
            "invalid-device"
        );
        assert_eq!(
            device_label(Some(&"x".repeat(MAX_LABEL_CHARS + 1)))
                .unwrap_err()
                .code,
            "invalid-device"
        );
    }

    #[test]
    fn the_heartbeat_reports_the_apps_state() {
        let status = heartbeat_status(&StatusSnapshot {
            camera_on: Some(true),
            mic_on: Some(false),
            screen_capturing: Some(true),
            displays: 2,
            third_eye: "connected",
            ..StatusSnapshot::default()
        });
        assert_eq!(status.camera, "on");
        assert_eq!(status.mic, "off");
        assert_eq!(status.screen, "capturing");
        assert_eq!(status.third_eye, "connected");
        assert_eq!(status.displays, 2);

        let idle = heartbeat_status(&StatusSnapshot::default());
        assert_eq!(
            (
                idle.camera.as_str(),
                idle.screen.as_str(),
                idle.third_eye.as_str()
            ),
            ("starting", "starting", "not_required")
        );
        // Devices that never open are off once the grace is over.
        let late = heartbeat_status(&StatusSnapshot {
            opened: Instant::now()
                .checked_sub(DEVICES_GRACE)
                .expect("the computer has been up longer"),
            ..StatusSnapshot::default()
        });
        assert_eq!((late.camera.as_str(), late.mic.as_str()), ("off", "off"));
        assert_eq!(late.screen, "stopped");
        assert_eq!(idle.displays, 1);
    }
}
