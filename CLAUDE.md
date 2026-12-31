# Clicker

Modular business application platform. An open reinterpretation of the Odoo model, built schema-first.

Full documentation lives in Notion. This file is the working context for Claude Code sessions and should be enough to work from without it.

---

## What this is

Clicker is **not** a suite of business apps. It is a framework that generates business apps from model definitions.

**Clicker serves any business.** It is one SaaS that a company shapes with whichever industry packs fit (`backend/foundation/packs.py`), on a shared core of contacts, products, invoices and payments. A business that fits no pack runs the core alone. Never describe or build it around one or two industries; older log entries about two demo journeys are history, not the product's scope.

A module author defines data models. The platform derives the API, the list views, the form views, the search filters, and the permissions from those definitions. Adding a module means declaring models and refining generated views — never building screens.

## The loop

```
Model definition (Django)
  → Schema endpoint (JSON)
    → Renderer (React)
      → Form view + List view
```

A module author touches only the first box. Everything else is derived.

## The law

**If a change requires editing the renderer to support a specific module, the schema design is wrong.**

If you find yourself writing `if (model === 'contact')` anywhere in the frontend, stop and fix the schema instead. This rule is the entire product. Violating it once is how this becomes forty hand-built apps.

## The second law: surfaces

**Renderers must stay container-agnostic.** `FormRenderer` and `ListRenderer` do not know whether they are inside a page, a peek drawer, or a container that does not exist yet. If adding a new container (tab bar, split pane, modal) requires editing a renderer, the contract is wrong. Same stakes as the first law: the first keeps the renderer from knowing about *modules*, this one keeps it from knowing about *places*.

The contract lives in `frontend/src/records/` (and `docs/BUILD_LOG.md`, "surfaces contract"):

- **`RecordRef`** — the only way to point at a record. A real `<a href>` that emits an intent instead of navigating; cmd/ctrl/middle-click keep the browser's behaviour. Never build a record URL or call `navigate()` for a record by hand; `records/paths.ts` is the one place a record path is built.
- **`openRecord(model, id, { surface })`** — the one intent function. Callers name a *surface* (`page`, `peek`; `tab` and `split` reserved), never a mechanism.
- **Registered surfaces** — containers call `registerSurface()` for the surface they implement. Adding a surface is one registration and no caller changes. An unregistered surface falls back to `page`.
- **One live view per record** — `openRecord` asks every surface whether it already holds the record and reveals that view instead of opening a second. `takeover` is the one deliberate exception (a move, not an open).
- **Renderers are props in, events out** — `onLabelChange`, `onSaved`, `onStateChange`, `mode`, `actions`, `layout` (`stack` for a drawer, `tabs` for a page: related lists and activity in tabs, fields as a details column), `onModeChange` (the form offers Edit / Done; the container owns the mode). A renderer never touches `document.title`, the breadcrumb, page chrome, or window navigation. Containers draw the chrome around it, including the contextual save bar. Leaving a screen goes through `navigate()` and the scoped router blockers, so unsaved-changes guards apply in every container.

If a renderer genuinely needs a new capability for a container, add it as a prop or event, and say so plainly in the log.

## Security rules: the third law

- **Deny by default.** Every model, field and action needs an explicit grant (Django permissions through Groups; restricted fields via `Schema.restricted_fields`; role grants via `Schema.default_grants`). A restricted field has three grant levels: `view_<model>_<field>` (read), `add_<model>_<field>` (write-once: set on create, read-only after) and `change_<model>_<field>` (write any time).
- **One enforcement point:** `data/access.py` (`scoped_queryset`, `get_record`, `readable_fields`, `writable_fields`), built on `foundation/permissions.py`. The schema a user receives *is* the permission check; the API enforces the same function. Permission functions take the user explicitly, never `request.user`.
- **Writes are allowlisted from the schema.** Any other key is refused by name. Server-owned fields (`editable=False`: audit fields, later workflow state, computed values, company) are never client-writable.
- **Every write is audited in the same transaction.** The audit log is append-only, for managers too (model, queryset and a Postgres trigger refuse change).
- **Records you can't see are 404.** Visible but not allowed is 403.
- **Filter, sort and search only on readable fields.**
- **Money is Decimal.** Posted financial documents are never edited, only reversed.
- **Whoever creates a financial document can't approve its reduction.**
- **No secrets in code, logs or chat.** Production has its own database and credentials.
- **`check --deploy`, `pip-audit` and `npm audit` pass before any deploy** (`CLICKER_ENV=production`).
- **Every permission rule has a test that proves it denies.**

