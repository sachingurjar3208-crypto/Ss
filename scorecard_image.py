"""Full scorecards after an innings (drawn by tv_cards): batting_card(data), bowling_card(data) -> JPEG bytes.

data = {
  "team": "GoneWithTheWind", "bowling_team": "Sora", "innings": 1, "venue": "Bay Oval",
  "match_id": 211347, "runs": 186, "wickets": 9, "overs": "20.0", "max_overs": 20, "extras": 2,
  "batters": [{"name", "runs", "balls", "fours", "sixes", "how": "c Kohli b Jacks" | "not out" |
               "yet to bat", "impact": bool}],
  "bowlers": [{"name", "balls", "maidens", "dots", "runs", "wickets"}],
  "fow": [{"score": 22, "over": "2.4", "name": "Gavaskar"}],
  "target_line": "Sora need 187 off 120 balls",     # optional
}
    "theme": (style, image)                                    # the match's rcsb theme, optional
"""
from __future__ import annotations

from tv_cards import batting_card, bowling_card  # noqa: F401

SAMPLE = {
    "team": "GoneWithTheWind", "bowling_team": "Sora", "innings": 1, "venue": "Bay Oval",
    "match_id": 211347, "runs": 186, "wickets": 9, "overs": "20.0", "max_overs": 20, "extras": 2,
    "target_line": "Sora need 187 off 120 balls  ·  RRR 9.35",
    "batters": [
        {"name": "Sachin Tendulkar", "runs": 69, "balls": 29, "fours": 7, "sixes": 4, "how": "c Kohli b Jacks"},
        {"name": "Sunil Gavaskar", "runs": 8, "balls": 4, "fours": 2, "sixes": 0, "how": "c Zampa b Cummins"},
        {"name": "Virat Kohli", "runs": 0, "balls": 2, "fours": 0, "sixes": 0, "how": "c Kohli b Jacks"},
        {"name": "Shubman Gill", "runs": 14, "balls": 9, "fours": 2, "sixes": 0, "how": "c Hazlewood b Jacks"},
        {"name": "K Sangakkara", "runs": 32, "balls": 16, "fours": 3, "sixes": 2, "how": "c de Villiers b Stokes"},
        {"name": "Jacques Kallis", "runs": 3, "balls": 4, "fours": 0, "sixes": 0, "how": "lbw b Hazlewood"},
        {"name": "Don Bradman", "runs": 7, "balls": 7, "fours": 1, "sixes": 0, "how": "c Sharma b Green", "impact": True},
        {"name": "Zen Zhu", "runs": 18, "balls": 9, "fours": 1, "sixes": 1, "how": "b Jacks"},
        {"name": "Shaun Pollock", "runs": 27, "balls": 17, "fours": 2, "sixes": 1, "how": "st de Villiers b Zampa"},
        {"name": "Mitchell Starc", "runs": 3, "balls": 4, "fours": 0, "sixes": 0, "how": "not out"},
        {"name": "Shane Warne", "runs": 3, "balls": 2, "fours": 0, "sixes": 0, "how": "not out"},
    ],
    "bowlers": [
        {"name": "Josh Hazlewood", "balls": 18, "maidens": 0, "dots": 3, "runs": 28, "wickets": 1},
        {"name": "Pat Cummins", "balls": 18, "maidens": 0, "dots": 5, "runs": 40, "wickets": 1},
        {"name": "Will Jacks", "balls": 24, "maidens": 1, "dots": 7, "runs": 27, "wickets": 4},
        {"name": "Ben Stokes", "balls": 18, "maidens": 0, "dots": 3, "runs": 39, "wickets": 1},
        {"name": "Adam Zampa", "balls": 18, "maidens": 0, "dots": 2, "runs": 23, "wickets": 1},
        {"name": "Cameron Green", "balls": 24, "maidens": 0, "dots": 7, "runs": 29, "wickets": 1},
    ],
    "fow": [{"score": 22, "over": "2.4", "name": "Gavaskar"}, {"score": 25, "over": "3.1", "name": "Kohli"},
            {"score": 45, "over": "5.2", "name": "Gill"}, {"score": 117, "over": "11.3", "name": "Tendulkar"},
            {"score": 125, "over": "12.4", "name": "Sangakkara"}, {"score": 131, "over": "13.5", "name": "Kallis"},
            {"score": 135, "over": "14.2", "name": "Bradman"}, {"score": 175, "over": "18.1", "name": "Zhu"},
            {"score": 182, "over": "19.2", "name": "Pollock"}],
}

