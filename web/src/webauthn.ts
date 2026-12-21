// Browser half of the passkey ceremonies. The node builds the options (byte
// fields as base64url); this module decodes them, calls the authenticator and
// encodes the response exactly as spec/reference/soft_webauthn.py and
// agatha_core.crypto.verify_webauthn_es256 expect: authenticatorData,
// clientDataJSON and the DER signature, each as unpadded base64url.

import { decode, encode } from "./base64url";
import type { MessageKey } from "./i18n";

export interface CreationOptionsJSON {
  rp: { id: string; name: string };
  user: { id: string; name: string; displayName: string };
  challenge: string;
  pubKeyCredParams: { type: "public-key"; alg: number }[];
  excludeCredentials?: { type: "public-key"; id: string }[];
  authenticatorSelection: {
    residentKey: ResidentKeyRequirement;
    requireResidentKey: boolean;
    userVerification: UserVerificationRequirement;
    authenticatorAttachment?: AuthenticatorAttachment;
  };
  attestation: AttestationConveyancePreference;
  timeout: number;
}

export interface RequestOptionsJSON {
  challenge: string;
  rpId: string;
  allowCredentials: { type: "public-key"; id: string }[];
  userVerification: UserVerificationRequirement;
  timeout: number;
}

export interface Registration {
  credential_id: string;
  client: string;
  authenticator: string;
  public_key: string;
  name?: string; // a label people recognize the passkey by (node-local, decision 814b489f)
}

export interface Assertion {
  credential_id: string;
  client: string;
  authenticator: string;
  signature: string;
}

// The part of CredentialsContainer used here, so tests can pass a fake.
export interface Credentials {
  create(options: CredentialCreationOptions): Promise<Credential | null>;
  get(options: CredentialRequestOptions): Promise<Credential | null>;
}

// The message is for developers and tests; the page shows `key`, translated.
export class PasskeyError extends Error {
  constructor(
    message: string,
    readonly key: MessageKey = "passkey.unreadable",
  ) {
    super(message);
  }
}

// A second passkey prompt while one is open fails in the browser with "A request
// is already pending" (a double click, two buttons). One ceremony at a time: a
// second call while one runs is refused here and never reaches the browser.
export class PasskeyBusy extends PasskeyError {}

let pending = false;

export const PASSKEY_NAME_MAX = 64; // PASSKEY_NAME_MAX in node/src/agatha_node/passkeys.py

async function oneAtATime<T>(ceremony: () => Promise<T>): Promise<T> {
  if (pending) {
    throw new PasskeyBusy("a passkey request is already open", "passkey.busy");
  }
  pending = true;
  try {
    return await ceremony();
  } finally {
    pending = false;
    ceremonyEnded = Date.now();
  }
}

// When the last passkey sheet closed: the page gets the focus and visibility back
// then, which is no reason to read everything again (refresh.ts).
let ceremonyEnded = -Infinity;

export function lastCeremony(): number {
  return pending ? Date.now() : ceremonyEnded;
}

