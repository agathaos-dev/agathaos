// What a draft does, in one plain sentence, for the Sign page (P15.3): "Gives
// p_ana the dev role in tm_acme". Built from the draft's data and the titles the
// node adds as context; display only, like present.ts. Every event type a person
// may sign (catalog `actors` holds `person`) has a sentence in en, es and pt-BR.

import type { DraftSummary } from "./api";
import { type Locale, fieldLabel } from "./i18n";
import { alternativeTitle, ruleText, shortId } from "./present";

type Params = Record<string, string | number>;

const en: Record<string, string> = {
  "team.created": "Creates the project {name} ({team}); its passkeys sign at {origins}.",
  "organization.created": "Creates the organization {name} ({team}); its passkeys sign at {origins}.",
  "team.organization_set": "Places {team} in the organization {organization}.",
  "team.origin_added": "Lets passkeys sign for {team} at {origin}.",
  "team.rp_id_added": "Lets {team} use passkeys made for {rp_id} at all its addresses.",
  "repo.linked": "Links the repository {repo} to {team}.",
  "repo.unlinked": "Unlinks the repository {repo} from {team}.",
  "person.added": "Adds {who} to {team}, without a role yet.",
  "key.registered.presence": "Registers the passkey {passkey} of {person} for {origin}: from then on it signs for {person}.",
  "key.registered.node": "Registers {key}, the computer key of {person}, in {team}: agents on that computer act for {person}.",
  "key.registered.encryption": "Registers {key}, the encryption key of {person}, in {team}: it can read the content {person} may read.",
  "key.registered": "Registers the key {key} of {person} in {team}.",
  "key.revoked": "Revokes the key {key}{of}: from then on it signs nothing.",
  "role.granted": "Gives {person} the {role} role in {scope}.",
  "role.revoked": "Takes the {role} role in {scope} away from {person}.",
  "project.created": "Creates the project {name} ({project}).",
  "project.repo_added": "Adds the repository {repo} to the project {project}.",
  "project.repo_removed": "Removes the repository {repo} from the project {project}.",
  "project.archived": "Archives the project {project}.",
  "initiative.created": "Starts the initiative {title}.",
  "initiative.updated": "Changes {fields} of the initiative {initiative}.",
  "initiative.updated.brief": "Replaces the brief of the initiative {initiative}.",
  "initiative.cancelled": "Cancels the initiative {initiative} and its open tasks.",
  "task.created": "Creates the task {title} in {initiative}.",
  "task.created.proposal": "Accepts the proposed task {title} in {initiative}.",
  "task.updated": "Changes {fields} of the task {task}.",
  "task.updated.brief": "Replaces the brief of the task {task}.",
  "task.cancelled": "Cancels the task {task}.",
  "dependency.proposed": "Proposes that {from} depends on {to}.",
  "dependency.confirmed": "Confirms that {from} depends on {to}.",
  "dependency.withdrawn": "Withdraws the dependency of {from} on {to}.",
  "dependency.confirmed.unknown": "Confirms the proposed dependency {dependency}.",
  "dependency.withdrawn.unknown": "Withdraws the dependency {dependency}.",
  "dependency.confirmed.list": "Confirms {count} proposed dependencies: each task waits for the task it depends on.",
  "proposal.dismissed.list": "Dismisses {count} proposals: they leave the inbox.",
  "queue.confirmed": "Confirms the order of {count} tasks in the queue of {person}.",
  "proposal.dismissed": "Dismisses the proposal {proposal}.",
  "session.started": "Starts a work session on the task {task}.",
  "session.ended": "Ends the work session {session}.",
  "evidence.recorded": "Records {kind} evidence: {result}.",
  "decision.proposed": "Proposes the decision {subject} for the deciders to sign.",
  "decision.signed": "Signs the decision {subject} with {choice}: it comes into force.",
  "decision.rejected": "Rejects the proposed decision {subject}.",
  "decision.superseded": "Replaces the decision {subject} with {by}.",
  "rule.defined": "Defines the rule {rule} for {scope}.",
  "rule.retired": "Retires the rule {rule} for good.",
  "gate.configured": "Sets the {point} gate to check {count} rules.",
  "gate.configured.strict": "Sets the {point} gate to check {count} rules, strictly.",
  "trace_level.changed": "Sets the trace level of {scope} to {level}.",
  "content.suppressed": "Deletes the content of the key scope {key_scope} on every node: nobody can read it again.",
  "signal.raised": "Raises a signal of severity {severity}: {reason}.",
  "signal.handled": "Closes the signal {signal}: {action}.",
  replica: "{sentence} A copy for {team} of a change made in the organization.",
  "the.team": "the whole project {team}",
  "your.queue": "your queue",
};

