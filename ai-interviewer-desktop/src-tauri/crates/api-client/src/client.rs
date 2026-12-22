use std::sync::{Arc, Mutex, PoisonError};
use std::time::{Duration, Instant};

use hv_security::{Signer, dpop};
use reqwest::header::{ACCEPT, AUTHORIZATION, CONTENT_TYPE, HeaderValue, RETRY_AFTER};
use reqwest::{Method, Response};
use serde::Serialize;
use serde::de::DeserializeOwned;
use url::Url;

use crate::ApiError;
use crate::clock::{Clock, ClockSample, local_now_ms};

const DPOP: &str = "DPoP";
const DPOP_NONCE: &str = "DPoP-Nonce";
const USE_DPOP_NONCE: &str = "use-dpop-nonce";
const JSON: &str = "application/json";
const BYTES: &str = "application/octet-stream";

/// The `User-Agent` every request sends: `HirevionInterview/<version> (Windows <build>; <arch>)`.
pub fn user_agent(app_version: &str, windows_build: &str, arch: &str) -> String {
    format!("HirevionInterview/{app_version} (Windows {windows_build}; {arch})")
}

/// Talks to the Hirevion API with DPoP-bound requests.
///
/// Call [`ApiClient::sync_clock`] at start-up: proofs are stamped in server time, and the server
/// refuses proofs more than 60 s off.
pub struct ApiClient {
    http: reqwest::Client,
    base: Url,
    signer: Arc<dyn Signer>,
    /// The latest `DPoP-Nonce` the server sent.
    nonce: Mutex<Option<String>>,
    clock: Clock,
}

impl std::fmt::Debug for ApiClient {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("ApiClient")
            .field("base", &self.base.as_str())
            .field("clock", &self.clock.best())
            .finish_non_exhaustive()
    }
}

const LOGO_PREFIX: &str = "/api/v1/branding/logos/";
const LOGO_MAX_BYTES: u64 = 262_144;
const LOGO_TYPES: [&str; 3] = ["image/png", "image/jpeg", "image/webp"];
const LOGO_TIMEOUT: Duration = Duration::from_secs(3);

/// The SHA-256 in a logo path, if the path is exactly a logo's (64 lower-case hex digits).
pub fn logo_hash(path: &str) -> Option<&str> {
    let sha = path.strip_prefix(LOGO_PREFIX)?;
    (sha.len() == 64
        && sha
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)))
    .then_some(sha)
}

impl ApiClient {
    /// A client for the API at `base`, the `/api/v1` root (for example
    /// `https://api.hirevion.localhost/api/v1`). Request paths are relative to it.
    ///
    /// TLS is rustls with the operating system's verifier, so certificates trusted in the
    /// Windows store (the local Caddy CA, corporate CAs) are accepted.
    pub fn new(base: Url, signer: Arc<dyn Signer>, user_agent: String) -> Result<Self, ApiError> {
        if base.cannot_be_a_base() || !matches!(base.scheme(), "https" | "http") {
            return Err(ApiError::Security(format!(
                "the API base must be an http(s) URL, not {base}"
            )));
        }
        let mut base = base;
        base.set_query(None);
        base.set_fragment(None);
        if !base.path().ends_with('/') {
            let with_slash = format!("{}/", base.path());
            base.set_path(&with_slash);
        }
        let http = reqwest::Client::builder()
            .tls_backend_preconfigured(tls_config()?)
            .user_agent(user_agent)
            // A redirect would replay the token and proof somewhere else.
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(Duration::from_secs(10))
            .timeout(Duration::from_secs(30))
            .build()
            .map_err(|e| ApiError::Network(error_chain(&e)))?;
        Ok(Self {
            http,
            base,
            signer,
            nonce: Mutex::new(None),
            clock: Clock::default(),
        })
    }

    /// The API root, always ending in `/`.
    pub fn base(&self) -> &Url {
        &self.base
    }

    /// The device key that signs the proofs.
    pub fn signer(&self) -> &Arc<dyn Signer> {
        &self.signer
    }

