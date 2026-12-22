//! On-device rules: observations to contract events.

use hv_event_queue::{AppRules, DeviceRules, EventDraft, EventName, PolicyMatcher, Thresholds};
use hv_monitor::{
    AppRef, CaptureDevice, DeviceChange, DeviceChangeKind, DeviceKind, DisplayChange,
    DisplayChangeKind, DisplayInfo, FocusChange, IntegrityFinding, MinimizeChange, Observation,
    ProcessInfo, RemoteSession, SignatureInfo, VirtualDeviceFound, VirtualMachine, WindowSighting,
    WindowTraits,
};
use serde_json::json;

fn rules_with(app_rules: serde_json::Value, single_display: bool) -> DeviceRules {
    let app_rules: AppRules = serde_json::from_value(app_rules).expect("rules");
    DeviceRules::new(
        PolicyMatcher::new(&app_rules),
        Thresholds::default(),
        single_display,
    )
}

fn rules() -> DeviceRules {
    rules_with(json!({}), false)
}

fn app(pid: u32, name: &str, interview: bool) -> AppRef {
    AppRef {
        pid,
        name: name.to_owned(),
        window_title: format!("{name} window"),
        interview_app: interview,
    }
}

fn focus(at_ms: i64, previous: Option<AppRef>, new: AppRef) -> Observation {
    Observation::FocusChanged(FocusChange {
        at_ms,
        previous,
        new,
        previous_duration_ms: None,
    })
}

fn names(drafts: &[EventDraft]) -> Vec<EventName> {
    drafts.iter().map(|d| d.event).collect()
}

#[test]
fn a_short_trip_away_from_the_interview_is_not_reported() {
    let mut rules = rules();
    let interview = app(1, "AI-Interview.exe", true);
    let chrome = app(2, "chrome.exe", false);
    assert!(
        rules
            .observe(&focus(1_000, Some(interview.clone()), chrome.clone()))
            .is_empty()
    );
    assert!(rules.tick(3_500).is_empty());
    assert!(
        rules
            .observe(&focus(3_900, Some(chrome), interview))
            .is_empty(),
        "2.9 s is under the 3 s threshold"
    );
}

#[test]
fn focus_away_for_more_than_three_seconds_is_reported_with_its_duration() {
    let mut rules = rules();
    let interview = app(1, "AI-Interview.exe", true);
    let chrome = app(2, "chrome.exe", false);
    let notepad = app(3, "notepad.exe", false);
    rules.observe(&focus(1_000, Some(interview.clone()), chrome.clone()));
    rules.observe(&focus(2_000, Some(chrome), notepad.clone()));
    let drafts = rules.observe(&focus(5_400, Some(notepad), interview));
    assert_eq!(names(&drafts), [EventName::ApplicationFocusChange]);
    let draft = &drafts[0];
    assert_eq!(draft.started_at_ms, 1_000);
    assert_eq!(draft.duration_ms, Some(4_400));
    assert_eq!(draft.details["previous_app"], "AI-Interview.exe");
    assert_eq!(draft.details["new_app"], "chrome.exe");
    assert_eq!(draft.details["window_title"], "chrome.exe window");
    assert_eq!(draft.details["apps"], json!(["chrome.exe", "notepad.exe"]));
    assert_eq!(draft.details["ongoing"], false);
}

#[test]
fn a_long_absence_is_reported_in_chunks_while_it_lasts() {
    let mut rules = rules();
    let interview = app(1, "AI-Interview.exe", true);
    let chrome = app(2, "chrome.exe", false);
    rules.observe(&focus(0, Some(interview.clone()), chrome.clone()));
    assert!(rules.tick(9_999).is_empty());
    let first = rules.tick(10_000);
    assert_eq!(names(&first), [EventName::ApplicationFocusChange]);
    assert_eq!(
        (first[0].started_at_ms, first[0].duration_ms),
        (0, Some(10_000))
    );
    assert_eq!(first[0].details["ongoing"], true);
    let last = rules.observe(&focus(12_500, Some(chrome), interview));
    assert_eq!(
        (last[0].started_at_ms, last[0].duration_ms),
        (10_000, Some(2_500))
    );
    assert_eq!(last[0].details["continued"], true);
    assert_eq!(last[0].details["ongoing"], false);
}

