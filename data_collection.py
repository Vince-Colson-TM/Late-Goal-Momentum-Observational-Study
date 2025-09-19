#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Added-Time Momentum Study (Understat, free web pages)

What it does
------------
- Pulls all matches for a given league & season from Understat.
- For each match, downloads shot-level data and detects added-time (>=90') goals.
- Builds a per-team, per-match dataset with a "late_goal_category" column:
  ["ScoredLate", "ConcededLate", "None"]
- Looks up each team's *next* league match to compute "next_match_points".
- Saves a clean CSV for analysis.

Usage
-----
python added_time_momentum_understat.py --league EPL --season 2023 --out data.csv

Leagues (Understat codes)
-------------------------
EPL, La_liga, Bundesliga, Serie_A, Ligue_1, RFPL, Primeira, Eredivisie
(Other leagues may exist; check the Understat site if needed.)

Notes
-----
- Understat pages embed JSON in JS variables. We parse that safely.
- Be polite: the script sleeps briefly between requests.
- This script is for educational research; check Understat's robots.txt/ToS for scraping policies.
"""

import argparse
import json
import re
import time
from typing import Dict, Tuple

import pandas as pd
import requests

UNDERSTAT_BASE = "https://understat.com"


def fetch(url: str, headers: dict = None, retry: int = 3, sleep: float = 1.0) -> str:
    """HTTP GET with simple retry and polite delay."""
    if headers is None:
        headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        }
    for i in range(retry):
        resp = requests.get(url, headers=headers, timeout=30)
        if resp.status_code == 200 and resp.text:
            time.sleep(sleep)
            return resp.text
        time.sleep(1 + i)
    resp.raise_for_status()
    return resp.text


def _extract_json_block(html: str, var_name: str) -> str:
    """Extract a JSON block embedded in a JS variable."""
    # Find the line with the variable
    for line in html.split('\n'):
        if var_name in line and 'JSON.parse' in line:
            # Extract content between single quotes
            m = re.search(r"JSON\.parse\('([^']+)'\)", line)
            if m:
                raw = m.group(1)
                # Use codecs to properly handle unicode escapes
                import codecs
                decoded = codecs.decode(raw, 'unicode_escape')
                return decoded

    # Fallback to original patterns
    pattern = rf"var\s+{re.escape(var_name)}\s*=\s*JSON\.parse\('([^']+)'\);"
    m = re.search(pattern, html, flags=re.DOTALL)
    if not m:
        pattern2 = rf"var\s+{re.escape(var_name)}\s*=\s*(\{{.*?\}}|\[.*?\]);"
        m2 = re.search(pattern2, html, flags=re.DOTALL)
        if not m2:
            raise ValueError(f"Could not find JSON variable '{var_name}' in page.")
        raw = m2.group(1)
        return raw

    raw = m.group(1)
    import codecs
    decoded = codecs.decode(raw, 'unicode_escape')
    return decoded


def parse_json_var(html: str, var_name: str):
    """Parse a JS-embedded JSON var into Python object."""
    raw = _extract_json_block(html, var_name)
    return json.loads(raw)


def get_league_matches(league_code: str, season: int) -> pd.DataFrame:
    """Extract match data from Understat league page."""
    url = f"{UNDERSTAT_BASE}/league/{league_code}/{season}"
    html = fetch(url)

    # The data is now in datesData variable
    matches = parse_json_var(html, "datesData")

    if not matches:
        raise ValueError("Could not extract match data from datesData")

    df = pd.DataFrame(matches)
    df["match_id"] = df["id"].astype(int)
    df["date"] = pd.to_datetime(df["datetime"]).dt.tz_localize(None)
    df["home_team"] = df["h"].apply(lambda d: d.get("title"))
    df["away_team"] = df["a"].apply(lambda d: d.get("title"))

    # Handle the new goals format (dict with 'h' and 'a' keys)
    df["h_goals"] = df["goals"].apply(lambda g: int(g.get("h", 0)) if isinstance(g, dict) else None)
    df["a_goals"] = df["goals"].apply(lambda g: int(g.get("a", 0)) if isinstance(g, dict) else None)

    return df[["match_id", "date", "home_team", "away_team", "h_goals", "a_goals"]].sort_values("date").reset_index(drop=True)


def get_match_shots(match_id: int) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Extract shot data from Understat match page."""
    url = f"{UNDERSTAT_BASE}/match/{match_id}"
    html = fetch(url)
    shots = parse_json_var(html, "shotsData")
    h = pd.DataFrame(shots.get("h", []))
    a = pd.DataFrame(shots.get("a", []))
    for df in (h, a):
        if not df.empty:
            if "minute" in df.columns:
                df["minute"] = pd.to_numeric(df["minute"], errors="coerce")
            if "xG" in df.columns:
                df["xG"] = pd.to_numeric(df["xG"], errors="coerce")
    return h, a


def detect_added_time_goals_for_match(match_id: int) -> Dict[str, bool]:
    h, a = get_match_shots(match_id)

    def get_late_goals_with_timing(df):
        """Get late goals with their exact timing"""
        if df is None or df.empty:
            return []
        mask = (df["result"] == "Goal") & (df["minute"].fillna(0) >= 90)
        late_goals = df[mask]
        return [(row["minute"]) for _, row in late_goals.iterrows()]

    home_late_goals = get_late_goals_with_timing(h)
    away_late_goals = get_late_goals_with_timing(a)

    return {
        "home_scored_late": len(home_late_goals) > 0,
        "away_scored_late": len(away_late_goals) > 0,
        "home_conceded_late": len(away_late_goals) > 0,
        "away_conceded_late": len(home_late_goals) > 0,
        "home_late_goal_times": home_late_goals,
        "away_late_goal_times": away_late_goals,
    }


def analyze_late_goal_impact(match_row, late_flags) -> str:
    """
    Determine if a late goal was decisive in changing the match outcome.

    Categories:
    - "DecisiveWin": Late goal turned draw/loss into win
    - "DecisiveDrawScored": Team scored late equalizer
    - "DecisiveDrawConceded": Team conceded late equalizer
    - "DecisiveLoss": Late goal conceded turned win/draw into loss
    - "NonDecisive": Late goal but didn't change outcome
    - "None": No late goals
    """
    h_goals = match_row["h_goals"]
    a_goals = match_row["a_goals"]
    match_id = int(match_row["match_id"])

    flags = late_flags.get(match_id, {})

    home_late_times = flags.get("home_late_goal_times", [])
    away_late_times = flags.get("away_late_goal_times", [])

    if not home_late_times and not away_late_times:
        return "None"

    # Simulate the score progression to see if late goals were decisive
    # We'll check if removing the late goals would change the final outcome

    # Count late goals
    home_late_count = len(home_late_times)
    away_late_count = len(away_late_times)

    # Score before late goals
    h_score_before = h_goals - home_late_count
    a_score_before = a_goals - away_late_count

    # Determine outcomes
    def get_outcome(h, a):
        if h > a:
            return "home_win"
        elif a > h:
            return "away_win"
        else:
            return "draw"

    outcome_before = get_outcome(h_score_before, a_score_before)
    outcome_after = get_outcome(h_goals, a_goals)

    # Check if outcome changed
    if outcome_before != outcome_after:
        # Late goal(s) were decisive
        if outcome_after == "home_win":
            return "DecisiveWin"  # Home team won because of late goal
        elif outcome_after == "away_win":
            return "DecisiveLoss"  # Home team lost because of late goal conceded
        else:  # outcome_after == "draw"
            if outcome_before == "home_win":
                return "DecisiveDrawConceded"  # Home was winning, late goal made it draw
            else:  # outcome_before == "away_win"
                return "DecisiveDrawScored"  # Home was losing, late goal made it draw
    else:
        return "NonDecisive"  # Late goal but outcome unchanged


def build_team_match_panel(matches_df: pd.DataFrame) -> pd.DataFrame:
    home = matches_df.rename(columns={
        "home_team": "team",
        "away_team": "opponent",
        "h_goals": "goals_for",
        "a_goals": "goals_against",
    }).copy()
    home["venue"] = "Home"

    away = matches_df.rename(columns={
        "away_team": "team",
        "home_team": "opponent",
        "a_goals": "goals_for",
        "h_goals": "goals_against",
    }).copy()
    away["venue"] = "Away"

    cols = ["match_id", "date", "team", "opponent", "venue", "goals_for", "goals_against"]
    panel = pd.concat([home[cols], away[cols]], ignore_index=True)
    panel["points"] = panel.apply(
        lambda r: 3 if r["goals_for"] > r["goals_against"] else (1 if r["goals_for"] == r["goals_against"] else 0),
        axis=1
    )
    return panel.sort_values(["team", "date"]).reset_index(drop=True)


def label_late_goal_category(panel: pd.DataFrame, late_flags_by_match: Dict[int, Dict[str, bool]]) -> pd.DataFrame:
    def cat_for_row(row):
        # Get the match data for analysis
        match_id = int(row["match_id"])

        # Create a temporary match row for analysis
        match_row = {
            "match_id": match_id,
            "h_goals": row["goals_for"] if row["venue"] == "Home" else row["goals_against"],
            "a_goals": row["goals_against"] if row["venue"] == "Home" else row["goals_for"]
        }

        # Get the decisive impact analysis
        impact = analyze_late_goal_impact(match_row, late_flags_by_match)

        # Map the impact to team perspective
        if row["venue"] == "Home":
            if impact == "DecisiveWin":
                return "DecisiveWin"
            elif impact == "DecisiveDrawScored":
                return "DecisiveDrawScored"
            elif impact == "DecisiveDrawConceded":
                return "DecisiveDrawConceded"
            elif impact == "DecisiveLoss":
                return "DecisiveLoss"
            elif impact == "NonDecisive":
                return "NonDecisive"
        else:  # Away team
            if impact == "DecisiveWin":
                return "DecisiveLoss"  # Home won, so away lost
            elif impact == "DecisiveDrawScored":
                return "DecisiveDrawConceded"  # Home scored draw, away conceded draw
            elif impact == "DecisiveDrawConceded":
                return "DecisiveDrawScored"  # Home conceded draw, away scored draw
            elif impact == "DecisiveLoss":
                return "DecisiveWin"  # Home lost, so away won
            elif impact == "NonDecisive":
                return "NonDecisive"

        return "None"

    panel["late_goal_category"] = panel.apply(cat_for_row, axis=1)
    return panel


def add_next_match_points(panel: pd.DataFrame) -> pd.DataFrame:
    panel = panel.sort_values(["team", "date"]).copy()
    panel["next_match_points"] = panel.groupby("team")["points"].shift(-1)
    panel["next_match_id"] = panel.groupby("team")["match_id"].shift(-1)
    panel["next_match_date"] = panel.groupby("team")["date"].shift(-1)
    return panel


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--league", type=str, default="EPL",
                    help="Understat league code, e.g., EPL, La_liga, Bundesliga, Serie_A, Ligue_1, RFPL, Primeira, Eredivisie")
    ap.add_argument("--season", type=int, required=True, help="Season key on Understat (e.g., 2023 for 2023/24)")
    ap.add_argument("--out", type=str, default="added_time_momentum.csv", help="Output CSV path")
    ap.add_argument("--max_matches", type=int, default=0, help="For testing: limit number of matches (0 = all)")
    ap.add_argument("--sleep", type=float, default=0.8, help="Sleep seconds between web requests")
    args = ap.parse_args()

    print(f"[INFO] Fetching league matches: league={args.league}, season={args.season}")
    matches_df = get_league_matches(args.league, args.season)

    if args.max_matches and args.max_matches > 0:
        matches_df = matches_df.head(args.max_matches).copy()
        print(f"[INFO] Limiting to first {args.max_matches} matches for testing.")

    print(f"[INFO] Total matches found: {len(matches_df)}")

    late_flags_by_match: Dict[int, Dict[str, bool]] = {}
    for i, mid in enumerate(matches_df["match_id"].tolist(), 1):
        try:
            flags = detect_added_time_goals_for_match(int(mid))
            late_flags_by_match[int(mid)] = flags
        except Exception as e:
            print(f"[WARN] match_id={mid}: {e}")
            late_flags_by_match[int(mid)] = {
                "home_scored_late": False,
                "away_scored_late": False,
                "home_conceded_late": False,
                "away_conceded_late": False
            }
        if i % 20 == 0:
            print(f"[INFO] Processed {i}/{len(matches_df)} matches...")

    print("[INFO] Building team-match panel...")
    panel = build_team_match_panel(matches_df)
    panel = label_late_goal_category(panel, late_flags_by_match)
    panel = add_next_match_points(panel)

    print("[INFO] Late goal categories distribution:")
    print(panel["late_goal_category"].value_counts().to_string())

    out = args.out
    panel.to_csv(out, index=False)
    print(f"[DONE] Saved dataset to: {out}")
    print("Columns:", ", ".join(panel.columns))


if __name__ == "__main__":
    main()
