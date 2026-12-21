"""Record WebAuthn Related Origin Requests from a real browser: spec/reference/fixtures/ror-chromium.json.

Run: uv run python spec/reference/record_ror.py   (needs Playwright's Chromium)

Spec section 3 lets a team's origins sign with passkeys of the team's RP ID
(`team.rp_id_added`, decision fe6874c9). The browser allows it only when the RP
ID's host lists the calling origin in `/.well-known/webauthn` (W3C Web
Authentication Level 3, section 5.11). Nothing here is invented: Chromium runs
both ceremonies against a local HTTPS server and its answers are stored as they
come, to be checked by the vectors (gen_phase1_vectors.py) and by core and node
tests.

Setup: one TLS server on 127.0.0.1 with a throwaway self-signed certificate
serves both hosts; Chromium maps them to it (`--host-resolver-rules`) and skips
certificate checks. Its virtual authenticator (DevTools WebAuthn domain: CTAP2,
internal, resident keys, user verification) holds the passkeys.

Recorded, in order:
1. `registration_at_rp_host`: p_ana creates a passkey at https://sign.agatha.test
   (RP ID sign.agatha.test, the host itself).
2. `registration_at_related_origin`: p_cruz creates a passkey at
   https://app.related.test for RP ID sign.agatha.test (a Related Origin Request).
3. The log: p_luis creates the team with both origins and adds the RP ID; p_ana is
   added, her passkey of step 1 registered and `admin` granted (software
   authenticator, spec/reference/soft_webauthn.py, at the RP ID's host). Then p_ana
   signs `person.added` of p_cruz at https://app.related.test with the passkey of
   step 1: the assertion Chromium returns is the event's signature.
4. `refused_caller`: the same request from http://localhost:7349, which
   `/.well-known/webauthn` also lists, and the error Chromium gives.
"""

from __future__ import annotations

import datetime
import hashlib
import http.server
import json
import ssl
import sys
import tempfile
import threading
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import agatha_ref as ref  # noqa: E402
from log_builder import LogBuilder  # noqa: E402
from soft_webauthn import b64url  # noqa: E402

OUT = HERE / "fixtures" / "ror-chromium.json"
RP_ID = "sign.agatha.test"
RP_ORIGIN = "https://sign.agatha.test"
RELATED = "https://app.related.test"
LOCAL = "http://localhost:7349"
WELL_KNOWN = {"origins": [RELATED, LOCAL]}
TLS_PORT = 8443
TEAM = "tm_ror"

CREATE = """async ([rpId, user, challenge]) => {
  const dec = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
  const enc = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\\+/g, '-').replace(/\\//g, '_').replace(/=+$/, '');
  try {
    const c = await navigator.credentials.create({publicKey: {
      challenge: dec(challenge), rp: {id: rpId, name: "Agatha"},
      user: {id: new TextEncoder().encode(user), name: user, displayName: user},
      pubKeyCredParams: [{type: "public-key", alg: -7}], attestation: "none",
      authenticatorSelection: {residentKey: "required", requireResidentKey: true, userVerification: "required"}}});
    const r = c.response;
    return {ok: true, credential_id: enc(c.rawId), client: enc(r.clientDataJSON),
            authenticator: enc(r.getAuthenticatorData()), public_key: enc(r.getPublicKey())};
  } catch (e) { return {ok: false, error: String(e)}; }
}"""

GET = """async ([rpId, challenge, credential]) => {
  const dec = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
  const enc = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\\+/g, '-').replace(/\\//g, '_').replace(/=+$/, '');
  try {
    const c = await navigator.credentials.get({publicKey: {
      challenge: dec(challenge), rpId, userVerification: "required",
      allowCredentials: [{type: "public-key", id: dec(credential)}]}});
    const r = c.response;
    return {ok: true, credential_id: enc(c.rawId), client: enc(r.clientDataJSON),
            authenticator: enc(r.authenticatorData), value: enc(r.signature)};
  } catch (e) { return {ok: false, error: String(e)}; }
}"""