#[test]
fn stopping_closes_an_open_absence() {
    let mut rules = rules();
    rules.observe(&focus(
        0,
        Some(app(1, "AI-Interview.exe", true)),
        app(2, "chrome.exe", false),
    ));
    let drafts = rules.finish(4_000);
    assert_eq!(names(&drafts), [EventName::ApplicationFocusChange]);
    assert_eq!(drafts[0].duration_ms, Some(4_000));
    assert!(rules.finish(9_000).is_empty());
}

#[test]
fn thresholds_come_from_the_policy() {
    let mut rules = DeviceRules::new(
        PolicyMatcher::new(&AppRules::default()),
        Thresholds {
            focus_away_ms: 10_000,
            ..Thresholds::default()
        },
        false,
    );
    let interview = app(1, "AI-Interview.exe", true);
    let chrome = app(2, "chrome.exe", false);
    rules.observe(&focus(0, Some(interview.clone()), chrome.clone()));
    assert!(
        rules
            .observe(&focus(6_000, Some(chrome), interview))
            .is_empty()
    );
}

#[test]
fn minimising_the_interview_app_for_more_than_three_seconds_is_reported() {
    let mut rules = rules();
    let interview = app(1, "AI-Interview.exe", true);
    let minimise = |at_ms, app: &AppRef, minimized| {
        Observation::Minimize(MinimizeChange {
            at_ms,
            app: app.clone(),
            minimized,
        })
    };
    // Other apps minimising don't matter.
    assert!(
        rules
            .observe(&minimise(0, &app(2, "chrome.exe", false), true))
            .is_empty()
    );
    rules.observe(&minimise(1_000, &interview, true));
    let drafts = rules.observe(&minimise(5_000, &interview, false));
    assert_eq!(names(&drafts), [EventName::WindowMinimized]);
    assert_eq!(drafts[0].duration_ms, Some(4_000));
    assert_eq!(drafts[0].details["app"], "AI-Interview.exe");
}

fn process(pid: u32, name: &str, sha256: &str) -> ProcessInfo {
    ProcessInfo {
        pid,
        parent_pid: 1,
        name: name.to_owned(),
        path: Some(format!(r"C:\Tools\{name}")),
        start_time_ms: Some(1_791_781_262_120),
        window_titles: vec![],
        sha256: Some(sha256.to_owned()),
        signature: SignatureInfo::default(),
        interview_app: false,
    }
}

#[test]
fn a_blocked_process_is_reported_once_with_its_metadata() {
    let mut rules = rules_with(
        json!({ "blocked": [ { "match": "hash", "value": "abc123", "category": "remote_access" } ] }),
        false,
    );
    let started = Observation::ProcessStarted {
        at_ms: 50,
        at_start: false,
        process: process(77, "renamed.exe", "ABC123"),
    };
    let drafts = rules.observe(&started);
    assert_eq!(names(&drafts), [EventName::BlockedProcessDetected]);
    let details = &drafts[0].details;
    assert_eq!(details["pid"], 77);
    assert_eq!(details["name"], "renamed.exe");
    assert_eq!(details["path"], r"C:\Tools\renamed.exe");
    assert_eq!(details["sha256"], "ABC123");
    assert_eq!(details["matched_by"], "hash");
    assert_eq!(details["category"], "remote_access");
    assert_eq!(details["severity_hint"], "critical");
    assert_eq!(details["already_running"], false);
    assert_eq!(details["start_time"], "2026-10-12T05:01:02.120Z");
    assert_eq!(drafts[0].started_at_ms, 50);
    assert!(rules.observe(&started).is_empty(), "once per process");
    assert!(
        rules
            .observe(&Observation::ProcessStarted {
                at_ms: 60,
                at_start: false,
                process: process(78, "fine.exe", "ffff"),
            })
            .is_empty()
    );
}

#[test]
fn a_window_title_rule_fires_when_the_title_appears() {
    let mut rules = rules_with(
        json!({ "blocked": [ { "match": "window_title", "value": "ChatGPT" } ] }),
        false,
    );
    assert!(
        rules
            .observe(&Observation::ProcessStarted {
                at_ms: 1,
                at_start: true,
                process: process(5, "browser.exe", "00"),
            })
            .is_empty()
    );
    let drafts = rules.observe(&Observation::ProcessWindowsChanged {
        at_ms: 2,
        pid: 5,
        window_titles: vec!["ChatGPT - Browser".to_owned()],
    });
    // Its first window also makes it an app the candidate opened (C8-27).
    assert_eq!(
        names(&drafts),
        [
            EventName::ApplicationOpened,
            EventName::BlockedProcessDetected
        ]
    );
    assert_eq!(drafts[1].details["severity_hint"], "warning");
    assert_eq!(
        drafts[1].details["window_titles"],
        json!(["ChatGPT - Browser"])
    );
}