const es: Record<string, string> = {
  "team.created": "Crea el proyecto {name} ({team}); sus passkeys firman en {origins}.",
  "organization.created": "Crea la organización {name} ({team}); sus passkeys firman en {origins}.",
  "team.organization_set": "Pone {team} en la organización {organization}.",
  "team.origin_added": "Permite firmar por {team} con passkeys en {origin}.",
  "team.rp_id_added": "Permite que {team} use passkeys creadas para {rp_id} en todas sus direcciones.",
  "repo.linked": "Vincula el repositorio {repo} a {team}.",
  "repo.unlinked": "Desvincula el repositorio {repo} de {team}.",
  "person.added": "Agrega a {who} a {team}, todavía sin rol.",
  "key.registered.presence": "Registra la passkey {passkey} de {person} para {origin}: desde entonces firma por {person}.",
  "key.registered.node": "Registra {key}, la clave de computador de {person}, en {team}: los agentes de ese computador actúan por {person}.",
  "key.registered.encryption": "Registra {key}, la clave de cifrado de {person}, en {team}: puede leer el contenido que {person} puede leer.",
  "key.registered": "Registra la clave {key} de {person} en {team}.",
  "key.revoked": "Revoca la clave {key}{of}: desde entonces no firma nada.",
  "role.granted": "Da a {person} el rol {role} en {scope}.",
  "role.revoked": "Quita a {person} el rol {role} en {scope}.",
  "project.created": "Crea el proyecto {name} ({project}).",
  "project.repo_added": "Agrega el repositorio {repo} al proyecto {project}.",
  "project.repo_removed": "Quita el repositorio {repo} del proyecto {project}.",
  "project.archived": "Archiva el proyecto {project}.",
  "initiative.created": "Inicia la iniciativa {title}.",
  "initiative.updated": "Cambia {fields} de la iniciativa {initiative}.",
  "initiative.updated.brief": "Reemplaza el brief de la iniciativa {initiative}.",
  "initiative.cancelled": "Cancela la iniciativa {initiative} y sus tareas abiertas.",
  "task.created": "Crea la tarea {title} en {initiative}.",
  "task.created.proposal": "Acepta la tarea propuesta {title} en {initiative}.",
  "task.updated": "Cambia {fields} de la tarea {task}.",
  "task.updated.brief": "Reemplaza el brief de la tarea {task}.",
  "task.cancelled": "Cancela la tarea {task}.",
  "dependency.proposed": "Propone que {from} depende de {to}.",
  "dependency.confirmed": "Confirma que {from} depende de {to}.",
  "dependency.withdrawn": "Retira la dependencia de {from} respecto de {to}.",
  "dependency.confirmed.unknown": "Confirma la dependencia propuesta {dependency}.",
  "dependency.withdrawn.unknown": "Retira la dependencia {dependency}.",
  "dependency.confirmed.list": "Confirma {count} dependencias propuestas: cada tarea espera a la tarea de la que depende.",
  "proposal.dismissed.list": "Descarta {count} propuestas: salen de la bandeja.",
  "queue.confirmed": "Confirma el orden de {count} tareas en la cola de {person}.",
  "proposal.dismissed": "Descarta la propuesta {proposal}.",
  "session.started": "Inicia una sesión de trabajo en la tarea {task}.",
  "session.ended": "Termina la sesión de trabajo {session}.",
  "evidence.recorded": "Registra evidencia de tipo {kind}: {result}.",
  "decision.proposed": "Propone la decisión {subject} para que la firmen quienes deciden.",
  "decision.signed": "Firma la decisión {subject} con {choice}: entra en vigor.",
  "decision.rejected": "Rechaza la decisión propuesta {subject}.",
  "decision.superseded": "Reemplaza la decisión {subject} por {by}.",
  "rule.defined": "Define la regla {rule} para {scope}.",
  "rule.retired": "Retira la regla {rule} para siempre.",
  "gate.configured": "Hace que el control {point} revise {count} reglas.",
  "gate.configured.strict": "Hace que el control {point} revise {count} reglas, en modo estricto.",
  "trace_level.changed": "Fija el nivel de traza de {scope} en {level}.",
  "content.suppressed": "Borra el contenido del ámbito de clave {key_scope} en todos los nodos: nadie podrá volver a leerlo.",
  "signal.raised": "Levanta una señal de severidad {severity}: {reason}.",
  "signal.handled": "Cierra la señal {signal}: {action}.",
  replica: "{sentence} Es una copia para {team} de un cambio hecho en la organización.",
  "the.team": "todo el proyecto {team}",
  "your.queue": "tu cola",
};

