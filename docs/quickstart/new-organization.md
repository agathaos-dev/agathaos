# Quickstart: start a new organization from zero

This guide takes an admin from an empty machine to the first signed decision of
a new organization: its organization log, a first project with its own log, the
code repository linked to it, the hooks, a first task and a first decision.
Then it invites the first developer. The model (organization, projects,
people) is spec 08 ([`docs/specs/08-organizations-and-projects.md`](../specs/08-organizations-and-projects.md));
the commands are those of decision record 0147.

## Conventions

Replace each placeholder everywhere. The right column is an example, the
organization Acme:

| Placeholder | What | Example |
| --- | --- | --- |
| `<Org>` | the organization's name | `Acme` |
| `<org>` | its id, `org_` and a lowercase slug | `org_acme` |
| `<Project>` | the first project's name | `Acme app` |
| `<project>` | its id, `tm_` and a lowercase slug | `tm_acme_app` |
| `<owner>` | the GitHub owner of the repositories | `acme-co` |
| `<repo>` | the code repository of the project | `app` |
| `<person>` | your person id, `p_<name>` | `p_example` |
| `<node>` | this machine's node, `n_<name>_<machine>` | `n_luis_mac` |
| `<developer>` | the first developer's person id | `p_ana` |

A person belongs to one organization: the same human in two organizations is
two persons, with their own passkeys and node keys (spec 08, "Model"). If you
are already in another organization on this machine, read "One node, two
organizations" in [second-developer.md](second-developer.md) first.

## 1. Prerequisites

