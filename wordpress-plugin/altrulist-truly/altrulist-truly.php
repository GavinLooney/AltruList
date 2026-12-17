<?php
/**
 * Plugin Name: AltruList Truly Connector
 * Description: (1) Signs logged-in members into Truly using their existing WordPress login (no separate password).
 *              (2) Sends signed, content-free change notices so Truly stays in sync with GeoDirectory listings.
 * Version: 0.1.0
 *
 * STAGING FIRST. Not installed anywhere. Configure in wp-config.php (never in the database or repo):
 *   define('ALTRULIST_TRULY_BASE_URL',   'https://truly-staging.example.com');
 *   define('ALTRULIST_TRULY_SSO_SECRET', '<32+ random chars; same as WP_SSO_SECRET on Truly>');
 *   define('ALTRULIST_TRULY_WEBHOOK_SECRET', '<same as WP_WEBHOOK_SECRET on Truly>');
 * Optional: define('ALTRULIST_TRULY_LISTING_TYPES', 'gd_place');   // GeoDirectory post type(s), comma-separated
 */
if (!defined('ABSPATH')) { exit; }

function altrulist_truly_cfg($k) { return defined($k) ? constant($k) : ''; }
function altrulist_truly_b64($s) { return rtrim(strtr(base64_encode($s), '+/', '-_'), '='); }

/* ---------- 1. Sign-in token: opaque id + role + display name only (no email/phone) ---------- */
function altrulist_truly_role($user) {
    $roles = (array) $user->roles;
    $role = in_array('administrator', $roles, true) ? 'administrator' : 'other';
    foreach ($roles as $r) {            // adjust to the roles your UsersWP registration forms assign
        if (stripos($r, 'vendor') !== false || stripos($r, 'provider') !== false) { $role = 'vendor'; break; }
        if (stripos($r, 'nonprofit') !== false || $r === 'subscriber' || $r === 'customer') { $role = 'nonprofit'; }
    }
    return apply_filters('altrulist_truly_role', $role, $user);
}

function altrulist_truly_token($user) {
    $secret = altrulist_truly_cfg('ALTRULIST_TRULY_SSO_SECRET');
    if (strlen($secret) < 32) { return ''; }
    $now = time();
    $head = altrulist_truly_b64(wp_json_encode(array('alg' => 'HS256', 'typ' => 'JWT')));
    $body = altrulist_truly_b64(wp_json_encode(array(
        'sub'  => hash_hmac('sha256', (string) $user->ID, $secret),   // opaque: never the WordPress user id
        'role' => altrulist_truly_role($user),
        'name' => mb_substr($user->display_name, 0, 60),
        'aud'  => 'truly', 'iat' => $now, 'exp' => $now + 300, 'jti' => wp_generate_uuid4(),
    )));
    $sig = altrulist_truly_b64(hash_hmac('sha256', "$head.$body", $secret, true));
    return "$head.$body.$sig";
}

add_action('wp_footer', function () {
    $base = altrulist_truly_cfg('ALTRULIST_TRULY_BASE_URL');
    if (!$base) { return; }
    $attrs = ' src="' . esc_url(trailingslashit($base) . 'widget.js') . '" data-mode="launcher"';
    if (is_user_logged_in()) {
        $token = altrulist_truly_token(wp_get_current_user());
        if ($token) {
            if (!defined('DONOTCACHEPAGE')) { define('DONOTCACHEPAGE', true); }  // never cache a page carrying a token
            nocache_headers();
            $attrs .= ' data-wp-token="' . esc_attr($token) . '"';
        }
    }
    echo '<script' . $attrs . ' defer></script>';   // (the listing-page button adds data-listing-id)
}, 99);

/* ---------- 2. Change notices: signed, no personal data, listing ids only ---------- */
function altrulist_truly_types() {
    $t = altrulist_truly_cfg('ALTRULIST_TRULY_LISTING_TYPES');
    return array_filter(array_map('trim', explode(',', $t ? $t : 'gd_place')));
}

function altrulist_truly_notify($kind, $entity_id = null) {
    $base = altrulist_truly_cfg('ALTRULIST_TRULY_BASE_URL');
    $secret = altrulist_truly_cfg('ALTRULIST_TRULY_WEBHOOK_SECRET');
    if (!$base || !$secret) { return; }
    $body = wp_json_encode(array(
        'event_id' => wp_generate_uuid4(), 'kind' => $kind, 'entity_id' => $entity_id,
        'modified' => gmdate('c'),
    ));
    $ts = (string) time();
    $sig = hash_hmac('sha256', $ts . '.' . $body, $secret);
    wp_remote_post(trailingslashit($base) . 'api/webhooks/wordpress', array(
        'timeout' => 5, 'blocking' => false, 'body' => $body,
        'headers' => array('Content-Type' => 'application/json', 'X-Altrulist-Timestamp' => $ts,
                           'X-Altrulist-Signature' => 'sha256=' . $sig),
    ));
}

// listing created / edited / published / unpublished / trashed
add_action('transition_post_status', function ($new, $old, $post) {
    if (!in_array($post->post_type, altrulist_truly_types(), true)) { return; }
    altrulist_truly_notify($new === 'publish' ? 'listing.upsert' : 'listing.unpublish', (int) $post->ID);
}, 10, 3);
add_action('deleted_post', function ($id, $post) {
    if ($post && in_array($post->post_type, altrulist_truly_types(), true)) { altrulist_truly_notify('listing.delete', (int) $id); }
}, 10, 2);

// reviews (GeoDirectory stores them as comments on the listing)
foreach (array('wp_insert_comment', 'edit_comment') as $hook) {
    add_action($hook, function ($cid) {
        $c = get_comment($cid);
        if ($c && in_array(get_post_type($c->comment_post_ID), altrulist_truly_types(), true)) {
            altrulist_truly_notify('review.upsert', (int) $c->comment_post_ID);
        }
    });
}
add_action('transition_comment_status', function ($new, $old, $c) {
    if (in_array(get_post_type($c->comment_post_ID), altrulist_truly_types(), true)) {
        altrulist_truly_notify($new === 'approved' ? 'review.upsert' : 'review.delete', (int) $c->comment_post_ID);
    }
}, 10, 3);

// categories / terms: re-sync the (bounded) set of listings in the term, since categories live on the listing
foreach (array('edited_term', 'created_term', 'delete_term') as $hook) {
    add_action($hook, function ($term_id, $tt_id, $taxonomy) {
        if (strpos((string) $taxonomy, 'category') === false) { return; }
        $ids = get_posts(array('post_type' => altrulist_truly_types(), 'numberposts' => 200, 'fields' => 'ids',
                               'tax_query' => array(array('taxonomy' => $taxonomy, 'terms' => $term_id))));
        foreach ($ids as $id) { altrulist_truly_notify('listing.upsert', (int) $id); }
    }, 10, 3);
}

// registrations: COUNT-ONLY notices, no identity or data
add_action('user_register', function ($uid) {
    $u = get_userdata($uid);
    $vendor = $u && (bool) array_filter((array) $u->roles, function ($r) { return stripos($r, 'vendor') !== false; });
    altrulist_truly_notify($vendor ? 'registration.vendor' : 'registration.nonprofit', null);
});