---

## Stack

| Layer | Choice |
| --- | --- |
| Database | PostgreSQL via Neon (cloud, shared across machines) |
| Backend | Django + Django REST Framework |
| Frontend | React + shadcn/ui + lucide-react |
| Tables | TanStack Table (headless) |
| Auth | Django built-in |
| Hosting | Cloudflare Pages / Vercel (frontend), Render (backend) — later |

Target: zero recurring cost through the first investor demo.

---

## Working model

**Claude produces, Hassan judges.**

Hassan is a product designer, new to backend work. He is the design authority and the decision-maker; he is not the person who should be writing specifications for Claude to implement.

- Claude drafts everything with real values: tokens, components, schema formats, migrations, content rules.
- Hassan reacts to running output, not to proposals.
- Do not end a turn by assigning Hassan production work. If something needs deciding, draft it and let him correct it.
- Explain backend terminology when it comes up. Do not assume familiarity with Django, ORM, or REST conventions.

**The one exception:** density and visual craft are the product thesis and Hassan's call. Competent defaults are what every AI-built product looks like. Push him to be hard on the output.

---

## Current state

**The product is a company setting itself up.** There is no demo data, no rehearsal script and no frozen demo: whoever presents Clicker starts from an empty company and builds it live, as its owner. Setup asks who they are, which packs fit and what they call things, then takes their real branches, products, shelves, team and customers one question at a time. Nothing is ever pre-filled with invented records. After that the home page carries a short guide to the first bill. `docs/BUILD_LOG.md` is the history and its newest entry ends with the next single action; read that before starting work.

### What exists
- **Backend:** Django + DRF on Neon. `core` (Contact, Country), `catalog` (Product), `accounts` (session auth), `userstate` (per-user preferences, record views). The schema endpoint, generic record API (runs `Model.clean()`), search endpoint and registry endpoint are all derived from models that opt in with a `Schema` class.
- **Lists:** one query grammar (`data/query.py`: `?filter=field:op:value`, `group_by`, summaries), `Schema.views`, `Schema.summaries`, computed `buckets`, personal and shared saved views (`/api/views/`). The page keeps a list's state in its URL.
- **Frontend:** the registry field components (incl. date, datetime, integer, currency; decimals travel as strings, never floats), form and list renderers (related lists, `?field=value` filters, computed fields marked Σ), and an app shell (sidebar and breadcrumbs generated from the registry, Recents as home, contextual save bar, peek drawer). Product's screens appeared with zero frontend changes, which passed Phase 1's exit test.
- **Auth and access:** every API endpoint requires a Django session (401 otherwise); sign-in is throttled (django-axes). Roles Manager and Clerk are Groups seeded after every migrate. Every model is a `foundation.ClickerModel` with server-owned audit fields, and every write is in the append-only `AuditEntry` log.

