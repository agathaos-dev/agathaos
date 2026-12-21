import { Suspense, lazy, useEffect, useMemo, useState } from "react";

import { Api, type DraftSummary, entryCodeFromLocation, localhostUrl, whenShown } from "./api";
import { AuthState } from "./AuthState";
import { isCreation } from "./batch";
import { Message } from "./feedback";
import { type Locale, type Translate, isLoaded, loadLocale, pickLocale, translator } from "./i18n";
import { InvitePage } from "./InvitePage";
import { JoinPage } from "./JoinPage";
import { LoginPage } from "./LoginPage";
import { chooseLocale, storedLocale } from "./localeChoice";
import { useHere } from "./nav";
import { prefetch } from "./prefetch";
import { START_PATH, backFrom, redirectPath, route, settingsSection, workView } from "./routes";
import { Sidebar } from "./Sidebar";
import { DraftCard, SignPage, resultText, sign, useDrafts } from "./SignPage";
import { Button, EmptyState, Gate } from "./ui";
import { version } from "./version";
import { createPasskey } from "./webauthn";

export { SignPage };

// Each page but Sign in a chunk of its own, loaded when first opened (the Sign
// page shares its cards with the Register page, which comes before any session).
const BoardPage = lazy(() => import("./BoardPage").then((m) => ({ default: m.BoardPage })));
const ProgressPage = lazy(() => import("./ProgressPage").then((m) => ({ default: m.ProgressPage })));
const DecisionsPage = lazy(() => import("./DecisionsPage").then((m) => ({ default: m.DecisionsPage })));
const CreatePage = lazy(() => import("./CreatePage").then((m) => ({ default: m.CreatePage })));
const DecisionPage = lazy(() => import("./DecisionPage").then((m) => ({ default: m.DecisionPage })));
const HistoryPage = lazy(() => import("./HistoryPage").then((m) => ({ default: m.HistoryPage })));
const InboxPage = lazy(() => import("./InboxPage").then((m) => ({ default: m.InboxPage })));
const InitiativePage = lazy(() => import("./InitiativePage").then((m) => ({ default: m.InitiativePage })));
const SettingsPage = lazy(() => import("./SettingsPage").then((m) => ({ default: m.SettingsPage })));
const StartPage = lazy(() => import("./StartPage").then((m) => ({ default: m.StartPage })));
const TaskPage = lazy(() => import("./TaskPage").then((m) => ({ default: m.TaskPage })));

// `login`: a hosted node with nobody signed in; `person`: who is signed in on a hosted node.
// `missing`: a local node this browser holds no session of; `expired`: its entry
// code was used already or expired.
type Session =
  | { state: "starting" }
  | { state: "ready"; api: Api; person?: string }
  | { state: "login" }
  | { state: "missing" | "expired" | "moving" };

// One exchange per entry code, even if an effect runs twice (React StrictMode in
// development) or the code is still in the address bar while the page waits to
// be shown (a prerender, whenShown in api.ts).
const entries = new Map<string, Promise<Session>>();

// Tests start each case from a page that never entered (the Api of a session
// keeps its reads, api.ts).
export function forgetSessions(): void {
  entries.clear();
}

// The account session's cookie (decisions 5f7c3535 and ec1fecee): a local node is
// entered once, with the entry code of a link `agatha open` printed, and every
// later visit in any tab carries the cookie; a hosted node shows its sign-in page.
function session(): Promise<Session> {
  const moved = localhostUrl(window.location);
  if (moved !== null) {
    window.location.replace(moved);
    return Promise.resolve({ state: "moving" });
  }
  const code = entryCodeFromLocation(window.location);
  if (code === null) {
    return [...entries.values()].pop() ?? current(null);
  }
  const known = entries.get(code);
  if (known !== undefined) {
    return known;
  }
  const entering = whenShown(document).then(() => {
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
    return current(code);
  });
  entries.set(code, entering);
  return entering;
}

async function current(code: string | null): Promise<Session> {
  const api = new Api(null);
  const info = await api.info().catch(() => null);
  if (info === null) {
    return { state: "missing" };
  }
  if (info.hosted) {
    const [person] = Object.values(info.persons);
    return person === undefined ? { state: "login" } : { state: "ready", api, person };
  }
  if (info.signed_in === true) {
    return { state: "ready", api }; // a code left in a link is not needed
  }
  if (code === null) {
    return { state: "missing" };
  }
  return api.enter(code).then(
    (): Session => ({ state: "ready", api }),
    (): Session => ({ state: "expired" }),
  );
}

