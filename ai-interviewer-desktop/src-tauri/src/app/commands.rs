//! The commands the webview calls instead of the API (master plan §6.4, ADR-0018). Each
//! returns only what the screens show; tokens stay in Rust. Failures are `CommandError`s.

use std::sync::{Mutex, PoisonError};

use hv_api_client::ApiClient;
use hv_api_client::auth::{self, AppInfo, DeviceInfo, LoginRequest, Organization, OtpVerify};
use hv_event_queue::{AppRules, AppsToClose, PolicyMatcher};
use hv_system_check::CheckResult;
use tauri::State;

use super::error::{CommandError, CommandResult};
use super::state::{AppState, Backend};
use super::views::{AppInfoView, ProfileView, ReleaseView, RoundTripView, SignInView};

#[tauri::command]
pub fn app_info(state: State<'_, AppState>) -> AppInfoView {
    state.info.clone()
}

#[tauri::command]
pub async fn release_check(state: State<'_, AppState>) -> CommandResult<ReleaseView> {
    match &state.backend {
        Backend::Stub(_) => Ok(ReleaseView {
            status: "ok",
            latest_version: Some(state.info.version.clone()),
            minimum_version: None,
            download_url: None,
        }),
        Backend::Live(session) => {
            // Proofs carry server time; sync it before anything is signed.
            session.api().sync_clock().await?;
            let check = auth::release_check(
                session.api(),
                &state.info.version,
                &state.info.channel,
                &state.info.arch,
            )
            .await?;
            Ok(check.into())
        }
    }
}

#[tauri::command]
pub async fn sign_in(
    state: State<'_, AppState>,
    email: String,
    password: String,
) -> CommandResult<SignInView> {
    match &state.backend {
        Backend::Stub(stub) => stub.sign_in(email.trim(), &password),
        Backend::Live(session) => {
            let request = LoginRequest {
                email: email.trim().to_owned(),
                password,
                app: AppInfo {
                    version: state.info.version.clone(),
                    channel: state.info.channel.clone(),
                    os: state.info.os.clone(),
                    arch: state.info.arch.clone(),
                },
                device: DeviceInfo {
                    name: state.device_name.clone(),
                },
            };
            Ok(with_logo(session.api(), session.sign_in(&request).await?.into()).await)
        }
    }
}

#[tauri::command]
pub async fn verify_code(
    state: State<'_, AppState>,
    challenge_id: String,
    code: String,
) -> CommandResult<SignInView> {
    match &state.backend {
        Backend::Stub(stub) => stub.verify_code(&challenge_id, &code),
        Backend::Live(session) => Ok(with_logo(
            session.api(),
            session
                .verify_code(&OtpVerify { challenge_id, code })
                .await?
                .into(),
        )
        .await),
    }
}

#[tauri::command]
pub async fn resend_code(state: State<'_, AppState>, challenge_id: String) -> CommandResult<()> {
    match &state.backend {
        Backend::Stub(_) => Ok(()),
        Backend::Live(session) => Ok(session.resend_code(&challenge_id).await?),
    }
}

/// Always ends the local session; a failed server-side logout isn't the candidate's problem.
#[tauri::command]
pub async fn sign_out(state: State<'_, AppState>) -> CommandResult<()> {
    match &state.backend {
        Backend::Stub(stub) => stub.sign_out(),
        Backend::Live(session) => {
            // The uploads need the session; the segments wait on disk for the next sign-in.
            state.services.cancel_background();
            let _ = session.sign_out().await;
        }
    }
    Ok(())
}

#[tauri::command]
pub async fn profile(state: State<'_, AppState>) -> CommandResult<ProfileView> {
    match &state.backend {
        Backend::Stub(stub) => stub.profile(),
        Backend::Live(session) => {
            let me = session.me().await?;
            // Signed in: upload what an earlier run (a crash, a closed laptop) left behind.
            state.services.resume_pending();
            let mut view: ProfileView = me.into();
            attach_logo(session.api(), &mut view.organization).await;
            Ok(view)
        }
    }
}

