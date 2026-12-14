from __future__ import annotations

import argparse
import logging
from pathlib import Path

import duckdb

from src.config import DATA_DIR, DUCKDB_PATH

logging.basicConfig(level=logging.INFO, format="[ETL-TRANSFORM] %(message)s")
logger = logging.getLogger(__name__)


def build_data_marts(db_path: Path = DUCKDB_PATH) -> None:
    """Costruisce le tabelle analitiche (data mart) dentro DuckDB."""
    if not db_path.exists():
        msg = f"Database DuckDB non trovato in: {db_path}"
        raise FileNotFoundError(msg)

    with duckdb.connect(str(db_path)) as con:
        # 1. Riepilogo partite + consenso Predictor 1/X/2
        con.execute("""
            CREATE OR REPLACE TABLE mart_match_summary AS
            WITH pred_agg AS (
                SELECT
                    match_id,
                    COUNT(*) AS total_predictions,
                    AVG(CASE WHEN pick = '1' THEN 1.0 ELSE 0.0 END) AS crowd_prob_1,
                    AVG(CASE WHEN pick = 'X' THEN 1.0 ELSE 0.0 END) AS crowd_prob_x,
                    AVG(CASE WHEN pick = '2' THEN 1.0 ELSE 0.0 END) AS crowd_prob_2,
                    AVG(CASE WHEN points_awarded > 0 THEN 1.0 ELSE 0.0 END) AS hit_rate
                FROM ladi_predictions
                GROUP BY match_id
            )
            SELECT
                m.match_id,
                m.season_year,
                m.stage,
                m.group_name,
                m.matchday,
                m.kickoff_at,
                m.home_team_id,
                ht.team_name AS home_team_name,
                ht.popularity AS home_popularity,
                m.away_team_id,
                awt.team_name AS away_team_name,
                awt.popularity AS away_popularity,
                m.home_score,
                m.away_score,
                m.home_penalties,
                m.away_penalties,
                m.status,
                m.mvp_player_id,
                CASE
                    WHEN m.home_score > m.away_score THEN '1'
                    WHEN m.home_score < m.away_score THEN '2'
                    ELSE 'X'
                END AS actual_outcome,
                COALESCE(p.total_predictions, 0) AS total_predictions,
                ROUND(COALESCE(p.crowd_prob_1, 0.0), 4) AS crowd_prob_1,
                ROUND(COALESCE(p.crowd_prob_x, 0.0), 4) AS crowd_prob_x,
                ROUND(COALESCE(p.crowd_prob_2, 0.0), 4) AS crowd_prob_2,
                ROUND(COALESCE(p.hit_rate, 0.0), 4) AS hit_rate
            FROM ladi_matches m
            LEFT JOIN ladi_teams ht ON m.home_team_id = ht.team_id
            LEFT JOIN ladi_teams awt ON m.away_team_id = awt.team_id
            LEFT JOIN pred_agg p ON m.match_id = p.match_id
        """)

        # 2. Rendimento stagionale calciatori (Stats + Listino + Voti MVP attivi)
        con.execute("""
            CREATE OR REPLACE TABLE mart_player_season AS
            WITH stats_agg AS (
                SELECT
                    player_id,
                    SUM(appeared) AS appearances,
                    SUM(goals) AS goals,
                    SUM(assists) AS assists,
                    SUM(own_goals) AS own_goals,
                    SUM(yellow_cards) AS yellow_cards,
                    SUM(red_cards) AS red_cards,
                    SUM(goals_conceded) AS goals_conceded,
                    SUM(penalty_saved) AS penalty_saved,
                    SUM(penalty_missed) AS penalty_missed,
                    SUM(fantasy_points) AS total_fantasy_points,
                    AVG(CASE WHEN appeared = 1 THEN fantasy_points END) AS avg_fantasy_points
                FROM ladi_player_match_stats
                GROUP BY player_id
            ),
            mvp_votes_agg AS (
                SELECT
                    player_id,
                    COUNT(*) AS mvp_votes_received
                FROM ladi_mvp_votes
                WHERE is_archived = 0
                GROUP BY player_id
            ),
            mvp_wins_agg AS (
                SELECT
                    mvp_player_id AS player_id,
                    COUNT(*) AS mvp_awards_won
                FROM ladi_matches
                WHERE mvp_player_id IS NOT NULL
                GROUP BY mvp_player_id
            )
            SELECT
                pl.player_id,
                pl.player_name,
                pl.team_id,
                t.team_name,
                pl.role,
                pl.shirt_number,
                pl.fantasy_price,
                pl.fantasy_ovr,
                pl.is_active,
                COALESCE(s.appearances, 0) AS appearances,
                COALESCE(s.goals, 0) AS goals,
                COALESCE(s.assists, 0) AS assists,
                COALESCE(s.yellow_cards, 0) AS yellow_cards,
                COALESCE(s.red_cards, 0) AS red_cards,
                ROUND(COALESCE(s.total_fantasy_points, 0.0), 2) AS total_fantasy_points,
                ROUND(COALESCE(s.avg_fantasy_points, 0.0), 2) AS avg_fantasy_points,
                ROUND(
                    COALESCE(s.total_fantasy_points, 0.0) / NULLIF(pl.fantasy_price, 0),
                    3
                ) AS points_per_credit,
                COALESCE(mv.mvp_votes_received, 0) AS mvp_votes_received,
                COALESCE(mw.mvp_awards_won, 0) AS mvp_awards_won
            FROM ladi_players pl
            LEFT JOIN ladi_teams t ON pl.team_id = t.team_id
            LEFT JOIN stats_agg s ON pl.player_id = s.player_id
            LEFT JOIN mvp_votes_agg mv ON pl.player_id = mv.player_id
            LEFT JOIN mvp_wins_agg mw ON pl.player_id = mw.player_id
        """)

        # 3. Classifica generale e profilo manager Fantasy
        con.execute("""
            CREATE OR REPLACE TABLE mart_fantasy_leaderboard AS
            WITH md_scores AS (
                SELECT
                    user_id,
                    matchday,
                    SUM(points_earned) AS matchday_points
                FROM ladi_fantasy_matchday_squads
                GROUP BY user_id, matchday
            ),
            user_totals AS (
                SELECT
                    user_id,
                    COUNT(DISTINCT matchday) AS matchdays_played,
                    ROUND(SUM(matchday_points), 2) AS total_points,
                    ROUND(AVG(matchday_points), 2) AS avg_matchday_points,
                    ROUND(MAX(matchday_points), 2) AS best_matchday_points
                FROM md_scores
                GROUP BY user_id
            ),
            squad_costs AS (
                SELECT
                    sp.user_id,
                    ROUND(SUM(pl.fantasy_price), 1) AS current_squad_cost
                FROM ladi_fantasy_squad_players sp
                JOIN ladi_players pl ON sp.player_id = pl.player_id
                GROUP BY sp.user_id
            )
            SELECT
                RANK() OVER (ORDER BY COALESCE(ut.total_points, 0) DESC) AS rank_pos,
                fs.user_id,
                au.user_pseudo_id,
                au.archetype,
                au.fav_team_id,
                fs.formation,
                COALESCE(sc.current_squad_cost, 0.0) AS current_squad_cost,
                COALESCE(ut.matchdays_played, 0) AS matchdays_played,
                COALESCE(ut.total_points, 0.0) AS total_points,
                COALESCE(ut.avg_matchday_points, 0.0) AS avg_matchday_points,
                COALESCE(ut.best_matchday_points, 0.0) AS best_matchday_points
            FROM ladi_fantasy_squads fs
            LEFT JOIN ladi_analytics_users au ON fs.user_id = au.user_id
            LEFT JOIN user_totals ut ON fs.user_id = ut.user_id
            LEFT JOIN squad_costs sc ON fs.user_id = sc.user_id
        """)

        # 4. Dataset analitico per calibrazione Predictor e bias tifosi
        con.execute("""
            CREATE OR REPLACE TABLE mart_predictor_outcomes AS
            SELECT
                pr.id AS prediction_id,
                pr.user_id,
                au.archetype,
                au.fav_team_id,
                pr.match_id,
                ms.stage,
                ms.matchday,
                ms.home_team_id,
                ms.away_team_id,
                ms.home_popularity,
                ms.away_popularity,
                pr.pick,
                ms.actual_outcome,
                CASE WHEN pr.pick = ms.actual_outcome THEN 1 ELSE 0 END AS is_correct,
                pr.points_awarded,
                CASE
                    WHEN (pr.pick = '1' AND au.fav_team_id = ms.home_team_id)
                      OR (pr.pick = '2' AND au.fav_team_id = ms.away_team_id)
                    THEN 1 ELSE 0
                END AS picked_fav_team
            FROM ladi_predictions pr
            JOIN mart_match_summary ms ON pr.match_id = ms.match_id
            LEFT JOIN ladi_analytics_users au ON pr.user_id = au.user_id
            WHERE ms.home_score IS NOT NULL
              AND ms.away_score IS NOT NULL
              AND LOWER(ms.status) IN ('completed', 'finished', 'played')
        """)

        for mart_name in (
            "mart_match_summary",
            "mart_player_season",
            "mart_fantasy_leaderboard",
            "mart_predictor_outcomes",
        ):
            row_count = con.execute(f"SELECT COUNT(*) FROM {mart_name}").fetchone()[0]
            logger.info("%-28s -> %6d righe", mart_name, row_count)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build Ladi Analytics DuckDB data marts.")
    parser.add_argument(
        "--mode",
        choices=("sim", "prod"),
        default=None,
        help="Sovrascrive LADI_DATA_MODE ('sim' -> ladi_sim_2026.duckdb, 'prod' -> ladi_prod_2026.duckdb)",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    if args.mode == "sim":
        target = DATA_DIR / "ladi_sim_2026.duckdb"
    elif args.mode == "prod":
        target = DATA_DIR / "ladi_prod_2026.duckdb"
    else:
        target = DUCKDB_PATH
    build_data_marts(target)