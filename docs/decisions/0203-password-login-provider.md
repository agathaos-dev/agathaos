# 0203. Password login provider

- Status: Accepted
- Date: 2026-11-18
- Source: Agatha decision a61640f5 (choice 0)

## Context

Hosted sign-in was passkey only. The maintainer asked for username and password sign-in
on devices without a passkey, keeping invariant 4.

## Decision

The server's `password` provider (`agatha_node.passwords`). A passkey session
sets the password, bound to that passkey. A password session is an ordinary
account session marked `password`: it reads and drafts, never signs, and cannot
change the password. Changing it, or revoking the passkey or role, ends those
sessions. scrypt hashes live in `account_passwords`, never in the log. Five
failures per username in 15 minutes answer 429. `AGATHA_PASSKEY_ONLY=1`
turns it off.

## Alternatives considered

- A password only to enroll a first passkey: not the everyday sign-in asked for.
- Passwords in agatha-cloud beside SSO: the open server would stay passkey only.

## Consequences

A stolen password reads and drafts as its person until changed; it signs nothing.