    /// Measures the server time with `GET /time` and keeps the sample with the shortest round
    /// trip seen so far. Returns this measurement.
    ///
    /// This is the one request sent without a proof: its `iat` couldn't be trusted before the
    /// clock is known.
    pub async fn sync_clock(&self) -> Result<ClockSample, ApiError> {
        #[derive(serde::Deserialize)]
        struct ServerTime {
            received_at_ms: i64,
            sent_at_ms: i64,
        }

        let url = self.url("time")?;
        let started = Instant::now();
        let t0 = local_now_ms();
        let response = self
            .http
            .get(url)
            .header(ACCEPT, JSON)
            .send()
            .await
            .map_err(network)?;
        let t3 = t0.saturating_add(i64::try_from(started.elapsed().as_millis()).unwrap_or(0));
        if !response.status().is_success() {
            return Err(problem_from(response).await);
        }
        let bytes = response.bytes().await.map_err(network)?;
        let time: ServerTime = serde_json::from_slice(&bytes)
            .map_err(|e| ApiError::Decode(format!("GET /time: {e}")))?;
        let sample = ClockSample::from_timestamps(t0, time.received_at_ms, time.sent_at_ms, t3);
        self.clock.record(sample);
        Ok(sample)
    }

    /// The best clock sample so far, if the clock was synced.
    pub fn clock(&self) -> Option<ClockSample> {
        self.clock.best()
    }

    /// The server's time now, in milliseconds since the Unix epoch (local time until synced).
    pub fn server_now_ms(&self) -> i64 {
        local_now_ms().saturating_add(self.clock.best().map_or(0, |s| s.offset_ms))
    }

    /// Sends a request and decodes the JSON answer.
    ///
    /// `path` is relative to the API root and may carry a query string. `body` is sent as JSON.
    /// `token`, when given, is sent as `Authorization: DPoP <token>` and bound into the proof.
    pub async fn send<B: Serialize + ?Sized, T: DeserializeOwned>(
        &self,
        method: Method,
        path: &str,
        body: Option<&B>,
        token: Option<&str>,
    ) -> Result<T, ApiError> {
        let response = self.execute(method, path, body, token).await?;
        let bytes = response.bytes().await.map_err(network)?;
        serde_json::from_slice(&bytes).map_err(|e| ApiError::Decode(format!("{path}: {e}")))
    }

    /// Sends a request and returns its JSON answer as it is, or `null` when the answer has no
    /// body (`202`, `204`). For calls whose answers the caller passes on without reading.
    pub async fn send_value(
        &self,
        method: Method,
        path: &str,
        body: Option<&serde_json::Value>,
        token: Option<&str>,
    ) -> Result<serde_json::Value, ApiError> {
        let response = self.execute(method, path, body, token).await?;
        let bytes = response.bytes().await.map_err(network)?;
        if bytes.iter().all(u8::is_ascii_whitespace) {
            return Ok(serde_json::Value::Null);
        }
        serde_json::from_slice(&bytes).map_err(|e| ApiError::Decode(format!("{path}: {e}")))
    }

    /// Sends a request whose answer has no body we need (`202`, `204`).
    pub async fn send_no_content<B: Serialize + ?Sized>(
        &self,
        method: Method,
        path: &str,
        body: Option<&B>,
        token: Option<&str>,
    ) -> Result<(), ApiError> {
        self.execute(method, path, body, token).await.map(drop)
    }

    /// Uploads `body` as plain bytes and returns how long that took with the JSON answer. The
    /// time counts whether it worked or not, so a caller can tell a slow line from a refusal.
    /// It covers the body going out and the answer coming back.
    pub async fn send_bytes(
        &self,
        path: &str,
        body: Vec<u8>,
        token: Option<&str>,
        timeout: Duration,
    ) -> (Duration, Result<serde_json::Value, ApiError>) {
        let started = Instant::now();
        let answer = async {
            let response = self
                .request(
                    Method::POST,
                    path,
                    Some((BYTES, body)),
                    token,
                    Some(timeout),
                )
                .await?;
            let bytes = response.bytes().await.map_err(network)?;
            serde_json::from_slice(&bytes).map_err(|e| ApiError::Decode(format!("{path}: {e}")))
        }
        .await;
        (started.elapsed(), answer)
    }

