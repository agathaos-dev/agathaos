// Batch signatures on the Sign page (SPEC section 3, "Batch signatures";
// decision 0113): which drafts the person can put under one passkey prompt, and
// the challenge the page checks before it asks for that prompt. The node plans
// the batch (node/src/agatha_node/batch.py) and core verifies each event; the
// selection rules here only keep the page from offering what the node refuses.

import type { Api, BatchResult, DraftSummary } from "./api";
import { decode } from "./base64url";
import { type Credentials, signChallenge } from "./webauthn";

export const BATCH_MIN = 2;
export const BATCH_MAX = 32;

// Types a batch never signs (catalog `batch: false`) and those it signs only as
// replicas (catalog `batch: "replicas"` and `"invitation"`, core's
// `validate.batch_excluded`): access control stays one passkey prompt per event
// where it is decided, but for an invitation (`invitations` below).
const NEVER_IN_BATCH = new Set([
  "team.created",
  "organization.created",
  "team.origin_added",
  "team.rp_id_added",
  "team.organization_set",
]);
const REPLICAS_ONLY = new Set(["person.added", "key.registered", "key.revoked", "role.granted", "role.revoked"]);

export function batchExcluded(type: string, data: Record<string, unknown> = {}): boolean {
  if (REPLICAS_ONLY.has(type)) {
    return !("replicates" in data);
  }
  return NEVER_IN_BATCH.has(type);
}

// Why a draft cannot join a batch: it is not ready, it is of an excluded type, a
// draft it needs cannot join (`after`, naming that draft), or it needs more than
// BATCH_MAX drafts with it.
export type Unselectable =
  | { reason: "not_ready" | "excluded" | "too_many" }
  | { reason: "after"; short: string };

// A log's creation: drafted before the log exists on the node, signed alone.
export function isCreation(type: string): boolean {
  return type === "team.created" || type === "organization.created";
}

// A team's drafts in the order the node lists them: the order they were made,
// which is the order a batch signs them in.
function chainOf(drafts: readonly DraftSummary[], team: string): DraftSummary[] {
  return drafts.filter((d) => d.team === team && !isCreation(d.type));
}

// The unsigned drafts a draft needs (`blocked_by`, its unsigned parents) and
// theirs, in the order they were made: signed before it, or in its batch.
function needed(drafts: readonly DraftSummary[], draft: DraftSummary): DraftSummary[] {
  const chain = chainOf(drafts, draft.team);
  const wanted = new Set(draft.blocked_by);
  for (const d of [...chain].reverse()) {
    if (d.short !== null && wanted.has(d.short)) {
      d.blocked_by.forEach((short) => wanted.add(short));
    }
  }
  return chain.filter((d) => d.short !== null && wanted.has(d.short));
}

function own(draft: DraftSummary): Unselectable | null {
  if (!draft.ready || draft.id === null) {
    return { reason: "not_ready" };
  }
  return batchExcluded(draft.type, draft.data) ? { reason: "excluded" } : null;
}

// A draft can join a batch only with the drafts it needs, and only if they can.
export function unselectable(drafts: readonly DraftSummary[], draft: DraftSummary): Unselectable | null {
  const mine = own(draft);
  if (mine !== null || isCreation(draft.type)) {
    return mine;
  }
  const needs = needed(drafts, draft);
  const blocking = needs.find((d) => own(d) !== null);
  if (blocking !== undefined) {
    return { reason: "after", short: blocking.short ?? "" };
  }
  return needs.length >= BATCH_MAX ? { reason: "too_many" } : null;
}

// The selected drafts in signing order: those of the first selected draft's team
// that are selectable and whose needed drafts are all in it. Drafts reloaded
// meanwhile (signed, discarded or rebuilt elsewhere) shorten it; a draft never
// stays without one it needs.
export function selection(drafts: readonly DraftSummary[], selected: readonly string[]): DraftSummary[] {
  const first = drafts.find((d) => d.id !== null && selected.includes(d.id));
  if (first === undefined) {
    return [];
  }
  const out: DraftSummary[] = [];
  for (const draft of chainOf(drafts, first.team)) {
    const inside = needed(drafts, draft).every((d) => out.includes(d));
    if (draft.id !== null && selected.includes(draft.id) && unselectable(drafts, draft) === null && inside) {
      out.push(draft);
    }
  }
  return out.slice(0, BATCH_MAX);
}

// Checking a draft checks the drafts it needs; unchecking one unchecks those that
// need it. A draft of another team starts a new selection.
export function toggle(
  drafts: readonly DraftSummary[],
  selected: readonly string[],
  draft: DraftSummary,
  checked: boolean,
): string[] {
  if (draft.id === null || unselectable(drafts, draft) !== null) {
    return [...selected];
  }
  const current = selection(drafts, selected);
  if (current[0] !== undefined && current[0].team !== draft.team) {
    return checked ? toggle(drafts, [], draft, true) : current.map((d) => d.id ?? "");
  }
  const ids = (list: readonly DraftSummary[]) => new Set(list.map((d) => d.id));
  let next: Set<string | null>;
  if (checked) {
    next = new Set([...ids(current), ...ids(needed(drafts, draft)), draft.id]);
  } else {
    next = ids(current.filter((d) => d.id !== draft.id && !needed(drafts, d).includes(draft)));
  }
  const out = chainOf(drafts, draft.team).filter((d) => next.has(d.id));
  return out.length > BATCH_MAX ? current.map((d) => d.id ?? "") : out.map((d) => d.id ?? "");
}

