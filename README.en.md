# Business_Idei — finding a US business and testing demand with facts

[Русский](README.md) · **English** · [中文](README.zh-CN.md) · [हिन्दी](README.hi.md)

> **Two repositories.** The project is run in the working repository `business-idei`, public since 2026-12-10, with the full history, decision log and diaries. Its open copy without the owner's personal data is the `business-idei-open` repository under the MIT licence: the method, gates, scripts, templates, ideas and radars. References such as “ADR-NNN” and “R-NNN” point to the decision log and risk register of the working repository; the copy has blank templates instead. The copy is built and checked by `07_SYSTEM/scripts/publish_open.py`.

An R&D department staffed by AI agents. We look for a business niche in the US and test demand with public data: government purchases, regulators' data and public registries. A weak idea is closed early and cheaply — before any investment, hiring or advertising.

## In short: problem, pain, solution

**1. People launch a business without testing demand.**
- **Pain.** Of the US establishments opened in 2013, only a third (34.7 %) were still operating 10 years later. The steepest drop comes in the first year: −20.4 percentage points ([BLS](https://www.bls.gov/opub/ted/2024/34-7-percent-of-business-establishments-born-in-2013-were-still-operating-in-2023.htm)). Among 385 venture-backed startups shut down since 2023, 43 % cited poor product-market fit ([CB Insights, 2026](https://www.cbinsights.com/research/startup-failure-reasons-top/); several reasons per company were allowed).
- **How we solve it.** An idea passes gates G1–G6 and moves on only with evidence. Opinions, articles and "market size" do not count as demand. Purchases, contracts, price requests and payments do.

**2. Testing demand is expensive and slow.**
- **Pain.** The NSF I-Corps program requires a team to complete at least 100 potential-customer interviews in seven weeks ([NSF](https://www.nsf.gov/funding/initiatives/i-corps/national-teams-applicants)).
- **How we solve it.** First comes a free desk check on public data. We look at who already pays for a solution, how much and to whom, and how many competitors there are. Buyer conversations and money tests are only for ideas that survive it.

**3. AI agents invent numbers and forget decisions between sessions.**
- **Pain.** In this project a sub-agent counted "about 10 competitors nationwide" from search snippets, while an industry directory listed 81. A green self-test of 53 checks actually protected 34 of 131 rules.
- **How we solve it.** Memory and rules live in files, and every decision is an ADR record. A number comes only from a primary source, otherwise "—". Only scripts write the idea registry. `validate.py` checks it before every commit, and the scripts themselves are covered by 286 tests and mutation testing.

**Why this approach.** In four randomized controlled trials with 759 firms, entrepreneurs who tested ideas like scientific hypotheses terminated weak ideas more often ([Camuffo et al., 2024](https://openaccess.city.ac.uk/id/eprint/32437/)).

**Who it is for.**
- The project owner and their team: to find a profitable business in the US.
- Anyone who tests business ideas with AI agents. The gates, templates and scripts can be reused; all thresholds live in one file, `00_META/GATES.yaml`.

## Done so far (as of 2026-12-08)

- 14 ideas tested: 11 closed with a recorded reason, 3 on hold. None has reached gate G4 "Money" — the business has not been found yet.
- The gate log holds 32 decisions; the project decision log holds 47 ADR records.
- The government-purchase radar went through 65,857 federal contracts from one year (USAspending, $25K–350K, competed). It picked niches by rules written down before counting.
- Scripts are checked: `selftest.py` passes 286 of 286. Mutation testing (2026-12-06): 176 of 178 checks are protected by tests; 2 duplicate each other by design.
- Calibration showed a weak spot: the G1 score does not yet separate future failures. Of the 13 ideas that passed G1, 10 were closed later. So the search now starts with the opportunity radar: first facts about buyers and their spending, then the idea (ADR-042).

## How it works

```
Opportunity radar (before an idea): facts D0–D6 → candidates
        ↓
G0 Entry → G1 Screening → G2 Desk check → G3 Buyer conversations
         → G4 Money or signature → G5 Economics → G6 Launch
```

- Each decision has one outcome: Go, Pivot, Kill, Inconclusive or Hold. A closed idea stays in `02_IDEAS/` with its reason: cheap early closing is the goal of the funnel.
- The agent decides G1–G2; the owner decides G3–G6.
- **G1** — knockouts and a scoring rubric. Knockouts: criminal risk, a long road to first revenue, high startup capital, government orders the owner cannot bid on, a licence that cannot be obtained quickly.
- **G2** — demand from data, competitors and prices, licences; free, up to 3 days.
- **G3** — confirmation from buyers: interviews, written price requests, payments, or public purchases of this service.
- **G4** — money or a signature: payments at the target price or a signed order.
- **Levels of demand evidence:** D0 opinion or article → D1 complaint, review, search → D2 workaround, job posting → D3 someone already pays for a solution → D4 a reply to our offer → D5 a payment to us → D6 a repeat purchase.

## Structure

```
Business_Idei/
├── AGENTS.md        rules for agents and people — read first
├── MEMORY.md        project memory between sessions
├── 00_META/         decisions (ADR), gates and thresholds (GATES.yaml), risks, roadmap
├── 01_BACKLOG/      idea registry and decision log (written only by scripts); views IDEAS.md and PIPELINE.md
├── 02_IDEAS/        one folder per idea: card, market, competitors, legal risks, evidence; template _TEMPLATE
├── 03_RESEARCH/     demand and opportunity radars, methodology, US market, analysis of chat archives
├── 04_OPERATIONS/   launching in the US: legal, taxes, go-to-market
├── 05_ARCHIVE/      old archive layout; closed ideas now stay in 02_IDEAS
├── 06_KNOWLEDGE/    insights, anti-patterns, playbooks, rejected attempts
├── 07_SYSTEM/       scripts and tests, prompt queue, session diaries, reviews by external models
├── codex/           independent audit of the project (Codex) and its review
├── docs/            guides for people
└── backup/          copies made before risky operations
```

The open copy has no `04_OPERATIONS/`, `codex/` or `backup/`, no chat-archive analysis in `03_RESEARCH/`, and no prompt queue, session diaries or external-model reviews in `07_SYSTEM/`. In it, `MEMORY.md`, the owner profile, the ADR log and the risk register are blank templates.

## Quick start

You need Python 3 and PyYAML.

```bash
python 07_SYSTEM/scripts/validate.py    # registry check → VERDICT: OK
python 07_SYSTEM/scripts/selftest.py    # script self-test → SELFTEST: OK (N/N)
python 07_SYSTEM/scripts/new_idea.py --slug pet-sitting-austin --title "Pet sitting in Austin" --lane B2C --source "<where the idea came from>"
python 07_SYSTEM/scripts/score.py --idea IDEA-NNN
python 07_SYSTEM/scripts/gate.py --help # gate decisions go only through this script
```

For an agent: read `AGENTS.md` → `MEMORY.md` → `00_META/ROADMAP.md` → `01_BACKLOG/IDEAS.md` → `00_META/DECISIONS.md`. The project's internal documents are in Russian.

## Rules

- Think first, then search the web, then verify with a primary source. No number without a source.
- Every decision is an ADR in `00_META/DECISIONS.md`. An ADR is never rewritten; a new ADR supersedes it.
- Only scripts change the registry, the log and the views.
- Nothing is deleted without a backup.
- An idea with legal risk needs a `07_LEGAL_RISK.md` file; criminal risk means an immediate Kill.
- Someone else's text (another model, an article, a summary) is a hypothesis until checked.

## Stack

- Claude Code and OpenCode are the agent runtimes; both read `AGENTS.md`.
- Python 3 (standard library and PyYAML); git for history and rollback.
- Public data: USAspending, SAM.gov, CMS, regulations.gov, FAA, FMCSA, HUD and others.
- Web search through MCP. Second opinions come from external models (Codex and others), and their conclusions are checked too.

## Limitations

- No business has been found yet: no idea has reached money (G4).
- All 14 ideas came from data the government publishes. That is a selection bias; the opportunity radar is meant to remove it (R-034–R-036).
- Gate thresholds were set before calibration, and calibration used a small sample.
- Numbers in the documents are dated — check the date.

## Licence

Both repositories are distributed under the MIT licence; copyright holder and author: Igor Saevets (the `LICENSE` and `AUTHORS` files).

---
*Created 2026-10-28. Description updated 2026-12-10. This is a translation of the Russian README.md; if they differ, the Russian text prevails.*
