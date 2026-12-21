// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { translator } from "./i18n";
import { Badge, Button, EmptyState, Field, Id, Panel, ShortId } from "./ui";

const t = translator("en");

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("base components", () => {
  it("buttons are plain buttons of one variant, secondary by default", () => {
    render(
      <>
        <Button>Keep</Button>
        <Button variant="primary">Sign</Button>
        <Button variant="danger" type="submit">
          Revoke
        </Button>
      </>,
    );
    const keep = screen.getByRole("button", { name: "Keep" });
    expect([keep.className, keep.getAttribute("type")]).toEqual(["secondary", "button"]);
    expect(screen.getByRole("button", { name: "Sign" }).className).toBe("primary");
    const revoke = screen.getByRole("button", { name: "Revoke" });
    expect([revoke.className, revoke.getAttribute("type")]).toEqual(["danger", "submit"]);
  });

  it("badges carry their tone, neutral by default", () => {
    render(
      <>
        <Badge>open</Badge>
        <Badge tone="signal">needs you</Badge>
      </>,
    );
    expect(screen.getByText("open").dataset.tone).toBe("neutral");
    expect(screen.getByText("needs you").dataset.tone).toBe("signal");
  });

  it("a field ties its label to the control and shows its error", () => {
    render(
      <Field id="title" label="Title" error="Required">
        <input id="title" />
      </Field>,
    );
    expect(screen.getByLabelText("Title").id).toBe("title");
    expect(screen.getByRole("alert").textContent).toBe("Required");
  });

  it("panels and empty states render their content", () => {
    render(
      <Panel label="Drafts">
        <EmptyState testId="empty">Nothing pending.</EmptyState>
      </Panel>,
    );
    expect(screen.getByRole("region", { name: "Drafts" }).className).toBe("panel");
    expect(screen.getByTestId("empty").className).toBe("empty");
  });

  it("an id shows in mono and copies whole", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<Id value="sha256:9f2c0e1a" shown="9f2c0e1a" t={t} />);
    expect(screen.getByText("9f2c0e1a").tagName).toBe("CODE");
    fireEvent.click(screen.getByRole("button", { name: "Copy sha256:9f2c0e1a" }));
    expect(writeText).toHaveBeenCalledWith("sha256:9f2c0e1a");
    await waitFor(() => expect(screen.getByRole("button").textContent).toBe("Copied"));
  });

  it("a short id shows its first characters and spells them out for screen readers", () => {
    render(<ShortId id={`sha256:${"2".repeat(64)}`} />);
    const shown = screen.getByText("22222222");
    expect(shown.getAttribute("aria-hidden")).toBe("true");
    expect(shown.parentElement?.getAttribute("title")).toBe(`sha256:${"2".repeat(64)}`);
    expect(screen.getByText("2 2 2 2 2 2 2 2").className).toBe("visually-hidden");
  });
});