// The challenge of a batch, computed in the browser from the ids the page shows:
// SHA-256 of "agatha/v0:batch:" + the sorted ids joined by commas (core's
// `ids.batch_challenge`). Ids are ASCII, so JavaScript's sort is the spec's.
export async function batchChallenge(
  ids: readonly string[],
  subtle: SubtleCrypto = crypto.subtle,
): Promise<Uint8Array> {
  const message = new TextEncoder().encode("agatha/v0:batch:" + [...ids].sort().join(","));
  return new Uint8Array(await subtle.digest("SHA-256", message));
}

// Whether the node's challenge (unpadded base64url) is the batch challenge of `ids`.
export async function challengeMatches(ids: readonly string[], challenge: string): Promise<boolean> {
  let given: Uint8Array;
  try {
    given = decode(challenge);
  } catch {
    return false;
  }
  const expected = await batchChallenge(ids);
  return given.length === expected.length && given.every((byte, i) => byte === expected[i]);
}

// The node's challenge is not the batch of the drafts the page showed.
export class ChallengeMismatch extends Error {}

// One passkey prompt for `ids`, a team's drafts in signing order (decision 0113):
// the node plans the batch, the page checks its challenge against the ids it
// showed and asks for no prompt when they differ, then sends the one assertion.
export async function signBatch(
  api: Pick<Api, "batchOptions" | "submitBatch">,
  credentials: Credentials,
  team: string,
  ids: readonly string[],
): Promise<BatchResult[]> {
  const options = await api.batchOptions(team, [...ids]);
  if (!(await challengeMatches(ids, options.publicKey.challenge))) {
    throw new ChallengeMismatch();
  }
  const assertion = await signChallenge(credentials, options.publicKey);
  return (await api.submitBatch(team, [...ids], assertion)).results;
}

// An invitation (SPEC section 3, "Invitation batch"; decision e8b629c5): a team's
// first drafts are a person.added and the role.granted drafts of that person made
// right after it, none a replica, all ready. One passkey prompt approves them, and
// nothing else joins that batch (the node refuses it).
function invitee(draft: DraftSummary, type: string): string | null {
  const person = draft.data["person"];
  const plain = draft.ready && draft.id !== null && !("replicates" in draft.data);
  return draft.type === type && plain && typeof person === "string" ? person : null;
}

export function invitations(drafts: readonly DraftSummary[], here: string): DraftSummary[][] {
  const signable = drafts.filter(
    (d) => (d.kept_by === undefined || d.kept_by === here) && (d.origins === undefined || d.origins.includes(here)),
  );
  const out: DraftSummary[][] = [];
  for (const team of new Set(signable.map((d) => d.team))) {
    const [first, ...rest] = chainOf(signable, team);
    const person = first === undefined ? null : invitee(first, "person.added");
    if (first === undefined || person === null) {
      continue;
    }
    const roles: DraftSummary[] = [];
    for (const draft of rest.slice(0, BATCH_MAX - 1)) {
      if (invitee(draft, "role.granted") !== person) {
        break;
      }
      roles.push(draft);
    }
    if (roles.length > 0) {
      out.push([first, ...roles]);
    }
  }
  return out;
}

// The Sign page's groups (P15.3): drafts kept by the person's hosted account at
// another origin, signed there on any device (`account`, decision bc23c925),
// drafts this page's origin cannot sign, as it is none of their team's
// (`elsewhere`), invitations one prompt approves (`invitation`), those that take a
// passkey prompt each (`alone`: other access events and log creations), and the
// rest, by team, which one prompt may sign together (`together`). Each keeps the
// order the node lists.
export interface Groups {
  together: [string, DraftSummary[]][];
  invitation: DraftSummary[][];
  alone: DraftSummary[];
  account: DraftSummary[];
  elsewhere: DraftSummary[];
}

export function groups(drafts: readonly DraftSummary[], here: string): Groups {
  const together = new Map<string, DraftSummary[]>();
  const invitation = invitations(drafts, here);
  const invited = new Set(invitation.flat().map((d) => d.id));
  const out: Groups = { together: [], invitation, alone: [], account: [], elsewhere: [] };
  for (const draft of drafts) {
    if (draft.kept_by !== undefined && draft.kept_by !== here) {
      out.account.push(draft);
    } else if (draft.origins !== undefined && !draft.origins.includes(here)) {
      out.elsewhere.push(draft);
    } else if (invited.has(draft.id)) {
      continue;
    } else if (isCreation(draft.type) || batchExcluded(draft.type, draft.data)) {
      out.alone.push(draft);
    } else {
      together.set(draft.team, [...(together.get(draft.team) ?? []), draft]);
    }
  }
  out.together = [...together.entries()];
  return out;
}