fn windowed(pid: u32, name: &str) -> ProcessInfo {
    ProcessInfo {
        window_titles: vec![format!("{name} window")],
        ..process(pid, name, "00")
    }
}

fn started(at_ms: i64, at_start: bool, process: ProcessInfo) -> Observation {
    Observation::ProcessStarted {
        at_ms,
        at_start,
        process,
    }
}

fn exited(at_ms: i64, pid: u32, name: &str) -> Observation {
    Observation::ProcessExited {
        at_ms,
        pid,
        name: name.to_owned(),
    }
}

#[test]
fn an_app_with_a_window_opened_during_the_interview_is_reported_without_its_titles() {
    let mut rules = rules();
    let drafts = rules.observe(&started(100, false, windowed(40, "notepad.exe")));
    assert_eq!(names(&drafts), [EventName::ApplicationOpened]);
    assert_eq!(
        json!(drafts[0].details),
        json!({
            "pid": 40,
            "name": "notepad.exe",
            "publisher": null,
            "start_time": "2026-10-12T05:01:02.120Z",
            "already_running": false,
        }),
        "no window titles, no path"
    );
    assert_eq!(drafts[0].started_at_ms, 100);
    assert!(
        rules
            .observe(&started(110, false, process(41, "svchost.exe", "00")))
            .is_empty(),
        "a process with no window isn't an app the candidate opened"
    );
}

#[test]
fn a_valid_signature_names_the_publisher() {
    let mut rules = rules();
    let signed = ProcessInfo {
        signature: SignatureInfo {
            status: hv_monitor::SignatureStatus::Valid,
            signer: Some("Notepad Corp".to_owned()),
            ..SignatureInfo::default()
        },
        ..windowed(42, "notepad.exe")
    };
    let drafts = rules.observe(&started(5, false, signed));
    assert_eq!(drafts[0].details["publisher"], "Notepad Corp");
}

#[test]
fn an_app_running_at_the_start_is_opened_when_it_shows_its_first_window() {
    let mut rules = rules();
    assert!(
        rules
            .observe(&started(1, true, process(5, "slack.exe", "00")))
            .is_empty()
    );
    let drafts = rules.observe(&Observation::ProcessWindowsChanged {
        at_ms: 20,
        pid: 5,
        window_titles: vec!["Slack".to_owned()],
    });
    assert_eq!(names(&drafts), [EventName::ApplicationOpened]);
    assert_eq!(drafts[0].details["already_running"], true);
    assert!(
        rules
            .observe(&Observation::ProcessWindowsChanged {
                at_ms: 30,
                pid: 5,
                window_titles: vec!["Slack - general".to_owned()],
            })
            .is_empty(),
        "once while it runs"
    );
}

#[test]
fn an_app_that_showed_a_window_is_reported_closed_when_it_exits() {
    let mut rules = rules();
    assert!(
        rules
            .observe(&started(1, true, windowed(6, "excel.exe")))
            .is_empty(),
        "an app open at the start is in the inventory"
    );
    rules.observe(&started(10, false, windowed(7, "notepad.exe")));
    rules.observe(&started(10, false, process(8, "helper.exe", "00")));
    let closed = rules.observe(&exited(50, 7, "notepad.exe"));
    assert_eq!(names(&closed), [EventName::ApplicationClosed]);
    assert_eq!(
        json!(closed[0].details),
        json!({ "pid": 7, "name": "notepad.exe", "already_running": false })
    );
    assert_eq!(closed[0].started_at_ms, 50);
    let at_start = rules.observe(&exited(60, 6, "excel.exe"));
    assert_eq!(names(&at_start), [EventName::ApplicationClosed]);
    assert_eq!(at_start[0].details["already_running"], true);
    assert!(rules.observe(&exited(70, 8, "helper.exe")).is_empty());
    // Opened again: a new run, reported again.
    let again = rules.observe(&started(80, false, windowed(9, "notepad.exe")));
    assert_eq!(names(&again), [EventName::ApplicationOpened]);
}

