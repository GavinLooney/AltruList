# Founding Member Program — PROPOSAL (not approved, not live)

Status: **draft for owner review (2026-12-17).** Nothing here may be implemented on production or
communicated externally until the business approvals in §9 are given. Letitia sends nothing; every
message is drafted for Chris Looney to review and send from his own business account.

## 1. Proposed offer
- Six calendar months (from the approved-listing date; Aug 31 + 6 months = Feb 28/29) of complimentary vendor membership.
- No initial fee; **no credit card at registration** (the plugin/gateway must not require one).
- All vendor benefits available to paying members during the trial.
- After the trial: **$5/month or $50/year** (proposed; see conflict below).
- Clear expiry communication; **no automatic charge ever** — continuing requires the member to
  authorize payment themselves. If they do nothing the listing follows an approved lapse policy.
- Nonprofits keep free directory access.
- **Pricing conflict to resolve:** the live page `/join-our-pro-network/` says "$49 per year… charged
  only after your listing is approved". The brief says $50/year. Neither is changed by us.

## 2. Success metric
Registrations and *completed listings* — not prospects collected or drafts written. Funnel:
Discovered → Researched → Qualified → Drafted → Approved → Contacted → Responded → Registered →
Listing completed → Active founding member → Trial expiring → Converted (or Lapsed/Declined/Unsubscribed).
Dashboard/CLI: `python -m altrulist.letitia report|milestones|growth`.

## 3. Credibility use (Chris Looney) — verified 2026-12-17
Only facts in `src/altrulist/letitia/credibility.json` may appear in drafts; each has a source and a
verification note. Verified (mostly self-stated on his own sites): founder/CEO of Fulcrum Nonprofit
Leadership; Chief Strategy Officer at Covenant Philanthropic Solutions (the firm's own pages say both
"Managing Partner" and "Managing Director", so the suffix is omitted until he confirms); author of
*The Five Tool Fundraiser*, *365 Nonprofit Leadership Lessons*, *365 Fundraising Truisms*; ~three decades
in fundraising consulting; 25 years at CCS Fundraising; advised hundreds of nonprofits.
**Not verified, not used:** CFRE or other certifications, awards, speaking engagements, campaign dollar
totals, retail/publisher page for the book, any independent corroboration of founding Fulcrum.
A 2016 CCS webinar titled "The Five Tool Fundraiser" lists multiple Looney presenters — confirm
authorship wording with him. Anything he wants added must come with a source.

## 4. Vendor acquisition strategy
Target nonprofit-experienced providers in underserved categories (`growth` report lists empty/thin
categories and states; ~19 of 59 categories have no listing in the cached snapshot, unverified). Sources
(free, public): professional-body member lists (AFP, Giving Institute, etc.), conference exhibitor lists,
the official websites of prospects. Each invitation: why identified (sourced fact), expertise alignment,
benefits, offer terms, how to register and finish the listing. Personal, not mass; ≤ daily limit;
unsubscribe honored; no harvesting, no guessed emails, robots.txt respected.

## 5. Nonprofit acquisition strategy
Separate track: executives/organizations. Message: free directory, free account where available,
please share/refer, tell us which services you cannot find (guides vendor recruitment). No payment ask.

## 6. Read-only architecture review (public data only; no admin access used)
Known: GeoDirectory (`gd_place`, all 47 listings on `package_id=1`), UsersWP accounts,
WooCommerce (public Store API shows only product 255 "Free Place" $0), Stripe via WooCommerce Stripe
gateway plus a custom `altrulist-billing/v1/stripe` route. **Unknown (needs staging/admin access):**
whether the listing fee is a Woo product, a GeoDirectory Pricing Manager package or custom code;
whether renewals are real Stripe Subscriptions; existing Stripe products/prices/customers; whether a
monthly plan exists; custom-route signature verification (SF-4); listing `email` exposure (SF-1).

Options for the trial (evaluate in staging):
- **A. GeoDirectory package "Founding Member" ($0, 6-calendar-month expiry, no gateway).** Cleanest if Pricing
  Manager is installed: native expiry, native "expiring" notices, separate from existing package 1 so
  paying members are untouched. Preferred.
- **B. Woo $0 product + coupon** (100% off): works with existing gateway but may demand card capture and
  creates order noise. Not preferred.
- **C. Custom post-meta (`founding_member`, `trial_end`) + scheduled job** in the connector plugin:
  fallback if no package manager; we then own expiry logic and tests.
Conversion: member-initiated checkout for $5/mo or $50/yr (Woo + existing Stripe gateway); never a
stored-card auto-charge.

## 7. Staging implementation plan (nothing touches production)
1. Clone production to a WordPress staging site (see docs/WORDPRESS_STAGING.md); inspect admin read-only to
   answer the "Unknown" list; record answers in docs/ASSUMPTIONS.md.
2. Stripe **test mode** only on staging.
3. Create the founding package/meta (Option A or C); eligibility = new account, no existing listing or
   subscription, one per verified domain/email; `founding_member` flag + `trial_start/trial_end`.
4. Listing approval stays manual (review queue unchanged); trial clock starts at approval.
5. Expiry reminders at 30/14/3 days via drafts reviewed by the owner (no sending until authorized).
6. Protect existing payers: migration and package changes must skip any listing with an active paid
   order/subscription; test with copies of real data.
7. Duplicate/abuse prevention: email + domain dedupe (Letitia DB already dedupes), one trial per
   organization, CAPTCHA/email verification on registration, flag same-domain re-registrations for review.
8. Attribution: invitation links carry a campaign tag (`?utm_source=letitia&utm_campaign=<id>`) stored with
   the registration; Letitia matches registrations to prospects by domain.
9. Acceptance tests on staging: new member, existing payer unchanged, expiry, renewal checkout, refund,
   duplicate attempt, listing rejection. Only then request production approval.

## 8. Member engagement (drafts only — `drafts.ENGAGEMENT`)
welcome, profile completion, profile improvement, new features, feedback, referral, membership value,
trial-expiry notice (states nothing is charged unless the member chooses), paid-conversion invitation.
All carry `{{PLACEHOLDERS}}` for unapproved terms and cannot be marked ready-to-send until resolved.

## 9. Approvals needed before acquiring any founding member
1. Final offer terms (length, start trigger, what happens at lapse) and legal/tax review of the terms.
2. Pricing: reconcile $49 vs $50; confirm adding $5/month.
3. Chris's sender account, name, signature (`OUTREACH_SENDER_*`) and explicit authorization to send.
4. CAN-SPAM: physical postal address and working unsubscribe/suppression process.
5. Chris's confirmation of each credibility statement (and his title wording).
6. WordPress staging access and approval of the chosen implementation option; later, production approval.
7. No new recurring costs: this plan uses only existing WordPress/Stripe/free sources.
