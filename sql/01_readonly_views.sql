-- =============================================================================
-- Ladi Analytics — Read-Only & GDPR-Safe Views for MySQL 8.4 (ladi-core v1.4)
-- =============================================================================

CREATE OR REPLACE VIEW vw_ladi_analytics_users AS
SELECT
    u.ID AS user_id,
    SHA2(CONCAT('ladi_salt_2026_', u.ID, '_', u.user_login), 256) AS user_pseudo_id,
    u.user_registered AS registered_at_utc
FROM wp_users u
WHERE u.ID IN (
    SELECT DISTINCT user_id FROM wp_ladi_fantasy_squads
    UNION
    SELECT DISTINCT user_id FROM wp_ladi_predictions
    UNION
    SELECT DISTINCT user_id FROM wp_ladi_mvp_votes
);

CREATE OR REPLACE VIEW vw_ladi_teams AS
SELECT
    p.ID AS team_id,
    p.post_title AS team_name,
    COALESCE(pm_grp.meta_value, 'A') AS group_name,
    CAST(COALESCE(pm_pop.meta_value, '1.0') AS DECIMAL(5, 2)) AS popularity
FROM wp_posts p
LEFT JOIN wp_postmeta pm_grp
    ON p.ID = pm_grp.post_id AND pm_grp.meta_key = '_ladi_team_group'
LEFT JOIN wp_postmeta pm_pop
    ON p.ID = pm_pop.post_id AND pm_pop.meta_key = '_ladi_team_popularity'
WHERE p.post_type = 'ladi_team'
  AND p.post_status = 'publish';

CREATE OR REPLACE VIEW vw_ladi_players AS
SELECT
    pl.player_id,
    COALESCE(p.post_title, CONCAT('Player #', pl.player_id)) AS player_name,
    pl.team_id,
    pl.role,
    pl.shirt_number,
    pl.fantasy_price,
    pl.fantasy_ovr,
    pl.is_active
FROM wp_ladi_players pl
LEFT JOIN wp_posts p
    ON pl.player_id = p.ID;