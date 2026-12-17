# Data architecture for the future project marketplace (design only; nothing is published)

RFP drafts are stored per account as versioned records (`truly.rfp.record`): `schema`, `status` (always `draft`
today), `fields`, `published=false`, `distributed_to=[]`. A later marketplace adds, without migrating drafts:
`Project` (id, account_id, rfp_record, visibility, status: draft|open|closed|awarded), `Invitation` (project_id,
listing_id, sent_by, sent_at, consent), `Proposal` (project_id, listing_id, document, submitted_at) and `Award`.
Rules carried forward: customers own their drafts; nothing is published or sent without an explicit action by the
customer and separate owner approval; vendors only ever see projects they are invited to or that are published;
verified status is read from the verification records, never from payment. No code for publishing or vendor
contact exists.
