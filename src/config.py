import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR = PROJECT_ROOT / "data"
OUTPUT_RESEARCH_DIR = PROJECT_ROOT / "output" / "research"
OUTPUT_SOCIAL_DIR = PROJECT_ROOT / "output" / "social"
DOCS_IMAGES_DIR = PROJECT_ROOT / "docs" / "images"

DATA_MODE = os.getenv("LADI_DATA_MODE", "sim").strip().lower()
DUCKDB_PATH = PROJECT_ROOT / os.getenv("LADI_DUCKDB_PATH", "data/ladi_sim_2026.duckdb")

# Configurazione MySQL 8.4 (sorgente produzione / Local)
MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "10016"))
MYSQL_USER = os.getenv("MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "root")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "local")

# Costanti di dominio allineate a plugin/ladi-core (schema v1.4)
SEASON_YEAR = 2026
FANTASY_BUDGET = 100.0
FANTASY_FORMATION = "3-2-2-2"
FANTASY_SLOTS = (
    "POR-1",
    "DIF-1", "DIF-2", "DIF-3",
    "CEN-1", "CEN-2",
    "ATT-1", "ATT-2",
    "JOL-1", "JOL-2",
)
PREDICTOR_EXACT_POINTS = 10

# Palette ufficiale tema LadiCL (ladi-base.css / ladi-predictor.css)
THEME_PALETTE = {
    "bg": "#0B0F19",
    "surface": "#131B2E",
    "card": "#172033",
    "border": "#334155",
    "accent": "#38BDF8",
    "cta": "#F59E0B",
    "yellow": "#FBBF24",
    "text": "#F8FAFC",
    "muted": "#94A3B8",
}