#[test]
fn the_interviews_own_windows_are_not_apps() {
    let mut rules = rules();
    let own = ProcessInfo {
        interview_app: true,
        ..windowed(9, "msedgewebview2.exe")
    };
    assert!(rules.observe(&started(5, false, own)).is_empty());
    assert!(
        rules
            .observe(&exited(6, 9, "msedgewebview2.exe"))
            .is_empty()
    );
}

fn display(name: &str) -> DisplayInfo {
    DisplayInfo {
        name: name.to_owned(),
        x: 0,
        y: 0,
        width: 1920,
        height: 1080,
        primary: false,
    }
}

#[test]
fn plugging_in_a_second_monitor_is_an_external_display_change() {
    let change = Observation::DisplayChanged(DisplayChange {
        at_ms: 10,
        change: DisplayChangeKind::Connected,
        display: display(r"\\.\DISPLAY2"),
        previous: None,
        display_count: 2,
        previous_count: 1,
    });
    let drafts = rules().observe(&change);
    assert_eq!(names(&drafts), [EventName::ExternalDisplayChange]);
    assert_eq!(drafts[0].details["change"], "connected");
    assert_eq!(drafts[0].details["display_count"], 2);
    assert_eq!(drafts[0].details["severity_hint"], "warning");
    let strict = rules_with(json!({}), true).observe(&change);
    assert_eq!(strict[0].details["severity_hint"], "critical");
}

fn device(kind: DeviceKind, id: &str, name: &str) -> CaptureDevice {
    CaptureDevice {
        kind,
        id: id.to_owned(),
        name: name.to_owned(),
    }
}

fn device_change(at_ms: i64, change: DeviceChangeKind, device: CaptureDevice) -> Observation {
    Observation::DeviceChanged(DeviceChange {
        at_ms,
        change,
        device,
        remaining: 0,
    })
}

#[test]
fn the_active_camera_disconnecting_and_reconnecting_is_reported() {
    let mut rules = rules();
    rules.set_active_devices(Some("Integrated Camera".to_owned()), None);
    let cam = device(DeviceKind::Camera, "cam-1", "Integrated Camera");
    let other = device(DeviceKind::Camera, "cam-2", "USB Camera");
    assert!(
        rules
            .observe(&device_change(1, DeviceChangeKind::Disconnected, other))
            .is_empty(),
        "not the camera in use"
    );
    let gone = rules.observe(&device_change(
        2,
        DeviceChangeKind::Disconnected,
        cam.clone(),
    ));
    assert_eq!(names(&gone), [EventName::CameraDisconnected]);
    let back = rules.observe(&device_change(3, DeviceChangeKind::Connected, cam));
    assert_eq!(names(&back), [EventName::CameraReconnected]);
}

#[test]
fn without_an_active_device_any_microphone_disconnect_is_reported() {
    let mut rules = rules();
    let mic = device(DeviceKind::Microphone, "mic-1", "Microphone (Realtek)");
    let new = device(DeviceKind::Microphone, "mic-9", "Headset");
    assert!(
        rules
            .observe(&device_change(1, DeviceChangeKind::Connected, new))
            .is_empty(),
        "a new device isn't a reconnection"
    );
    let gone = rules.observe(&device_change(
        2,
        DeviceChangeKind::Disconnected,
        mic.clone(),
    ));
    assert_eq!(names(&gone), [EventName::MicDisconnected]);
    assert_eq!(gone[0].details["active"], serde_json::Value::Null);
    let back = rules.observe(&device_change(3, DeviceChangeKind::Connected, mic));
    assert_eq!(names(&back), [EventName::MicReconnected]);
}

