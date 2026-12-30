// How the app's Windows files are signed, and what a good signature is (Q131, ADR-0163). No side
// effects, so the tests can check every way without a certificate.
//
// Everything that identifies the certificate comes from the environment; nothing is in the
// repository and nothing secret is ever put on a command line or printed:
//
//   HV_SIGN_METHOD      certificate | artifact-signing | command | development
//                       (default: `certificate` with HV_SIGN_THUMBPRINT, else `development`)
//   HV_SIGN_REQUIRED=1  the build fails unless it is signed for real (`bundle --release` sets it)
//   HV_SIGN_PUBLISHER   the publisher's name exactly as in the certificate (its CN); a release
//                       needs it, so files signed by anybody else are never shipped
//   HV_SIGN_TIMESTAMP_URL  RFC 3161 timestamp server: the signature outlives the certificate
//   HV_SIGNTOOL         signtool.exe, when the Windows SDK's isn't found
//
//   certificate         a certificate in the Windows certificate store, its key on a hardware
//                       token or behind a cloud HSM's Windows driver: HV_SIGN_THUMBPRINT
//   artifact-signing    Azure Artifact Signing: HV_SIGN_DLIB (Azure.CodeSigning.Dlib.dll),
//                       HV_SIGN_ENDPOINT, HV_SIGN_ACCOUNT, HV_SIGN_PROFILE; its own library reads
//                       AZURE_TENANT_ID, AZURE_CLIENT_ID and AZURE_CLIENT_SECRET
//   command             any other signer, as a cloud HSM's own tool: HV_SIGN_COMMAND, a JSON list
//                       of the program and its arguments with "{file}" where the file goes. The
//                       tool reads its credentials from its own environment variables.
//   development         the self-signed certificate of `dev-signing-cert.ps1`; never a release

export const METHODS = ["certificate", "artifact-signing", "command", "development"];
export const ARTIFACT_SIGNING_TIMESTAMP = "http://timestamp.acs.microsoft.com";

const NEEDS = {
  certificate: ["HV_SIGN_THUMBPRINT"],
  "artifact-signing": ["HV_SIGN_DLIB", "HV_SIGN_ENDPOINT", "HV_SIGN_ACCOUNT", "HV_SIGN_PROFILE"],
  command: ["HV_SIGN_COMMAND"],
  development: [],
};

export function signingRequired(env, release = false) {
  return release || env.HV_SIGN_REQUIRED === "1";
}

function commandList(text) {
  let list;
  try {
    list = JSON.parse(text);
  } catch {
    list = null;
  }
  if (
    !Array.isArray(list) ||
    list.length < 2 ||
    !list.every((part) => typeof part === "string" && part !== "") ||
    !list.slice(1).some((part) => part.includes("{file}"))
  ) {
    // The value itself isn't repeated: somebody may have put a password in it.
    throw new Error(
      'HV_SIGN_COMMAND must be a JSON list of strings with "{file}" in it, as ["tool","sign","{file}"]',
    );
  }
  return list;
}

/**
 * The way to sign, from the environment; null when nothing is to be signed. Throws an Error that
 * says what is missing, by name and never by value.
 */
