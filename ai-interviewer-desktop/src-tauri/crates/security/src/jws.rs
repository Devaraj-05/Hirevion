//! Compact JWS signed with the device key: the DPoP proofs and the app's own statement.

use serde::{Deserialize, Serialize};

use crate::jwk::{b64, b64_decode};
use crate::{Jwk, SecurityError, Signer};

/// The JOSE header.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Header {
    pub typ: String,
    pub alg: String,
    pub jwk: Jwk,
}

const ALG: &str = "ES256";

/// Signs `claims` as a compact JWS of the type `typ`, with the public key in its header.
pub(crate) fn sign<T: Serialize>(
    signer: &dyn Signer,
    typ: &str,
    claims: &T,
) -> Result<String, SecurityError> {
    let header = Header {
        typ: typ.into(),
        alg: ALG.into(),
        jwk: signer.public_jwk(),
    };
    let signing_input = format!("{}.{}", encode_json(&header)?, encode_json(claims)?);
    let signature = signer.sign(signing_input.as_bytes())?;
    Ok(format!("{signing_input}.{}", b64(&signature)))
}

/// Parses a JWS of the type `typ` and checks its signature under the key in its header.
pub(crate) fn verify<T: for<'de> Deserialize<'de>>(
    token: &str,
    typ: &str,
) -> Result<(Header, T), SecurityError> {
    let mut parts = token.split('.');
    let (Some(header_b64), Some(claims_b64), Some(signature_b64), None) =
        (parts.next(), parts.next(), parts.next(), parts.next())
    else {
        return Err(SecurityError::InvalidProof(
            "expected three dot-separated parts".into(),
        ));
    };
    let header: Header = decode_json(header_b64)?;
    if header.typ != typ || header.alg != ALG {
        return Err(SecurityError::InvalidProof(format!(
            "unexpected header typ={} alg={}",
            header.typ, header.alg
        )));
    }
    let claims: T = decode_json(claims_b64)?;
    let signature = b64_decode(signature_b64)?;
    header
        .jwk
        .verify(format!("{header_b64}.{claims_b64}").as_bytes(), &signature)?;
    Ok((header, claims))
}

fn encode_json<T: Serialize>(value: &T) -> Result<String, SecurityError> {
    serde_json::to_vec(value)
        .map(|json| b64(&json))
        .map_err(|e| SecurityError::Encoding(e.to_string()))
}

fn decode_json<T: for<'de> Deserialize<'de>>(part: &str) -> Result<T, SecurityError> {
    let bytes = b64_decode(part).map_err(|e| SecurityError::InvalidProof(e.to_string()))?;
    serde_json::from_slice(&bytes).map_err(|e| SecurityError::InvalidProof(e.to_string()))
}
