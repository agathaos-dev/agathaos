// "Return to this decision" (task "Decision graph (4/4)"): its dialog, open, in
// headless Chromium. No WCAG 2.2 AA violation axe-core finds in any look, empty
// or filled in; a modal alertdialog whose description is the destructive warning;
// Tab keeps the focus inside it with a visible focus; Escape closes it and gives
// the focus back to the button. Nothing here signs: no passkey is asked.

import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { userEvent } from "vitest/browser";

import { THEMES, check, close, open } from "./harness";
import { RETURN_PLAN, VIEWS } from "./views";

afterEach(close);

const VIEW = VIEWS.find((v) => v.name === "decisions, return")!;
const SHORT = RETURN_PLAN.decision.slice(7, 15);

// A focus indicator: the outline of :focus-visible (styles.css), or a shadow.
function focusShown(el: Element): boolean {
  const style = getComputedStyle(el);
  return (style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2) || style.boxShadow !== "none";
}

// The button, pressed from the keyboard, and the dialog it opens.
async function opened(): Promise<{ button: HTMLButtonElement; dialog: HTMLDialogElement }> {
  const button = [...document.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent === "Return to this decision")!;
  button.focus();
  await userEvent.keyboard("{Enter}");
  const dialog = await waitFor(() => {
    const found = document.querySelector<HTMLDialogElement>('[data-testid="return-dialog"]');
    if (found === null) {
      throw new Error("no dialog yet");
    }
    return found;
  });
  return { button, dialog };
}

async function filledIn(dialog: HTMLDialogElement) {
  const select = dialog.querySelector("select")!;
  select.focus();
  await userEvent.selectOptions(select, "Phase 4");
  await userEvent.fill(dialog.querySelector<HTMLInputElement>('input[type="text"]')!, SHORT);
}

describe.each(THEMES)("the return dialog at WCAG 2.2 AA, %s theme", (theme) => {
  it("open, then filled in", async () => {
    await open(VIEW, theme);
    const { dialog } = await opened();
    expect(await check()).toEqual([]);
    await filledIn(dialog);
    const sign = [...dialog.querySelectorAll("button")].find((b) => b.textContent === "Sign with passkey")!;
    expect(sign.disabled).toBe(false);
    expect(await check()).toEqual([]);
  });
});

describe("the return dialog by keyboard", () => {
  it("is modal and announces its warning, keeps the focus inside, and Escape gives it back", async () => {
    await open(VIEW, "ours-light");
    const { button, dialog } = await opened();
    expect(dialog.matches(":modal")).toBe(true);
    expect(dialog.getAttribute("role")).toBe("alertdialog");
    const warning = document.getElementById(dialog.getAttribute("aria-describedby") ?? "");
    expect(warning?.textContent).toContain("Merging that pull request removes their code from the default branch.");
    expect(dialog.contains(document.activeElement)).toBe(true);
    await filledIn(dialog);
    // Twice around: every stop is in the dialog and shows its focus.
    const stops = dialog.querySelectorAll("a[href], button:not([disabled]), input, select").length;
    const seen = new Set<Element>();
    for (let n = 0; n < 2 * stops + 2; n += 1) {
      await userEvent.tab();
      const el = document.activeElement as HTMLElement;
      expect(dialog.contains(el), `the focus left the dialog for <${el.tagName.toLowerCase()}>`).toBe(true);
      expect(focusShown(el), `no visible focus on <${el.tagName.toLowerCase()}> "${el.textContent?.slice(0, 30)}"`).toBe(true);
      seen.add(el);
    }
    expect(seen.size).toBe(stops);
    await userEvent.tab({ shift: true });
    expect(dialog.contains(document.activeElement)).toBe(true);
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(document.querySelector('[data-testid="return-dialog"]')).toBeNull());
    expect(document.activeElement).toBe(button);
    // The panel stays open.
    expect(document.querySelector('[data-testid="dmap-panel"]')).not.toBeNull();
  });
});
