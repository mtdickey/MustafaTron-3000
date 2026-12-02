from collections import Counter
from dataclasses import replace

import pytest

from mustafatron.model import Game
from mustafatron.stats.scenarios import (
    ScenarioRecord,
    career_medians,
    completed_weeks,
    median_tables,
    playoff_field,
    schedule_grid,
    swapped_records,
)


@pytest.mark.parametrize("year", range(2015, 2026))
def test_original_schedule_reproduces_espn(player_league, year):
    season = player_league.seasons[year]
    weeks = completed_weeks(season)
    assert len(weeks) == season.settings.regular_season_matchups
    grid = schedule_grid(season, weeks)
    teams = {t.manager_id: t for t in season.teams}
    ranks = {}
    for row in grid.rows:
        team = teams[row.manager]
        diagonal = row.records[grid.schedules.index(row.manager)]
        assert diagonal == ScenarioRecord(team.wins, team.losses, team.ties)
        points = sum(w.scores[row.manager] for w in weeks)
        assert round(points, 2) == team.points_for
        ranks[row.manager] = (diagonal.win_pct, round(points, 2))
        assert len(row.records) == season.settings.team_count
        assert all(r.wins + r.losses + r.ties == len(weeks) for r in row.records)
        assert 0 <= row.qualifying + row.tied_at_cutoff <= len(teams)
    spots = season.settings.playoff_team_count
    assert playoff_field(ranks, {m: t.division_id for m, t in teams.items()}, spots) == (
        {m for m, t in teams.items() if t.playoff_seed <= spots},
        set(),
    )


def test_median_snapshots_and_careers(player_league):
    weeks = completed_weeks(player_league.seasons[2015])
    table = median_tables(weeks)[3]
    assert table == median_tables(weeks[:3])[3]
    assert table.median_score == 92
    assert Counter(r.week_result for r in table.rows) == {"W": 4, "T": 2, "L": 4}
    assert all(r.combined.wins + r.combined.losses + r.combined.ties == 6 for r in table.rows)
    end = median_tables(completed_weeks(player_league.seasons[2025]))[13]
    rich = next(r for r in end.rows if r.manager == "richardson")
    assert (rich.actual, rich.median, rich.combined) == (
        ScenarioRecord(8, 5),
        ScenarioRecord(11, 2),
        ScenarioRecord(19, 7),
    )
    assert end.rows[0].manager == "carpenter" and rich.combined_rank == 2
    old = next(r for r in table.rows if r.manager == "richardson")
    totals = career_medians([table, end])["richardson"]
    assert totals.median == rich.median + old.median
    assert totals.combined == rich.combined + old.combined


def test_partial_week_excluded(player_league):
    season = player_league.seasons[2025]
    games = [g for g in season.games if g.week <= 2]
    i = next(i for i, g in enumerate(games) if g.week == 2)
    games[i] = replace(games[i], final=False, winner_id=None)
    weeks = completed_weeks(replace(season, games=games))
    assert list(median_tables(weeks)) == [1]
    assert schedule_grid(season, weeks).week == 1
    assert schedule_grid(season, []) is None
    assert completed_weeks(replace(season, games=[g for g in games if g.week == 2][1:])) == []


def test_swap_changes_opponents_but_preserves_divisions(player_league):
    template = player_league.seasons[2016]
    teams = [
        replace(template.teams[i], manager_id=m, division_id=d)
        for i, (m, d) in enumerate([("a", 0), ("b", 1), ("c", 0), ("d", 1)])
    ]
    games = [
        Game(2016, 1, "NONE", "a", "c", 100, 90, True, "a", ((1, 100, 90),)),
        Game(2016, 1, "NONE", "b", "d", 80, 70, True, "b", ((1, 80, 70),)),
    ]
    season = replace(
        template,
        teams=teams,
        games=games,
        settings=replace(template.settings, playoff_team_count=2, team_count=4),
    )
    weeks = completed_weeks(season)
    original = swapped_records(weeks, "a", "a")
    swapped = swapped_records(weeks, "a", "b")
    assert original["c"].losses == 1 and swapped["c"].wins == 1
    assert original == swapped_records(weeks, "a", "c")  # Direct opponents still play each other.
    ranks = {m: (r.win_pct, weeks[0].scores[m]) for m, r in swapped.items()}
    divisions = {t.manager_id: t.division_id for t in teams}
    assert playoff_field(ranks, divisions, 2) == ({"a", "b"}, set())
    grid = schedule_grid(season, weeks)
    b = next(row for row in grid.rows if row.manager == "b")
    assert b.records == [
        ScenarioRecord(0, 1),
        ScenarioRecord(1, 0),
        ScenarioRecord(0, 1),
        ScenarioRecord(1, 0),
    ]
    assert b.qualifying == 4 and b.tied_at_cutoff == 0


def test_cutoff_ties_and_shared_ranks(player_league):
    ranks = {"a": (1, 100), "b": (1, 100), "c": (1, 100), "d": (0, 50)}
    divisions = {"a": 0, "b": 0, "c": 1, "d": 1}
    assert playoff_field(ranks, divisions, 2) == ({"c"}, {"a", "b"})
    assert playoff_field(ranks, divisions, 3) == ({"a", "b", "c"}, set())
    season = player_league.seasons[2025]
    tied_week = [
        replace(g, home_score=0, away_score=0, winner_id=None, period_scores=((1, 0, 0),))
        for g in season.games
        if g.week == 1
    ]
    rows = median_tables(completed_weeks(replace(season, games=tied_week)))[1].rows
    assert all(r.actual_rank == r.combined_rank == 1 and r.combined == ScenarioRecord(ties=2) for r in rows)