#[test]
fn environment_observations_map_to_their_events() {
    let mut rules = rules();
    let sighting = WindowSighting {
        at_ms: 5,
        pid: 44,
        process_name: "overlay.exe".to_owned(),
        window_title: "Helper".to_owned(),
        display_affinity: 0x11,
        traits: WindowTraits::default(),
        width: 300,
        height: 200,
    };
    let cases = [
        (
            Observation::CaptureExcludedWindow(sighting.clone()),
            Some(EventName::CaptureExcludedWindow),
        ),
        (Observation::OverlayWindow(sighting), None),
        (
            Observation::RemoteSession(RemoteSession {
                at_ms: 6,
                remote_session: true,
                remote_control: false,
            }),
            Some(EventName::RemoteSessionDetected),
        ),
        (
            Observation::VirtualMachine(VirtualMachine {
                at_ms: 7,
                hypervisor_present: true,
                vendor: Some("VMwareVMware".to_owned()),
            }),
            Some(EventName::VmDetected),
        ),
        (
            Observation::ClientIntegrity(IntegrityFinding {
                at_ms: 8,
                reason: "debugger_attached".to_owned(),
                detail: None,
            }),
            Some(EventName::ClientIntegrityWarning),
        ),
        (
            Observation::VirtualDevice(VirtualDeviceFound {
                at_ms: 9,
                device: device(DeviceKind::Camera, "obs", "OBS Virtual Camera"),
                matched: "OBS Virtual Camera".to_owned(),
                at_start: true,
            }),
            Some(EventName::VirtualDeviceDetected),
        ),
    ];
    for (observation, expected) in cases {
        let drafts = rules.observe(&observation);
        assert_eq!(drafts.first().map(|d| d.event), expected, "{observation:?}");
        if let Some(draft) = drafts.first() {
            assert_eq!(draft.started_at_ms, observation.at_ms());
            assert_eq!(draft.source, hv_event_queue::Source::Native);
        }
    }
    let excluded = rules.observe(&Observation::CaptureExcludedWindow(WindowSighting {
        at_ms: 10,
        pid: 45,
        process_name: "x.exe".to_owned(),
        window_title: String::new(),
        display_affinity: 0x11,
        traits: WindowTraits::default(),
        width: 1,
        height: 1,
    }));
    assert_eq!(
        excluded[0].details["display_affinity"],
        "exclude_from_capture"
    );
}

/// A window that lies on top of the others, hiding in the given ways.
fn overlay(pid: u32, affinity: u32, traits: WindowTraits) -> Observation {
    Observation::OverlayWindow(WindowSighting {
        at_ms: 20,
        pid,
        process_name: "notes.exe".to_owned(),
        window_title: "Notes".to_owned(),
        display_affinity: affinity,
        traits: WindowTraits {
            topmost: true,
            ..traits
        },
        width: 400,
        height: 300,
    })
}

#[test]
fn an_overlay_is_sent_only_when_it_also_hides() {
    let mut rules = rules();
    let plain = WindowTraits::default();
    let click_through = WindowTraits {
        click_through: true,
        ..plain
    };
    let no_taskbar = WindowTraits {
        no_taskbar: true,
        ..plain
    };
    assert!(rules.observe(&overlay(60, 0, plain)).is_empty());
    for traits in [click_through, no_taskbar] {
        let drafts = rules.observe(&overlay(60, 0, traits));
        assert_eq!(names(&drafts), [EventName::UnexpectedWindow]);
        assert_eq!(drafts[0].details["process_name"], "notes.exe");
        assert_eq!(drafts[0].details["display_affinity"], "none");
        // Without a duration the server keeps it as information for the reviewer.
        assert_eq!(drafts[0].duration_ms, None);
    }
    // Hidden from capture too: CAPTURE_EXCLUDED_WINDOW already tells of it.
    assert!(rules.observe(&overlay(60, 0x11, click_through)).is_empty());
}

#[test]
fn windows_own_overlays_are_not_sent_and_the_publisher_is_named() {
    let mut rules = rules();
    let mut shell = process(61, "explorer.exe", "aa");
    shell.path = Some(r"C:\Windows\explorer.exe".to_owned());
    let mut helper = process(62, "notes.exe", "bb");
    helper.path = Some(r"D:\Tools\notes.exe".to_owned());
    helper.signature.signer = Some("Example Ltd".to_owned());
    helper.signature.status = hv_monitor::SignatureStatus::Valid;
    for process in [shell, helper] {
        rules.observe(&started(1, true, process));
    }
    let traits = WindowTraits {
        no_taskbar: true,
        ..WindowTraits::default()
    };
    assert!(rules.observe(&overlay(61, 0, traits)).is_empty());
    let drafts = rules.observe(&overlay(62, 0, traits));
    assert_eq!(names(&drafts), [EventName::UnexpectedWindow]);
    assert_eq!(drafts[0].details["publisher"], "Example Ltd");
    assert_eq!(drafts[0].details["no_taskbar"], true);
}

