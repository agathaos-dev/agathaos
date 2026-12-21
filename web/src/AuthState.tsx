// What a local node's page says when this browser holds no session of the node's
// person (decision ec1fecee): `agatha open` signs the browser in once, for every
// tab, until 30 days without use; the command for this page comes with a copy
// button. `expired`: the link's entry code was used already or expired. A hosted
// node shows its sign-in page instead (LoginPage.tsx).

import type { Translate } from "./i18n";
import { type Route, linkCommand } from "./routes";
import { Id } from "./ui";

export function AuthState(props: { state: "missing" | "expired"; where: Route; t: Translate }) {
  const { state, where, t } = props;
  return (
    <section className="auth" data-testid="auth">
      {state === "expired" && <p>{t("auth.linkUsed")}</p>}
      <p>{t("auth.noLink")}</p>
      <p>{t("auth.runCommand")}</p>
      <p>
        <Id value={linkCommand(where)} t={t} />
      </p>
    </section>
  );
}
