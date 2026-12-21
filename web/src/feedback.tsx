// Messages shared by the pages: what went wrong, or what was done.

import { ApiError } from "./api";
import type { Translate } from "./i18n";
import { PasskeyError } from "./webauthn";

export type Feedback = { text: string; kind: "ok" | "error" };

export function describe(error: unknown, t: Translate): string {
  if (error instanceof DOMException && (error.name === "NotAllowedError" || error.name === "AbortError")) {
    return t("passkey.cancelled");
  }
  // excludeCredentials: the authenticator holds one of the person's passkeys already.
  if (error instanceof DOMException && error.name === "InvalidStateError") {
    return t("passkey.exists");
  }
  if (error instanceof PasskeyError) {
    return t(error.key);
  }
  if (error instanceof ApiError && error.status === 401) {
    return t("auth.expired");
  }
  return t("error", { message: error instanceof Error ? error.message : String(error) });
}

export function Message(props: { message: Feedback | null }) {
  if (props.message === null) {
    return null;
  }
  return (
    // An error interrupts (alert); what was done waits its turn (status).
    <p className={`message ${props.message.kind}`} role={props.message.kind === "error" ? "alert" : "status"} data-testid="message">
      {props.message.text}
    </p>
  );
}
