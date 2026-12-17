# Unresolved assumptions / items to verify

Nothing below has been verified; the site and Stripe were intentionally not accessed in Phase 1.

- WordPress: directory plugin/theme and listing post type; REST API availability; auth method.
- Which listing features are free vs. paid (must be confirmed BEFORE changing pricing).
- Stripe: how it is integrated (plugin vs. custom), existing products/prices, subscriber count,
  webhook handling, test-mode availability.
- Whether the current annual price is $50 and whether any monthly plan already exists.
- Hosting for Python services and scheduler (cloud provider not chosen).
- Anthropic model choice and monthly budget cap for Truly/Letitia.
- Provider/access method for Chris Looney's designated business email account and his approved
  sender name, address and signature (see docs/PHASE2_CHECKLIST.md). Not connected.
- Email provider, sending domain (SPF/DKIM/DMARC), and physical address for CAN-SPAM footers.
- Staging environment for the WordPress site.
- Mobile subscriptions may be subject to Apple/Google in-app purchase rules.

## Update after Phase 2 public discovery (2026-12-16)
Resolved by observation (see docs/DISCOVERY.md): platform is WP Engine + Cloudflare, GeoDirectory,
WooCommerce (+ Stripe gateway), UsersWP, Elementor; public GeoDirectory REST API is available and
sufficient for Truly; 47 listings and 59 categories.
New open items: the public price is $49/year (brief says $50); the custom `altrulist-billing`
code is unread; free-vs-paid features unknown; whether renewals are Stripe Subscriptions unknown.

## Phase 3D assumptions
- Review REST field names are guessed (WP-comment style); the live site has 0 reviews, so unverified.
- The WordPress webhook plugin does not exist yet (docs/WORDPRESS_PLUGIN.md). Polling covers the gap.
- Registration counts require owner authorization before any live source is connected.
- Model pricing figures used for spend estimates must be confirmed by the owner before activation.

## Phase 3E assumptions (research)
- Provider prices/limits come from Anthropic docs read 2026-12-16; confirm before activation.
- Whether the owner wants paid independent search at all (level 2 official-site research is free).
- Whether Anthropic web search is enabled for the organization in the Console.
- Official-site extraction is rule-based and unverified against real sites (fixtures only); sites that
  render content with JavaScript will yield little.
- robots.txt/terms of specific sites are respected at runtime; legal review of automated retrieval
  and of storing public contact details is recommended before live use.
- Cache invalidation on WordPress listing changes is not yet wired.
- Production sign-in for nonprofit accounts is undecided (WordPress SSO vs emailed sign-in link). The
  emailed link needs authorization to send email; until then accounts work only in local dev mode.
- Saved items are keyed by account but sessions are in memory on one instance; running more than one
  instance needs a shared session store (not built).
- Provider-side verification applications are submitted by anyone claiming a listing; the human reviewer
  must check the evidence actually belongs to that business. Domain-ownership proof is not automated.