    /// An organisation's logo, given the path the API names it by
    /// (`/api/v1/branding/logos/{sha256}`, ADR-0060): its type and bytes, or None when the path
    /// isn't one, the logo is gone, or the answer isn't a PNG, JPEG or WebP of at most 256 KiB.
    /// Logos are public, so this is sent without a token or proof.
    pub async fn logo(&self, path: &str) -> Result<Option<(String, Vec<u8>)>, ApiError> {
        let Some(sha) = logo_hash(path) else {
            return Ok(None);
        };
        let url = self.url(&format!("branding/logos/{sha}"))?;
        // Decoration: never worth holding up sign-in for long.
        let mut response = self
            .http
            .get(url)
            .timeout(LOGO_TIMEOUT)
            .send()
            .await
            .map_err(network)?;
        if !response.status().is_success()
            || response
                .content_length()
                .is_some_and(|length| length > LOGO_MAX_BYTES)
        {
            return Ok(None);
        }
        let kind = response
            .headers()
            .get(CONTENT_TYPE)
            .and_then(|value| value.to_str().ok())
            .unwrap_or_default()
            .to_owned();
        if !LOGO_TYPES.contains(&kind.as_str()) {
            return Ok(None);
        }
        // Read in chunks and stop past the limit, whatever the length header said (or didn't).
        let mut bytes = Vec::new();
        while let Some(chunk) = response.chunk().await.map_err(network)? {
            bytes.extend_from_slice(&chunk);
            if bytes.len() as u64 > LOGO_MAX_BYTES {
                return Ok(None);
            }
        }
        Ok((!bytes.is_empty()).then_some((kind, bytes)))
    }

    /// Resolves `path` against the API root, refusing anything that would leave it.
    pub fn url(&self, path: &str) -> Result<Url, ApiError> {
        let leaves = |why: &str| ApiError::Security(format!("refused path {path:?}: {why}"));
        if path.starts_with(['/', '\\']) || path.contains("://") {
            return Err(leaves("paths are relative to the API root"));
        }
        let url = self.base.join(path).map_err(|e| leaves(&e.to_string()))?;
        if url.origin() != self.base.origin() || !url.path().starts_with(self.base.path()) {
            return Err(leaves("it resolves outside the API root"));
        }
        Ok(url)
    }

    async fn execute<B: Serialize + ?Sized>(
        &self,
        method: Method,
        path: &str,
        body: Option<&B>,
        token: Option<&str>,
    ) -> Result<Response, ApiError> {
        let body = body
            .map(serde_json::to_vec)
            .transpose()
            .map_err(|e| ApiError::Decode(format!("request body for {path}: {e}")))?
            .map(|body| (JSON, body));
        self.request(method, path, body, token, None).await
    }