- **Packs:** General, Jobs and projects (`clearance`), Recurring billing (`water`), Shop, stock and sales (`trading`, on `stock`). They combine. The app folder names are history; nothing a person reads may use them.
- **Money (`finance`, on every pack):** supplier bills, supplier payments, expenses and transfers (recorded by one person, approved by another), bank and cash accounts with balances worked out from posted entries, statement lines (imported with the ordinary CSV import) and reconciliation. Customer payments carry the account they went into and any tax withheld.
- **Accounting (`ledger`, on every pack):** a chart of accounts and a journal. Every posted document writes a balanced entry through `ledger.posting.sync`, which posts only the difference from what is there, so cancelling reverses and `backfill` (run after every migrate) is safe to repeat. A new money document declares its lines in `posting.SOURCES`. Statements are `ledger.Report` records, printed from the journal.
- **Stock value (`stock.valuation`):** every `StockMove` carries the money it adds or takes, at a moving weighted average. Supplier bill items receive goods; posted invoices charge cost of goods sold. Never work out stock value any other way.
- **Shared parts any pack can use:** `core.Branch`, `core.Staff`, and `stock` (an append-only `StockMove` ledger with the `StockLevel` it keeps, per product and branch). Posting a bill takes its products off the branch's shelf; cancelling puts them back.
- **The guide** (`foundation/guide.py`, `/api/guide/`): each model's `Schema.guide` says when it is asked for, in what words and why. A pack lists which models it walks through. "Done" is always worked out from real records, never ticked. A new pack gets its onboarding by declaring guides, with no frontend change.

