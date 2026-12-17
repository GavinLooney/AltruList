# Letitia: zero-recurring-cost business-development plan (evaluation; no development started)

Goal: help grow AltruList (vendors, directory coverage, nonprofit customers, traffic, SEO, memberships) with **$0 recurring
cost**, local operation and human supervision. Rules (CLAUDE.md): Letitia is an internal assistant; every outbound message
would come from Chris Looney's designated business account, with his approval; no email, prospect contact, purchase or paid
API without explicit authorization; every personalization fact must trace to a recorded public source; WordPress stays the
system of record.

## 1. Starting point (what already exists, reusable at no cost)
`letitia/` (typed Prospect vendor|nonprofit, suppression list, human-approval and send gates that fail closed,
`recruitment_priorities`, `ResearchFinding`/`ProposedUpdate` with required sources and approval, `data_quality_tasks`);
`research/` (SSRF-safe, robots-respecting fetcher, official-site extraction of services/leadership/credentials, public contact
extraction from official pages only, proposal queue, external-lead store with dedupe); `truly/insights.py` (unmet demand,
coverage gaps, outdated/incomplete vendor profiles); `directory/` snapshot of the live public directory.
Today's directory (cached snapshot): **47 providers across 59 categories; roughly a third of categories appear to have no
listing** (verify with the growth report below), only 15 states are named on listings, and 13 of 47 profiles dominate the top
categories. Coverage is the biggest growth lever and the clearest research target.

## 2. Free and low-cost tools evaluated (prefer in this order)
| Need | Zero-cost option | Notes / limits |
|---|---|---|
| Find nonprofit customers | IRS Exempt Organizations Business Master File + Tax Exempt Organization Search (free bulk CSV, irs.gov); state charity registries | Public, authoritative for legal name, city, state, NTEE cause code, revenue band. No emails; contact comes from each org's own website. |
| Find providers (vendors) | Public member/directory pages of professional bodies (AFP chapters, CFRE, GPA, state nonprofit associations), conference speaker/sponsor lists, nonprofit-focused agency lists, Wikipedia/Wikidata, OpenStreetMap | Respect each site's terms and robots.txt; no bulk scraping of sites that forbid it; keep a source URL per record. |
| Verify and enrich a candidate | Existing official-site fetcher/extractor (free HTTP) | Contacts only from the company's own published pages; never guessed; 1 company at a time unless reviewed. |
| Duplicate prevention | Local normalized key (registrable domain + normalized name + city) in SQLite/JSON; existing ExternalLeads dedupe | Also check against the AltruList snapshot so existing members are not "prospected". |
| Storage / CRM | Local SQLite file (or CSV) in `data/local` | Git-ignored; backup with `scripts/backup.py`. No hosted CRM needed. |
| Drafting personalized outreach | **Claude Code session (existing subscription) acting as Letitia, human in the loop**, or deterministic templates | No API spend. Drafts are plain text/CSV for Chris to review. Paid API stays off. |
| Sending | Chris sends from his own mail client using a mail-merge CSV/draft files; log the send date in the tracker | Letitia never connects to the mailbox until Chris authorizes it. Low volume (≤ 20–30/day) protects deliverability. |
| Tracking | Tracker states: new → qualified → drafted → approved → contacted → replied → listed / not interested / unsubscribed; UTM links to AltruList pages | Conversion = vendor claims/pays listing; nonprofit uses directory. Web analytics already on the site. |
| Search for prospects without paid search | Manual seed lists + sitemap/crawl of known directories + free public datasets; optional free-tier search engines only if their terms allow automation | Do not scrape search engines against their terms; skip rather than risk blocks. |
| Compliance | CAN-SPAM: accurate sender, business postal address, working opt-out honored in 10 days, suppression list; target business addresses only, no purchased lists; state laws vary | Not legal advice; have the owner confirm policy. |

Paid options deliberately **not** used: Anthropic API web search ($10/1,000 searches), hosted CRMs/sequencers, data vendors
(Apollo/ZoomInfo etc.), cloud hosting. Reconsider only after revenue, each separately approved.

## 3. Capabilities mapped to your priorities
1. **Nationwide provider research**: seed from professional-body directories + IRS-style public data; enrich with the official-site
   extractor; score by the same service taxonomy Truly uses; one source URL per fact.
2. **Underserved categories**: report from the snapshot (empty/thin categories, states with no providers, categories with demand
   signals) → target lists per category/region. Works offline today.
