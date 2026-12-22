//! DPoP proofs (RFC 9449), as `docs/api/contracts/README.md` specifies them.
//!
//! A proof is a compact JWS: header `{"typ":"dpop+jwt","alg":"ES256","jwk":…}` and claims
//! `jti` (a fresh UUID), `htm`, `htu` (no query or fragment), `iat` (server time),
//! `ath` (when an access token is sent) and `nonce` (when the server asked for one).

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::jwk::b64;
pub use crate::jws::Header as ProofHeader;
use crate::{SecurityError, Signer, jws};

/// The proof's claims.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ProofClaims {
    pub jti: String,
    pub htm: String,
    pub htu: String,
    pub iat: i64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ath: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub nonce: Option<String>,
}

/// A proof whose signature verified under the JWK in its own header.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct VerifiedProof {
    pub header: ProofHeader,
    pub claims: ProofClaims,
}

const TYP: &str = "dpop+jwt";

/// Builds and signs a DPoP proof for one request.
///
/// - `method` is the HTTP method (`htm`), as sent.
/// - `url` is the request URL; the query and fragment are dropped for `htu`.
/// - `access_token`, when the request carries one, adds `ath`.
/// - `nonce`, when the server gave one, adds `nonce`.
/// - `iat_unix` is the server time in seconds.
pub fn proof(
    signer: &dyn Signer,
    method: &str,
    url: &str,
    access_token: Option<&str>,
    nonce: Option<&str>,
    iat_unix: i64,
) -> Result<String, SecurityError> {
    let claims = ProofClaims {
        jti: uuid::Uuid::new_v4().to_string(),
        htm: method.into(),
        htu: htu(url).into(),
        iat: iat_unix,
        ath: access_token.map(access_token_hash),
        nonce: nonce.map(str::to_owned),
    };
    jws::sign(signer, TYP, &claims)
}

/// The `ath` claim: base64url SHA-256 of the access token.
pub fn access_token_hash(access_token: &str) -> String {
    b64(&Sha256::digest(access_token.as_bytes()))
}

/// The `htu` claim: the URL without its query or fragment.
pub fn htu(url: &str) -> &str {
    match url.find(['?', '#']) {
        Some(end) => &url[..end],
        None => url,
    }
}

/// Parses a proof and checks its header and its signature under the header's JWK.
///
/// This doesn't check `iat`, `jti` replay, `htm`/`htu` or `ath` against a request: the
/// server does that. It's for tests and diagnostics.
pub fn verify(proof: &str) -> Result<VerifiedProof, SecurityError> {
    let (header, claims) = jws::verify(proof, TYP)?;
    Ok(VerifiedProof { header, claims })
}

#[cfg(test)]
mod tests {
    use super::htu;

    #[test]
    fn htu_drops_query_and_fragment() {
        assert_eq!(htu("https://a.test/p?q=1"), "https://a.test/p");
        assert_eq!(htu("https://a.test/p#f"), "https://a.test/p");
        assert_eq!(htu("https://a.test/p#f?x"), "https://a.test/p");
        assert_eq!(htu("https://a.test/p"), "https://a.test/p");
    }
}
