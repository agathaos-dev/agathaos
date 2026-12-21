// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Api } from "./api";
import { translator } from "./i18n";
import { Organizations } from "./OrganizationsPage";
import { redirectPath, route, settingsSection } from "./routes";

type Call = { method: string; path: string; body: unknown };

function draft(team: string, type: string, short: string) {
  return {
    id: `sha256:${short.repeat(8)}`,
    short,
    team,
    type,
    person: "p_luis",
    data: {},
    context: {},
    blocked_by: [],
    ready: true,
    created_ms: 0,
  };
}

function show(
  organizations: Record<string, string[]>,
  teams: string[],
  locale: "en" | "es" | "pt-BR" = "en",
  persons: Record<string, string> = Object.fromEntries(teams.map((t) => [t, "p_luis"])),
) {
  const calls: Call[] = [];
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body: unknown = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    if (path === "/api") {
      return Response.json({ node: "n_luis_mac", version: "0", teams, persons, web: true, organizations });
    }
    if (path === "/api/organizations") {
      return Response.json({ draft: draft("org_acme", "organization.created", "aaaaaaaa"), page: "register" }, { status: 201 });
    }
    if (path === "/api/o/org_acme/projects") {
      return Response.json(
        { drafts: [draft("org_acme", "project.created", "bbbbbbbb"), draft("tm_legacy", "team.organization_set", "cccccccc")] },
        { status: 201 },
      );
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
  render(<Organizations api={api} t={translator(locale)} />);
  return calls;
}

function fill(form: HTMLElement, label: string, value: string) {
  fireEvent.change(within(form).getByLabelText(label), { target: { value } });
}

afterEach(cleanup);

describe("Organizations (a section of Settings, P15.21)", () => {
  it("moved from /organizations to /settings/organizations", () => {
    expect(route("/settings/organizations")).toEqual({ page: "settings" });
    expect(settingsSection("/settings/organizations")).toBe("organizations");
    expect(redirectPath("/organizations", "")).toBe("/settings/organizations");
  });

  it("drafts an organization and sends the founder to the Register page", async () => {
    const calls = show({}, ["tm_legacy"]);
    // Each form waits behind the button that names it (P15.16).
    const create = await screen.findByRole("button", { name: "Create an organization" });
    expect(screen.queryByTestId("new-organization")).toBeNull();
    expect(create.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(create);
    const form = screen.getByTestId("new-organization");
    expect(screen.getByText("No organization on this computer yet.")).toBeTruthy();
    expect(screen.getByTestId("empty-next").textContent).toBe("Create one with the form below; you sign it with your passkey.");
    // The founder is the signed-in person: shown, not typed.
    expect(within(form).queryByLabelText("Your person id (p_…)")).toBeNull();
    expect(within(form).getByTestId("org-founder").textContent).toContain("p_luis");
    fill(form, "Name", "Acme");
    expect((within(form).getByLabelText("Organization id (org_…)") as HTMLInputElement).value).toBe("org_acme");
    fill(form, "Empty git repository for the organization log", "git@github.com:acme/org-log.git");
    fireEvent.click(within(form).getByRole("button", { name: "Draft the organization" }));
    await waitFor(() => expect(within(form).getByRole("link", { name: "Continue" }).getAttribute("href")).toBe("/register"));
    expect(calls.find((c) => c.path === "/api/organizations")?.body).toEqual({
      organization: "org_acme",
      name: "Acme",
      person: "p_luis",
      log_remote: "git@github.com:acme/org-log.git",
    });
  });

  it("links an existing team log as a project of an organization", async () => {
    const calls = show({ org_acme: ["org_acme"] }, ["org_acme", "tm_legacy"]);
    fireEvent.click(await screen.findByRole("button", { name: "Create a project of org_acme" }));
    const [form] = await screen.findAllByTestId("new-project");
    if (form === undefined) {
      throw new Error("no project form");
    }
    fill(form, "Project name", "Legacy");
    fill(form, "Repositories (host/path, one per line)", "github.com/acme/legacy\n\ngithub.com/acme/web\n");
    fireEvent.click(within(form).getByLabelText("A project already on this computer"));
    expect((within(form).getByLabelText("Project") as HTMLSelectElement).value).toBe("tm_legacy");
    fireEvent.click(within(form).getByRole("button", { name: "Draft the project" }));
    await screen.findByText("2 drafts wait for your passkey.");
    expect(calls.find((c) => c.path === "/api/o/org_acme/projects")?.body).toEqual({
      name: "Legacy",
      repos: ["github.com/acme/legacy", "github.com/acme/web"],
      team: "tm_legacy",
    });
    expect(within(form).getByRole("link", { name: "Continue" }).getAttribute("href")).toBe("/sign");
  });

  it("drafts a project with a new log, in Spanish", async () => {
    const calls = show({ org_acme: ["org_acme", "tm_pay"] }, ["org_acme", "tm_pay"], "es");
    expect(await screen.findByText("Proyectos de org_acme en este computador: tm_pay")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Crear un proyecto de org_acme" }));
    const [form] = screen.getAllByTestId("new-project");
    if (form === undefined) {
      throw new Error("no project form");
    }
    fill(form, "Nombre del proyecto", "Web");
    fill(form, "Repositorios (host/ruta, uno por línea)", "github.com/acme/web");
    fill(form, "Repositorio git vacío para el log del proyecto", "/srv/web-log.git");
    fireEvent.click(within(form).getByRole("button", { name: "Crear los borradores del proyecto" }));
    await screen.findByText("2 borradores esperan tu passkey.");
    expect(calls.find((c) => c.path === "/api/o/org_acme/projects")?.body).toEqual({
      name: "Web",
      repos: ["github.com/acme/web"],
      log_remote: "/srv/web-log.git",
    });
  });

  it("asks for the founder only where the node knows no person yet", async () => {
    show({}, [], "en", {});
    fireEvent.click(await screen.findByRole("button", { name: "Create an organization" }));
    const form = screen.getByTestId("new-organization");
    expect((within(form).getByLabelText("Your person id (p_…)") as HTMLInputElement).value).toBe("p_");
    expect(within(form).queryByTestId("org-founder")).toBeNull();
  });

  it("says a hosted node creates no organization", async () => {
    render(
      <Organizations
        api={new Api("tok", async () => Response.json({ node: "n", version: "0", teams: [], persons: {}, web: true, hosted: "https://app.example.com" }))}
        t={translator("en")}
      />,
    );
    expect((await screen.findByTestId("org-hosted")).textContent).toContain("agatha serve");
  });
});
