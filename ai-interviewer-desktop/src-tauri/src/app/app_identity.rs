//! What this copy of the app is, told to the server when it asks (ADR-0115; contract
//! interview-session, "The app check"): while the candidate prepares, at Start, and every ten
//! minutes during the interview, when the question comes with a heartbeat's answer.
//!
//! The server decides what the answer is worth. A copy it won't begin an interview with comes
//! back as `app-outdated` or `app-not-verified`, and the app then shows how to get the right one.

use std::sync::{Arc, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};

use hv_api_client::{Method, SessionManager};
use hv_monitor::{SignatureStatus, file_signature};
use hv_security::app_check::{Statement, executable_sha256, sign};
use serde_json::{Value, json};
use tauri::State;
use tokio::sync::mpsc;

use super::error::{CommandError, CommandResult};
use super::interview::{SessionTokens, interview_path, send_path};
use super::journal::say;
use super::state::{AppState, Backend};

/// Who the app is and how it was started.
#[derive(Debug, Clone, Default)]
pub struct AboutApp {
    pub version: String,
    pub channel: String,
    pub arch: String,
    /// The `WEBVIEW2_*` variables that were set at launch; the monitor reports them too, as
    /// `CLIENT_INTEGRITY_WARNING` events.
    pub environment: Vec<String>,
    /// A debugger was attached at launch.
    pub debugger: bool,
}

/// The program file's fingerprint and what Windows says of its signature.
type Program = (String, &'static str);

fn signature_word(status: SignatureStatus) -> &'static str {
    match status {
        SignatureStatus::Valid => "valid",
        SignatureStatus::Unsigned => "none",
        SignatureStatus::Invalid => "invalid",
        SignatureStatus::Unknown => "unknown",
    }
}

/// Read once: a running program's file can't change, and a rejoin has no time to spare.
fn program() -> CommandResult<Program> {
    static READ: OnceLock<Program> = OnceLock::new();
    if let Some(known) = READ.get() {
        return Ok(known.clone());
    }
    let unreadable = |error: std::io::Error| CommandError::new("security", error.to_string());
    let sha256 = executable_sha256().map_err(unreadable)?;
    let path = std::env::current_exe().map_err(unreadable)?;
    let read = (sha256, signature_word(file_signature(&path).status));
    Ok(READ.get_or_init(|| read).clone())
}

fn seconds(ms: i64) -> f64 {
    ms as f64 / 1000.0
}

fn statement(
    about: &AboutApp,
    (executable_sha256, signature): Program,
    nonce: &str,
    interview_id: &str,
    server_now_ms: i64,
) -> Statement {
    let clock = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0.0, |since| since.as_secs_f64());
    Statement {
        nonce: nonce.to_owned(),
        interview_id: interview_id.to_owned(),
        version: about.version.clone(),
        channel: about.channel.clone(),
        arch: about.arch.clone(),
        executable_sha256,
        signature: signature.to_owned(),
        debugger: about.debugger || hv_security::integrity::debugger_present(),
        environment: about.environment.clone(),
        iat: seconds(server_now_ms),
        clock,
    }
}

/// Why this copy may not begin the interview, or `None` when it may.
fn refusal(answer: &Value) -> Option<CommandError> {
    if answer["may_start"] != false {
        return None;
    }
    let code = if answer["outcome"] == "outdated" {
        "app-outdated"
    } else {
        "app-not-verified"
    };
    Some(CommandError {
        code: code.to_owned(),
        detail: None,
        extra: json!({
            "minimum_version": answer["minimum_version"],
            "download_url": answer["download_url"],
        }),
    })
}

