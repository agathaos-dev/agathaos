// A link an admin copied or mailed (node/src/agatha_node/invites.py): an
// invitation (`/join#i=<code>`, decision 9fbbca7d) or a one-time sign-in link for a
// new device (`/join#e=<code>`, decision a1be013a). The page exchanges the code once for an
// account session, whose cookie it never reads, and goes to the inbox. A session
// reads and drafts; signing takes a passkey, which the Sign page offers to create
// at the first signature.
//
// An invitation whose person and role the admin has not signed yet is not used
// up: the page says so and tries the same code again on request.

import { useEffect, useState } from "react";

import { Api, ApiError, codeFromLocation, whenShown } from "./api";
import { describe } from "./feedback";
import type { Translate } from "./i18n";
import { Button } from "./ui";

type Link = { kind: "i" | "e"; code: string };
type JoinState =
  | { state: "opening" }
  | { state: "waiting"; message: string }
  | { state: "expired"; message: string };

// Read once: the code leaves the address bar before anything is sent.
let taken: Link | null = null;

export function linkFromLocation(location: Pick<Location, "hash">): Link | null {
  for (const kind of ["i", "e"] as const) {
    const code = codeFromLocation(location, kind);
    if (code !== null) {
      return { kind, code };
    }
  }
  return null;
}

export function JoinPage(props: { t: Translate; api?: Api; onJoined?: () => void }) {
  const { t } = props;
  const [current, setCurrent] = useState<JoinState>({ state: "opening" });
  async function open() {
    setCurrent({ state: "opening" });
    const link = taken;
    if (link === null) {
      setCurrent({ state: "expired", message: "" });
      return;
    }
    try {
      await (props.api ?? new Api(null)).join(link.kind, link.code);
      taken = null;
      (props.onJoined ?? (() => window.location.replace("/")))();
    } catch (error) {
      const message = error instanceof ApiError ? error.message : describe(error, t);
      setCurrent(error instanceof ApiError && error.status === 409 ? { state: "waiting", message } : { state: "expired", message });
    }
  }
  useEffect(() => {
    void whenShown(document).then(() => {
      taken = linkFromLocation(window.location) ?? taken;
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      return open();
    });
  }, []);
  return (
    <section data-testid="join" data-state={current.state}>
      <h1>{t("join.title")}</h1>
      {current.state === "opening" && <p>{t("join.opening")}</p>}
      {current.state === "waiting" && (
        <>
          <p role="status">{t("join.waiting", { message: current.message })}</p>
          <Button variant="primary" onClick={() => void open()}>
            {t("join.retry")}
          </Button>
        </>
      )}
      {current.state === "expired" && (
        <>
          <p role="alert">{t("join.expired", { message: current.message })}</p>
          <a className="button primary" href="/">
            {t("join.signIn")}
          </a>
        </>
      )}
      <p className="gate-help">{t("join.help")}</p>
    </section>
  );
}