function RegisterPage(props: { api: Api; locale: Locale; t: Translate }) {
  const { api, locale, t } = props;
  const { drafts, message, busy, run } = useDrafts(api, t);
  const [founded, setFounded] = useState<string | null>(null);
  // Get started sends the person here and takes them back once the team is founded.
  const back = useMemo(() => backFrom(window.location.search), []);
  const creations = drafts?.filter((d) => isCreation(d.type)) ?? null;
  const onCreate = (draft: DraftSummary) =>
    run(async () => {
      const options = await api.registerOptions(draft.team);
      const registration = await createPasskey(navigator.credentials, options);
      await api.registerVerify(draft.team, registration);
      return { text: t("register.created"), kind: "ok" };
    });
  const onSign = (draft: DraftSummary) =>
    run(async () => {
      const result = await sign(api, draft);
      if (result.status === "valid") {
        setFounded(result.team);
        if (result.sync_error) {
          return { text: t("result.syncError", { message: result.sync_error }), kind: "error" };
        }
        return null;
      }
      return { text: resultText(result, draft.short ?? "", t), kind: "error" };
    });
  return (
    <>
      <h1>{t("register.title")}</h1>
      <p className="intro">{t("register.intro")}</p>
      <Message message={message} />
      {founded !== null && (
        <section className="done" data-testid="founded">
          <p>{t("register.done", { team: founded })}</p>
          <a className="button primary" href={back === null ? "/sign" : `/sign?back=${encodeURIComponent(back.path)}`}>
            {t("register.continue")}
          </a>
        </section>
      )}
      {creations === null && <p>{t("loading")}</p>}
      {creations !== null && creations.length === 0 && founded === null && (
        <EmptyState
          testId="empty"
          next={
            <>
              <a href={START_PATH}>{t("empty.start")}</a> {t("empty.registerCli")}
            </>
          }
        >
          {t("register.none")}
        </EmptyState>
      )}
      {creations?.map((draft) => (
        <DraftCard key={draft.team} draft={draft} locale={locale} t={t} busy={busy}>
          {draft.ready ? (
            <Button variant="primary" disabled={busy} onClick={() => void onSign(draft)}>
              {t("register.sign")}
            </Button>
          ) : (
            <Button variant="primary" disabled={busy} onClick={() => void onCreate(draft)}>
              {t("register.create")}
            </Button>
          )}
        </DraftCard>
      ))}
    </>
  );
}

// A path of an earlier version moves to where it is now (routes.ts,
// `redirectPath`), keeping the fragment: it may hold the entry code of a link
// `agatha settings` printed. Done before anything reads the location.
function redirect(): void {
  const moved = redirectPath(window.location.pathname, window.location.search);
  if (moved !== null) {
    window.history.replaceState(null, "", moved + window.location.hash);
  }
}

