// Runs PowerShell with values passed as environment variables (`$env:HV_ARG_<NAME>`), never
// spliced into the script text. A path with an apostrophe, `$`, backtick or `;` (a profile
// folder like O'Brien's) then can't break the command or change what it does.
import { spawnSync } from "node:child_process";

/** Runs `script`; each `args` entry NAME is readable as `$env:HV_ARG_NAME`. */
export function powershell(script, args = {}) {
  const env = { ...process.env };
  for (const [name, value] of Object.entries(args)) env[`HV_ARG_${name}`] = String(value);
  return spawnSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", script], {
    encoding: "utf8",
    env,
  });
}

/** "Valid", "NotSigned", "UnknownError" (a certificate Windows doesn't trust), plus who signed. */
export function authenticodeStatus(file) {
  const result = powershell(
    '$s = Get-AuthenticodeSignature -LiteralPath $env:HV_ARG_FILE; "$($s.Status) $($s.SignerCertificate.Subject) $($s.SignerCertificate.Thumbprint)"',
    { FILE: file },
  );
  return (result.stdout ?? "").trim();
}

/**
 * A file's signature in full: Windows' verdict, who signed, whether a timestamp is on it, and what
 * is wrong with the certificate's chain by .NET's own names (`UntrustedRoot`, `NotTimeValid`...),
 * which are the same in every language of Windows. The chain is built at the time of signing when
 * there is a timestamp, and asks no revocation server.
 */
export function inspectSignature(file) {
  const result = powershell(
    [
      "$ErrorActionPreference = 'Stop'",
      "$s = Get-AuthenticodeSignature -LiteralPath $env:HV_ARG_FILE",
      "$faults = @()",
      "if ($s.SignerCertificate) {",
      "  $c = New-Object System.Security.Cryptography.X509Certificates.X509Chain",
      "  $c.ChainPolicy.RevocationMode = 'NoCheck'",
      "  [void]$c.Build($s.SignerCertificate)",
      "  $faults = @($c.ChainStatus | ForEach-Object { [string]$_.Status })",
      "  if ($s.TimeStamperCertificate) { $faults = @($faults | Where-Object { $_ -ne 'NotTimeValid' }) }",
      "}",
      "@{ status = [string]$s.Status; subject = [string]$s.SignerCertificate.Subject;",
      "   thumbprint = [string]$s.SignerCertificate.Thumbprint;",
      "   timestamped = [bool]$s.TimeStamperCertificate; chain = $faults } | ConvertTo-Json -Compress",
    ].join("\n"),
    { FILE: file },
  );
  if (result.status !== 0) {
    throw new Error(`couldn't read the signature of ${file}: ${(result.stderr ?? "").trim()}`);
  }
  const read = JSON.parse(result.stdout);
  return { ...read, chain: [read.chain ?? []].flat() };
}

/** The product name and version written into a program or an installer. */
export function versionInfo(file) {
  const result = powershell(
    '$v = (Get-Item -LiteralPath $env:HV_ARG_FILE).VersionInfo; "$($v.ProductName)|$($v.ProductVersion)"',
    { FILE: file },
  );
  const [product = "", version = ""] = (result.stdout ?? "").trim().split("|");
  return { product: product.trim(), version: version.trim() };
}

/** Unpacks a .zip into `folder`, which must be a path PowerShell may create. */
export function expandArchive(zip, folder) {
  const result = powershell(
    "Expand-Archive -LiteralPath $env:HV_ARG_ZIP -DestinationPath $env:HV_ARG_DIR -Force",
    { ZIP: zip, DIR: folder },
  );
  if (result.status !== 0) {
    throw new Error(`couldn't unpack ${zip} into ${folder}: ${result.stderr || result.stdout}`);
  }
}
