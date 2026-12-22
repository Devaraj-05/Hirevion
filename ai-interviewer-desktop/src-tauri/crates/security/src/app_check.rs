//! What the app says it is, when the server asks (ADR-0115, contract interview-session): the
//! number the server gave, the version, the SHA-256 of the program file, its Windows signature
//! and whether something looks into the process, signed with the device key.
//!
//! The server compares the fingerprint with its releases. A changed copy of the app is noticed
//! that way; a program written to lie isn't, and the server doesn't rely on this alone.

use std::io::Read;

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::{SecurityError, Signer, jws};

const TYP: &str = "hv-app-check+jwt";

/// The statement's claims.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Statement {
    /// The number the server asked with.
    pub nonce: String,
    pub interview_id: String,
    pub version: String,
    pub channel: String,
    /// `x64` or `arm64`.
    pub arch: String,
    pub executable_sha256: String,
    /// What Windows says of the program file's signature: `valid`, `none`, `invalid`, `unknown`.
    pub signature: String,
    pub debugger: bool,
    /// The names of WebView2 override variables set at launch; never their values.
    pub environment: Vec<String>,
    /// Server time, in seconds.
    pub iat: f64,
    /// This PC's own clock, uncorrected, in seconds.
    pub clock: f64,
}

/// Signs the statement with the device key.
pub fn sign(signer: &dyn Signer, statement: &Statement) -> Result<String, SecurityError> {
    jws::sign(signer, TYP, statement)
}

/// Reads a statement back and checks its signature under the key it names (tests, diagnostics).
pub fn verify(token: &str) -> Result<Statement, SecurityError> {
    jws::verify(token, TYP).map(|(_, statement)| statement)
}

/// The SHA-256 of the program file this process runs from, in lower-case hex.
pub fn executable_sha256() -> std::io::Result<String> {
    let mut file = std::fs::File::open(std::env::current_exe()?)?;
    let mut hasher = Sha256::new();
    let mut buffer = vec![0u8; 1 << 20];
    loop {
        let read = file.read(&mut buffer)?;
        if read == 0 {
            break;
        }
        hasher.update(&buffer[..read]);
    }
    Ok(hasher
        .finalize()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect())
}