export function App() {
  useMemo(redirect, []);
  const browser = useMemo(() => pickLocale(navigator.languages ?? [navigator.language]), []);
  // The language chosen in Appearance, kept per browser, else the browser's.
  const [chosen, setChosen] = useState<Locale | null>(storedLocale);
  const wanted = chosen ?? browser;
  // Spanish and Portuguese load as chunks of their own (i18n.ts): until the one
  // wanted arrives, the page keeps the language it shows, or waits on a first load.
  const [locale, setLocale] = useState<Locale | null>(() => (isLoaded(wanted) ? wanted : null));
  useEffect(() => {
    let current = true;
    loadLocale(wanted).then(
      () => current && setLocale(wanted),
      () => current && setLocale((was) => was ?? "en"),
    );
    return () => {
      current = false;
    };
  }, [wanted]);
  const t = useMemo(() => translator(locale ?? "en"), [locale]);
  const onLocale = (choice: Locale | null) => {
    chooseLocale(choice);
    setChosen(choice);
  };
  const [current, setCurrent] = useState<Session>({ state: "starting" });
  // Links and `navigate` change the page without loading the document (nav.ts).
  const here = useHere();
  const where = route(here.pathname);
  const page = where.page;
  const exchanging = page === "invite" || page === "join";
  useEffect(() => {
    if (locale !== null) {
      document.documentElement.lang = locale;
    }
  }, [locale]);
  // A new language keeps the session and its Api, with the reads it holds (api.ts).
  useEffect(() => {
    if (exchanging) {
      return; // these pages exchange their own codes (InvitePage.tsx, JoinPage.tsx)
    }
    void session().then(setCurrent);
    // A new link from `agatha open` opened in this tab only changes the fragment.
    const onHash = () => {
      if (entryCodeFromLocation(window.location) !== null) {
        void session().then(setCurrent);
      }
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [exchanging]);
  // The page's first read starts with the session, not once its code has loaded
  // (prefetch.ts). Effects run child first: the sidebar's reads, which wait for
  // `Api.idle` from the next task on, find it in flight.
  const ready = current.state === "ready" ? current.api : null;
  useEffect(() => {
    if (ready !== null) {
      prefetch(page, here.search, ready);
    }
  }, [ready, page, here.search]);
  async function signOut(api: Api) {
    await api.logout().catch(() => undefined);
    setCurrent(await session());
  }
  // The sidebar once a person is in; before that, and on the pages that exchange a
  // code or found a project, one panel in the middle of the page (Gate).
  if (locale === null) {
    return null; // a first load in Spanish or Portuguese, a moment
  }
  const inside = current.state === "ready" && page !== "register" && page !== "invite" && page !== "join";
  if (!inside) {
    return (
      <div className="app" data-version={version} data-page={page} data-layout="gate">
        <Gate wide={page === "register"}>
          {page === "invite" && <InvitePage t={t} />}
          {page === "join" && <JoinPage t={t} />}
          {!exchanging && current.state === "starting" && <p>{t("loading")}</p>}
          {current.state === "moving" && <p>{t("auth.localhost")}</p>}
          {!exchanging && (current.state === "missing" || current.state === "expired") && (
            <AuthState state={current.state} where={where} t={t} />
          )}
          {!exchanging && current.state === "login" && (
            <LoginPage t={t} onSignedIn={() => void session().then(setCurrent)} />
          )}
          {current.state === "ready" && page === "register" && <RegisterPage api={current.api} locale={locale} t={t} />}
        </Gate>
      </div>
    );
  }
  return (
    <div className="app" data-version={version} data-page={page} data-layout="sidebar">
      <Sidebar
        api={current.api}
        page={page}
        pathname={here.pathname}
        search={here.search}
        hosted={current.person !== undefined}
        t={t}
        account={
          current.person !== undefined && (
            <span className="who" data-testid="signed-in">
              {t("login.as", { person: current.person })}{" "}
              <Button onClick={() => void signOut(current.api)}>{t("login.signOut")}</Button>
            </span>
          )
        }
      />
      <div className="app-page">
      {/* A new path mounts its page anew; the sidebar stays. */}
      <main key={here.pathname + here.search}>
        <Suspense fallback={<p>{t("loading")}</p>}>
        {page === "start" && <StartPage api={current.api} locale={locale} t={t} />}
        {page === "inbox" && <InboxPage api={current.api} locale={locale} t={t} />}
        {page === "sign" && <SignPage api={current.api} locale={locale} t={t} />}
        {page === "settings" && (
          <SettingsPage
            api={current.api}
            locale={locale}
            t={t}
            section={settingsSection(here.pathname, here.search)}
            chosenLocale={chosen}
            onLocale={onLocale}
          />
        )}
        {page === "board" && <BoardPage api={current.api} locale={locale} t={t} view={workView(here.search)} />}
        {page === "progress" && <ProgressPage api={current.api} locale={locale} t={t} />}
        {page === "decisions" && <DecisionsPage api={current.api} locale={locale} t={t} />}
        {page === "create" && <CreatePage api={current.api} locale={locale} t={t} />}
        {page === "history" && <HistoryPage api={current.api} locale={locale} t={t} />}
        {where.page === "decision" && (
          <DecisionPage api={current.api} team={where.team} id={where.id} locale={locale} t={t} />
        )}
        {where.page === "task" && <TaskPage api={current.api} team={where.team} id={where.id} locale={locale} t={t} />}
        {where.page === "initiative" && (
          <InitiativePage api={current.api} team={where.team} id={where.id} locale={locale} t={t} />
        )}
        </Suspense>
      </main>
      </div>
    </div>
  );
}
