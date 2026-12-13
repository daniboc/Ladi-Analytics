import hashlib
import os
from datetime import UTC, datetime, timedelta

import duckdb
import numpy as np
import pandas as pd

SEED = 42
SEASON_YEAR = 2026
N_TEAMS = 16          # 4 gironi (A, B, C, D) da 4 squadre
N_USERS = 200         # Utenti registrati simulati
DB_PATH = "data/ladi_sim_2026.duckdb"


def fantasy_points_from_stats(row: dict, role: str) -> float:
    if not row["appeared"]:
        return 0.0
    pts = 1.0  # Presenza
    goal_pts = {"POR": 6.0, "DIF": 5.0, "CEN": 4.0, "ATT": 3.0}[role]
    pts += row["goals"] * goal_pts
    pts += row["assists"] * 2.0
    if role == "POR" and row["goals_conceded"] == 0:
        pts += 3.0
    if role == "POR":
        pts -= row["goals_conceded"] * 1.0
    pts += row["penalty_saved"] * 3.0
    pts -= row["penalty_missed"] * 3.0
    pts -= row["yellow_cards"] * 0.5
    pts -= row["red_cards"] * 2.0
    pts -= row["own_goals"] * 2.0
    return round(pts, 1)


def run_simulation(db_path: str = DB_PATH) -> None:
    rng = np.random.default_rng(SEED)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)

    # 1. SQUADRE E GIOCATORI (176 tesserati + 4 svincolati con team_id = NULL)
    groups = ["A", "B", "C", "D"]
    teams = []
    for idx in range(N_TEAMS):
        team_id = 100 + idx + 1
        teams.append({
            "team_id": team_id,
            "team_name": f"Ladispoli FC {idx + 1:02d}",
            "group_name": groups[idx // 4],
            "popularity": float(rng.uniform(0.5, 2.5)),
        })
    teams_df = pd.DataFrame(teams)

    role_template = ["POR", "POR", "DIF", "DIF", "DIF", "DIF", "CEN", "CEN", "CEN", "ATT", "ATT"]
    players = []
    pid = 1000
    for t in teams:
        team_bias = rng.normal(0, 3.5)
        for shirt, role in enumerate(role_template, start=1):
            pid += 1
            ovr = int(np.clip(round(rng.normal(76 + team_bias, 5.5)), 64, 92))
            fair_price = 4.5 + (ovr - 64) * 0.36
            price = round(float(np.clip(fair_price + rng.normal(0, 1.1), 4.0, 16.5)), 1)
            players.append({
                "player_id": pid,
                "player_name": f"Giocatore_{pid}",
                "team_id": t["team_id"],
                "role": role,
                "shirt_number": shirt,
                "fantasy_price": price,
                "fantasy_ovr": ovr,
                "is_active": 1,
            })

    # Giocatori svincolati (v1.4: team_id NULL invece di 0)
    for role in ["POR", "DIF", "CEN", "ATT"]:
        pid += 1
        players.append({
            "player_id": pid,
            "player_name": f"Svincolato_{pid}",
            "team_id": None,
            "role": role,
            "shirt_number": None,
            "fantasy_price": 6.0,
            "fantasy_ovr": 68,
            "is_active": 0,
        })

    players_df = pd.DataFrame(players)
    players_df["team_id"] = players_df["team_id"].astype("Int64")
    players_df["shirt_number"] = players_df["shirt_number"].astype("Int64")

    active_players_df = players_df[players_df["team_id"].notna() & (players_df["is_active"] == 1)].copy()
    team_strength = active_players_df.groupby("team_id")["fantasy_ovr"].mean().to_dict()

    # 2. CALENDARIO TORNEO (Giornate 1-3 Gironi, 4 Quarti, 5 Semifinali, 6 Finale)
    base_kickoff = datetime(2026, 6, 1, 18, 0, tzinfo=UTC)
    matches = []
    mid = 5000

    pairings = [(0, 1), (2, 3), (0, 2), (1, 3), (0, 3), (1, 2)]
    for g_idx, grp in enumerate(groups):
        g_teams = teams_df[teams_df["group_name"] == grp]["team_id"].tolist()
        for p_idx, (i, j) in enumerate(pairings):
            mid += 1
            matchday = (p_idx // 2) + 1
            ko = base_kickoff + timedelta(days=(matchday - 1) * 4 + (g_idx % 2), hours=(p_idx % 2) * 2)
            matches.append({
                "match_id": mid,
                "season_year": SEASON_YEAR,
                "stage": "group",
                "group_name": grp,
                "matchday": matchday,
                "kickoff_at": ko.strftime("%Y-%m-%d %H:%M:%S"),
                "venue": f"Campo {(g_idx % 2) + 1} - Ladispoli",
                "home_team_id": g_teams[i],
                "away_team_id": g_teams[j],
                "home_score": None,
                "away_score": None,
                "home_penalties": None,
                "away_penalties": None,
                "status": "finished",
                "mvp_player_id": None,
            })

    ko_stages = [("quarterfinal", 4, 4), ("semifinal", 5, 2), ("final", 6, 1)]
    all_team_ids = teams_df["team_id"].tolist()
    for stage, md, count in ko_stages:
        sampled = rng.choice(all_team_ids, size=count * 2, replace=False)
        for k in range(count):
            mid += 1
            ko = base_kickoff + timedelta(days=(md - 1) * 4, hours=k * 2)
            matches.append({
                "match_id": mid,
                "season_year": SEASON_YEAR,
                "stage": stage,
                "group_name": "",
                "matchday": md,
                "kickoff_at": ko.strftime("%Y-%m-%d %H:%M:%S"),
                "venue": "Campo Centrale - Ladispoli",
                "home_team_id": int(sampled[2 * k]),
                "away_team_id": int(sampled[2 * k + 1]),
                "home_score": None,
                "away_score": None,
                "home_penalties": None,
                "away_penalties": None,
                "status": "finished",
                "mvp_player_id": None,
            })

    # 3. SIMULAZIONE PARTITE, RIGORI (v1.4) E TABELLINI (ladi_player_match_stats)
    stats_rows = []
    match_top2_candidates = {}

    for m in matches:
        h_id, a_id = m["home_team_id"], m["away_team_id"]
        diff = (team_strength[h_id] - team_strength[a_id]) / 6.0
        lam_h = float(np.clip(2.5 + diff, 0.6, 5.5))
        lam_a = float(np.clip(2.5 - diff, 0.6, 5.5))
        h_goals = int(rng.poisson(lam_h))
        a_goals = int(rng.poisson(lam_a))

        # v1.4: pareggio nei knockout -> rigori registrati in home_penalties / away_penalties
        if m["stage"] != "group" and h_goals == a_goals:
            pen_pairs = [(5, 4), (4, 5), (4, 3), (3, 4), (6, 5), (5, 6)]
            hp, ap = pen_pairs[int(rng.integers(0, len(pen_pairs)))]
            m["home_penalties"] = hp
            m["away_penalties"] = ap

        m["home_score"] = h_goals
        m["away_score"] = a_goals

        match_performances = []
        for side_team, gf, ga in [(h_id, h_goals, a_goals), (a_id, a_goals, h_goals)]:
            roster = active_players_df[active_players_df["team_id"] == side_team].copy()
            gk = roster[roster["role"] == "POR"].iloc[[0]]
            outfield = roster[roster["role"] != "POR"].sample(n=9, random_state=int(rng.integers(1, 1e6)))
            lineup = pd.concat([gk, outfield])

            role_w = lineup["role"].map({"POR": 0.02, "DIF": 0.4, "CEN": 1.0, "ATT": 1.8}).to_numpy(dtype=float)
            weights = (lineup["fantasy_ovr"].to_numpy(dtype=float) ** 2) * role_w
            weights = weights / weights.sum()

            scorers = rng.choice(lineup["player_id"].values, size=gf, p=weights) if gf > 0 else []
            assisters = (
                rng.choice(lineup["player_id"].values, size=max(0, gf - int(rng.binomial(gf, 0.25))), p=weights)
                if gf > 0
                else []
            )

            for _, pl in lineup.iterrows():
                p_id = int(pl["player_id"])
                role = pl["role"]
                g = int(np.sum(scorers == p_id))
                a = int(np.sum(assisters == p_id))
                yc = int(rng.random() < 0.11)
                rc = int(rng.random() < 0.015)
                og = int(rng.random() < 0.01)
                ps = int(role == "POR" and rng.random() < 0.08)
                pm = int(role != "POR" and rng.random() < 0.04)
                gc = ga if role == "POR" else 0

                st = {
                    "match_id": m["match_id"],
                    "player_id": p_id,
                    "team_id": side_team,
                    "appeared": 1,
                    "goals": g,
                    "assists": a,
                    "own_goals": og,
                    "yellow_cards": yc,
                    "red_cards": rc,
                    "goals_conceded": gc,
                    "penalty_saved": ps,
                    "penalty_missed": pm,
                }
                st["fantasy_points"] = fantasy_points_from_stats(st, role)
                stats_rows.append(st)
                match_performances.append((p_id, side_team, st["fantasy_points"]))

        match_performances.sort(key=lambda x: x[2], reverse=True)
        top2 = [match_performances[0][0], match_performances[1][0]]
        match_top2_candidates[m["match_id"]] = top2
        m["mvp_player_id"] = top2[0]

    matches_df = pd.DataFrame(matches)
    for col in ["home_penalties", "away_penalties", "mvp_player_id"]:
        matches_df[col] = matches_df[col].astype("Int64")
    stats_df = pd.DataFrame(stats_rows)

    # 4. UTENTI E ARCHETIPI COMPORTAMENTALI
    users = []
    for u_idx in range(N_USERS):
        uid = u_idx + 1
        archetype = rng.choice(["analyst", "fan", "casual"], p=[0.20, 0.35, 0.45])
        fav_team = int(rng.choice(all_team_ids)) if archetype == "fan" else 0
        reg_dt = base_kickoff - timedelta(days=int(rng.integers(1, 25)))
        users.append({
            "user_id": uid,
            "user_pseudo_id": hashlib.sha256(f"user:{uid}".encode()).hexdigest(),
            "archetype": archetype,
            "fav_team_id": fav_team,
            "registered_at_utc": reg_dt.strftime("%Y-%m-%d %H:%M:%S"),
        })
    users_df = pd.DataFrame(users)

    # 5. PREDICTOR 1/X/2 (ladi_predictions)
    predictions = []
    pred_id = 0
    for m in matches:
        ko_dt = datetime.strptime(m["kickoff_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
        h_id, a_id = m["home_team_id"], m["away_team_id"]
        real_pick = "1" if m["home_score"] > m["away_score"] else ("2" if m["home_score"] < m["away_score"] else "X")

        diff = (team_strength[h_id] - team_strength[a_id]) / 10.0
        p1 = float(np.clip(0.40 + diff, 0.15, 0.75))
        p2 = float(np.clip(0.40 - diff, 0.15, 0.75))
        px = max(0.10, 1.0 - p1 - p2)
        probs = np.array([p1, px, p2], dtype=float)
        probs = probs / probs.sum()

        for u in users:
            play_prob = {"analyst": 0.92, "fan": 0.75, "casual": 0.45}[u["archetype"]]
            if rng.random() > play_prob:
                continue

            if u["archetype"] == "fan" and u["fav_team_id"] in (h_id, a_id):
                pick = "1" if u["fav_team_id"] == h_id else "2"
            elif u["archetype"] == "analyst":
                pick = str(rng.choice(["1", "X", "2"], p=probs))
            else:
                pick = str(rng.choice(["1", "X", "2"], p=[0.48, 0.22, 0.30]))

            mins_before = int(rng.exponential(180)) + 5
            upd_dt = ko_dt - timedelta(minutes=mins_before)
            pred_id += 1
            predictions.append({
                "id": pred_id,
                "user_id": u["user_id"],
                "match_id": m["match_id"],
                "pick": pick,
                "points_awarded": 10 if pick == real_pick else 0,
                "updated_at": upd_dt.strftime("%Y-%m-%d %H:%M:%S"),
            })
    predictions_df = pd.DataFrame(predictions)

    # 6. FANTASY ARENA (v1.4: colonna formation nello snapshot di giornata)
    slot_keys = ["POR-1", "DIF-1", "DIF-2", "DIF-3", "CEN-1", "CEN-2", "ATT-1", "ATT-2", "JOL-1", "JOL-2"]
    active_squads = {}
    md_snapshot_rows = []
    squads_table_rows = []
    squad_players_rows = []

    min_player_price = float(active_players_df["fantasy_price"].min())

    def build_valid_squad(archetype: str, fav_team_id: int) -> dict:
        for _ in range(100):
            chosen = {}
            used_ids = set()
            total_cost = 0.0
            valid = True

            for idx_sk, sk in enumerate(slot_keys):
                req_role = sk.split("-")[0]
                remaining_after = len(slot_keys) - idx_sk - 1
                max_affordable = round(100.0 - total_cost - (remaining_after * min_player_price), 1)

                pool = active_players_df[
                    (~active_players_df["player_id"].isin(used_ids))
                    & (active_players_df["fantasy_price"] <= max_affordable)
                    ].copy()

                if req_role == "JOL":
                    pool = pool[pool["role"] != "POR"]
                else:
                    pool = pool[pool["role"] == req_role]

                if pool.empty:
                    valid = False
                    break

                ovr_arr = pool["fantasy_ovr"].to_numpy(dtype=float)
                price_arr = pool["fantasy_price"].to_numpy(dtype=float)
                team_arr = pool["team_id"].to_numpy(dtype=int)

                if archetype == "analyst":
                    w = (ovr_arr / price_arr) ** 3
                elif archetype == "fan" and fav_team_id > 0:
                    w = np.where(team_arr == fav_team_id, 4.0, 1.0) * (ovr_arr ** 2)
                else:
                    w = ovr_arr ** 1.5

                w = np.array(w, dtype=float, copy=True)
                w = w / w.sum()
                pick_row = pool.iloc[int(rng.choice(len(pool), p=w))]
                pid_sel = int(pick_row["player_id"])
                chosen[sk] = pid_sel
                used_ids.add(pid_sel)
                total_cost = round(total_cost + float(pick_row["fantasy_price"]), 1)

            if valid and len(chosen) == len(slot_keys) and total_cost <= 100.0:
                return chosen
        raise RuntimeError("Impossibile generare una rosa entro il budget 100")

    stats_with_md = stats_df.merge(matches_df[["match_id", "matchday"]], on="match_id")
    pts_lookup = stats_with_md.groupby(["matchday", "player_id"])["fantasy_points"].sum().to_dict()

    for md in range(1, 7):
        md_ko = datetime.strptime(
            matches_df[matches_df["matchday"] == md]["kickoff_at"].min(), "%Y-%m-%d %H:%M:%S"
        ).replace(tzinfo=UTC)

        for u in users:
            uid = u["user_id"]
            if md == 1:
                if rng.random() > 0.85:
                    continue
                active_squads[uid] = build_valid_squad(u["archetype"], u["fav_team_id"])
            elif uid in active_squads:
                change_prob = {"analyst": 0.70, "fan": 0.30, "casual": 0.08}[u["archetype"]]
                if rng.random() < change_prob:
                    active_squads[uid] = build_valid_squad(u["archetype"], u["fav_team_id"])
            else:
                continue

            locked_dt = md_ko - timedelta(minutes=int(rng.integers(10, 300)))
            for sk, pid_sel in active_squads[uid].items():
                md_snapshot_rows.append({
                    "season_year": SEASON_YEAR,
                    "matchday": md,
                    "user_id": uid,
                    "slot_key": sk,
                    "player_id": pid_sel,
                    "formation": "3-2-2-2",
                    "points_earned": round(float(pts_lookup.get((md, pid_sel), 0.0)), 1),
                    "locked_at": locked_dt.strftime("%Y-%m-%d %H:%M:%S"),
                })

    for uid, slots in active_squads.items():
        squads_table_rows.append({
            "user_id": uid,
            "formation": "3-2-2-2",
            "updated_at": base_kickoff.strftime("%Y-%m-%d %H:%M:%S"),
        })
        for sk, pid_sel in slots.items():
            squad_players_rows.append({"user_id": uid, "slot_key": sk, "player_id": pid_sel})

    fantasy_squads_df = pd.DataFrame(squads_table_rows)
    fantasy_squad_players_df = pd.DataFrame(squad_players_rows)
    fantasy_md_df = pd.DataFrame(md_snapshot_rows)

    # 7. VOTAZIONI MVP MULTI-ROUND (v1.4: poll_key round 1 vs round 2 + is_archived)
    mvp_rows = []
    vote_id = 0
    pop_map = teams_df.set_index("team_id")["popularity"].to_dict()
    p_team_map = active_players_df.set_index("player_id")["team_id"].to_dict()

    for idx_m, m in enumerate(matches):
        mid_val = m["match_id"]
        c1, c2 = sorted(match_top2_candidates[mid_val])
        ko_dt = datetime.strptime(m["kickoff_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)

        # Simuliamo un reset sondaggio (round 2) su 2 partite per collaudare il filtro is_archived = 0
        rounds = [(1, 1), (2, 0)] if idx_m in (0, 5) else [(1, 0)]

        for rnd, archived_flag in rounds:
            if rnd == 1:
                poll_key = hashlib.md5(f"m{mid_val}_{c1}_{c2}".encode()).hexdigest()
            else:
                poll_key = hashlib.md5(f"m{mid_val}_r{rnd}_{c1}_{c2}".encode()).hexdigest()

            voters = rng.choice(users_df["user_id"].values, size=int(rng.integers(45, 110)), replace=False)
            for uid in voters:
                vote_id += 1
                fav_t = int(users_df.loc[users_df["user_id"] == uid, "fav_team_id"].iloc[0])
                t1, t2 = int(p_team_map[c1]), int(p_team_map[c2])
                if fav_t == t1:
                    chosen_mvp = c1
                elif fav_t == t2:
                    chosen_mvp = c2
                else:
                    w1, w2 = pop_map[t1], pop_map[t2]
                    chosen_mvp = int(rng.choice([c1, c2], p=[w1 / (w1 + w2), w2 / (w1 + w2)]))

                voted_dt = ko_dt + timedelta(minutes=90 + (rnd - 1) * 30 + int(rng.integers(1, 55)))
                mvp_rows.append({
                    "id": vote_id,
                    "poll_key": poll_key,
                    "match_id": mid_val,
                    "user_id": int(uid),
                    "player_id": chosen_mvp,
                    "is_archived": archived_flag,
                    "created_at": voted_dt.strftime("%Y-%m-%d %H:%M:%S"),
                })
    mvp_votes_df = pd.DataFrame(mvp_rows)

    # 8. ANALYTICS PWA (v1.4: tutti i 6 eventi whitelistati in app.php / ladi-app.js)
    interactions = []
    iid = 0
    pages = [
        ("/", "home"),
        ("/predictor/", "predictor"),
        ("/fantasy/", "fantasy"),
        ("/classifica/", "classifica"),
        ("/partite/", "partite"),
        ("/diretta/", "diretta"),
    ]
    for day_offset in range(25):
        day_dt = base_kickoff + timedelta(days=day_offset)
        n_sessions = int(rng.integers(60, 180)) if day_offset % 4 == 0 else int(rng.integers(25, 65))
        for s in range(n_sessions):
            s_hash = hashlib.sha256(f"sess:{day_offset}:{s}".encode()).hexdigest()
            t_cur = day_dt + timedelta(minutes=int(rng.integers(0, 300)))
            chosen_indices = rng.choice(len(pages), size=int(rng.integers(1, 5)), replace=False)

            for idx_p in chosen_indices:
                p_url, sec = pages[int(idx_p)]
                iid += 1
                interactions.append({
                    "id": iid,
                    "event_type": "page_view",
                    "page_url": p_url,
                    "section": sec,
                    "session_hash": s_hash,
                    "duration_seconds": 0,
                    "created_at": t_cur.strftime("%Y-%m-%d %H:%M:%S"),
                })
                if rng.random() < 0.35:
                    iid += 1
                    interactions.append({
                        "id": iid,
                        "event_type": "cta_click",
                        "page_url": p_url,
                        "section": sec,
                        "session_hash": s_hash,
                        "duration_seconds": 0,
                        "created_at": (t_cur + timedelta(seconds=8)).strftime("%Y-%m-%d %H:%M:%S"),
                    })
                t_cur += timedelta(seconds=int(rng.integers(15, 180)))

            # Funnel installazione PWA: install_prompt -> install_start -> installed
            if rng.random() < 0.40:
                iid += 1
                interactions.append({
                    "id": iid,
                    "event_type": "install_prompt",
                    "page_url": "/",
                    "section": "home",
                    "session_hash": s_hash,
                    "duration_seconds": 0,
                    "created_at": t_cur.strftime("%Y-%m-%d %H:%M:%S"),
                })
                if rng.random() < 0.45:
                    iid += 1
                    interactions.append({
                        "id": iid,
                        "event_type": "install_start",
                        "page_url": "/",
                        "section": "home",
                        "session_hash": s_hash,
                        "duration_seconds": 0,
                        "created_at": (t_cur + timedelta(seconds=3)).strftime("%Y-%m-%d %H:%M:%S"),
                    })
                    if rng.random() < 0.78:
                        iid += 1
                        interactions.append({
                            "id": iid,
                            "event_type": "installed",
                            "page_url": "/",
                            "section": "home",
                            "session_hash": s_hash,
                            "duration_seconds": 0,
                            "created_at": (t_cur + timedelta(seconds=9)).strftime("%Y-%m-%d %H:%M:%S"),
                        })

            iid += 1
            interactions.append({
                "id": iid,
                "event_type": "session_end",
                "page_url": "/",
                "section": "home",
                "session_hash": s_hash,
                "duration_seconds": int(rng.integers(30, 600)),
                "created_at": t_cur.strftime("%Y-%m-%d %H:%M:%S"),
            })
    interactions_df = pd.DataFrame(interactions)

    # Salvataggio completo in DuckDB
    con = duckdb.connect(db_path)
    tables_map = {
        "ladi_teams": teams_df,
        "ladi_players": players_df,
        "ladi_matches": matches_df,
        "ladi_player_match_stats": stats_df,
        "ladi_fantasy_squads": fantasy_squads_df,
        "ladi_fantasy_squad_players": fantasy_squad_players_df,
        "ladi_fantasy_matchday_squads": fantasy_md_df,
        "ladi_predictions": predictions_df,
        "ladi_mvp_votes": mvp_votes_df,
        "ladi_interactions": interactions_df,
        "ladi_analytics_users": users_df,
    }
    for name, df in tables_map.items():
        con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM df")
        print(f"[SIM v1.4] {name:30s} -> {len(df):6d} righe")

    con.execute("""
        CREATE OR REPLACE TABLE ladi_analytics_daily AS
        SELECT
            CAST(created_at AS DATE) AS day_date,
            event_type,
            section,
            MD5(page_url) AS page_hash,
            page_url,
            COUNT(*) AS events_count,
            COALESCE(SUM(duration_seconds), 0) AS total_duration
        FROM ladi_interactions
        GROUP BY 1, 2, 3, 4, 5
    """)
    con.close()
    print(f"\nSimulazione v1.4 completata in: {db_path}")


if __name__ == "__main__":
    run_simulation()