- macOS or Linux, with `git`, and [`gh`](https://cli.github.com/) logged in
  (`gh auth status`) with the right to create repositories under `<owner>`.
- Agatha installed in a runtime clone, with a bare `agatha` in your shell
  pointing at it: [docs/install.md](../install.md).
- A passkey-capable authenticator (Touch ID, Windows Hello, a FIDO2 key).
- A clone of the code repository at `~/src/<repo>`, with `origin` on GitHub.

## 2. Your node

On a machine with no node yet (skip this if `agatha --version` works and
`~/.agatha/config.toml` exists):

```bash
agatha init --node <node>
```

Start the daemon in its own terminal tab and leave it running: the passkey and
signing pages are served by it, at `http://localhost:7340`.

```bash
agatha serve
```

## 3. The log repositories on GitHub

The organization has a small log of its own (people, keys, organization
roles, its projects), and each project has its log (spec 08, "Log layout").
Both repositories start empty: no README, no `main` branch.

```bash
gh repo create <owner>/agatha-org-log --private --description "Agatha organization log"
```

```bash
gh repo create <owner>/<repo>-log --private --description "Agatha log of <Project>"
```

Each of these prints nothing while the repository is empty:

```bash
git ls-remote git@github.com:<owner>/agatha-org-log.git
```

```bash
git ls-remote git@github.com:<owner>/<repo>-log.git
```

## 4. The organization

```bash
agatha org create --name <Org> --org <org> --person <person> --log-remote git@github.com:<owner>/agatha-org-log.git
```

It drafts `organization.created` and prints the URL of the Register page. There
you create your passkey, then sign `organization.created` and the
`key.registered` of this node's key that follows it. Your node creates a node
key for this organization only (`keys/<org>/`), so no other organization ever
sees it. You are the organization's admin.

The passkeys of an organization work at the origins its log lists:
`http://localhost:7340` by default. If the organization will also have a
hosted server, name both origins now with `--origin http://localhost:7340
--origin https://app.<domain>`; its projects start with the same list. To add
one later, `agatha team origin --add https://app.<domain> --project <org>`.

Register this node's encryption key in the organization too. Nothing drafts it
for you, and without it your node can neither write nor read the encrypted
briefs, rationale and session summaries of the projects:

```bash
agatha key register --encryption --project <org>
```

Sign it on the printed `/sign` page. Each project you create next replicates
both of your node's keys from the organization log. Push the organization log:

```bash
agatha sync --project <org>
```

## 5. The first project

```bash
agatha project create --name "<Project>" --project <project> --repo github.com/<owner>/<repo> --log-remote git@github.com:<owner>/<repo>-log.git
```

It drafts `project.created` in the organization log and the project's own log,
whose first key is your passkey of the organization. Sign on the printed
`/sign` page: `project.created` and `team.created`, then your `decider` and
`dev` roles and the replicas of your node and encryption keys in the project. `--repo` is repeatable for a project
with several repositories. Push both logs:

```bash
agatha sync --project <org>
```

```bash
agatha sync --project <project>
```

## 6. Link the code repository

```bash
agatha repo link --path ~/src/<repo> --project <project>
```

It writes `.agatha/repo.toml` (the organization and the project) and registers
the checkout with your node for ingestion. Commit that file: every developer's
node, hook and agent then selects `<project>` in this repository without a
flag. Link every repository of the project the same way.

A repository with history gets a baseline: its PRs and CI runs since a date,
its dependency summary and the rules the code already follows, to propose as
decisions. [pilot-baseline.md](pilot-baseline.md) walks through it:

```bash
agatha baseline --repo ~/src/<repo> --since 2026-10-01 --out ~/agatha-baseline --project <project>
```

## 7. Install the hooks

```bash
agatha hooks install --tool claude-code --path ~/src/<repo>
```

It merges Agatha's hooks into `.claude/settings.local.json` (not committed) and
registers the `agatha` MCP server in Claude Code's local scope for this clone;
without `claude` on your `PATH` it prints the `claude mcp add` command to run.

```bash
agatha hooks install --tool git --path ~/src/<repo>
```

It installs the `prepare-commit-msg` hook that adds `Agatha-Session` to your
commits.

## 8. The first task

An initiative groups tasks; a task carries its brief, the scope and acceptance
criteria an agent works from. Write the brief in `brief.md`, then:

```bash
agatha initiative create --title "<first initiative>" --repo github.com/<owner>/<repo> --project <project>
```

Sign it on the printed `/sign` page. Then, with the id (or a prefix) of the
initiative, which `agatha open board` shows:

```bash
agatha task create --initiative <initiative> --title "<first task>" --brief-file brief.md --project <project>
```

Sign it. The web app does the same: `agatha open start` opens **Get started**,
which shows each step of this guide as done or still to do.

## 9. The first decision

Open a Claude Code session in `~/src/<repo>`. The SessionStart hook offers the
task; ask the agent to call `agatha_start_session` on it. When the work needs a
choice, the agent proposes it with `agatha_propose_decision`: alternatives, a
recommendation and its reasons. Agents never decide (CLAUDE.md, invariant 5):
the proposal arrives in your inbox.

```bash
agatha inbox
```

Sign the alternative you choose in the inbox, or from the terminal, where
`--choice` is the alternative's index, counted from 0:

```bash
agatha decision sign <decision> --choice 0 --project <project>
```

Check both logs and the project's state:

```bash
agatha verify --project <org>
```

```bash
agatha verify --project <project>
```

```bash
agatha state --project <project>
```

## 10. Invite a developer

- **On a hosted server** (the organization's server, set up as in
  [`docs/self-hosting/render.md`](../self-hosting/render.md)): in **Settings**,
  **Invitations**, **Invite a person**, with `<developer>`, their name and role;
  copy the link and send it. They need only a browser (decisions 0161 and 0179).
- **With a node of their own**, to work on the code: they follow
  [second-developer.md](second-developer.md) and you follow
  [admin-add-a-developer.md](admin-add-a-developer.md), both with this
  organization's values.

A person who works in several projects of the organization is added once, to
the organization log, and replicated into the projects (spec 08,
"Replication"): add them with `--project <org>`, then

```bash
agatha org replicate --person <developer> --project <project>
```

drafts the replicas, which you sign in one batch.