/// Fetches the organisation's logo (ADR-0060) and keeps it as a `data:` URL, so the webview's
/// image policy can stay `'self' data: blob:`. A logo that can't be had is left out: it's
/// decoration, never a reason to fail sign-in.
async fn attach_logo(api: &ApiClient, organization: &mut Organization) {
    use base64::Engine as _;
    // The last logo fetched, by its path: the path names the content, so it never goes stale.
    static LAST: Mutex<Option<(String, String)>> = Mutex::new(None);
    let Some(path) = organization
        .brand
        .as_ref()
        .and_then(|brand| brand.logo_url.clone())
    else {
        return;
    };
    let cached = LAST
        .lock()
        .unwrap_or_else(PoisonError::into_inner)
        .as_ref()
        .filter(|(known, _)| *known == path)
        .map(|(_, data)| data.clone());
    if let Some(data) = cached {
        organization.logo_data = Some(data);
        return;
    }
    if let Ok(Some((kind, bytes))) = api.logo(&path).await {
        let encoded = base64::engine::general_purpose::STANDARD.encode(bytes);
        let data = format!("data:{kind};base64,{encoded}");
        *LAST.lock().unwrap_or_else(PoisonError::into_inner) = Some((path, data.clone()));
        organization.logo_data = Some(data);
    }
}

async fn with_logo(api: &ApiClient, mut view: SignInView) -> SignInView {
    if let SignInView::Ok(profile) = &mut view {
        attach_logo(api, &mut profile.organization).await;
    }
    view
}

#[tauri::command]
pub async fn native_checks(state: State<'_, AppState>) -> CommandResult<Vec<CheckResult>> {
    if let Backend::Stub(stub) = &state.backend
        && let Some(canned) = stub.native_checks()
    {
        return Ok(canned);
    }
    tauri::async_runtime::spawn_blocking(hv_system_check::native_checks)
        .await
        .map_err(|error| CommandError::new("check-failed", error.to_string()))
}

/// The running apps to close before Start (ADR-0046): those `rules` block, matched as the
/// interview's monitor would match them, and the other apps with a window.
#[tauri::command]
pub async fn apps_to_close(
    state: State<'_, AppState>,
    rules: AppRules,
) -> CommandResult<AppsToClose> {
    scan_apps(&state, &rules).await
}

/// The running apps `rules` block and the other apps with a window: the check before Start and
/// the start command's own look (C8-17).
pub async fn scan_apps(state: &AppState, rules: &AppRules) -> CommandResult<AppsToClose> {
    if let Backend::Stub(stub) = &state.backend
        && let Some(canned) = stub.apps_to_close()
    {
        return Ok(canned);
    }
    let matcher = PolicyMatcher::new(rules);
    // Hashing every executable is the slow part: only when a rule compares hashes.
    let with_hash = rules.uses_hash();
    tauri::async_runtime::spawn_blocking(move || {
        let read_file = |process: &hv_monitor::ProcessInfo| matcher.needs_file_facts(process);
        let running = hv_monitor::running_processes(std::process::id(), with_hash, &read_file);
        hv_event_queue::apps_to_close(&running, &matcher)
    })
    .await
    .map_err(|error| CommandError::new("check-failed", error.to_string()))
}

#[tauri::command]
pub async fn screen_capture_probe(state: State<'_, AppState>) -> CommandResult<CheckResult> {
    if let Backend::Stub(stub) = &state.backend
        && let Some(canned) = stub.screen_capture()
    {
        return Ok(canned);
    }
    tauri::async_runtime::spawn_blocking(hv_system_check::screen_capture_probe)
        .await
        .map_err(|error| CommandError::new("check-failed", error.to_string()))
}

#[tauri::command]
pub async fn api_round_trip(state: State<'_, AppState>) -> CommandResult<RoundTripView> {
    match &state.backend {
        Backend::Stub(_) => Ok(RoundTripView { rtt_ms: 42 }),
        Backend::Live(session) => {
            let sample = session.api().sync_clock().await?;
            Ok(RoundTripView {
                rtt_ms: sample.round_trip_ms,
            })
        }
    }
}