export function signingPlan(env, { release = false } = {}) {
  const required = signingRequired(env, release);
  if (env.HV_SIGN === "0") {
    if (required) throw new Error("HV_SIGN=0 skips signing, but this build must be signed");
    return null;
  }
  const method = env.HV_SIGN_METHOD || (env.HV_SIGN_THUMBPRINT ? "certificate" : "development");
  if (!METHODS.includes(method)) {
    throw new Error(`HV_SIGN_METHOD is one of ${METHODS.join(", ")}`);
  }
  if (required && method === "development") {
    throw new Error(
      "this build must be signed with a real certificate, and none is set " +
        "(docs/runbooks/desktop-signing.md)",
    );
  }
  const missing = NEEDS[method].filter((name) => !env[name]);
  const timestampUrl =
    env.HV_SIGN_TIMESTAMP_URL || (method === "artifact-signing" ? ARTIFACT_SIGNING_TIMESTAMP : "");
  if (required && !env.HV_SIGN_PUBLISHER) missing.push("HV_SIGN_PUBLISHER");
  if (required && method === "certificate" && !timestampUrl) missing.push("HV_SIGN_TIMESTAMP_URL");
  if (missing.length) throw new Error(`signing by ${method} needs ${missing.join(", ")}`);
  if (method === "certificate" && !/^[0-9A-Fa-f]{40}$/.test(env.HV_SIGN_THUMBPRINT)) {
    throw new Error("HV_SIGN_THUMBPRINT is the certificate's SHA-1 thumbprint, 40 hex digits");
  }
  if (timestampUrl && !/^https?:\/\//.test(timestampUrl)) {
    throw new Error("HV_SIGN_TIMESTAMP_URL is an http or https address");
  }
  return {
    method,
    required,
    publisher: env.HV_SIGN_PUBLISHER || null,
    timestampUrl: timestampUrl || null,
    ...(method === "certificate" ? { thumbprint: env.HV_SIGN_THUMBPRINT } : {}),
    ...(method === "command" ? { command: commandList(env.HV_SIGN_COMMAND) } : {}),
    ...(method === "artifact-signing"
      ? {
          dlib: env.HV_SIGN_DLIB,
          metadata: {
            Endpoint: env.HV_SIGN_ENDPOINT,
            CodeSigningAccountName: env.HV_SIGN_ACCOUNT,
            CertificateProfileName: env.HV_SIGN_PROFILE,
          },
        }
      : {}),
  };
}

/**
 * The program and arguments that sign `file`. `signtool` and `metadataFile` (Artifact Signing's
 * settings, written by the caller) are paths. Always SHA-256; timestamped when there is a server.
 */
export function signInvocation(plan, file, { signtool, metadataFile } = {}) {
  if (plan.method === "command") {
    const [program, ...args] = plan.command.map((part) => part.replaceAll("{file}", file));
    return { program, args };
  }
  const args = ["sign", "/fd", "SHA256"];
  if (plan.timestampUrl) args.push("/tr", plan.timestampUrl, "/td", "SHA256");
  if (plan.method === "artifact-signing") args.push("/dlib", plan.dlib, "/dmdf", metadataFile);
  else args.push("/sha1", plan.thumbprint);
  return { program: signtool, args: [...args, file] };
}

/** The settings for Tauri: it runs this for the app, NSIS's plug-ins, the uninstaller and the
 * installer, so all of them are signed in one way. The object form allows spaces in a path. */
export function tauriSignCommand(node, script) {
  return { cmd: node, args: [script, "%1"] };
}

/** The CN of a certificate's subject, as `Get-AuthenticodeSignature` prints it. */
export function commonName(subject) {
  const found = /(?:^|,\s*)CN=(?:"((?:[^"]|"")*)"|([^,]*))/.exec(subject ?? "");
  if (!found) return "";
  return (found[1]?.replaceAll('""', '"') ?? found[2] ?? "").trim();
}

/**
 * What is wrong with a file's signature; an empty list when it may ship.
 *
 * `seen` is `inspectSignature`'s answer. `untrustedRoot` is for the test certificate: then the
 * one thing that must be wrong is that Windows doesn't know who issued it. A changed file, a
 * missing signature or a certificate that has run out still fails, and so does a certificate
 * Windows *does* trust, because that would mean somebody trusted the test certificate here.
 */
export function signatureFaults(
  seen,
  { publisher = null, timestamp = true, untrustedRoot = false } = {},
) {
  if (seen.status === "NotSigned") return ["it isn't signed"];
  const faults = [];
  if (untrustedRoot) {
    const chain = [...new Set(seen.chain)];
    if (seen.status !== "UnknownError" || chain.length !== 1 || chain[0] !== "UntrustedRoot") {
      faults.push(
        `expected only an untrusted root, found ${seen.status} (${chain.join(", ") || "a trusted chain"})`,
      );
    }
  } else if (seen.status !== "Valid") {
    faults.push(
      `Windows says ${seen.status}${seen.chain.length ? ` (${seen.chain.join(", ")})` : ""}`,
    );
  }
  if (publisher !== null && commonName(seen.subject) !== publisher) {
    faults.push(`signed by "${commonName(seen.subject)}", not "${publisher}"`);
  }
  if (timestamp && !seen.timestamped) faults.push("it has no timestamp");
  return faults;
}
