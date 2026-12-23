//! The app's long-lived state: who it is (version, OS, device), and the candidate session,
//! either against the API or, in debug builds with `HV_DESKTOP_STUB=1`, the stub.

use std::path::Path;
use std::sync::Arc;

use hv_api_client::{ApiClient, SessionManager, Url, user_agent};
use hv_security::{Signer, Vault};

use super::app_identity::AboutApp;
use super::interview::SessionTokens;
use super::services::Services;
use super::stub::Stub;
use super::third_eye::Pairings;
use super::views::AppInfoView;

/// The API root compiled into release builds (`HV_API_URL` at build time).
const DEFAULT_API_URL: &str = match option_env!("HV_API_URL") {
    Some(url) => url,
    None => "https://api.hirevion.localhost/api/v1/",
};
pub const CHANNEL: &str = "stable";

pub enum Backend {
    Live(Arc<SessionManager>),
    Stub(Box<Stub>),
}

pub struct AppState {
    pub info: AppInfoView,
    pub device_name: String,
    pub backend: Backend,
    /// Interview-session tokens, kept until the server rejects one. Shared with the uploaders.
    pub session_tokens: Arc<SessionTokens>,
    /// Monitoring, proctoring events and recordings during an interview.
    pub services: Services,
    /// What the app tells the server it is, when it asks.
    pub about: Arc<AboutApp>,
    /// Each interview's third-eye pairing (its id only), kept across restarts.
    pub third_eye: Pairings,
    /// Each interview's apps check, from its briefing: Start looks at the running apps again
    /// with its rules (C8-17), unless the server allows open apps (C8-29).
    pub app_rules: std::sync::Mutex<std::collections::HashMap<String, AppCheck>>,
}

/// An interview's apps check, as its briefing gives it.
#[derive(Debug, Clone)]
pub struct AppCheck {
    pub rules: hv_event_queue::AppRules,
    /// The server lets Start go on with apps open (`open_apps: "allow"`, a test server; never
    /// production). The apps running are recorded either way (ADR-0088).
    pub allow_open: bool,
}

/// The API root: the build-time default, which debug builds may override at run time.
pub fn api_url() -> Result<Url, String> {
    let configured = if cfg!(debug_assertions) {
        std::env::var("HV_API_URL").unwrap_or_else(|_| DEFAULT_API_URL.to_owned())
    } else {
        DEFAULT_API_URL.to_owned()
    };
    // The client resolves relative paths against the root, so it must end with a slash.
    let root = if configured.ends_with('/') {
        configured
    } else {
        format!("{configured}/")
    };
    Url::parse(&root).map_err(|error| format!("HV_API_URL is not a URL: {error}"))
}

/// Whether the eye check reads canned looks instead of the camera: the stub backend, or
/// `HV_DESKTOP_STUB_GAZE=1` (the chaos drills run the real API on WebView2's fake camera, which
/// shows no face; B5, ADR-0106). Never in a release build.
fn canned_gaze(debug: bool, stub: bool, gaze: Option<&str>) -> bool {
    debug && (stub || gaze == Some("1"))
}

fn arch() -> &'static str {
    match std::env::consts::ARCH {
        "x86_64" => "x64",
        "aarch64" => "arm64",
        other => other,
    }
}

#[cfg(windows)]
fn device_key() -> Result<Arc<dyn Signer>, String> {
    hv_security::NcryptKey::open_or_create(hv_security::DEVICE_KEY_NAME, true)
        .map(|key| Arc::new(key) as Arc<dyn Signer>)
        .map_err(|error| format!("the device key couldn't be opened: {error}"))
}

#[cfg(not(windows))]
fn device_key() -> Result<Arc<dyn Signer>, String> {
    Ok(Arc::new(hv_security::SoftwareKey::generate()))
}

impl AppState {
    pub fn new(
        version: &str,
        data_dir: &Path,
        integrity_variables: Vec<String>,
        debugger_present: bool,
    ) -> Result<Self, String> {
        let stub = cfg!(debug_assertions)
            && std::env::var("HV_DESKTOP_STUB").is_ok_and(|value| value == "1");
        let about = Arc::new(AboutApp {
            environment: integrity_variables,
            debugger: debugger_present,
            ..this_app(version)
        });
        if stub {
            return Ok(Self {
                about,
                ..Self::stubbed(version)
            });
        }
        let info = app_info(version, false);
        // The User-Agent wants the build ("26200.9457"), the last word of the description.
        let build = info.os.rsplit(' ').next().unwrap_or("unknown");
        let api = ApiClient::new(
            api_url()?,
            device_key()?,
            user_agent(version, build, arch()),
        )
        .map_err(|error| error.to_string())?;
        let session = Arc::new(SessionManager::new(api, Vault::new(data_dir.join("vault"))));
        let session_tokens = Arc::new(SessionTokens::default());
        // The recording store opens at launch; a crash's leftovers are repaired here and
        // uploaded after sign-in.
        let services = Services::live(
            about.clone(),
            data_dir,
            session.clone(),
            session_tokens.clone(),
        );
        Ok(Self {
            info,
            device_name: device_name(),
            backend: Backend::Live(session),
            session_tokens,
            services,
            about,
            third_eye: Pairings::load(data_dir.join("third-eye.json")),
            app_rules: std::sync::Mutex::default(),
        })
    }

    /// The app without a server (`HV_DESKTOP_STUB=1`, and the integration tests): canned
    /// answers, nothing recorded, nothing written.
    pub fn stubbed(version: &str) -> Self {
        Self {
            info: app_info(version, true),
            device_name: device_name(),
            backend: Backend::Stub(Box::new(Stub::from_env())),
            session_tokens: Arc::new(SessionTokens::default()),
            services: Services::disabled(),
            about: Arc::new(this_app(version)),
            third_eye: Pairings::default(),
            app_rules: std::sync::Mutex::default(),
        }
    }
}

fn this_app(version: &str) -> AboutApp {
    AboutApp {
        version: version.to_owned(),
        channel: CHANNEL.to_owned(),
        arch: arch().to_owned(),
        ..AboutApp::default()
    }
}

fn app_info(version: &str, stub: bool) -> AppInfoView {
    AppInfoView {
        version: version.to_owned(),
        channel: CHANNEL.to_owned(),
        arch: arch().to_owned(),
        os: hv_system_check::os_description(),
        debug: cfg!(debug_assertions),
        stub,
        canned_gaze: canned_gaze(
            cfg!(debug_assertions),
            stub,
            std::env::var("HV_DESKTOP_STUB_GAZE").ok().as_deref(),
        ),
    }
}

fn device_name() -> String {
    std::env::var("COMPUTERNAME").unwrap_or_else(|_| "Windows PC".to_owned())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_api_root_ends_with_a_slash() {
        assert!(api_url().expect("a URL").as_str().ends_with('/'));
    }

    #[test]
    fn only_debug_builds_read_canned_looks() {
        // The stub backend, or the drills' switch against the real API.
        assert!(canned_gaze(true, true, None));
        assert!(canned_gaze(true, false, Some("1")));
        assert!(!canned_gaze(true, false, None));
        assert!(!canned_gaze(true, false, Some("0")));
        // A release build never does, whatever is set.
        assert!(!canned_gaze(false, true, Some("1")));
        assert!(!canned_gaze(false, false, Some("1")));
    }
}
