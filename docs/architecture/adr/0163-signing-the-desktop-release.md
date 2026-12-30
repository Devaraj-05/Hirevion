# ADR-0163: Signing the desktop release

- **Status:** Accepted; extends ADR-0019 and ADR-0106
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 131
- **For whoever makes a release:** [docs/runbooks/desktop-signing.md](../../runbooks/desktop-signing.md)

## Context

- The build could sign with a certificate from the Windows store, or with a self-signed one by default. Nothing stopped a release with the self-signed certificate or none, nothing checked the publisher or a timestamp, and the uninstaller wasn't checked.
- Since June 2023 the key of a public code-signing certificate must be in hardware: a token, or a cloud HSM. Azure's signing service has a tool of its own. So there isn't one way to sign.

## Decision

- **Tauri signs through our own script.** `bundle.windows.signCommand` runs `sign-file.mjs` for the app, NSIS's plug-ins, the uninstaller and the installer. It signs, tries again when a timestamp server doesn't answer, and then reads the signature back from the file.
- **Four ways, chosen by the environment:** `certificate` (Windows store: a token or an HSM's driver), `artifact-signing` (Azure), `command` (any other tool, given as a list, run without a shell), and `development` (self-signed, for our own computers).
- **`bundle:release` can't ship an unsigned file.** Before the build it stops without a real certificate, a publisher's name or a timestamp server. After it, every file must be trusted by Windows, signed by exactly that publisher and timestamped.
- **`check-installer` also checks what gets installed:** the app, the uninstaller and any other program or library beside them, so a sidecar added later can't be forgotten.
- **Secrets stay in the environment.** The scripts name a missing setting, never its value, and don't print a signer's command line.
- **A drill proves it without a bought certificate:** `signing-drill` makes a throwaway certificate and timestamp server as files, signs a small program and a small NSIS installer with its uninstaller, checks for exactly one fault (an untrusted root), and tries seven things that must be refused. Nothing enters a Windows certificate store and everything is deleted.

## Consequences

- The certificate has to be bought by the owner in the company's name. The guide compares the choices; Azure's service isn't open to companies in India at the time of writing.
- Real signing by a token, an HSM or Azure hasn't been run: there is no certificate yet. Their command lines are tested as text.
- A signature shows the publisher's name; it doesn't silence SmartScreen at once. That comes with downloads over weeks.
