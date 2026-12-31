//! The interview calls (contract interview-session), made from Rust with the interview's
//! session token. The webview names an action from a fixed list; it never builds a path or
//! holds the token (ADR-0018). The one thing it does receive is the LiveKit participant token
//! from `start`: a short-lived media token the in-webview LiveKit client needs to join the room.

use std::collections::HashMap;
use std::sync::Mutex;

use hv_api_client::{ApiError, Method, SessionManager};
use serde::Deserialize;
use tauri::State;

use hv_event_queue::{AppRules, holds_start};

use super::app_identity::checked;
use super::commands::scan_apps;
use super::error::{CommandError, CommandResult};
use super::journal::say;
use super::state::{AppCheck, AppState, Backend};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum InterviewAction {
    Briefing,
    /// The candidate's choice of the interview's language, where the recruiter gives it
    /// (ADR-0161); answers the briefing in that language.
    BriefingLanguage,
    SystemChecks,
    /// A room of its own for the network check's sound test (Q19): short-lived media tokens for
    /// a room that is no interview's.
    NetworkRoom,
    Consents,
    /// The candidate's photo or ID photo before the start, or a still during the interview
    /// (ADR-0162).
    IdentityPhoto,
    /// They show who they are to a person instead.
    IdentityOtherWay,
    Accommodations,
    Start,
    Session,
    Workspace,
    Complete,
    /// The coding console (contract coding.md): the open coding question and its draft.
    Coding,
    /// Runs the code on the question's examples, in the server's sandbox (ADR-0141).
    CodingRun,
    /// The one submission of a coding question's code.
    CodingSubmit,
    /// The console's integrity events: kinds, times and lengths, never text or keystrokes.
    CodingTelemetry,
    /// A person of the hiring team (live help, ADR-0116): what they wrote and whether the
    /// interview waits.
    Help,
    HelpAsk,
    HelpMessage,
    HelpClose,
    /// The candidate is ready: a waiting interview goes on.
    HelpContinue,
    /// A technical problem with the app's log, once the candidate has read it and agreed
    /// (ADR-0174).
    ProblemReport,
}

impl InterviewAction {
    pub fn route(self) -> (Method, &'static str) {
        match self {
            Self::Briefing => (Method::GET, "briefing"),
            Self::BriefingLanguage => (Method::PUT, "briefing/language"),
            Self::SystemChecks => (Method::POST, "system-checks"),
            Self::NetworkRoom => (Method::POST, "network-check/room"),
            Self::Consents => (Method::POST, "consents"),
            Self::IdentityPhoto => (Method::POST, "identity-photos"),
            Self::IdentityOtherWay => (Method::POST, "identity-other-way"),
            Self::Accommodations => (Method::POST, "accommodations"),
            Self::Start => (Method::POST, "start"),
            Self::Session => (Method::GET, "session"),
            Self::Workspace => (Method::POST, "workspace"),
            Self::Complete => (Method::POST, "complete"),
            Self::Coding => (Method::GET, "coding"),
            Self::CodingRun => (Method::POST, "coding/runs"),
            Self::CodingSubmit => (Method::POST, "coding/submissions"),
            Self::CodingTelemetry => (Method::POST, "coding/telemetry"),
            Self::Help => (Method::GET, "help"),
            Self::HelpAsk => (Method::POST, "help"),
            Self::HelpMessage => (Method::POST, "help/messages"),
            Self::HelpClose => (Method::POST, "help/close"),
            Self::HelpContinue => (Method::POST, "help/continue"),
            Self::ProblemReport => (Method::POST, "problem-reports"),
        }
    }
}

/// Interview ids are UUIDs; anything else never reaches a URL path, a file name or a store.
pub fn check_interview_id(interview_id: &str) -> CommandResult<()> {
    let valid = !interview_id.is_empty()
        && interview_id.len() <= 64
        && interview_id
            .chars()
            .all(|c| c.is_ascii_hexdigit() || c == '-');
    if valid {
        Ok(())
    } else {
        Err(CommandError::new("invalid-interview", None))
    }
}

pub fn interview_path(interview_id: &str, rest: &str) -> CommandResult<String> {
    check_interview_id(interview_id)?;
    Ok(format!("interviews/{interview_id}/{rest}"))
}

/// Session tokens per interview, kept until the server rejects one.
#[derive(Default)]
pub struct SessionTokens(Mutex<HashMap<String, String>>);

impl SessionTokens {
    pub fn get(&self, interview_id: &str) -> Option<String> {
        self.0.lock().ok()?.get(interview_id).cloned()
    }

