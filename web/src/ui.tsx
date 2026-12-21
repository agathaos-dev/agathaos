// Base components of the design system (docs/brand/README.md): the panel of the
// pages before signing in, buttons, badges, panels, form fields, empty states,
// ids and links to copy. Colors and type come from tokens.css through the classes
// in styles.css; the views of phase 15 build on these.

import { useState, type ButtonHTMLAttributes, type ReactNode } from "react";

import type { Translate } from "./i18n";
import { Isotipo } from "./logo";
import { shortId } from "./present";
import { START_PATH } from "./routes";

/** The logo: the brandbook's horizontal logo on a dark background, without its
 * tile: the white isotipo, "Agatha" in Bold white and "OS" in Regular mostaza. Its
 * name is its visible text, "Agatha OS" (WCAG 2.5.3): the space before "OS" is
 * for the name only, the flex gap draws it. */
export function Logo() {
  return (
    <a className="brand" href="/">
      <Isotipo className="mark" />
      <span className="name">Agatha</span>
      <span className="os"> OS</span>
    </a>
  );
}

/** The pages a person sees before signing in (sign-in, an invitation, a sign-in
 * link, `/register`, a local node with no session): one panel in the middle of
 * the page, with the logo on berenjena, the title, the one action and a line of
 * help. No navigation and no theme switch: the theme follows the system, or the
 * choice kept from Settings, Appearance (main.tsx). */
export function Gate(props: { children: ReactNode; wide?: boolean }) {
  return (
    <main className="gate">
      <div className="gate-panel" data-wide={props.wide ? "" : undefined}>
        <header className="gate-brand">
          <Logo />
        </header>
        <div className="gate-body">{props.children}</div>
      </div>
    </main>
  );
}

/** A one-use link the person copies and sends by any channel: the link, selectable,
 * and a button that puts it on the clipboard. */
export function CopyLink(props: { url: string; label: string; t: Translate; testId?: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(props.url);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // no clipboard (insecure context, denied): the link stays selectable
    }
  }
  return (
    <div className="copy-link" data-testid={props.testId ?? "copy-link"}>
      <input type="text" readOnly value={props.url} aria-label={props.label} onFocus={(e) => e.target.select()} />
      <Button onClick={() => void copy()}>{props.t(copied ? "copyLink.copied" : "copyLink.copy")}</Button>
    </div>
  );
}

export type ButtonVariant = "primary" | "secondary" | "danger";

export function Button(
  props: {
    variant?: ButtonVariant;
    children: ReactNode;
  } & Omit<ButtonHTMLAttributes<HTMLButtonElement>, "className">,
) {
  const { variant = "secondary", children, type = "button", ...rest } = props;
  return (
    <button type={type} className={variant} {...rest}>
      {children}
    </button>
  );
}

/** A state or kind: neutral, ok, error (errors and violated rules only), accent, or
    signal (mostaza: what needs a person's attention). */
export type Tone = "neutral" | "ok" | "error" | "accent" | "signal";

export function Badge(props: { tone?: Tone; children: ReactNode }) {
  return (
    <span className="badge" data-tone={props.tone ?? "neutral"}>
      {props.children}
    </span>
  );
}

export function Panel(props: { children: ReactNode; as?: "section" | "article" | "li" | "div"; label?: string }) {
  const Tag = props.as ?? "section";
  return (
    <Tag className="panel" aria-label={props.label}>
      {props.children}
    </Tag>
  );
}

/** A part of a page folded to its title until a person opens it (P15.16): the
    page's one primary task stays in view, everything else one click away. */
export function Disclosure(props: { title: ReactNode; testId?: string; open?: boolean; children: ReactNode }) {
  return (
    <details className="disclosure" data-testid={props.testId} open={props.open}>
      <summary>{props.title}</summary>
      <div className="disclosure-body">{props.children}</div>
    </details>
  );
}

/** A labelled control with an optional hint and error, tied to it for assistive tech. */
export function Field(props: { id: string; label: string; hint?: string; error?: string; children: ReactNode }) {
  return (
    <div className="field">
      <label htmlFor={props.id}>{props.label}</label>
      {props.children}
      {props.hint !== undefined && (
        <span className="hint" id={`${props.id}-hint`}>
          {props.hint}
        </span>
      )}
      {props.error !== undefined && (
        <span className="field-error" id={`${props.id}-error`} role="alert">
          {props.error}
        </span>
      )}
    </div>
  );
}

/** Nothing to show. The one place where the brand allows a light touch of humor.
 * `next` is the step to take from here (P15.24): every empty state names one. */
export function EmptyState(props: { children: ReactNode; next?: ReactNode; testId?: string }) {
  return (
    <>
      <p className="empty" data-testid={props.testId}>
        {props.children}
      </p>
      {props.next !== undefined && (
        <p className="empty-next" data-testid="empty-next">
          {props.next}
        </p>
      )}
    </>
  );
}

/** No team on this computer yet: Get started creates the first (P15.24). */
export function NoTeam(props: { t: Translate }) {
  return (
    <EmptyState testId="empty" next={<a href={START_PATH}>{props.t("empty.start")}</a>}>
      {props.t("settings.noTeam")}
    </EmptyState>
  );
}

/** An id, hash or commit in the mono face, with a button that copies it whole. */
export function Id(props: { value: string; shown?: string; t: Translate }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(props.value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // no clipboard (insecure context, denied): the id stays selectable
    }
  }
  return (
    <span className="id">
      <code title={props.value}>{props.shown ?? props.value}</code>
      <button type="button" aria-label={props.t("id.copyLabel", { id: props.value })} onClick={() => void copy()}>
        {copied ? props.t("id.copied") : props.t("id.copy")}
      </button>
    </span>
  );
}

/** A short id or hash as the views show it: its first characters, the full id on
 * hover, and for screen readers the characters one by one, which they would
 * otherwise read as a number ("22222222", "twenty-two million…"). */
export function ShortId(props: { id: string | null; shown?: string }) {
  const shown = props.shown ?? shortId(props.id ?? "");
  return (
    <span className="short" title={props.id ?? undefined}>
      <span aria-hidden="true">{shown}</span>
      <span className="visually-hidden">{[...shown].join(" ")}</span>
    </span>
  );
}

/** One technical fact the fold lists: what it is, and the id, hash, key or code. */
export interface TechnicalRow {
  label: string;
  value: string;
}

/** "Technical details" (P15.22): the ids, hashes, keys and rule codes behind
    what a page says in names and sentences, folded until a person opens it. The
    same for every role; rows without a value are left out, and with none the
    fold is not shown. */
export function TechnicalDetails(props: { rows: (TechnicalRow | null)[]; t: Translate }) {
  const rows = props.rows.filter((row): row is TechnicalRow => row !== null && row.value !== "");
  if (rows.length === 0) {
    return null;
  }
  return (
    <details className="technical" data-testid="technical">
      <summary>{props.t("technical.title")}</summary>
      <dl>
        {rows.map((row, i) => (
          <div key={i} className="row">
            <dt>{row.label}</dt>
            <dd>
              <code>{row.value}</code>
            </dd>
          </div>
        ))}
      </dl>
    </details>
  );
}