/// Answers the server's question (`nonce`), or asks for one first, and returns its verdict.
async fn tell(
    session: &SessionManager,
    tokens: &SessionTokens,
    about: &AboutApp,
    interview_id: &str,
    nonce: Option<String>,
) -> CommandResult<Value> {
    let post = async |rest: &str, body: Option<Value>| {
        let path = interview_path(interview_id, rest)?;
        send_path(
            session,
            tokens,
            interview_id,
            Method::POST,
            &path,
            body.as_ref(),
        )
        .await
    };
    let nonce = match nonce {
        Some(nonce) => nonce,
        None => post("app-check/challenge", None).await?["nonce"]
            .as_str()
            .ok_or_else(|| CommandError::new("unexpected-response", None))?
            .to_owned(),
    };
    let program = tauri::async_runtime::spawn_blocking(program)
        .await
        .map_err(|error| CommandError::new("security", error.to_string()))??;
    let api = session.api();
    let said = statement(about, program, &nonce, interview_id, api.server_now_ms());
    let signed = sign(api.signer().as_ref(), &said)
        .map_err(|error| CommandError::new("security", error.to_string()))?;
    post("app-check", Some(json!({ "statement": signed }))).await
}

/// Tells the server what the app is and fails when it won't begin an interview with it. Any other
/// failure is only logged: the server asks again at Start and has the last word there.
pub async fn checked(
    session: &SessionManager,
    tokens: &SessionTokens,
    about: &AboutApp,
    interview_id: &str,
) -> CommandResult<()> {
    match tell(session, tokens, about, interview_id, None).await {
        Ok(answer) => refusal(&answer).map_or(Ok(()), Err),
        Err(error) => {
            say!("app check: {} {:?}", error.code, error.detail);
            Ok(())
        }
    }
}

/// Answers the questions that come with the heartbeats until the session ends. One that couldn't
/// be answered stays unanswered: the server notes that and asks again.
pub async fn answer_questions(
    mut questions: mpsc::Receiver<String>,
    session: Arc<SessionManager>,
    tokens: Arc<SessionTokens>,
    about: Arc<AboutApp>,
    interview_id: String,
) {
    while let Some(nonce) = questions.recv().await {
        if let Err(error) = tell(&session, &tokens, &about, &interview_id, Some(nonce)).await {
            say!("app check: {} {:?}", error.code, error.detail);
        }
    }
}

/// While the candidate prepares: a copy of the app that can't begin the interview is told so
/// before they go through the steps.
#[tauri::command]
pub async fn app_check(state: State<'_, AppState>, interview_id: String) -> CommandResult<()> {
    match &state.backend {
        Backend::Stub(_) => Ok(()),
        Backend::Live(session) => {
            checked(session, &state.session_tokens, &state.about, &interview_id).await
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_statement_says_what_runs_and_the_pcs_own_clock() {
        let about = AboutApp {
            version: "1.4.0".into(),
            channel: "stable".into(),
            arch: "x64".into(),
            environment: vec!["WEBVIEW2_USER_DATA_FOLDER".into()],
            debugger: false,
        };
        let read = program().expect("this test's own file");
        assert_eq!(read.0.len(), 64);
        let said = statement(&about, read.clone(), "n", "iv", 1_797_000_000_250);
        assert_eq!(said.version, "1.4.0");
        assert_eq!(said.executable_sha256, read.0);
        assert_eq!(said.environment, ["WEBVIEW2_USER_DATA_FOLDER"]);
        assert!((said.iat - 1_797_000_000.25).abs() < 1e-6);
        // Uncorrected: the server compares it with its own.
        assert!(said.clock > 1_700_000_000.0);
    }

    #[test]
    fn only_a_copy_the_server_refuses_holds_the_interview_back() {
        assert!(refusal(&json!({ "outcome": "verified", "may_start": true })).is_none());
        // A development server records an unknown build and lets it begin.
        assert!(refusal(&json!({ "outcome": "unknown_build", "may_start": true })).is_none());
        // A server from before the check says nothing.
        assert!(refusal(&json!({})).is_none());
        let old = refusal(&json!({ "outcome": "outdated", "may_start": false,
                                   "minimum_version": "2.0.0", "download_url": null }))
        .expect("refused");
        assert_eq!(old.code, "app-outdated");
        assert_eq!(old.extra["minimum_version"], "2.0.0");
        let other = refusal(&json!({ "outcome": "altered", "may_start": false })).expect("refused");
        assert_eq!(other.code, "app-not-verified");
    }
}
