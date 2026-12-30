// Proves the signing step on real files without a bought certificate (Q131, ADR-0163):
//
//   node scripts/signing-drill.mjs [--folder <empty or new folder>]
//
// It makes a throwaway self-signed certificate and a throwaway timestamp server (OpenSSL, on
// 127.0.0.1) in a folder of its own, signs a tiny program and a tiny NSIS installer with its
// uninstaller through sign-file.mjs, and checks them with verify-signatures.mjs. Then it changes
// a signed file, leaves one out and names another publisher, and each must be refused.
//
// The certificate is a file: it is never put into a Windows certificate store, trusted or not, so
// the drill checks for exactly one fault, an untrusted root. The folder is deleted at the end,
// whatever happens. Nothing is sent anywhere but to this computer.
import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import {
  copyFileSync,
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { findSigntool } from "./sign-file.mjs";

const scripts = dirname(fileURLToPath(import.meta.url));
const at = process.argv.indexOf("--folder");
const folder = resolve(
  at > 0 && process.argv[at + 1]
    ? process.argv[at + 1]
    : join(tmpdir(), `hv-signing-drill-${process.pid}`),
);
const PUBLISHER = "Signing Drill, not a real publisher";
const results = [];

function first(paths, what) {
  const found = paths.find((path) => path && existsSync(path));
  if (!found) throw new Error(`the drill needs ${what}`);
  return found;
}
const windows = process.env.SystemRoot ?? "C:\\Windows";
const programs = process.env.ProgramFiles ?? "C:\\Program Files";
const openssl = first(
  [
    process.env.HV_OPENSSL,
    join(programs, "Git", "mingw64", "bin", "openssl.exe"),
    join(programs, "Git", "usr", "bin", "openssl.exe"),
  ],
  "openssl.exe (Git for Windows has it; or set HV_OPENSSL)",
);
const csc = first(
  [join(windows, "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe")],
  "the C# compiler of the .NET Framework",
);
const makensis = first(
  [process.env.HV_MAKENSIS, join(process.env.LOCALAPPDATA ?? "", "tauri", "NSIS", "makensis.exe")],
  "NSIS (a first `bundle:local` fetches it; or set HV_MAKENSIS)",
);

function run(program, args, options = {}) {
  const done = spawnSync(program, args, { encoding: "utf8", cwd: folder, ...options });
  if (done.status !== 0) {
    throw new Error(`${program} failed: ${(done.stderr || done.stdout || "").slice(-800)}`);
  }
  return done.stdout;
}

/** Runs a script while the timestamp server here goes on answering. */
function script(name, args, env) {
  return new Promise((done) => {
    const child = spawn(process.execPath, [join(scripts, name), ...args], { env });
    let said = "";
    for (const stream of [child.stdout, child.stderr]) stream.on("data", (text) => (said += text));
    child.on("close", (code) => done({ code, said: said.trim() }));
  });
}

function note(what, ok, detail) {
  results.push(ok);
  console.log(
    `${ok ? "PASS" : "FAIL"} ${what}${detail ? `\n${detail.replace(/^/gm, "     ")}` : ""}`,
  );
}

/** A certificate and its key as files; `use` is what it may sign. */
function certificate(name, subject, use) {
  run(openssl, [
    ...["req", "-x509", "-newkey", "rsa:3072", "-sha256", "-days", "2", "-nodes"],
    ...["-keyout", `${name}.key`, "-out", `${name}.crt`, "-subj", `/CN=${subject}`],
    ...[
      "-addext",
      `extendedKeyUsage=critical,${use}`,
      "-addext",
      "keyUsage=critical,digitalSignature",
    ],
    ...["-addext", "basicConstraints=critical,CA:FALSE"],
  ]);
}

/** An RFC 3161 timestamp server of our own. */
async function timestampServer() {
  writeFileSync(join(folder, "serial"), "01\n");
  writeFileSync(
    join(folder, "tsa.cnf"),
    [
      "[tsa]",
      "default_tsa = here",
      "[here]",
      "serial = serial",
      "crypto_device = builtin",
      "signer_digest = sha256",
      "default_policy = 1.2.3.4.1",
      "digests = sha256, sha384, sha512",
      "ordering = yes",
      "tsa_name = no",
      "ess_cert_id_chain = no",
      "ess_cert_id_alg = sha256",
    ].join("\n"),
  );
  let asked = 0;
  const server = createServer((request, response) => {
    const parts = [];
    request.on("data", (part) => parts.push(part));
    request.on("end", () => {
      asked += 1;
      const query = `query-${asked}.tsq`;
      writeFileSync(join(folder, query), Buffer.concat(parts));
      run(openssl, [
        ...["ts", "-reply", "-config", "tsa.cnf", "-queryfile", query, "-signer", "tsa.crt"],
        ...["-inkey", "tsa.key", "-out", `${query}.tsr`],
      ]);
      response.setHeader("Content-Type", "application/timestamp-reply");
      response.end(readFileSync(join(folder, `${query}.tsr`)));
    });
  });
  await new Promise((ready) => server.listen(0, "127.0.0.1", ready));
  return {
    url: `http://127.0.0.1:${server.address().port}/`,
    close: () => server.close(),
    asked: () => asked,
  };
}

async function drill() {
  certificate("signer", PUBLISHER, "codeSigning");
  certificate("tsa", "Signing Drill timestamps", "timeStamping");
  const password = randomBytes(24).toString("base64url");
  run(
    openssl,
    [
      ...["pkcs12", "-export", "-inkey", "signer.key", "-in", "signer.crt", "-out", "signer.pfx"],
      ...["-passout", "env:HV_DRILL_PASSWORD"],
    ],
    { env: { ...process.env, HV_DRILL_PASSWORD: password } },
  );
  const server = await timestampServer();
  const signer = ["sign", "/fd", "SHA256", "/f", join(folder, "signer.pfx"), "/p", password];
  // The `command` way, as a cloud HSM's tool would be used. The password is this run's own.
  const env = {
    ...process.env,
    HV_SIGN: "",
    HV_SIGN_REQUIRED: "",
    HV_SIGN_METHOD: "command",
    HV_SIGN_PUBLISHER: PUBLISHER,
    HV_SIGN_TIMESTAMP_URL: server.url,
    HV_SIGN_COMMAND: JSON.stringify([
      findSigntool(process.env),
      ...signer,
      ...["/tr", server.url, "/td", "SHA256", "{file}"],
    ]),
  };
  const files = join(folder, "a b"); // a space, as in a real path
  mkdirSync(files);
  try {
    writeFileSync(join(folder, "app.cs"), "class App { static int Main() { return 0; } }\n");
    run(csc, ["/nologo", "/target:winexe", `/out:${join(files, "app.exe")}`, "app.cs"]);
    copyFileSync(join(files, "app.exe"), join(files, "sidecar.exe"));
    copyFileSync(join(files, "app.exe"), join(folder, "unsigned.exe"));
    const app = join(files, "app.exe");

    const signed = await script("sign-file.mjs", [app, join(files, "sidecar.exe")], env);
    note("signs the app and a sidecar", signed.code === 0, signed.said);

    // Tauri's NSIS script signs the uninstaller and the installer by these same two hooks.
    const hook = `'"${process.execPath}" "${join(scripts, "sign-file.mjs")}" "%1"'`;
    writeFileSync(
      join(folder, "setup.nsi"),
      [
        'Name "Signing drill"',
        `OutFile "${join(folder, "drill-setup.exe")}"`,
        "RequestExecutionLevel user",
        "SilentInstall silent",
        "SilentUnInstall silent",
        `!uninstfinalize ${hook} = 0`,
        `!finalize ${hook} = 0`,
        "Section",
        "  SetOutPath $INSTDIR",
        `  File "${app}"`,
        `  File "${join(files, "sidecar.exe")}"`,
        '  WriteUninstaller "$INSTDIR\\uninstall.exe"',
        "SectionEnd",
        'Section "Uninstall"',
        '  Delete "$INSTDIR\\*.exe"',
        '  RMDir "$INSTDIR"',
        "SectionEnd",
      ].join("\r\n"),
    );
    const packed = await new Promise((done) => {
      const child = spawn(makensis, ["/V2", "setup.nsi"], { cwd: folder, env });
      let said = "";
      for (const stream of [child.stdout, child.stderr])
        stream.on("data", (text) => (said += text));
      child.on("close", (code) => done({ code, said: said.trim() }));
    });
    note(
      "signs the installer and its uninstaller while NSIS packs them",
      packed.code === 0,
      packed.said,
    );

    const setup = join(folder, "drill-setup.exe");
    const installed = join(folder, "installed");
    run(setup, ["/S", `/D=${installed}`]);
    const names = readdirSync(installed).sort();
    note("installs the app, the sidecar and the uninstaller", names.length === 3, names.join(", "));

    const good = await script("verify-signatures.mjs", ["--untrusted-root", setup, installed], env);
    note("everything is signed, by the publisher, with a timestamp", good.code === 0, good.said);
    note("the timestamps came from the server", server.asked() >= 4, `${server.asked()} asked for`);

    // What must be refused.
    const refuse = async (what, args, words, other = env) => {
      const seen = await script("verify-signatures.mjs", args, other);
      note(`refuses ${what}`, seen.code === 1 && seen.said.includes(words), seen.said);
    };
    await refuse("a release signed with an unknown certificate", [setup], "UntrustedRoot");
    await refuse(
      "an unsigned file",
      ["--untrusted-root", join(folder, "unsigned.exe")],
      "isn't signed",
    );
    await refuse("another publisher", ["--untrusted-root", setup], "signed by", {
      ...env,
      HV_SIGN_PUBLISHER: "Somebody Else",
    });
    const changed = join(folder, "changed.exe");
    const bytes = readFileSync(app);
    // One bit in the program's own header text; the signature stays where it is.
    bytes[0x50] ^= 1;
    writeFileSync(changed, bytes);
    await refuse(
      "a file changed after it was signed",
      ["--untrusted-root", changed],
      "HashMismatch",
    );
    const undated = join(folder, "undated.exe");
    copyFileSync(join(folder, "unsigned.exe"), undated);
    run(findSigntool(process.env), [...signer, undated]);
    await refuse("a signature without a timestamp", ["--untrusted-root", undated], "no timestamp");

    const release = await script("sign-file.mjs", [join(folder, "unsigned.exe")], {
      ...env,
      HV_SIGN_REQUIRED: "1",
    });
    note(
      "a release build stops at a certificate Windows doesn't trust",
      release.code === 1 && release.said.includes("UntrustedRoot"),
      release.said,
    );
    const none = await script("build-installer.mjs", ["--local", "--release"], env);
    note("a build can't be local and a release", none.code === 1, none.said);
  } finally {
    server.close();
  }
}

if (existsSync(folder) && readdirSync(folder).length > 0) {
  console.error(`signing-drill: ${folder} isn't empty`);
  process.exit(2);
}
mkdirSync(folder, { recursive: true });
try {
  await drill();
} catch (wrong) {
  note("the drill ran to its end", false, wrong.message);
} finally {
  rmSync(folder, { recursive: true, force: true, maxRetries: 5, retryDelay: 500 });
}
note("the certificate, its key and every file are deleted", !existsSync(folder));
const failed = results.filter((ok) => !ok).length;
console.log(failed ? `\n${failed} of ${results.length} failed` : `\nAll ${results.length} passed`);
process.exitCode = failed ? 1 : 0;
