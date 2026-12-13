from src.config import FANTASY_BUDGET, FANTASY_SLOTS
from src.etl.simulate import fantasy_points_from_stats


def test_fantasy_points_goalkeeper_clean_sheet_and_penalty_save():
    row = {
        "appeared": 1,
        "goals": 0,
        "assists": 1,
        "goals_conceded": 0,
        "penalty_saved": 1,
        "penalty_missed": 0,
        "yellow_cards": 0,
        "red_cards": 0,
        "own_goals": 0,
    }
    # 1 (presenza) + 2 (assist) + 3 (clean sheet) + 3 (rigore parato) = 9.0
    assert fantasy_points_from_stats(row, "POR") == 9.0


def test_fantasy_points_striker_brace_with_yellow_card():
    row = {
        "appeared": 1,
        "goals": 2,
        "assists": 0,
        "goals_conceded": 2,
        "penalty_saved": 0,
        "penalty_missed": 0,
        "yellow_cards": 1,
        "red_cards": 0,
        "own_goals": 0,
    }
    # 1 (presenza) + 6 (2 gol ATT) - 0.5 (ammonizione) = 6.5
    assert fantasy_points_from_stats(row, "ATT") == 6.5


def test_fantasy_formation_contract():
    assert len(FANTASY_SLOTS) == 10
    assert FANTASY_BUDGET == 100.0