    pub fn put(&self, interview_id: &str, token: String) {
        if let Ok(mut tokens) = self.0.lock() {
            tokens.insert(interview_id.to_owned(), token);
        }
    }

    pub fn forget(&self, interview_id: &str) {
        if let Ok(mut tokens) = self.0.lock() {
            tokens.remove(interview_id);
        }
    }
}

pub async fn session_token(
    session: &SessionManager,
    tokens: &SessionTokens,
    interview_id: &str,
) -> Result<String, ApiError> {
    if let Some(token) = tokens.get(interview_id) {
        return Ok(token);
    }
    let token = session.session_token(interview_id).await?.session_token;
    tokens.put(interview_id, token.clone());
    Ok(token)
}

/// Sends one interview call; a rejected session token (`token-invalid`, e.g. expired) is
/// replaced once.
pub async fn send(
    session: &SessionManager,
    tokens: &SessionTokens,
    interview_id: &str,
    action: InterviewAction,
    body: Option<&serde_json::Value>,
) -> CommandResult<serde_json::Value> {
    let (method, rest) = action.route();
    let path = interview_path(interview_id, rest)?;
    send_path(session, tokens, interview_id, method, &path, body).await
}

/// Sends a call that the interview's session token authorises (`path` is fixed by Rust, never
/// by the webview); a rejected token is replaced once.
pub async fn send_path(
    session: &SessionManager,
    tokens: &SessionTokens,
    interview_id: &str,
    method: Method,
    path: &str,
    body: Option<&serde_json::Value>,
) -> CommandResult<serde_json::Value> {
    check_interview_id(interview_id)?;
    for attempt in 0..2 {
        let token = session_token(session, tokens, interview_id).await?;
        let answer = session
            .api()
            .send_value(method.clone(), path, body, Some(&token))
            .await;
        match answer {
            Err(error) if attempt == 0 && error.is_problem("token-invalid") => {
                tokens.forget(interview_id);
            }
            other => return other.map_err(CommandError::from),
        }
    }
    Err(CommandError::new("signed-out", None))
}

#[tauri::command]
pub async fn interview_request(
    state: State<'_, AppState>,
    interview_id: String,
    action: InterviewAction,
    body: Option<serde_json::Value>,
) -> CommandResult<serde_json::Value> {
    if matches!(action, InterviewAction::Start) {
        apps_closed(&state, &interview_id).await?;
        if let Backend::Live(session) = &state.backend {
            checked(session, &state.session_tokens, &state.about, &interview_id).await?;
        }
    }
    let answer = match &state.backend {
        Backend::Stub(stub) => stub.interview(&interview_id, action, body.as_ref()),
        Backend::Live(session) => {
            send(
                session,
                &state.session_tokens,
                &interview_id,
                action,
                body.as_ref(),
            )
            .await
        }
    }
    // Which call and the server's code: never what was sent or answered.
    .inspect_err(|error| say!("api: {action:?} failed: {}", error.code))?;
    // The server's word on the third eye (a waiver already applied), for the heartbeat.
    match action {
        InterviewAction::Briefing | InterviewAction::BriefingLanguage => {
            state.third_eye.note_mode(&interview_id, &answer);
            note_app_rules(&state, &interview_id, &answer);
        }
        InterviewAction::Start | InterviewAction::Session => {
            state.third_eye.note_mode(&interview_id, &answer["state"]);
        }
        _ => {}
    }
    Ok(answer)
}

/// The interview's apps check from its briefing: its app rules, and whether the server lets
/// Start go on with apps open (`open_apps: "allow"`, a test server; C8-29, ADR-0088). None when
/// the interview doesn't check apps.
fn app_check(briefing: &serde_json::Value) -> Option<AppCheck> {
    if briefing["app_rules"].is_null() {
        return None;
    }
    let rules = serde_json::from_value::<AppRules>(briefing["app_rules"].clone()).ok()?;
    Some(AppCheck {
        rules,
        allow_open: briefing["open_apps"] == "allow",
    })
}

fn note_app_rules(state: &AppState, interview_id: &str, briefing: &serde_json::Value) {
    if let Ok(mut known) = state.app_rules.lock() {
        match app_check(briefing) {
            Some(check) => {
                known.insert(interview_id.to_owned(), check);
            }
            None => {
                known.remove(interview_id);
            }
        }
    }
}

