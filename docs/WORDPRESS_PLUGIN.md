# WordPress-side requirements for near-real-time sync (specification only)

Nothing here has been built, installed or tested against production. It needs the owner's written
authorization and WordPress admin access (plugin install on a **staging** copy first).

## Plugin (small custom mu-plugin, ~150 lines)
Hooks: `transition_post_status` and `deleted_post` for the GeoDirectory post type (publish/unpublish/
trash/delete); `wp_insert_comment`, `edit_comment`, `transition_comment_status`, `deleted_comment` for
reviews; user-registration and order events as **count-only** notices (no personal data in the payload).

## Delivery
`wp_remote_post` to the AltruList receiver with JSON `{event_id, kind, entity_id, modified, data?}` where
`kind` is one of `listing.upsert|listing.unpublish|listing.delete|review.upsert|review.delete|registration.created`.
Headers: `X-Altrulist-Timestamp` (unix s) and `X-Altrulist-Signature: sha256=` + HMAC-SHA256(secret, `"{ts}.{body}"`).
Use a unique `event_id` per change; retry on non-2xx with backoff. Payloads for listings should be the
public REST representation only (never email, phone, author id).

## Access needed from the owner
1. Approval to install the plugin on staging, then production.
2. A WordPress admin (or WP Engine SFTP) account used once to install it; no credentials shared in chat.
3. The shared secret, stored in the secret manager as `WP_WEBHOOK_SECRET`.
4. Confirmation of how GeoDirectory exposes reviews (to replace the field-name assumption).
5. A public HTTPS URL for the receiver (deployment is a separate authorization).

Without the plugin, the 15-minute incremental poll and nightly reconcile still keep data current.