const ptBR: Record<string, string> = {
  "team.created": "Cria o projeto {name} ({team}); suas passkeys assinam em {origins}.",
  "organization.created": "Cria a organização {name} ({team}); suas passkeys assinam em {origins}.",
  "team.organization_set": "Coloca {team} na organização {organization}.",
  "team.origin_added": "Permite assinar por {team} com passkeys em {origin}.",
  "team.rp_id_added": "Permite que {team} use passkeys criadas para {rp_id} em todos os seus endereços.",
  "repo.linked": "Vincula o repositório {repo} a {team}.",
  "repo.unlinked": "Desvincula o repositório {repo} de {team}.",
  "person.added": "Adiciona {who} a {team}, ainda sem função.",
  "key.registered.presence": "Registra a passkey {passkey} de {person} para {origin}: a partir daí ela assina por {person}.",
  "key.registered.node": "Registra {key}, a chave do computador de {person}, em {team}: os agentes desse computador agem por {person}.",
  "key.registered.encryption": "Registra {key}, a chave de criptografia de {person}, em {team}: ela lê o conteúdo que {person} pode ler.",
  "key.registered": "Registra a chave {key} de {person} em {team}.",
  "key.revoked": "Revoga a chave {key}{of}: a partir daí ela não assina nada.",
  "role.granted": "Dá a {person} a função {role} em {scope}.",
  "role.revoked": "Tira de {person} a função {role} em {scope}.",
  "project.created": "Cria o projeto {name} ({project}).",
  "project.repo_added": "Adiciona o repositório {repo} ao projeto {project}.",
  "project.repo_removed": "Remove o repositório {repo} do projeto {project}.",
  "project.archived": "Arquiva o projeto {project}.",
  "initiative.created": "Inicia a iniciativa {title}.",
  "initiative.updated": "Altera {fields} da iniciativa {initiative}.",
  "initiative.updated.brief": "Substitui o brief da iniciativa {initiative}.",
  "initiative.cancelled": "Cancela a iniciativa {initiative} e suas tarefas abertas.",
  "task.created": "Cria a tarefa {title} em {initiative}.",
  "task.created.proposal": "Aceita a tarefa proposta {title} em {initiative}.",
  "task.updated": "Altera {fields} da tarefa {task}.",
  "task.updated.brief": "Substitui o brief da tarefa {task}.",
  "task.cancelled": "Cancela a tarefa {task}.",
  "dependency.proposed": "Propõe que {from} depende de {to}.",
  "dependency.confirmed": "Confirma que {from} depende de {to}.",
  "dependency.withdrawn": "Retira a dependência de {from} em relação a {to}.",
  "dependency.confirmed.unknown": "Confirma a dependência proposta {dependency}.",
  "dependency.withdrawn.unknown": "Retira a dependência {dependency}.",
  "dependency.confirmed.list": "Confirma {count} dependências propostas: cada tarefa espera pela tarefa da qual depende.",
  "proposal.dismissed.list": "Descarta {count} propostas: elas saem da caixa de entrada.",
  "queue.confirmed": "Confirma a ordem de {count} tarefas na fila de {person}.",
  "proposal.dismissed": "Descarta a proposta {proposal}.",
  "session.started": "Inicia uma sessão de trabalho na tarefa {task}.",
  "session.ended": "Encerra a sessão de trabalho {session}.",
  "evidence.recorded": "Registra evidência do tipo {kind}: {result}.",
  "decision.proposed": "Propõe a decisão {subject} para quem decide assinar.",
  "decision.signed": "Assina a decisão {subject} com {choice}: ela entra em vigor.",
  "decision.rejected": "Rejeita a decisão proposta {subject}.",
  "decision.superseded": "Substitui a decisão {subject} por {by}.",
  "rule.defined": "Define a regra {rule} para {scope}.",
  "rule.retired": "Retira a regra {rule} de vez.",
  "gate.configured": "Faz o controle {point} verificar {count} regras.",
  "gate.configured.strict": "Faz o controle {point} verificar {count} regras, em modo estrito.",
  "trace_level.changed": "Define o nível de rastreamento de {scope} como {level}.",
  "content.suppressed": "Apaga o conteúdo do escopo de chave {key_scope} em todos os nós: ninguém poderá lê-lo de novo.",
  "signal.raised": "Levanta um sinal de severidade {severity}: {reason}.",
  "signal.handled": "Fecha o sinal {signal}: {action}.",
  replica: "{sentence} É uma cópia para {team} de uma mudança feita na organização.",
  "the.team": "todo o projeto {team}",
  "your.queue": "sua fila",
};

