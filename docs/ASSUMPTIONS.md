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