#[test]
fn the_process_list_at_the_start_is_one_info_event() {
    let mut rules = rules();
    let mut mail = process(10, "mail.exe", "aa");
    mail.window_titles = vec!["Inbox".to_owned()];
    mail.signature.signer = Some("Example Ltd".to_owned());
    mail.signature.status = hv_monitor::SignatureStatus::Valid;
    let drafts = rules.observe(&Observation::ProcessInventory {
        at_ms: 70,
        processes: vec![mail, process(11, "svc.exe", "bb")],
    });
    assert_eq!(names(&drafts), [EventName::ProcessInventory]);
    let details = &drafts[0].details;
    assert_eq!(details["count"], 2);
    assert_eq!(
        details["processes"][0],
        json!({
            "name": "mail.exe",
            "path": r"C:\Tools\mail.exe",
            "publisher": "Example Ltd",
            "window_titles": ["Inbox"],
        })
    );
    assert_eq!(
        details["processes"][1]["publisher"],
        serde_json::Value::Null
    );
    assert_eq!(drafts[0].started_at_ms, 70);
}

#[test]
fn the_process_list_is_bounded_on_the_device_and_names_only_verified_publishers() {
    // A huge list must never push a batch past the API's 1 MiB (review, 2026-11-21).
    let mut rules = rules();
    let long = "x".repeat(900);
    let processes: Vec<_> = (0..5_000)
        .map(|n| {
            let mut p = process(n, &format!("p{n}.exe"), "aa");
            p.path = Some(format!(r"C:\{long}\p{n}.exe"));
            p.window_titles = vec![long.clone(); 9];
            p.signature.signer = Some("Claims Corp".to_owned());
            p
        })
        .collect();
    let drafts = rules.observe(&Observation::ProcessInventory {
        at_ms: 1,
        processes,
    });
    let details = &drafts[0].details;
    assert_eq!(details["count"], 5_000);
    assert_eq!(details["truncated"], true);
    let size = serde_json::to_string(details).expect("json").len();
    assert!(
        size <= hv_event_queue::INVENTORY_BUDGET_BYTES,
        "{size} bytes"
    );
    let first = &details["processes"][0];
    assert_eq!(first["path"].as_str().map(str::len), Some(300));
    assert_eq!(first["window_titles"].as_array().map(Vec::len), Some(5));
    // Its signature isn't valid: no publisher.
    assert_eq!(first["publisher"], serde_json::Value::Null);
}

#[test]
fn the_process_list_marks_the_interviews_own_processes() {
    let mut rules = rules();
    let own = ProcessInfo {
        interview_app: true,
        ..process(12, "msedgewebview2.exe", "cc")
    };
    let drafts = rules.observe(&Observation::ProcessInventory {
        at_ms: 1,
        processes: vec![own, process(13, "svc.exe", "dd")],
    });
    let listed = &drafts[0].details["processes"];
    assert_eq!(listed[0]["interview_app"], true);
    assert!(listed[1].get("interview_app").is_none(), "only when true");
}

// Background apps (C8-29, owner 2026-12-07: "record every background apps that are running
// during the interview"): processes without a window, outside the Windows directory.

fn ticks(rules: &mut DeviceRules, now_ms: i64) -> Vec<EventDraft> {
    rules.tick(now_ms)
}

#[test]
fn a_background_app_started_during_the_interview_is_reported_once_it_has_run_a_moment() {
    let mut rules = rules();
    assert!(
        rules
            .observe(&started(1_000, false, process(50, "helper.exe", "00")))
            .is_empty()
    );
    assert!(ticks(&mut rules, 3_000).is_empty(), "not after two seconds");
    let opened = ticks(&mut rules, 6_000);
    assert_eq!(names(&opened), [EventName::ApplicationOpened]);
    assert_eq!(opened[0].started_at_ms, 1_000, "when it started");
    assert_eq!(
        json!(opened[0].details),
        json!({
            "pid": 50,
            "name": "helper.exe",
            "publisher": null,
            "start_time": "2026-10-12T05:01:02.120Z",
            "already_running": false,
            "background": true,
        })
    );
    // Another process of the same app is the same app.
    assert!(
        rules
            .observe(&started(7_000, false, process(51, "Helper.exe", "00")))
            .is_empty()
    );
    assert!(ticks(&mut rules, 20_000).is_empty());
}