export const SENTENCES: Record<Locale, Record<string, string>> = { en, es, "pt-BR": ptBR };

function fill(template: string, params: Params): string {
  return template.replace(/\{(\w+)\}/g, (match, name: string) => (name in params ? String(params[name]) : match));
}

function str(value: unknown): string {
  return typeof value === "string" ? value : value === undefined || value === null ? "" : JSON.stringify(value);
}

function quoted(text: string): string {
  return `«${text}»`;
}

// A named entity: «title» (short id) when the node gave its title, else its short id.
function named(id: unknown, title: unknown): string {
  const short = shortId(str(id));
  return typeof title === "string" && title !== "" ? `${quoted(title)} (${short})` : short;
}

function map(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

// The key of the sentence for a draft and its parameters.
function sentence(locale: Locale, draft: DraftSummary, origin: string | undefined): [string, Params] {
  const { type, team } = draft;
  const d = draft.data;
  const c = draft.context;
  const table = SENTENCES[locale];
  const scope = (value: unknown): string =>
    value === "team" || value === undefined
      ? fill(table["the.team"] ?? "", { team })
      : value === "organization"
        ? team
        : named(value, c.initiative_title);
  const task = (value: unknown, title: unknown = c.task_title) => named(value, title);
  const fields = (changes: unknown) =>
    Object.keys(map(changes))
      .map((f) => fieldLabel(locale, f))
      .join(", ");
  switch (type) {
    case "team.created":
    case "organization.created":
      return [type, { name: str(d.name), team, origins: (Array.isArray(d.webauthn_origins) ? d.webauthn_origins : []).join(", ") }];
    case "team.organization_set":
      return [type, { team, organization: str(d.organization) }];
    case "team.origin_added":
      return [type, { team, origin: str(d.origin) }];
    case "team.rp_id_added":
      return [type, { team, rp_id: str(d.rp_id) }];
    case "repo.linked":
    case "repo.unlinked":
    case "project.repo_added":
    case "project.repo_removed":
      return [type, { team, repo: str(d.repo), project: str(d.project) }];
    case "person.added": {
      const person = str(d.person);
      return [type, { team, who: typeof d.name === "string" && d.name !== "" ? `${d.name} (${person})` : person }];
    }
    case "key.registered": {
      const kind = str(d.key_class);
      const known = ["presence", "node", "encryption"].includes(kind);
      const key = str(d.key);
      const passkey = typeof c.passkey_name === "string" ? `${quoted(c.passkey_name)} (${key})` : key;
      return [known ? `${type}.${kind}` : type, { key, passkey, person: str(d.person), team, origin: origin ?? team }];
    }
    case "key.revoked": {
      const person = str(c.key_person);
      return [type, { key: str(d.key), of: person === "" ? "" : ` (${person})` }];
    }
    case "role.granted":
    case "role.revoked":
      return [type, { person: str(d.person), role: str(d.role), scope: scope(d.scope) }];
    case "project.created":
      return [type, { name: str(d.name), project: str(d.project) }];
    case "project.archived":
      return [type, { project: str(d.project) }];
    case "initiative.created":
      return [type, { title: quoted(str(d.title)) }];
    case "initiative.updated":
    case "initiative.cancelled": {
      const initiative = named(d.initiative, c.initiative_title);
      const changed = fields(d.changes);
      return [type === "initiative.updated" && changed === "" ? `${type}.brief` : type, { initiative, fields: changed }];
    }
    case "task.created":
      return [
        "proposal" in d ? `${type}.proposal` : type,
        { title: quoted(str(d.title)), initiative: named(d.initiative, c.initiative_title) },
      ];
    case "task.updated": {
      const changed = fields(d.changes);
      return [changed === "" ? `${type}.brief` : type, { task: task(d.task), fields: changed }];
    }
    case "task.cancelled":
    case "session.started":
      return [type, { task: task(d.task) }];
    case "dependency.proposed":
      return [type, { from: task(d.from, null), to: task(d.to, null) }];
    case "dependency.confirmed":
    case "dependency.withdrawn": {
      if (Array.isArray(d.proposals)) {
        return [`${type}.list`, { count: d.proposals.length }]; // decision e0e7a851
      }
      const dep = map(c.dependency);
      if (dep.from === undefined || dep.to === undefined) {
        return [`${type}.unknown`, { dependency: shortId(str(d.proposal ?? d.dependency)) }];
      }
      return [type, { from: task(dep.from, dep.from_title), to: task(dep.to, dep.to_title) }];
    }
    case "queue.confirmed": {
      const person = str(c.queue_person);
      return [type, { count: Array.isArray(d.tasks) ? d.tasks.length : 0, person: person === "" ? (table["your.queue"] ?? "") : person }];
    }
    case "proposal.dismissed":
      if (Array.isArray(d.proposals)) {
        return [`${type}.list`, { count: d.proposals.length }];
      }
      return [type, { proposal: named(d.proposal, c.proposal_title ?? c.subject) }];
    case "session.ended":
      return [type, { session: shortId(str(d.session)) }];
    case "evidence.recorded":
      return [type, { kind: str(d.kind), result: str(d.result) }];
    case "decision.proposed":
      return [type, { subject: quoted(str(d.subject)) }];
    case "decision.signed":
    case "decision.rejected":
    case "decision.superseded": {
      const subject = named(d.proposal ?? d.original, c.subject);
      const choice = alternativeTitle(d.choice, c.alternatives);
      return [type, { subject, choice: choice === null ? str(d.choice) : quoted(choice), by: named(d.by, c.by_subject) }];
    }
    case "rule.defined":
      return [type, { rule: ruleText(map(d.rule)), scope: scope(d.scope) }];
    case "rule.retired": {
      const retired = map(c.rule);
      const name = typeof retired.subject === "string" ? quoted(retired.subject) : shortId(str(d.rule));
      return [type, { rule: name }];
    }
    case "gate.configured":
      return [d.strict === true ? `${type}.strict` : type, { point: str(d.point), count: Array.isArray(d.rules) ? d.rules.length : 0 }];
    case "trace_level.changed":
      return [type, { scope: scope(d.scope), level: str(d.level) }];
    case "content.suppressed":
      return [type, { key_scope: str(d.key_scope) }];
    case "signal.raised":
      return [type, { severity: str(d.severity), reason: str(d.reason) }];
    case "signal.handled":
      return [type, { signal: shortId(str(d.signal)), action: str(d.action) }];
    default:
      return [type, {}];
  }
}

// One sentence saying what signing the draft does, or null for a type with no
// sentence (an agent's or a system's). `origin` is where its passkey prompt runs.
export function explain(locale: Locale, draft: DraftSummary, origin?: string): string | null {
  const [key, params] = sentence(locale, draft, origin ?? draft.origins?.[0]);
  const template = SENTENCES[locale][key];
  if (template === undefined) {
    return null;
  }
  const text = fill(template, params);
  if (typeof draft.data.replicates === "object" && draft.data.replicates !== null) {
    return fill(SENTENCES[locale].replica ?? "{sentence}", { sentence: text, team: draft.team });
  }
  return text;
}
