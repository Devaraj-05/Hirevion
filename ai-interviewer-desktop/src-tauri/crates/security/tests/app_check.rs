//! The app's statement about itself (ADR-0115).

use hv_security::app_check::{Statement, executable_sha256, sign, verify};
use hv_security::{SoftwareKey, dpop};
use sha2::{Digest, Sha256};

fn statement() -> Statement {
    Statement {
        nonce: "n-1".into(),
        interview_id: "0190f1a2-0000-7000-8000-000000000000".into(),
        version: "1.4.0".into(),
        channel: "stable".into(),
        arch: "x64".into(),
        executable_sha256: "ab".repeat(32),
        signature: "valid".into(),
        debugger: false,
        environment: vec!["WEBVIEW2_USER_DATA_FOLDER".into()],
        iat: 1_797_000_000.5,
        clock: 1_797_000_090.25,
    }
}

#[test]
fn a_signed_statement_reads_back_and_a_changed_one_does_not() {
    let key = SoftwareKey::generate();
    let token = sign(&key, &statement()).expect("signed");
    assert_eq!(verify(&token).expect("verified"), statement());

    let other = sign(
        &key,
        &Statement {
            version: "9.9.9".into(),
            ..statement()
        },
    )
    .expect("signed");
    let mut parts: Vec<&str> = token.split('.').collect();
    parts[1] = other.split('.').nth(1).expect("claims");
    assert!(verify(&parts.join(".")).is_err());
}

#[test]
fn a_dpop_proof_is_no_statement_and_a_statement_no_proof() {
    let key = SoftwareKey::generate();
    let proof = dpop::proof(&key, "GET", "https://a.test/p", None, None, 1).expect("signed");
    assert!(verify(&proof).is_err());
    assert!(dpop::verify(&sign(&key, &statement()).expect("signed")).is_err());
}

#[test]
fn the_fingerprint_is_the_running_program_files() {
    let bytes = std::fs::read(std::env::current_exe().expect("a path")).expect("readable");
    let expected: String = Sha256::digest(&bytes)
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect();
    assert_eq!(executable_sha256().expect("hashed"), expected);
}
