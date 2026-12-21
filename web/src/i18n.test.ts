// Every string the app shows is in the three locales, and none is written in a
// component (CLAUDE.md, invariant 7). The voice rules of docs/brand/README.md
// that a machine can check are checked here; the rest is a human review.

import { readFileSync, readdirSync } from "node:fs";

import { parseAst } from "vite";
import { describe, expect, it } from "vitest";

import { SENTENCES } from "./explain";
import {
  CONFLICTS,
  EVENTS,
  FIELDS,
  KINDS,
  LOCALES,
  type Locale,
  MESSAGES,
  pickLocale,
  PR_STATES,
  STATES,
  STEPS,
  TASK_STATES,
  translator,
  TYPES,
  typeTitle,
} from "./i18n";

const TABLES: Record<string, Record<Locale, Record<string, string>>> = {
  MESSAGES,
  TYPES,
  KINDS,
  FIELDS,
  STATES,
  STEPS,
  TASK_STATES,
  PR_STATES,
  CONFLICTS,
  EVENTS,
  SENTENCES,
};

function placeholders(text: string): string[] {
  return [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1] ?? "").sort();
}

function strings(locale: Locale): [string, string][] {
  return Object.entries(TABLES).flatMap(([table, byLocale]) =>
    Object.entries(byLocale[locale]).map(([key, text]): [string, string] => [`${table}.${key}`, text]),
  );
}

describe("locales", () => {
  it("have every key of every table, with the same placeholders", () => {
    for (const [table, byLocale] of Object.entries(TABLES)) {
      const keys = Object.keys(byLocale.en).sort();
      for (const locale of LOCALES) {
        expect(Object.keys(byLocale[locale]).sort(), `${table} in ${locale}`).toEqual(keys);
        for (const key of keys) {
          const text = byLocale[locale][key] ?? "";
          expect(text.trim(), `${table}.${key} in ${locale}`).not.toBe("");
          expect(placeholders(text), `${table}.${key} in ${locale}`).toEqual(placeholders(byLocale.en[key] ?? ""));
        }
      }
    }
  });

  it("names the retirement of a rule in every language", () => {
    expect(LOCALES.map((locale) => typeTitle(locale, "rule.retired"))).toEqual(["Retire rule", "Retirar regla", "Retirar regra"]);
  });

  it("picks the first supported language", () => {
    expect(pickLocale(["pt-BR", "en"])).toBe("pt-BR");
    expect(pickLocale(["pt-PT"])).toBe("pt-BR");
    expect(pickLocale(["fr-FR", "es-CL"])).toBe("es");
    expect(pickLocale(["de"])).toBe("en");
    expect(translator("es")("sign.blocked", { short: "abcd1234" })).toContain("abcd1234");
  });
});

// The brandbook's voice: no exclamation marks, no emoji, the product's name
// written one way, and each language's own punctuation and terms.
const NOT_IN: Record<Locale, [RegExp, string][]> = {
  en: [
    [/[«»¿¡]/, "English quotes are “ ” and questions take no opening mark"],
    [/\bp_\w+/, "a person id belongs in a placeholder"],
  ],
  es: [
    [/[“”]/, "Spanish quotes are « »"],
    [/[ãõçê]/, "a Portuguese letter in Spanish"],
    [/\bllaves?\b(?! de seguridad)/, "a key is «clave»; «llave» is only a security key"],
    [/\baviso de passkey\b/, "a passkey prompt is a «solicitud de passkey»"],
    [/\bConfiguración\b/, "the Settings page is «Ajustes»"],
  ],
  "pt-BR": [
    [/[«»¿¡ñ]/, "Spanish punctuation or letters in Portuguese"],
    [/\b(?:[oO]|do|no|pelo) Agatha\b/, "Agatha is feminine: a Agatha, da Agatha, na Agatha"],
    [/\bpap(?:el|éis)\b/, "a role is «função»"],
    [/\brastreio\b/, "a trace level is a «nível de rastreamento»"],
    [/\bpedido de passkey\b/, "a passkey prompt is a «solicitação de passkey»"],
  ],
};

describe("voice", () => {
  it("has no exclamation mark and no emoji", () => {
    for (const locale of LOCALES) {
      for (const [key, text] of strings(locale)) {
        expect(text, `${key} in ${locale}`).not.toMatch(/[!¡]|\p{Extended_Pictographic}/u);
      }
    }
  });

  it("writes the product's name as Agatha OS or Agatha", () => {
    for (const locale of LOCALES) {
      for (const [key, text] of strings(locale)) {
        expect(text, `${key} in ${locale}`).not.toMatch(/AgathaOS|Agatha (?:os|Os)\b|\bAGATHA\b/);
      }
    }
    expect(readFileSync(new URL("../index.html", import.meta.url), "utf8")).toContain("<title>Agatha OS</title>");
  });

  it("keeps each language's punctuation and terms", () => {
    for (const locale of LOCALES) {
      for (const [key, text] of strings(locale)) {
        for (const [pattern, why] of NOT_IN[locale]) {
          expect(text, `${key} in ${locale}: ${why}`).not.toMatch(pattern);
        }
      }
    }
  });
});

