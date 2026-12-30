# Signing the desktop app for candidates

Windows shows who made a program from its code signature. Without one, a candidate sees "unknown publisher", and Smart App Control may block the app. This page is for the owner: what to buy, where to put it, and how to check the result. Decisions: [ADR-0163](../architecture/adr/0163-signing-the-desktop-release.md).

## Which certificate to buy

Prices and rules as published in November 2026 ([Microsoft: code signing options](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options)); ask for a quote before you buy.

| Choice | Cost | For whom |
|---|---|---|
| **OV certificate** from a public certificate authority | about 150 to 300 US dollars a year, and a hardware token or a cloud HSM for the key | **The choice for a company in India.** Available worldwide |
| Azure Artifact Signing | about 10 US dollars a month | Companies in the USA, Canada, the EU and the UK only, so not an Indian company today. No token needed |
| EV certificate | from about 400 US dollars a year | Not worth the extra: since 2024 it no longer skips SmartScreen's warning |
| Self-signed | nothing | Our own computers only. Windows trusts nobody's self-signed certificate |

**Before you order**
- Order in the company's registered name. That name is what candidates read, and it goes into `HV_SIGN_PUBLISHER` letter for letter. The authority checks the company's papers; allow a few days or weeks.
- The key can't be a file: since June 2023 it must be on a hardware token or in an HSM. A token has to be plugged in at each release. Choose a cloud HSM if releases should be built by a server; ask the authority which ones it supports.
- Ask for the address of its RFC 3161 timestamp server. With a timestamp, the installers you made stay valid after the certificate runs out.
- Renew with the same company name, so that the publisher keeps its reputation.

**What SmartScreen will do.** A signature doesn't remove its warning on the first day. Microsoft looks at the publisher's and the file's reputation, which grows with downloads: "several weeks and hundreds of clean installs" ([SmartScreen reputation](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation)). Until then a candidate may see "Windows protected your PC", now with the company's name under "More info". There is no form to speed it up. So let your own team and a first group of candidates install it early, and tell candidates in the invitation what name they will see.

## Settings

Put them in the environment of the computer that builds the release, or in the root `.env`. Never commit them.

| For every way | |
|---|---|
| `HV_SIGN_PUBLISHER` | the name in the certificate (its "CN"), exactly |
| `HV_SIGN_TIMESTAMP_URL` | the authority's timestamp server (Azure's is built in) |
| `HV_SIGNTOOL` | only if `signtool.exe` of the Windows SDK isn't found |

| Way (`HV_SIGN_METHOD`) | Its settings |
|---|---|
| `certificate`: a token, or an HSM with a Windows driver | `HV_SIGN_THUMBPRINT`, the 40 digits under "Thumbprint" in `certmgr.msc`, Personal. The token's own window asks for its PIN |
| `artifact-signing`: Azure | `HV_SIGN_DLIB` (the path of `Azure.CodeSigning.Dlib.dll` from Microsoft's client tools), `HV_SIGN_ENDPOINT`, `HV_SIGN_ACCOUNT`, `HV_SIGN_PROFILE`; and `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`, which Azure's library reads itself |
| `command`: any other tool, such as a cloud HSM's | `HV_SIGN_COMMAND`, a JSON list with `{file}` where the file goes, as `["C:\\tools\\signer.exe", "sign", "--key", "release", "{file}"]`. The tool must add the timestamp. Give its password through the tool's own environment variable, not in this list |

## Make a release

1. `pnpm --filter @hirevion/ai-interviewer-desktop bundle:release`. It stops at once when a setting is missing, and at the end when a file isn't trusted by Windows, isn't signed by `HV_SIGN_PUBLISHER` or has no timestamp.
2. `pnpm --filter @hirevion/ai-interviewer-desktop check-installer -- --target x64 --release`. It installs the app for you into a temporary folder, checks the installer, the app, the uninstaller and every other program in it, starts the app and removes it again.
3. Look at it as a candidate would: on a Windows PC that never had the app, download the installer with a browser and run it. The name under "Verified publisher" must be the company's.

**Check any file by hand:** `pnpm --filter @hirevion/ai-interviewer-desktop verify-signatures -- --publisher "Company name" <file or folder>`.

## Try the signing step without a certificate

`pnpm --filter @hirevion/ai-interviewer-desktop signing-drill` signs a small program and a small installer with a certificate it makes for the moment, checks them, and checks that wrong ones are refused. It needs Git for Windows (OpenSSL), the Windows SDK and NSIS (the first `bundle:local` fetches it). It changes nothing on the computer and deletes what it made.

## When something is wrong

| Message | What to do |
|---|---|
| "this build must be signed with a real certificate, and none is set" | set the certificate's settings above |
| "signed by "A", not "B"" | `HV_SIGN_PUBLISHER` isn't the certificate's name, or the wrong certificate was used |
| "Windows says UnknownError (UntrustedRoot)" | a self-signed or a test certificate: buy one from a public authority |
| "it has no timestamp" | the timestamp server's address is missing or didn't answer; with `command`, add it to the tool's own arguments |
| "HashMismatch" | the file changed after it was signed: build it again, don't edit it |

If the certificate's key may have been copied or the token is lost, tell the authority to revoke it the same day, and make a new release with a new certificate.
