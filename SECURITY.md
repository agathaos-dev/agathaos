# Security

Agatha keeps a signed record of who decided what. A flaw that lets someone
forge a person's decision, sign without a passkey, read encrypted content
without a key, or change or drop an event from the log is a security issue.

## Report a vulnerability

Report it privately through GitHub: on this repository's **Security** tab,
**Report a vulnerability**. Do not open a public issue or pull request for it.

Include what you found, how to reproduce it, and the commit you tested. You
get an answer within a week. A fix is published with a note crediting you,
unless you prefer otherwise.

## Supported versions

Agatha is early and has no releases yet. Only the latest `main` gets fixes.

## Scope

The trust model is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Some
limits are by design, not vulnerabilities: a compromised developer machine
can forge that node's agent and system events (not a person's decision), and
anyone with read access to a log repository reads its events (the free
text in them is encrypted, the rest is not).
