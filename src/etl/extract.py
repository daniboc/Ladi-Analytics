from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import quote_plus

import duckdb
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from src.config import (
    DUCKDB_PATH,
    MYSQL_DATABASE,
    MYSQL_HOST,
    MYSQL_PASSWORD,
    MYSQL_PORT,
    MYSQL_USER,
)

logging.basicConfig(level=logging.INFO, format="[ETL-EXTRACT] %(message)s")
logger = logging.getLogger(__name__)

# Mappatura sorgente MySQL (vista o tabella) -> tabella destinazione DuckDB
SOURCE_TABLE_MAP: dict[str, str] = {
    "vw_ladi_analytics_users": "ladi_analytics_users",
    "vw_ladi_teams": "ladi_teams",
    "vw_ladi_players": "ladi_players",
    "wp_ladi_matches": "ladi_matches",
    "wp_ladi_player_match_stats": "ladi_player_match_stats",
    "wp_ladi_fantasy_squads": "ladi_fantasy_squads",
    "wp_ladi_fantasy_squad_players": "ladi_fantasy_squad_players",
    "wp_ladi_fantasy_matchday_squads": "ladi_fantasy_matchday_squads",
    "wp_ladi_predictions": "ladi_predictions",
    "wp_ladi_mvp_votes": "ladi_mvp_votes",
    "wp_ladi_interactions": "ladi_interactions",
    "wp_ladi_analytics_daily": "ladi_analytics_daily",
}


def get_mysql_engine() -> Engine:
    """Crea un engine SQLAlchemy read-only verso MySQL 8.4."""
    encoded_pwd = quote_plus(MYSQL_PASSWORD)
    uri = (
        f"mysql+pymysql://{MYSQL_USER}:{encoded_pwd}"
        f"@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DATABASE}?charset=utf8mb4"
    )
    return create_engine(uri, pool_pre_ping=True)


def run_extraction(target_db: Path = DUCKDB_PATH) -> None:
    """Estrae tutte le tabelle da MySQL 8.4 e popola il warehouse DuckDB."""
    target_db.parent.mkdir(parents=True, exist_ok=True)
    engine = get_mysql_engine()

    with engine.connect() as mysql_conn, duckdb.connect(str(target_db)) as duck_conn:
        for mysql_source, duck_table in SOURCE_TABLE_MAP.items():
            query = text(f"SELECT * FROM {mysql_source}")
            df = pd.read_sql(query, mysql_conn)

            # Garantiamo che i timestamp siano serializzati in formato ISO UTC coerente
            for col in df.select_dtypes(include=["datetime64[ns]", "datetimetz"]).columns:
                df[col] = df[col].dt.strftime("%Y-%m-%d %H:%M:%S")

            duck_conn.register("tmp_df", df)
            duck_conn.execute(f"CREATE OR REPLACE TABLE {duck_table} AS SELECT * FROM tmp_df")
            duck_conn.unregister("tmp_df")
            logger.info("%-32s -> %6d righe", duck_table, len(df))

    logger.info("Estrazione completata con successo in: %s", target_db)


if __name__ == "__main__":
    run_extraction()