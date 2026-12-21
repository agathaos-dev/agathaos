// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type Onboarding, type OnboardingStep } from "./api";
import { translator } from "./i18n";
import { backFrom, route } from "./routes";
import { StartPage } from "./StartPage";

const ORG = "org_acme";
const PROJECT = "tm_payments";
const id = (c: string) => `sha256:${c.repeat(64)}`;

function onboarding(steps: OnboardingStep[], hosted = false): Onboarding {
  const names = ["organization", "project", "repository", "passkey", "session", "decision"] as const;
  const all = names.map((step) => steps.find((s) => s.step === step) ?? { step, state: "todo" as const });
  return { hosted, steps: all, current: all.find((s) => s.state !== "done")?.step ?? null };
}

const DONE_TO_REPOSITORY: OnboardingStep[] = [
  { step: "organization", state: "done", organization: ORG },
  { step: "project", state: "done", organization: ORG, project: PROJECT },
  { step: "passkey", state: "done", person: "p_luis", project: PROJECT, keys: ["k_luis_1"] },
];

function show(first: Onboarding, options: { locale?: "en" | "es" | "pt-BR"; then?: Onboarding[] } = {}) {
  const locale = options.locale ?? "en";
  const later = [...(options.then ?? [])];
  let current = first;
  const calls: { method: string; path: string; body: unknown }[] = [];
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    if (path === "/api/onboarding") {
      current = later.shift() ?? current;
      return Response.json(current);
    }
    if (path === "/api") {
      return Response.json({ node: "n_luis_mac", version: "0", teams: [], persons: {}, web: true });
    }
    if (path === "/api/organizations") {
      return Response.json({ draft: {}, page: "register" }, { status: 201 });
    }
    if (path === `/api/o/${ORG}/projects`) {
      return Response.json({ drafts: [] }, { status: 201 });
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
  const navigate = vi.fn<(url: string) => void>();
  render(<StartPage api={api} locale={locale} t={translator(locale)} navigate={navigate} pollMs={0} />);
  return { calls, navigate };
}

function step(name: string): HTMLElement {
  const found = screen.getAllByTestId("start-step").find((s) => s.dataset.step === name);
  if (found === undefined) {
    throw new Error(`no step ${name}`);
  }
  return found;
}

describe("StartPage", () => {
  afterEach(cleanup);

  it("starts an empty node at the organization and sends its draft to the Register page", async () => {
    const { calls, navigate } = show(onboarding([]));
    expect((await screen.findByTestId("start-progress")).textContent).toBe("Step 1 of 6");
    const first = within(step("organization"));
    expect(step("organization").getAttribute("aria-current")).toBe("step");
    fireEvent.change(first.getByLabelText("Name"), { target: { value: "Acme Corp" } });
    expect((first.getByLabelText("Organization id (org_…)") as HTMLInputElement).value).toBe("org_acme_corp");
    fireEvent.change(first.getByLabelText("Your person id (p_…)"), { target: { value: "p_luis" } });
    fireEvent.change(first.getByLabelText("Empty git repository for the organization log"), {
      target: { value: "git@github.com:acme/log.git" },
    });
    fireEvent.click(first.getByRole("button", { name: "Draft the organization" }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/register?back=%2Fstart"));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      organization: "org_acme_corp",
      name: "Acme Corp",
      person: "p_luis",
      log_remote: "git@github.com:acme/log.git",
    });
  });

  it("resumes a creation waiting for its passkey", async () => {
    show(onboarding([{ step: "organization", state: "waiting", organization: ORG, page: "sign" }]));
    const link = await within(await screen.findByTestId("start-steps")).findByRole("link", { name: "Sign the creation" });
    expect(link.getAttribute("href")).toBe("/sign?back=%2Fstart");
    expect(step("organization").dataset.state).toBe("waiting");
  });

  it("drafts the project with its repositories", async () => {
    const { calls, navigate } = show(
      onboarding([
        { step: "organization", state: "done", organization: ORG },
        { step: "project", state: "todo", organization: ORG, page: "sign" },
      ]),
    );
    const project = within(await waitFor(() => step("project")));
    fireEvent.change(await project.findByLabelText("Project name"), { target: { value: "Payments" } });
    fireEvent.change(project.getByLabelText("Repositories (host/path, one per line)"), {
      target: { value: "github.com/acme/pay\ngithub.com/acme/web" },
    });
    fireEvent.change(project.getByLabelText("Empty git repository for the project log"), {
      target: { value: "/tmp/pay.git" },
    });
    fireEvent.click(project.getByRole("button", { name: "Draft the project" }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?back=%2Fstart"));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      name: "Payments",
      repos: ["github.com/acme/pay", "github.com/acme/web"],
      log_remote: "/tmp/pay.git",
    });
  });

  it("shows the commands of the terminal steps and the first proposal to sign", async () => {
    const repository: OnboardingStep = { step: "repository", state: "todo", project: PROJECT, repos: ["github.com/acme/pay"], linked: [] };
    show(onboarding([...DONE_TO_REPOSITORY, repository]), { locale: "es" });
    const command = await within(await waitFor(() => step("repository"))).findByTestId("command");
    expect(command.textContent).toContain(`agatha repo link --team ${PROJECT} --repo github.com/acme/pay`);
    expect(screen.getByTestId("start-progress").textContent).toBe("Paso 3 de 6");
    cleanup();

    const linked = { ...repository, state: "done" as const, linked: ["/src/pay"] };
    const session: OnboardingStep = {
      step: "session",
      state: "todo",
      project: PROJECT,
      task: id("7"),
      initiatives: [{ id: id("6"), title: "v1" }],
      sessions: [],
    };
    show(onboarding([...DONE_TO_REPOSITORY, linked, session]));
    const start = within(await waitFor(() => step("session")));
    expect((await start.findByTestId("command")).textContent).toContain(
      `agatha session start --team ${PROJECT} --task ${id("7")}`,
    );
    expect(start.getByRole("status").textContent).toBe("Waiting for the session to appear in the log…");
    cleanup();

    const decision: OnboardingStep = { step: "decision", state: "waiting", project: PROJECT, proposed: [id("5")] };
    show(onboarding([...DONE_TO_REPOSITORY, linked, { ...session, state: "done" }, decision]));
    const open = await within(await waitFor(() => step("decision"))).findByRole("link", { name: "Open the inbox" });
    expect(open.getAttribute("href")).toBe(`/t/${PROJECT}/decisions/${encodeURIComponent(id("5"))}`);
  });

  it("offers a first initiative when the project has no task", async () => {
    const session: OnboardingStep = { step: "session", state: "todo", project: PROJECT, task: null, initiatives: [], sessions: [] };
    show(onboarding([...DONE_TO_REPOSITORY, { step: "repository", state: "done", linked: ["/src"] }, session]));
    const body = within(await waitFor(() => step("session")));
    expect(await body.findByText(/First create a task/)).toBeTruthy();
    expect(body.getByRole("button", { name: "Draft the initiative" })).toBeTruthy();
  });

  it("says when everything is done, and what a hosted server does instead", async () => {
    const names = ["organization", "project", "repository", "passkey", "session", "decision"] as const;
    show(onboarding(names.map((s) => ({ step: s, state: "done" as const }))));
    expect((await screen.findByTestId("start-finished")).textContent).toContain("All set");
    cleanup();
    show(onboarding([], true), { locale: "pt-BR" });
    expect((await screen.findByTestId("start-hosted")).textContent).toContain("Adicionar um servidor");
  });

  it("is a page of its own that the Sign page links back to", () => {
    expect(route("/start")).toEqual({ page: "start" });
    expect(backFrom("?draft=abcd1234&back=%2Fstart")).toEqual({ page: "start", path: "/start" });
  });
});