3. **Public business contacts**: only from official pages (role inbox or published email/phone/contact form); recorded with source and date.
4. **Potential nonprofit customers**: filter IRS data by NTEE cause, size and state; research the org's website for needs (e.g., campaigns, grants, board development) with sources.
5. **Prospect database and de-duplication**: SQLite with unique keys, source list, status history, suppression and unsubscribe tables.
6. **Personalized drafts**: template + facts from recorded sources only; Chris approves each batch; every draft shows its sources.
7. **Outreach and conversion tracking**: manual "sent/replied/joined" updates; weekly funnel report (prospects → contacted → replied → listed → paid).
8. **Outdated vendor information**: reuse `data_quality_tasks` + official-site comparison to propose profile updates (human approval; never auto-edit WordPress).
9. **Growth reports**: weekly local report (coverage gaps, funnel, top categories to recruit, outdated profiles, SEO page ideas).

## 4. Recommended roadmap (all local, $0 recurring)
- **Phase L0 (1–2 days): growth report.** Command that reads the directory snapshot and prints/exports coverage gaps, thin
  categories, outdated profiles, and recruitment targets. No network, no new dependencies. *Immediate value; builds on existing code.*
- **Phase L1 (3–5 days): local prospect database.** SQLite schema, import from CSV/IRS data, normalization + duplicate prevention
  (against itself and the directory), suppression/unsubscribe tables, status history, CSV export. Tests; no network.
- **Phase L2 (3–5 days): supervised enrichment.** Reuse the official-site fetcher to confirm identity, services and published
  contact channels for prospects reviewed by a human; store sources; bulk limits and rate limits kept.
- **Phase L3 (3–4 days): draft generator and review queue.** Template-based drafts with source-cited personalization; approval
  queue in a local page or CSV; export for Chris's mail client; nothing sent by Letitia. Optional: draft with a Claude Code session.
- **Phase L4 (2–3 days): tracking and reports.** Log sends/replies/conversions, funnel and weekly report; unsubscribe handling.
- **Gate before any sending integration:** Chris's written authorization, sender settings (`OUTREACH_SENDER_*`), a compliance
  checklist (CAN-SPAM address and opt-out), and an initial 10-message pilot reviewed by him.

## 5. Opportunities to grow AltruList with existing infrastructure (no new spend)
- **Fill the coverage gaps**: invite providers for the empty/thin categories first; every new listing creates a new SEO page.
- **"Claim your listing" campaign** to providers already findable online; free listing → $5/month membership upgrade.
- **SEO**: category × city/state landing copy using GeoDirectory's existing category and location pages; unique descriptions;
  internal links between categories; submit the sitemap to Google Search Console and Bing Webmaster Tools (both free).
- **Nonprofit acquisition**: free downloadable "How to hire a fundraising consultant" and RFP template (PDF/Word, built with the
  existing generators) as lead magnets on the current WordPress site; share via nonprofit associations and community groups.
- **Partnerships**: AFP chapters, state nonprofit associations, community foundations, SCORE/SBDC chapters (free newsletters/listings).
- **Content**: short vendor spotlights and "how to choose" guides; reuse Truly's guidance topics as articles.
- **Low-cost verification**: the evidence-review workflow exists; offer a free "evidence reviewed" badge to early members to
  boost trust and conversion; keep the human review.
- **Social proof**: ratings/reviews nudges to vendors' past nonprofit clients (manual, opt-in).

## 6. Risks and controls
Spam/deliverability and legal exposure (small batches, opt-out honored, no purchased lists, owner approval); inaccurate research
(sources and human approval for every claim); duplicate or inappropriate outreach (de-dup, suppression, review queue); scope
creep into paid services (any recurring cost needs separate approval); data privacy (store only public business information;
local, git-ignored files; no personal data beyond published business contacts).


## Founding Member Acquisition (added 2026-12-17)
Letitia's primary metric is now **successful registrations and completed vendor listings**, not
prospects collected or drafts written. See docs/FOUNDING_MEMBER_PROGRAM.md (proposal; unapproved).

Implemented locally (no network, no sends, $0): `letitia/funnel.py` (SQLite prospect DB with 12 funnel
stages, dedupe by domain/name incl. against the directory snapshot, suppression/unsubscribe, approval and
no-backwards-move gates, trial dates, attribution), `letitia/reports.py` (funnel dashboard, trial
expirations, actual vs assumption-based projected recurring revenue, category/state coverage,
100/250/500/1000/2500 milestones, nonprofit participation and traffic tracked as separate manual metrics),
`letitia/drafts.py` (unsent vendor/nonprofit drafts built only from sourced facts; nine engagement
templates; verified credibility registry in `credibility.json`). CLI: `python -m altrulist.letitia`.
Drafts cannot be ready-to-send while terms/postal address/unsubscribe placeholders are unresolved.
Not implemented: email sending, prospect discovery crawlers, WordPress registration sync (needs staging).