#[test]
fn a_background_app_closes_a_minute_after_its_last_process_exits() {
    let mut rules = rules();
    rules.observe(&started(1_000, false, process(50, "helper.exe", "00")));
    rules.observe(&started(1_000, false, process(51, "helper.exe", "00")));
    ticks(&mut rules, 6_000);
    assert!(rules.observe(&exited(9_000, 50, "helper.exe")).is_empty());
    assert!(rules.observe(&exited(10_000, 51, "helper.exe")).is_empty());
    assert!(ticks(&mut rules, 30_000).is_empty(), "within the minute");
    let closed = ticks(&mut rules, 70_001);
    assert_eq!(names(&closed), [EventName::ApplicationClosed]);
    assert_eq!(
        closed[0].started_at_ms, 10_000,
        "when its last process exited"
    );
    assert_eq!(
        json!(closed[0].details),
        json!({ "name": "helper.exe", "already_running": false, "background": true })
    );
    assert!(ticks(&mut rules, 200_000).is_empty(), "once");
}

#[test]
fn a_process_of_the_same_app_returning_within_the_minute_cancels_the_close() {
    let mut rules = rules();
    rules.observe(&started(1_000, false, process(50, "updater.exe", "00")));
    ticks(&mut rules, 6_000);
    rules.observe(&exited(10_000, 50, "updater.exe"));
    rules.observe(&started(20_000, false, process(52, "updater.exe", "00")));
    assert!(
        ticks(&mut rules, 80_000).is_empty(),
        "no close, no second open"
    );
    rules.observe(&exited(90_000, 52, "updater.exe"));
    // The interview ends before the minute is up: the close is sent then.
    let closed = rules.finish(100_000);
    assert_eq!(names(&closed), [EventName::ApplicationClosed]);
    assert_eq!(closed[0].started_at_ms, 90_000);
}

#[test]
fn a_background_app_running_at_the_start_is_in_the_inventory_and_reported_when_it_closes() {
    let mut rules = rules();
    rules.observe(&started(1, true, process(60, "Docker Desktop.exe", "00")));
    assert!(ticks(&mut rules, 10_000).is_empty(), "the inventory has it");
    rules.observe(&exited(20_000, 60, "Docker Desktop.exe"));
    let closed = ticks(&mut rules, 81_000);
    assert_eq!(names(&closed), [EventName::ApplicationClosed]);
    assert_eq!(closed[0].details["already_running"], true);
    assert_eq!(closed[0].details["background"], true);
}

#[test]
fn windows_own_processes_unknown_paths_the_interview_and_short_runs_are_left_out() {
    let mut rules = rules();
    let system = ProcessInfo {
        path: Some(r"C:\WINDOWS\System32\svchost.exe".to_owned()),
        ..process(70, "svchost.exe", "00")
    };
    let no_path = ProcessInfo {
        path: None,
        ..process(71, "Registry", "00")
    };
    let own = ProcessInfo {
        interview_app: true,
        ..process(72, "msedgewebview2.exe", "00")
    };
    for process in [system, no_path, own] {
        rules.observe(&started(1_000, false, process));
    }
    // A process that ran for a second.
    rules.observe(&started(
        1_000,
        false,
        process(73, "setup-helper.exe", "00"),
    ));
    rules.observe(&exited(2_000, 73, "setup-helper.exe"));
    assert!(ticks(&mut rules, 10_000).is_empty());
    assert!(ticks(&mut rules, 100_000).is_empty());
    assert!(rules.finish(200_000).is_empty());
}

#[test]
fn an_app_with_a_window_is_not_also_a_background_app() {
    let mut rules = rules();
    let opened = rules.observe(&started(1_000, false, windowed(40, "notepad.exe")));
    assert_eq!(names(&opened), [EventName::ApplicationOpened]);
    rules.observe(&started(1_500, false, process(41, "notepad.exe", "00")));
    // One that shows its window a moment after it starts.
    rules.observe(&started(2_000, false, process(42, "slack.exe", "00")));
    let slack = rules.observe(&Observation::ProcessWindowsChanged {
        at_ms: 3_000,
        pid: 42,
        window_titles: vec!["Slack".to_owned()],
    });
    assert_eq!(names(&slack), [EventName::ApplicationOpened]);
    assert!(slack[0].details.get("background").is_none());
    assert!(ticks(&mut rules, 10_000).is_empty());
}

#[test]
fn at_most_300_background_apps_are_followed() {
    let mut rules = rules();
    for n in 0..310 {
        rules.observe(&started(
            1_000,
            false,
            process(n, &format!("tool{n}.exe"), "00"),
        ));
    }
    let opened = ticks(&mut rules, 10_000);
    assert_eq!(opened.len(), 300);
    assert!(
        opened
            .iter()
            .all(|d| d.event == EventName::ApplicationOpened)
    );
}
