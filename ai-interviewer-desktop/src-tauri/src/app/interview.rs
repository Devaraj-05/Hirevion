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

use super::commands::scan_apps;
use super::error::{CommandError, CommandResult};
use super::state::{AppCheck, AppState, Backend};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum InterviewAction {
    Briefing,
    SystemChecks,
    Consents,
    Accommodations,
    Start,
    Session,
    Answer,
    Workspace,
    Complete,
    /// The coding console (contract coding.md): the open coding question and its draft.
    Coding,
    /// The one submission of a coding question's code.
    CodingSubmit,
    /// The console's integrity events: kinds, times and lengths, never text or keystrokes.
    CodingTelemetry,
}

impl InterviewAction {
    pub fn route(self) -> (Method, &'static str) {
        match self {
            Self::Briefing => (Method::GET, "briefing"),
            Self::SystemChecks => (Method::POST, "system-checks"),
            Self::Consents => (Method::POST, "consents"),
            Self::Accommodations => (Method::POST, "accommodations"),
            Self::Start => (Method::POST, "start"),
            Self::Session => (Method::GET, "session"),
            Self::Answer => (Method::POST, "answer"),
            Self::Workspace => (Method::POST, "workspace"),
            Self::Complete => (Method::POST, "complete"),
            Self::Coding => (Method::GET, "coding"),
            Self::CodingSubmit => (Method::POST, "coding/submissions"),
            Self::CodingTelemetry => (Method::POST, "coding/telemetry"),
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

/// `GET /interviews/{id}/workspace/{question_id}` (ADR-0041): both ids are UUIDs.
pub fn workspace_draft_path(interview_id: &str, question_id: &str) -> CommandResult<String> {
    let valid = !question_id.is_empty()
        && question_id.len() <= 64
        && question_id
            .chars()
            .all(|c| c.is_ascii_hexdigit() || c == '-');
    if !valid {
        return Err(CommandError::new("invalid-question", None));
    }
    interview_path(interview_id, &format!("workspace/{question_id}"))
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
    }?;
    // The server's word on the third eye (a waiver already applied), for the heartbeat.
    match action {
        InterviewAction::Briefing => {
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
    eprintln!("start: the running apps couldn't be checked twice; the interview starts");
    Ok(())
}

/// A question's last saved workspace (`{ "draft": … | null }`), for the notes pad to restore
/// after a restart; a follow-up starts from the question it follows (ADR-0041).
#[tauri::command]
pub async fn workspace_draft(
    state: State<'_, AppState>,
    interview_id: String,
    question_id: String,
) -> CommandResult<serde_json::Value> {
    match &state.backend {
        Backend::Stub(stub) => stub.workspace_draft(&question_id),
        Backend::Live(session) => {
            // Only ids that are UUIDs reach the URL.
            let path = workspace_draft_path(&interview_id, &question_id)?;
            send_path(
                session,
                &state.session_tokens,
                &interview_id,
                Method::GET,
                &path,
                None,
            )
            .await
        }
    }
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
        assert_eq!(InterviewAction::Session.route(), (Method::GET, "session"));
        assert!(serde_json::from_str::<InterviewAction>("\"logout\"").is_err());
        // The coding console (contract coding.md).
        assert_eq!(InterviewAction::Coding.route(), (Method::GET, "coding"));
        let submit: InterviewAction = serde_json::from_str("\"coding_submit\"").expect("known");
        assert_eq!(submit.route(), (Method::POST, "coding/submissions"));
        let telemetry: InterviewAction =
            serde_json::from_str("\"coding_telemetry\"").expect("known");
        assert_eq!(telemetry.route(), (Method::POST, "coding/telemetry"));
    }

    #[test]
    fn a_workspace_draft_path_takes_only_uuid_like_ids() {
        let interview = "0190f1a2-0000-7000-8000-000000000000";
        let question = "0190f1a2-0000-7000-8000-00000000000b";
        assert_eq!(
            workspace_draft_path(interview, question).expect("valid"),
            format!("interviews/{interview}/workspace/{question}")
        );
        assert_eq!(
            workspace_draft_path(interview, "../coding")
                .unwrap_err()
                .code,
            "invalid-question"
        );
        assert_eq!(
            workspace_draft_path("x/y", question).unwrap_err().code,
            "invalid-interview"
        );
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
