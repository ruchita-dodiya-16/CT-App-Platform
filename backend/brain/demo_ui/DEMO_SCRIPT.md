# Context Brain - 12 Minute Demo Script

> **Goal**: Start with the problem, show how we solve it, create the "aha" moment. This is a sales script - read it blind, no thinking required. Every section is 2-3 minutes max.

---

## Pre-Demo Setup (Do before the call)

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml -f brain/docker-compose.brain.yml --env-file .env.brain ps
curl -s http://localhost:18080/ready
```

Start Streamlit:

```bash
cd /Users/jimiljoshi/CT-Brain-Testing/platform/backend/brain/demo_ui
. .venv/bin/activate
export BRAIN_API_URL=http://localhost:18080
export BRAIN_ORG_ID=1
export BRAIN_JWT="$(cd /Users/jimiljoshi/platform && bash brain/tools/print_dev_jwt.sh)"
streamlit run app.py
```

Pre-check: Home page shows non-zero counters. Graph Explorer shows a dense, complex graph. Compliance Dashboard loads.

## Demo IDs To Use

Use these currently visible, naturally minted change IDs during the walkthrough:

- **PR #4 / audit logging timeline:** `chg_01KS0C2W9ND4Z1XEGRWDVCKAZE - Add audit logging and rate limiting for encryption endpoints`
- **PR #4 / richer provenance-policy view if needed:** `chg_01KS0C09RP044CEKM6WZ4DT2E4 - Add audit logging and rate limiting for encryption endpoints`
- **PR #3 / signing fix:** `chg_01KS0C08AFDT2387EPGRR7XTVZ - Harden encryption signing with SHA-256 replay protection`
- **PR #2 / encryption layer:** `chg_01KS0C06KJ723111K1H8JZYHD5 - Add eNote encryption layer with AES-256-GCM envelope encryption`

If the dropdown has multiple audit logging changes, pick `chg_01KS0C2W9ND4Z1XEGRWDVCKAZE` for the Change Timeline story because it visibly connects to the PR decision, Slack discussion, human review, PR #2, and PR #3.

---

## OPENING (1 minute) - The Problem Statement

**SAY THIS:**

"Let me start with a question every engineering leader has asked at 2 AM during an incident:

**Who changed this? Why did they change it? Did anyone actually review it? And does this break something we fixed three months ago?**

Today, the answers live in six different tools - Jira tickets, Slack threads no one can find, PR comments that got buried, wiki pages that are outdated, and the engineer's head who quit last month.

Now imagine this during a SOC2 audit. An auditor asks: 'Show me evidence that every change to your encryption layer was reviewed, approved according to policy, and didn't introduce a regression from a previous security fix.'

Your team spends two weeks pulling screenshots from GitHub, digging through Slack, and building a spreadsheet. That spreadsheet becomes outdated the moment it's finished.

**That is the problem we solve.**

Context Brain is a living memory layer. It watches everything your engineering team does - every PR, every conversation, every decision, every review - and connects them into one traceable, queryable graph. Not after the fact. In real time. Continuously."

---

## SECTION 1: THE BRAIN (3 minutes) - Show the Graph

**Open: Knowledge Graph Explorer**

Set atom type to `change`, limit to `250`. Let the full graph render.

**SAY THIS:**

"What you're seeing is not a dashboard. This is a living representation of your engineering organization's memory.

Every dot here is a real data point - a code change, a conversation between two engineers on Slack, a decision someone made, a policy your security team defined, a review that happened, a vulnerability that was flagged.

And every connection between them is a real relationship. This PR triggered that conversation. That conversation led to this decision. This decision was governed by this policy. This policy required that review.

Think of it like your engineering team's collective brain. Right now, all of this context lives scattered across tools and people's memories. We capture it and connect it - automatically."

**ACTION:** Switch atom types to show `decision`, then `policy`, then `provenance`. Let the graph grow dense and complex each time.

**SAY THIS:**

"Watch what happens as I add more entity types. Decisions connect to changes. Policies connect to decisions. Actions connect to everything. This is not a simple diagram - this is the actual complexity of how engineering work happens. The relationships are the value."

**WHY THIS MATTERS:**

"Now here's the key insight - every new change your team makes can instantly access all of this prior context. A developer working on encryption today doesn't start from scratch. The system already knows what was decided before, what went wrong, what policies apply, and who has the expertise."

---

## SECTION 2: REPEATING MISTAKES (2 minutes) - Developer Quality

**Open: Change Timeline**

Select: `chg_01KS0C2W9ND4Z1XEGRWDVCKAZE - Add audit logging and rate limiting for encryption endpoints`

**SAY THIS:**

"Here's a real scenario. A developer opens PR #4 to add audit logging around encryption endpoints. Sounds straightforward.

But look what Context Brain already knows and shows on this screen:

- PR #2 added the eNote encryption layer: `chg_01KS0C06KJ723111K1H8JZYHD5`.
- PR #3 hardened the signing path with SHA-256 replay protection: `chg_01KS0C08AFDT2387EPGRR7XTVZ`.
- The Slack discussion links PR #4 back to PR #3 and PR #2, saying encryption came first, replay-safe signing came next, and audit records plus rate limits are the operational control layer.
- The human review note confirms this PR aligns with the prior encryption and replay-protection work.

Now look at this timeline and graph response. Context Brain is not only showing the current PR. It is connecting the PR decision, Slack rationale, human review, PR #2, and PR #3 into one story.

**The pain point:** Without this, your developers keep making the same mistakes. The context from three months ago is lost. The security fix that was carefully designed gets accidentally weakened by a new change that doesn't know the history.

**The action we take:** Context Brain flags this pattern automatically. Before this kind of PR can merge, the system can surface: 'This change touches the same encryption flow that had a replay-protection follow-up in PR #3. Check the prior signing decision, the Slack rationale, and the human-review expectation before approving.'

That's not a code linter. That's institutional memory actively preventing regression."

---

## SECTION 3: CHANGE JOURNEY (2 minutes) - Traceability

**Stay on Change Timeline first. Then switch to Provenance Deep Dive if you want to show policies.**

For Change Timeline, select: `chg_01KS0C2W9ND4Z1XEGRWDVCKAZE`

For Provenance Deep Dive, select: `chg_01KS0C09RP044CEKM6WZ4DT2E4` if you want the richer policy/provenance evidence view.

**SAY THIS:**

"Let me show you how every change becomes a traceable journey.

This single PR - adding audit logging - look what we can answer about it:

1. **What changed** - PR #4 added audit logging and rate limiting for encryption endpoints.
2. **Why it exists** - the Slack discussion connects it to the earlier encryption work and signing hardening.
3. **What it depends on** - PR #2 created the encryption layer and PR #3 added replay-safe signing.
4. **Who reviewed it** - the human review note is attached to the same change story.
5. **What governed it** - in Provenance Deep Dive, the richer PR #4 view shows policy and provenance evidence for the same audit-logging story.

Now imagine an auditor, a new team lead, or an engineer who just joined asks: 'Why does this code exist? Who approved it? Was it reviewed properly?'

They don't need to hunt through GitHub, Slack, Jira, and Confluence. They click one link. The full story is right here - with evidence, not just someone's memory.

**The pain point:** Today, change context is fragmented. A year from now, nobody remembers why this audit logging works the way it does. The Slack thread is buried. The PR description was vague. The Jira ticket was closed without notes.

**The action we take:** Every change automatically builds its own evidence trail. We generate traceable links - here's the PR, here's the conversation that explains it, here's the earlier work it depends on, here's the reviewer, and here's the policy/provenance view when governance evidence is needed. One journey answers the questions that normally take hours to reconstruct."

---

## SECTION 4: ASK YOUR CODEBASE ANYTHING (2 minutes) - Natural Language

**Open: Natural Language Query**

Framework: `eu_ai_act`

**SAY THIS:**

"Now here's where it gets powerful for non-technical stakeholders. Your VP of Engineering, your compliance officer, your CTO - they shouldn't need to read code or understand graph databases.

Watch this."

**Type:** `Which security-related changes touched encryption, what policies applied, and who reviewed them?`

**Hit Ask.**

**SAY THIS (after result appears):**

"I just asked a natural language question and got back a complete answer - with evidence. It cites the specific PRs, the policies that applied, the reviewers, and the timeline.

Let me try another one."

**Type:** `What happens if a developer bypasses the human review requirement for security changes?`

**SAY THIS:**

"This is where drift detection lives. The system doesn't just record what happened - it knows what SHOULD have happened. If a change touches security-sensitive code and merges without the required human review, Context Brain flags it as a policy violation.

**The pain point:** Your policies exist in a wiki. Nobody reads them. Engineers bypass processes not maliciously, but because they forgot or didn't know. You only discover the gap months later during an audit.

**The action we take:** Real-time drift detection. The moment a change violates a policy or contradicts a past decision, the system flags it. Not after the audit - right now. In Slack. In the PR. Before it ships."

---

## SECTION 5: SOC2 COMPLIANCE (2 minutes) - The Closer

**Open: Compliance Dashboard**

Select: `soc2`, period: `90d`

**SAY THIS:**

"Now let me show you the part that makes your compliance team's life dramatically easier.

This is SOC2 evidence generated automatically from the same graph we've been exploring. Not a spreadsheet someone filled in. Not screenshots someone took. This is live, queryable, continuously updated evidence.

For every change - who was the approver and what did it touch. That's the fundamental question SOC2 asks. And we answer it automatically for every single change, every single day."

**Point to the coverage chart and controls.**

**SAY THIS:**

"Look at the coverage - change management, monitoring, processing integrity, policy evidence. Each of these maps to a SOC2 control. The graph provides the evidence. No manual work.

And notice it shows gaps too. A credible compliance system doesn't just show green checkmarks. It shows you what's missing so you can fix it before the auditor finds it.

**The pain point:** SOC2 audits today cost weeks of engineering time. Your best engineers stop building product to pull evidence. They screenshot GitHub, export Slack, write narratives. Next quarter, they do it again from scratch.

**The action we take:** Continuous compliance evidence. The graph is always current. When the auditor asks, you don't scramble. You give them a signed evidence package - generated in seconds, covering every change, every review, every policy application.

Your engineering team stays focused on building. Your compliance team gets real-time visibility. And your auditors get better evidence than they've ever seen from a manual process."

**Click Export Signed Evidence Package** (if available).

"This is an exportable, signed attestation. Tamper-evident. Auditor-ready. Generated from the same data that helps your developers avoid repeating mistakes."

---

## CLOSING (30 seconds)

**SAY THIS:**

"Let me bring it all together.

Context Brain solves four problems that every growing engineering team faces:

1. **Developers repeat mistakes** - because past context is lost. We surface it automatically.
2. **Change history is untraceable** - scattered across tools. We connect everything into one journey.
3. **Policies are ignored** - not maliciously, but because nobody remembers them. We enforce them in real-time.
4. **Compliance is manual** - costing weeks every quarter. We make it continuous and automatic.

One living memory layer. From code to compliance. Always current. Always traceable.

That's Context Brain."

---

## If They Ask Questions

**"Is this real data?"**
"Yes. The data you saw came through actual product paths - real GitHub PRs, real Slack messages, real governance policies. This is not mocked. The graph was built the same way it would be for your team."

**"How long does setup take?"**
"You connect GitHub and Slack. Policies come from your existing governance setup. The graph starts building from day one. Most teams see meaningful context within the first sprint."

**"What about privacy / sensitive code?"**
"The system processes metadata and context - not your source code. Decisions, relationships, policy applications. The brain stores the WHY, not the raw code."

**"Does it work with our tools?"**
"GitHub, GitLab, Slack, Jira - the integration layer is designed to plug into your existing workflow. No new tools for your engineers to learn."

---

## Demo Recovery

- If graph looks empty: Increase limit to 250, select "change" type first
- If compliance shows partial coverage: "That's intentional - it shows evidence AND gaps. That's what auditors actually need."
- If NL query returns no answer: Use framework `eu_ai_act` and ask `What evidence proves human oversight for the encryption changes?`
- If timeline is sparse: "In a live environment with months of activity, this timeline shows the full lifecycle. This is demo data from three PRs and it already shows meaningful connections."