// The default name of a passkey made in this browser: its browser and OS.
export function deviceName(userAgent: string): string {
  const browser = (
    [
      [/Edg\//, "Edge"],
      [/OPR\//, "Opera"],
      [/Firefox\//, "Firefox"],
      [/Chrome\//, "Chrome"],
      [/Safari\//, "Safari"],
    ] as const
  ).find(([pattern]) => pattern.test(userAgent))?.[1];
  const os = (
    [
      [/iPhone|iPad/, "iOS"],
      [/Android/, "Android"],
      [/Mac OS X|Macintosh/, "macOS"],
      [/Windows/, "Windows"],
      [/CrOS/, "ChromeOS"],
      [/Linux/, "Linux"],
    ] as const
  ).find(([pattern]) => pattern.test(userAgent))?.[1];
  return [browser, os].filter((part) => part !== undefined).join(" · ");
}

function isPublicKeyCredential(value: Credential | null): value is PublicKeyCredential {
  return value !== null && value.type === "public-key" && "rawId" in value;
}

export function creationOptions(json: CreationOptionsJSON): PublicKeyCredentialCreationOptions {
  return {
    rp: json.rp,
    user: { ...json.user, id: decode(json.user.id) },
    challenge: decode(json.challenge),
    pubKeyCredParams: json.pubKeyCredParams,
    excludeCredentials: (json.excludeCredentials ?? []).map((c) => ({ type: c.type, id: decode(c.id) })),
    authenticatorSelection: json.authenticatorSelection,
    attestation: json.attestation,
    timeout: json.timeout,
  };
}

export function requestOptions(json: RequestOptionsJSON): PublicKeyCredentialRequestOptions {
  return {
    challenge: decode(json.challenge),
    rpId: json.rpId,
    allowCredentials: json.allowCredentials.map((c) => ({ type: c.type, id: decode(c.id) })),
    userVerification: json.userVerification,
    timeout: json.timeout,
  };
}

// `name` (default: this browser and OS) is what Settings shows for the passkey.
export async function createPasskey(
  credentials: Credentials,
  json: CreationOptionsJSON,
  name: string = deviceName(globalThis.navigator?.userAgent ?? ""),
): Promise<Registration> {
  const credential = await oneAtATime(() => credentials.create({ publicKey: creationOptions(json) }));
  if (!isPublicKeyCredential(credential)) {
    throw new PasskeyError("no passkey was created", "passkey.notCreated");
  }
  const response = credential.response as AuthenticatorAttestationResponse;
  // Some passkey managers (LastPass) answer null to getPublicKey(), or lack the
  // helpers: read both from attestationObject, which every response carries.
  const authenticator =
    typeof response.getAuthenticatorData === "function"
      ? response.getAuthenticatorData()
      : attestedAuthenticatorData(response.attestationObject);
  const publicKey =
    (typeof response.getPublicKey === "function" ? response.getPublicKey() : null) ??
    spkiFromAuthenticatorData(new Uint8Array(authenticator));
  return {
    credential_id: encode(credential.rawId),
    client: encode(response.clientDataJSON),
    authenticator: encode(authenticator),
    public_key: encode(publicKey),
    ...(name.trim() === "" ? {} : { name: name.trim().slice(0, PASSKEY_NAME_MAX) }),
  };
}

// -- attestationObject (WebAuthn L3 section 6.5) --------------------------------

type Cbor = number | string | Uint8Array | Cbor[] | Map<Cbor, Cbor> | boolean | null;

// The CBOR subset WebAuthn uses (RFC 8949): integers, byte and text strings,
// arrays, maps, tags and simple values, all with definite lengths.
function readCbor(bytes: Uint8Array, at: number): [Cbor, number] {
  if (at >= bytes.length) {
    throw new PasskeyError("the passkey's attestation is truncated");
  }
  const head = bytes[at] as number;
  const major = head >> 5;
  const info = head & 31;
  let length = info;
  let next = at + 1;
  if (info >= 24 && info <= 27) {
    const size = 1 << (info - 24);
    if (next + size > bytes.length) {
      throw new PasskeyError("the passkey's attestation is truncated");
    }
    length = 0;
    for (let i = 0; i < size; i++) {
      length = length * 256 + (bytes[next + i] as number);
    }
    next += size;
  } else if (info > 27) {
    throw new PasskeyError("the passkey's attestation uses an indefinite length");
  }
  switch (major) {
    case 0:
      return [length, next];
    case 1:
      return [-1 - length, next];
    case 2:
    case 3: {
      if (next + length > bytes.length) {
        throw new PasskeyError("the passkey's attestation is truncated");
      }
      const data = bytes.slice(next, next + length);
      return [major === 2 ? data : new TextDecoder().decode(data), next + length];
    }
    case 4: {
      const items: Cbor[] = [];
      for (let i = 0; i < length; i++) {
        const [item, end] = readCbor(bytes, next);
        items.push(item);
        next = end;
      }
      return [items, next];
    }
    case 5: {
      const map = new Map<Cbor, Cbor>();
      for (let i = 0; i < length; i++) {
        const [key, afterKey] = readCbor(bytes, next);
        const [value, end] = readCbor(bytes, afterKey);
        map.set(key, value);
        next = end;
      }
      return [map, next];
    }
    case 6:
      return readCbor(bytes, next);
    default:
      return [info === 20 ? false : info === 21 ? true : null, next];
  }
}

function cborMap(bytes: Uint8Array): Map<Cbor, Cbor> {
  const [value] = readCbor(bytes, 0);
  if (!(value instanceof Map)) {
    throw new PasskeyError("the passkey's attestation is not a CBOR map");
  }
  return value;
}

export function attestedAuthenticatorData(attestationObject: ArrayBuffer): ArrayBuffer {
  const authData = cborMap(new Uint8Array(attestationObject)).get("authData");
  if (!(authData instanceof Uint8Array)) {
    throw new PasskeyError("the passkey's attestation has no authenticator data");
  }
  return authData.slice().buffer;
}

// SubjectPublicKeyInfo of a P-256 key, up to the uncompressed point (RFC 5480).
const P256_SPKI_PREFIX = Uint8Array.from([
  0x30, 0x59, 0x30, 0x13, 0x06, 0x07, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x02, 0x01, 0x06, 0x08, 0x2a, 0x86, 0x48,
  0xce, 0x3d, 0x03, 0x01, 0x07, 0x03, 0x42, 0x00, 0x04,
]);

// The SPKI getPublicKey() returns, from the COSE key of the attested credential
// data: rpIdHash (32), flags (1), signCount (4), aaguid (16), credentialIdLength
// (2), credentialId, then the COSE key {1: 2, 3: -7, -1: 1, -2: x, -3: y}.
export function spkiFromAuthenticatorData(authData: Uint8Array): ArrayBuffer {
  if (authData.length < 55 || ((authData[32] as number) & 0x40) === 0) {
    throw new PasskeyError("the browser did not return the public key");
  }
  const length = ((authData[53] as number) << 8) | (authData[54] as number);
  const cose = cborMap(authData.slice(55 + length));
  const x = cose.get(-2);
  const y = cose.get(-3);
  if (
    cose.get(1) !== 2 ||
    cose.get(3) !== -7 ||
    cose.get(-1) !== 1 ||
    !(x instanceof Uint8Array) ||
    !(y instanceof Uint8Array) ||
    x.length !== 32 ||
    y.length !== 32
  ) {
    throw new PasskeyError("the passkey is not an ES256 (P-256) key", "passkey.notEs256");
  }
  const spki = new Uint8Array(P256_SPKI_PREFIX.length + 64);
  spki.set(P256_SPKI_PREFIX);
  spki.set(x, P256_SPKI_PREFIX.length);
  spki.set(y, P256_SPKI_PREFIX.length + 32);
  return spki.buffer;
}

export async function signChallenge(
  credentials: Credentials,
  json: RequestOptionsJSON,
): Promise<Assertion> {
  const credential = await oneAtATime(() => credentials.get({ publicKey: requestOptions(json) }));
  if (!isPublicKeyCredential(credential)) {
    throw new PasskeyError("no signature was made", "passkey.noSignature");
  }
  const response = credential.response as AuthenticatorAssertionResponse;
  return {
    credential_id: encode(credential.rawId),
    client: encode(response.clientDataJSON),
    authenticator: encode(response.authenticatorData),
    signature: encode(response.signature),
  };
}