/// Start refuses while any app still runs (owner, 2026-12-02; C8-17, ADR-0074), so the rule
/// holds whatever the page shows, unless the server allows open apps (C8-29). A look that fails
/// twice lets Start go on: a failed look isn't an open app, and the monitor reports what runs
/// during the interview.
async fn apps_closed(state: &AppState, interview_id: &str) -> CommandResult<()> {
    let check = state
        .app_rules
        .lock()
        .ok()
        .and_then(|known| known.get(interview_id).cloned());
    let Some(check) = check.filter(|check| !check.allow_open) else {
        return Ok(());
    };
    for _ in 0..2 {
        if let Ok(apps) = scan_apps(state, &check.rules).await {
            if holds_start(&apps) {
                return Err(CommandError::new("apps-open", None));
            }
            return Ok(());
        }
    }
    say!("start: the running apps couldn't be checked twice; the interview starts");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_uuid_like_interview_ids_reach_a_path() {
        assert_eq!(
            interview_path("0190f1a2-0000-7000-8000-000000000000", "start").expect("valid"),
            "interviews/0190f1a2-0000-7000-8000-000000000000/start"
        );
        for bad in ["", "../me", "a/b", "x?y=1", "%2e%2e"] {
            assert_eq!(
                interview_path(bad, "start").unwrap_err().code,
                "invalid-interview"
            );
        }
    }

    #[test]
    fn every_action_maps_to_the_contract() {
        let action: InterviewAction = serde_json::from_str("\"system_checks\"").expect("known");
        assert_eq!(action.route(), (Method::POST, "system-checks"));
        assert_eq!(InterviewAction::Briefing.route(), (Method::GET, "briefing"));
        let language: InterviewAction =
            serde_json::from_str("\"briefing_language\"").expect("known");
        assert_eq!(language.route(), (Method::PUT, "briefing/language"));
        let room: InterviewAction = serde_json::from_str("\"network_room\"").expect("known");
        assert_eq!(room.route(), (Method::POST, "network-check/room"));
        assert_eq!(InterviewAction::Session.route(), (Method::GET, "session"));
        assert!(serde_json::from_str::<InterviewAction>("\"logout\"").is_err());
        // Answers are spoken (ADR-0104): there is no typed one to send.
        assert!(serde_json::from_str::<InterviewAction>("\"answer\"").is_err());
        // The coding console (contract coding.md).
        assert_eq!(InterviewAction::Coding.route(), (Method::GET, "coding"));
        let run: InterviewAction = serde_json::from_str("\"coding_run\"").expect("known");
        assert_eq!(run.route(), (Method::POST, "coding/runs"));
        let submit: InterviewAction = serde_json::from_str("\"coding_submit\"").expect("known");
        assert_eq!(submit.route(), (Method::POST, "coding/submissions"));
        let telemetry: InterviewAction =
            serde_json::from_str("\"coding_telemetry\"").expect("known");
        assert_eq!(telemetry.route(), (Method::POST, "coding/telemetry"));
        // Live help (ADR-0116).
        assert_eq!(InterviewAction::Help.route(), (Method::GET, "help"));
        for (name, rest) in [
            ("help_ask", "help"),
            ("help_message", "help/messages"),
            ("help_close", "help/close"),
            ("help_continue", "help/continue"),
            // Support tools (ADR-0174).
            ("problem_report", "problem-reports"),
        ] {
            let action: InterviewAction =
                serde_json::from_value(serde_json::json!(name)).expect("known");
            assert_eq!(action.route(), (Method::POST, rest));
        }
    }

    #[test]
    fn the_briefing_says_whether_start_waits_for_the_apps_to_close() {
        // C8-29 (owner, 2026-12-07): the server decides; production always waits.
        let rules = serde_json::json!({ "blocked": [], "allowed": [] });
        let allow = serde_json::json!({ "app_rules": rules, "open_apps": "allow" });
        let check = app_check(&allow).expect("apps are checked");
        assert!(check.allow_open);
        let close = serde_json::json!({ "app_rules": rules, "open_apps": "close" });
        assert!(!app_check(&close).expect("checked").allow_open);
        // A server from before C8-29 says nothing: Start waits.
        let older = serde_json::json!({ "app_rules": rules });
        assert!(!app_check(&older).expect("checked").allow_open);
        let unchecked = serde_json::json!({ "app_rules": null, "open_apps": "allow" });
        assert!(app_check(&unchecked).is_none());
    }

    #[test]
    fn a_forgotten_token_is_fetched_again() {
        let tokens = SessionTokens::default();
        tokens.put("iv", "t1".into());
        assert_eq!(tokens.get("iv").as_deref(), Some("t1"));
        tokens.forget("iv");
        assert_eq!(tokens.get("iv"), None);
    }
}