def certificate(folder: Path) -> tuple[Path, Path]:
    """A throwaway self-signed certificate for both hosts (Chromium ignores its trust)."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, RP_ID)])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(hours=1))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(RP_ID), x509.DNSName("app.related.test")]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = folder / "cert.pem", folder / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/.well-known/webauthn" and self.headers.get("Host", "").startswith(RP_ID):
            body, kind = json.dumps(WELL_KNOWN).encode(), "application/json"
        else:
            body, kind = b"<!doctype html><title>Agatha</title>", "text/html"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


def serve(cert: Path, key: Path) -> None:
    tls = http.server.ThreadingHTTPServer(("127.0.0.1", TLS_PORT), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    tls.socket = context.wrap_socket(tls.socket, server_side=True)
    threading.Thread(target=tls.serve_forever, daemon=True).start()
    local = http.server.ThreadingHTTPServer(("127.0.0.1", int(LOCAL.rsplit(":", 1)[1])), Handler)
    threading.Thread(target=local.serve_forever, daemon=True).start()


def challenge_of(event_id: str) -> str:
    return b64url(hashlib.sha256(ref.signed_message(event_id)).digest())


def main() -> None:
    from playwright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory() as folder:
        serve(*certificate(Path(folder)))
        with sync_playwright() as p:
            rules = f"MAP {RP_ID}:443 127.0.0.1:{TLS_PORT}, MAP app.related.test:443 127.0.0.1:{TLS_PORT}"
            browser = p.chromium.launch(
                args=[f"--host-resolver-rules={rules}", "--ignore-certificate-errors"]
            )
            context = browser.new_context()
            page = context.new_page()
            page.goto(RP_ORIGIN + "/")
            cdp = context.new_cdp_session(page)
            cdp.send("WebAuthn.enable", {"enableUI": False})
            cdp.send(
                "WebAuthn.addVirtualAuthenticator",
                {
                    "options": {
                        "protocol": "ctap2",
                        "transport": "internal",
                        "hasResidentKey": True,
                        "hasUserVerification": True,
                        "isUserVerified": True,
                        "automaticPresenceSimulation": True,
                    }
                },
            )

            at_host = page.evaluate(CREATE, [RP_ID, "p_ana", b64url(b"register p_ana at host")])
            assert at_host["ok"], at_host
            page.goto(RELATED + "/")
            related = page.evaluate(CREATE, [RP_ID, "p_cruz", b64url(b"register p_cruz related")])
            assert related["ok"], related

            log = LogBuilder(team=TEAM, origin=RP_ORIGIN)
            log.create_team("p_luis", origins=[RP_ORIGIN, RELATED])
            log.emit("team.rp_id_added", log.person("p_luis"), {"rp_id": RP_ID})
            log.add_person("p_luis", "p_ana")
            log.emit(
                "key.registered",
                log.person("p_luis"),
                {
                    "key": "k_ana_sign",
                    "key_class": "presence",
                    "person": "p_ana",
                    "public_key": point_of(at_host["public_key"]),
                },
            )
            log.grant("p_luis", "p_ana", "admin")
            parents = log.heads()
            log.wall += log.step_ms
            body = {
                "format": ref.FORMAT,
                "team": TEAM,
                "type": "person.added",
                "actor": log.person("p_ana"),
                "clock": ref.next_clock(
                    log.wall, [log.by_id[x]["clock"] for x in parents], "n_ana_web"
                ),
                "parents": parents,
                "data": {"person": "p_cruz", "name": "Cruz"},
            }
            event_id = ref.compute_id(body)
            signed = page.evaluate(GET, [RP_ID, challenge_of(event_id), at_host["credential_id"]])
            assert signed["ok"], signed
            event = {
                **body,
                "id": event_id,
                "signature": {
                    "scheme": "webauthn-es256",
                    "key": "k_ana_sign",
                    "value": signed["value"],
                    "authenticator": signed["authenticator"],
                    "client": signed["client"],
                },
            }

            page.goto(LOCAL + "/")
            refused = page.evaluate(GET, [RP_ID, challenge_of(event_id), at_host["credential_id"]])
            assert not refused["ok"], refused
            version = browser.version
            browser.close()

    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(
        json.dumps(
            {
                "description": "Recorded by spec/reference/record_ror.py from a real browser; never "
                "edit by hand. See that file for the setup.",
                "browser": f"Chromium {version} (Playwright), DevTools virtual authenticator",
                "recorded": datetime.date.today().isoformat(),
                "rp_id": RP_ID,
                "rp_origin": RP_ORIGIN,
                "related_origin": RELATED,
                "well_known": WELL_KNOWN,
                "registration_at_rp_host": {
                    k: at_host[k]
                    for k in ("credential_id", "client", "authenticator", "public_key")
                },
                "registration_at_related_origin": {
                    "challenge": b64url(b"register p_cruz related"),
                    **{
                        k: related[k]
                        for k in ("credential_id", "client", "authenticator", "public_key")
                    },
                },
                "events": log.events + [event],
                "signed_at_related_origin": event_id,
                "refused_caller": {"origin": LOCAL, "error": refused["error"]},
            },
            indent=1,
        )
        + "\n"
    )
    print(f"recorded with Chromium {version}: {OUT}")


def point_of(spki_b64url: str) -> str:
    """The 65-byte uncompressed P-256 point of a DER SubjectPublicKeyInfo, as base64url."""
    import base64

    der = base64.urlsafe_b64decode(spki_b64url + "=" * (-len(spki_b64url) % 4))
    key = serialization.load_der_public_key(der)
    assert isinstance(key, ec.EllipticCurvePublicKey)
    return b64url(
        key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )


if __name__ == "__main__":
    main()