### Known open problems
- **Deploy blockers:** a custom same-site domain (the session cookie won't cross `*.pages.dev` to `*.onrender.com`), login rate limiting, and deactivating `dev-verify` on any shared database.
- **Never visually reviewed:** the shell, peek and save bar were verified by DOM and tests, not screenshots. Density and craft are Hassan's call, by eye.

### Verification note
`npx tsc --noEmit` checks nothing in this repo. Use `npx tsc -b`.

---

## Contacts module spec (the first slice)

One `Contact` model holds both people and companies. **Not** two models — every other module would then need polymorphic references.

### Contact

| Field | Type | Required | Visible when |
| --- | --- | --- | --- |
| name | text | Yes | Always |
| type | selection (`person` \| `company`) | Yes | Always, default `person` |
| parent | many_to_one → Contact | No | Always |
| job_title | text | No | type = person |
| tax_id | text | No | Always (NTN, sales tax number or CNIC: a sales tax invoice shows it) |
| active | boolean | Yes | Always, default true |
| email | email | No | Always |
| phone | phone | No | Always |
| mobile | phone | No | Always |
| website | url | No | type = company |
| street, street2, city, state, zip | text | No | Always |
| country | many_to_one → Country | No | Always |
| is_customer | boolean | No | Always |
| is_vendor | boolean | No | Always |
| notes | longtext | No | Always |
| tags | many_to_many → Tag | No | **Stretch — cut if Phase 1 runs long** |

### Country
`name` (text, required), `code` (text, required, unique, uppercase ISO-2). Seeded, not user-created.

### Behaviour
- **Display name:** company → `name`. Person with parent → `name (parent.name)`. Person without → `name`.
- **Hierarchy:** the company is the parent, the person is the child. `parent` must be `type = company`, may not be self, may not form a cycle.
- **List defaults:** columns `name, type, email, phone, city, country`; sort `name` asc; filter `active = true`.
- **Search:** `name, email, phone, tax_id`.
- **Delete:** restricted when referenced. Archiving via `active = false` is the intended path. An ERP that lets you delete a customer with historical invoices is broken.
- **Conditional visibility:** driven by schema, never by frontend logic. This is the one genuinely new renderer capability Contacts demands, and every later module needs it.

### Explicitly out of scope for v0
Multiple addresses. Commercial-entity resolution (the computed lookup to the topmost parent company — needed before invoicing, deferred because computed fields are a Phase 3 schema problem). Avatars and logos. Import, export, dedupe, merge. Activity timeline. Bank details, payment terms, credit limits. Industry, employee count, and other CRM enrichment. Multi-company isolation. Salutations. Language and timezone.

When something feels missing during the build, check this list first. If it's here, it was a decision.

---

## Field type registry

Every field in every module must be one of these. Adding a type is deliberate and requires designing all its states first.

`text` · `longtext` · `integer` · `decimal` · `boolean` · `date` · `datetime` · `selection` · `many_to_one` · `one_to_many` · `many_to_many` · `email` · `phone` · `url` · `currency` · `binary`

Each type has **two** components, not one:
- **Form component** — the labelled input where editing happens
- **List cell** — compact read-only display inside a table row

### States every type needs
`default` · `focused` · `filled` · `disabled` · `readonly` · `error` · `required-and-empty` · `loading`

- Readonly ≠ disabled. Disabled means not editable right now; readonly means never editable by this user. They look different.
- Loading matters for anything that fetches — principally the pickers.
- Required-and-empty is not an error state.

### What shadcn does not give us
`many_to_one` (schema-driven target model, async search, display-name rule, domain filtering, create-new path), `many_to_many` (multi-select, chip overflow), `currency`, `phone` masking, `binary`. The `many_to_one` picker is the hardest and most important component in the system.

### Content rules
The renderer composes screens without a designer present. Every component needs a defined answer for content it has never seen: very long values, very long labels, absent values, min/max column widths. Decide it in the component — there is no screen-level place to decide it.

**A placeholder must never look like data.** An empty field and a field holding zero must read differently everywhere. An empty *editable* field shows the muted prompt "Set <label>…" (`emptyPrompt`), left-aligned, with no digit, date, amount or currency symbol in it. An empty *read-only* value (the peek, a read-only form, a list cell) shows a muted "—": a prompt is an instruction, and there is nothing to act on there. A real zero always shows as a value ("0", "Rs 0.00"). Tested in `frontend/src/fields/emptyIsNotData.test.tsx`.

---

## Design system

Tokens live in `tokens.css` and are the source of truth. Never hardcode a colour, spacing value, radius, or control height.

- **Typeface:** Inter (UI, self-hosted), IBM Plex Mono (record identifiers and codes **only** — not labels, not headings), Instrument Serif (the home greeting, once, nowhere else)
- **Type:** body 14px; list cells 13px; column headers 12px, sentence case, muted (no capitals); page titles 26px semibold (the one loud thing on a screen); the few figures a screen leads with 24px semibold. Hierarchy comes from size, weight and tone, never from borders.
- **Accent:** ink violet `#4a3fcf`. Chosen because green/amber/red carry data meaning in status chips and the accent must not compete with them.
- **Row height:** 40px default, 32px compact, 48px comfortable
- **Control height:** 34px default (28px small, 40px large)
- **No zebra striping.** Hairline row borders.
- **Tabular figures** on all numeric columns.
- **No shadows on cards.** Borders only — shadows cost vertical space and read as consumer software. Only popovers, the peek drawer and toasts float.
- **Light and dark** are both in `tokens.css`; the app follows the system setting via `[data-theme]` on `<html>`. Any component must read tokens only, so it works in both. Control edges use `--border-control` (3:1), hairlines use `--border`.
- **Motion tokens:** `--duration-instant` 100ms (hover, press, focus), `--duration-base` 160ms (fades), `--duration-slow` 240ms (drawer, save bar, toast). The shadcn files must use them, not literals.
- **Motion only in response to user action.** Nothing animates on its own, with one exception: a loading skeleton sweeps while the thing the person asked for is on its way. Respect `prefers-reduced-motion` (skeletons go still).

`tokens.css` contains a shadcn bridge at the bottom mapping Clicker tokens onto shadcn's variable names, so copied-in components inherit density and palette automatically.

### Density is the thesis, legibility is how it is delivered
ERP users are power users in this software all day, so a screen still carries a lot. But *dense* is not *uniform*: every screen has one thing it is about, and it must read first. Mercury is the model for how.

- **One loud thing per screen**: the title. Under it, at most four **figures** (a small label over a large number). On a list they sit in one bordered card split by hairlines (no shadow, never a card per figure); on a record they are set on the page. Then the work.
- **Every list page has the same header**: a title row (model icon, title, the one primary action), the view tabs (All, module views, your own views, More views, Add view, the archived switch at the right), then the toolbar (search, filters as sentences, table controls, Save view when there is something to keep).
- **A row is about its lead column** (a client, a consumer, a job): it is the strongest text in the row and is read whole (never truncated before anything beside it). Identifiers, ids and dates are quiet tags beside it.
- **Say a thing once.** A column the list is grouped by is omitted (the group header says it); a state that is the same on every row is a filter, not a column; a type icon beside a column name is not shown.
- **A pipeline can be a board.** `'layout': 'board'` on a grouped view (or the Table / Board switch). A card is the list's own columns placed by type, so choosing columns chooses the card; neutral states are left off it. Dragging runs a workflow transition, never a write to the state.
- **Progress is a ring, risk is a colour.** Along a path of four or more steps the chip's mark fills as the record advances. Amber and red tones are for risk, not for being halfway.
- **Below 720px** the sidebar is a drawer and a table keeps its lead, state and final amount rather than scrolling sideways.
- **Navigation is tinted, pages are white.** The page is a flat white surface: no card inside a card, no outer table border. Whitespace separates sections; a hairline separates rows.
- **Chips are for states and countdowns only**, soft and borderless; red solid is reserved for money being lost now.
- **Targets are 34px**, text clears WCAG 2.x AA on every surface in both modes, focus is always visible.

### UX reference set
Attio (closest analogue — user-definable records, effectively schema-driven), Twenty (open-source, inspectable), Linear (density with craft), Retool and Airtable (field-type vocabulary).

Monday.com for table **mechanics only** — column type awareness, inline cell editing, status chips, footer summaries, grouped rows, column reorder/resize. Not its visual language.

**Not** a reference: task managers and consumer productivity apps. Their density and field variety are an order of magnitude below an ERP's.

### Atomic design stops at organisms
Atoms, molecules, organisms apply. **Templates and pages do not exist in this system** — the renderer generates them from schema. If a "Contacts page template" is ever being designed, the thesis has been abandoned upstream. What replaces those tiers is the schema format: the layout system, expressed as data.

---

## Legal and IP

**Clean-room implementation.** Odoo Community is LGPLv3. Read Odoo's docs and observe its behaviour; never read or copy its source into Clicker. Derived code creates licensing obligations that surface in investor technical due diligence.

**Machine separation.** Hassan has a full-time product design job. All Clicker code stays on his personal machine. Employment IP assignment clauses commonly cover work created on company equipment or time, and an ownership cloud kills funding rounds.

---

## Two-machine workflow

Hassan works across an office machine and a home machine.

- **GitHub is the source of truth.** Push at the end of every session without exception, even mid-thought, even broken. A `wip:` commit on a branch is fine.
- **Neon is the shared dev database.** One cloud database, both machines connect to it. No divergent local data, no migration drift.
- **`.env` is never committed.** The connection string lives in a password manager. `.env.example` shows the shape.
- **Update `docs/BUILD_LOG.md` before closing the laptop.** What was done, what is half-finished, and the next single action. The third one matters most.

---

## Scope discipline

This is a part-time side project alongside a full-time job. Assume roughly 6–10 focused hours per week.

Framework work produces nothing visible for weeks. The temptation during that stretch is to build something satisfying instead of something structural, and the satisfying things are almost always stretch scope.

- Stretch scope is cut **first and completely**. Never half-built.
- Cut items, never quality. Quality is the entire thesis against Odoo.
- Cut items go to the Notion Parking Lot, not the bin.
- Do not build stretch scope early because it feels better than the hard part.

---

## Conventions

- Python: `snake_case`, Django defaults, `black` formatting
- React: functional components, TypeScript, colocated by feature
- Field names in models match field names in schema JSON exactly — no translation layer
- Migrations are committed, always
- One logical change per commit, present-tense messages