// Literal text a component may still show: the logotype, which is the brand and
// not a translated string, and example values that read the same in any language.
const ALLOWED = new Set(["Agatha", "OS", "Agatha OS", "github.com/acme/api", "src/pay.py", "https://app.example.com"]);

// Attributes and props whose value people read or hear.
const SHOWN = new Set([
  "aria-label",
  "aria-description",
  "aria-placeholder",
  "aria-roledescription",
  "aria-valuetext",
  "alt",
  "title",
  "placeholder",
  "label",
  "hint",
  "error",
]);

type Node = { type: string; [field: string]: unknown };

function isNode(value: unknown): value is Node {
  return typeof value === "object" && value !== null && typeof (value as Node).type === "string";
}

function children(node: Node): Node[] {
  return Object.values(node).flatMap((value) => (Array.isArray(value) ? value.filter(isNode) : isNode(value) ? [value] : []));
}

function hasWords(text: string): boolean {
  return /\p{L}/u.test(text) && !ALLOWED.has(text.trim());
}

function attributeName(node: Node): string {
  const name = node.name as Node;
  return name.type === "JSXNamespacedName" ? `${(name.namespace as Node).name}:${(name.name as Node).name}` : String(name.name);
}

// The literal strings a component shows: JSX text, a shown attribute set to a
// string, a string or template as a JSX child, or the text of a Feedback message.
function literals(source: string, file: string): string[] {
  const found: string[] = [];
  const visit = (node: Node, parent: Node | null) => {
    if (node.type === "JSXText" && hasWords(String(node.value))) {
      found.push(String(node.value).trim());
    }
    if (node.type === "JSXAttribute" && SHOWN.has(attributeName(node)) && isNode(node.value)) {
      const value = node.value.type === "JSXExpressionContainer" ? (node.value.expression as Node) : node.value;
      if (value.type === "Literal" && typeof value.value === "string" && hasWords(value.value)) {
        found.push(`${attributeName(node)}="${value.value}"`);
      }
    }
    if (node.type === "JSXExpressionContainer" && parent?.type !== "JSXAttribute") {
      const value = node.expression as Node;
      if (value.type === "Literal" && typeof value.value === "string" && hasWords(value.value)) {
        found.push(`{"${value.value}"}`);
      }
      if (value.type === "TemplateLiteral") {
        const quasis = (value.quasis as Node[]).map((q) => String((q.value as { cooked: string }).cooked));
        if (quasis.some(hasWords)) {
          found.push(`{\`${quasis.join("…")}\`}`);
        }
      }
    }
    if (
      node.type === "Property" &&
      isNode(node.key) &&
      node.key.name === "text" &&
      isNode(node.value) &&
      node.value.type === "Literal" &&
      typeof node.value.value === "string" &&
      hasWords(node.value.value)
    ) {
      found.push(`text: "${node.value.value}"`);
    }
    for (const child of children(node)) {
      visit(child, node);
    }
  };
  visit(parseAst(source, { lang: "tsx" } as never, file) as unknown as Node, null);
  return found;
}

describe("components", () => {
  const dir = new URL("./", import.meta.url);
  const files = readdirSync(dir).filter((name) => name.endsWith(".tsx") && !name.includes(".test."));

  it("are all scanned", () => {
    expect(files.length).toBeGreaterThan(20);
  });

  it.each(files)("%s shows no literal string", (file) => {
    expect(literals(readFileSync(new URL(file, dir), "utf8"), file)).toEqual([]);
  });

  it("finds the literal strings a component would show", () => {
    const source = `
      export function Page(props: { t: Translate }) {
        setMessage({ text: "Saved", kind: "ok" });
        return (
          <section aria-label="Main page" className="page" data-testid="page">
            <h1>Inbox</h1>
            <Field id="x" label="Name" hint={props.t("hint")}>{"Loading"}</Field>
            <p>{\`\${count} items\`}</p>
            <Logo /> Agatha
          </section>
        );
      }`;
    expect(literals(source, "page.tsx")).toEqual([
      'text: "Saved"',
      'aria-label="Main page"',
      "Inbox",
      'label="Name"',
      '{"Loading"}',
      "{`… items`}",
    ]);
  });
});
