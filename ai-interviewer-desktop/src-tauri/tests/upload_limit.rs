//! The upload limit's command as the webview calls it: `invoke("recording_upload_limit", { kbps })`
//! through Tauri's own IPC, to the bandwidth every recording upload paces itself by (Q136).

use hirevion_desktop_lib::{AppState, service_commands};
use serde_json::json;
use tauri::Manager;
use tauri::ipc::{CallbackFn, InvokeBody};
use tauri::test::{INVOKE_KEY, get_ipc_response, mock_builder, mock_context, noop_assets};
use tauri::webview::InvokeRequest;

#[test]
fn the_webview_sets_and_lifts_the_upload_limit() {
    let app = mock_builder()
        .manage(AppState::stubbed("0.1.0"))
        .invoke_handler(tauri::generate_handler![
            service_commands::recording_upload_limit
        ])
        .build(mock_context(noop_assets()))
        .expect("a mock app");
    let window = tauri::WebviewWindowBuilder::new(&app, "main", tauri::WebviewUrl::default())
        .build()
        .expect("a window");
    let call = |kbps: serde_json::Value| {
        let origin = if cfg!(windows) {
            "http://tauri.localhost"
        } else {
            "tauri://localhost"
        };
        let request = InvokeRequest {
            cmd: "recording_upload_limit".into(),
            callback: CallbackFn(0),
            error: CallbackFn(1),
            url: origin.parse().expect("a URL"),
            body: InvokeBody::from(json!({ "kbps": kbps })),
            headers: tauri::http::HeaderMap::new(),
            invoke_key: INVOKE_KEY.to_owned(),
        };
        get_ipc_response(&window, request)
    };
    let state = app.state::<AppState>();
    let uploads = state.services.uploads();
    let limit = || uploads.bandwidth().limit();

    // An interview starts to record.
    uploads.begin();
    call(json!(800)).expect("set");
    assert_eq!(limit(), Some(100_000), "800 kbps in bytes a second");
    call(json!(null)).expect("lifted");
    assert_eq!(limit(), None);
    assert!(call(json!("fast")).is_err());
    assert_eq!(limit(), None);
}