    /// Sends `body` (its content type and bytes) with a fresh proof; `timeout` replaces the
    /// client's own for this request.
    async fn request(
        &self,
        method: Method,
        path: &str,
        body: Option<(&'static str, Vec<u8>)>,
        token: Option<&str>,
        timeout: Option<Duration>,
    ) -> Result<Response, ApiError> {
        let url = self.url(path)?;
        let authorization = token
            .map(|token| {
                let mut value = HeaderValue::from_str(&format!("DPoP {token}"))
                    .map_err(|_| ApiError::Security("the token isn't a valid header".into()))?;
                value.set_sensitive(true);
                Ok::<_, ApiError>(value)
            })
            .transpose()?;

        let mut retried = false;
        loop {
            let nonce = self
                .nonce
                .lock()
                .unwrap_or_else(PoisonError::into_inner)
                .clone();
            let proof = dpop::proof(
                self.signer.as_ref(),
                method.as_str(),
                url.as_str(),
                token,
                nonce.as_deref(),
                self.server_now_ms().div_euclid(1000),
            )?;
            let mut request = self
                .http
                .request(method.clone(), url.clone())
                .header(DPOP, proof)
                .header(ACCEPT, JSON);
            if let Some(authorization) = &authorization {
                request = request.header(AUTHORIZATION, authorization.clone());
            }
            if let Some((kind, body)) = &body {
                request = request.header(CONTENT_TYPE, *kind).body(body.clone());
            }
            if let Some(timeout) = timeout {
                request = request.timeout(timeout);
            }
            let response = request.send().await.map_err(network)?;

            // The server may hand out a fresh nonce on any answer; keep the latest.
            let fresh_nonce = response
                .headers()
                .get(DPOP_NONCE)
                .and_then(|v| v.to_str().ok())
                .map(str::to_owned);
            if let Some(fresh) = &fresh_nonce {
                *self.nonce.lock().unwrap_or_else(PoisonError::into_inner) = Some(fresh.clone());
            }
            if response.status().is_success() {
                return Ok(response);
            }
            let error = problem_from(response).await;
            if !retried && fresh_nonce.is_some() && error.is_problem(USE_DPOP_NONCE) {
                retried = true;
                continue;
            }
            return Err(error);
        }
    }
}

/// rustls with the ring provider and the OS certificate verifier.
fn tls_config() -> Result<rustls::ClientConfig, ApiError> {
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let verifier = rustls_platform_verifier::Verifier::new(provider.clone())
        .map_err(|e| ApiError::Security(format!("TLS verifier: {e}")))?;
    Ok(rustls::ClientConfig::builder_with_provider(provider)
        .with_safe_default_protocol_versions()
        .map_err(|e| ApiError::Security(format!("TLS versions: {e}")))?
        .dangerous()
        .with_custom_certificate_verifier(Arc::new(verifier))
        .with_no_client_auth())
}

/// Turns an error answer into [`ApiError::Problem`].
async fn problem_from(response: Response) -> ApiError {
    let status = response.status().as_u16();
    let retry_after = response
        .headers()
        .get(RETRY_AFTER)
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.trim().parse::<u64>().ok());
    let bytes = match response.bytes().await {
        Ok(bytes) => bytes,
        Err(error) => return network(error),
    };
    let body = serde_json::from_slice::<serde_json::Value>(&bytes).unwrap_or_else(|_| {
        if bytes.is_empty() {
            serde_json::Value::Null
        } else {
            serde_json::Value::String(String::from_utf8_lossy(&bytes).into_owned())
        }
    });
    let code = body
        .get("code")
        .and_then(serde_json::Value::as_str)
        .map_or_else(|| format!("http-{status}"), str::to_owned);
    let detail = body
        .get("detail")
        .and_then(serde_json::Value::as_str)
        .map(str::to_owned);
    ApiError::Problem {
        status,
        code,
        detail,
        retry_after,
        body,
    }
}

fn network(error: reqwest::Error) -> ApiError {
    ApiError::Network(error_chain(&error))
}

/// The error and its sources, joined: reqwest's own message rarely says what went wrong.
fn error_chain(error: &dyn std::error::Error) -> String {
    let mut message = error.to_string();
    let mut source = error.source();
    while let Some(cause) = source {
        message.push_str(": ");
        message.push_str(&cause.to_string());
        source = cause.source();
    }
    message
}

#[cfg(test)]
mod logo_tests {
    use super::logo_hash;

    #[test]
    fn only_a_logo_path_names_a_logo() {
        let sha = "a1".repeat(32);
        assert_eq!(
            logo_hash(&format!("/api/v1/branding/logos/{sha}")),
            Some(sha.as_str())
        );
        for path in [
            "/api/v1/branding/logos/".to_owned(),
            format!("/api/v1/branding/logos/{}", "A1".repeat(32)),
            format!("/api/v1/branding/logos/{sha}/x"),
            format!("https://evil.example/api/v1/branding/logos/{sha}"),
            format!("/api/v1/candidate-auth/me?{sha}"),
        ] {
            assert_eq!(logo_hash(&path), None, "{path}");
        }
    }
}
