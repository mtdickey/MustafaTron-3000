"""Median games and pairwise schedule swaps over completed regular-season weeks."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import combinations_with_replacement, groupby, product
from statistics import median

from mustafatron.model import Game, Result, Season
from mustafatron.stats.weeks import week_scores


@dataclass(frozen=True)
class ScenarioRecord:
    wins: int = 0
    losses: int = 0
    ties: int = 0

    @property
    def win_pct(self) -> float:
        games = self.wins + self.losses + self.ties
        return (self.wins + self.ties / 2) / games if games else 0.0

    def __add__(self, other: "ScenarioRecord") -> "ScenarioRecord":
        return ScenarioRecord(self.wins + other.wins, self.losses + other.losses, self.ties + other.ties)

    def with_result(self, result: Result) -> "ScenarioRecord":
        return self + ScenarioRecord(int(result == "W"), int(result == "L"), int(result == "T"))


def compare(points: float, opponent: float) -> Result:
    return "W" if points > opponent else "L" if points < opponent else "T"


@dataclass(frozen=True)
class ScoredWeek:
    week: int
    games: list[Game]
    scores: dict[str, float]
    median_score: float


def completed_weeks(season: Season) -> list[ScoredWeek]:
    """The league plays single-week regular-season matchups. Wait for the whole field to finish."""
    groups = defaultdict(list)
    for game in season.games:
        if not game.is_playoff and not season.settings.is_playoffs(game.week):
            groups[game.week].append(game)
    by_period = defaultdict(dict)
    for score in week_scores(season):
        by_period[score.period][score.manager_id] = score.points
    weeks = []
    managers = {team.manager_id for team in season.teams}
    for week, games in sorted(groups.items()):
        if not all(g.final for g in games):
            continue
        (period,) = season.settings.scoring_periods(week)
        scores = by_period[period]
        if scores.keys() == managers and len(games) * 2 == len(managers):
            weeks.append(ScoredWeek(week, games, scores, median(scores.values())))
    return weeks


@dataclass(frozen=True)
class MedianLine:
    manager: str
    actual: ScenarioRecord
    median: ScenarioRecord
    combined: ScenarioRecord
    actual_rank: int
    combined_rank: int
    week_result: Result


@dataclass(frozen=True)
class MedianTable:
    week: int
    median_score: float
    rows: list[MedianLine]


def _ranks(keys: dict[str, tuple[float, float]]) -> dict[str, int]:
    order = sorted(keys, key=keys.__getitem__, reverse=True)
    ranks = {}
    for i, mid in enumerate(order):
        ranks[mid] = ranks[order[i - 1]] if i and keys[mid] == keys[order[i - 1]] else i + 1
    return ranks


def median_tables(weeks: Iterable[ScoredWeek]) -> dict[int, MedianTable]:
    actual = defaultdict(ScenarioRecord)
    bonus = defaultdict(ScenarioRecord)
    points = defaultdict(float)
    tables = {}
    for w in weeks:
        weekly = {m: compare(score, w.median_score) for m, score in w.scores.items()}
        for g in w.games:
            for m in (g.home_id, g.away_id):
                actual[m] = actual[m].with_result(g.result_for(m))
                bonus[m] = bonus[m].with_result(weekly[m])
                points[m] += w.scores[m]
        combined = {m: actual[m] + bonus[m] for m in actual}
        ranks = _ranks({m: (rec.win_pct, round(points[m], 2)) for m, rec in actual.items()})
        new_ranks = _ranks({m: (rec.win_pct, round(points[m], 2)) for m, rec in combined.items()})
        rows = [
            MedianLine(m, actual[m], bonus[m], combined[m], ranks[m], new_ranks[m], weekly[m])
            for m in sorted(actual, key=lambda m: (new_ranks[m], m))
        ]
        tables[w.week] = MedianTable(w.week, w.median_score, rows)
    return tables


@dataclass(frozen=True)
class MedianTotals:
    median: ScenarioRecord
    combined: ScenarioRecord


def career_medians(tables: Iterable[MedianTable]) -> dict[str, MedianTotals]:
    bonus = defaultdict(ScenarioRecord)
    combined = defaultdict(ScenarioRecord)
    for table in tables:
        for row in table.rows:
            bonus[row.manager] += row.median
            combined[row.manager] += row.combined
    return {m: MedianTotals(bonus[m], combined[m]) for m in combined}


def playoff_field(
    ranks: dict[str, tuple[float, float]], divisions: dict[str, int], spots: int
) -> tuple[set[str], set[str]]:
    """Guaranteed qualifiers and unresolved qualifiers, allowing every tied division winner."""
    leaders = []
    for division in sorted(set(divisions.values())):
        members = [m for m in ranks if divisions[m] == division]
        best = max(ranks[m] for m in members)
        leaders.append([m for m in members if ranks[m] == best])

    certain = set(ranks)
    possible = set()
    for winners in product(*leaders):
        # Division winners first, then wild cards. Within each group use record and points.
        priority = {m: (m in winners, ranks[m]) for m in ranks}
        order = sorted(ranks, key=priority.__getitem__, reverse=True)
        remaining = spots
        qualified = set()
        for _, group in groupby(order, key=priority.__getitem__):
            tied = set(group)
            if remaining <= 0:
                break
            possible.update(tied)
            if len(tied) <= remaining:
                qualified.update(tied)
            remaining -= len(tied)
        certain.intersection_update(qualified)
    return certain, possible - certain


@dataclass(frozen=True)
class ScheduleRow:
    manager: str
    records: list[ScenarioRecord]
    best: ScenarioRecord
    worst: ScenarioRecord
    qualifying: int
    tied_at_cutoff: int


@dataclass(frozen=True)
class ScheduleGrid:
    week: int
    schedules: list[str]
    rows: list[ScheduleRow]


def swapped_records(weeks: list[ScoredWeek], a: str, b: str) -> dict[str, ScenarioRecord]:
    """Move A and B into each other's fixtures. Every manager keeps their own score."""
    swap = {a: b, b: a}
    records = defaultdict(ScenarioRecord)
    for w in weeks:
        for g in w.games:
            home, away = swap.get(g.home_id, g.home_id), swap.get(g.away_id, g.away_id)
            if {home, away} == {g.home_id, g.away_id}:
                home_result, away_result = g.result_for(home), g.result_for(away)
            else:
                home_result = compare(w.scores[home], w.scores[away])
                away_result = compare(w.scores[away], w.scores[home])
            records[home] = records[home].with_result(home_result)
            records[away] = records[away].with_result(away_result)
    return records


def schedule_grid(season: Season, weeks: list[ScoredWeek]) -> ScheduleGrid | None:
    if not weeks:
        return None
    divisions = {t.manager_id: t.division_id for t in season.teams}
    managers = sorted(divisions)
    points = {m: round(sum(w.scores[m] for w in weeks), 2) for m in managers}
    cells = defaultdict(dict)
    qualifying = defaultdict(int)
    unresolved = defaultdict(int)
    for a, b in combinations_with_replacement(managers, 2):
        records = swapped_records(weeks, a, b)
        ranks = {m: (rec.win_pct, points[m]) for m, rec in records.items()}
        field, tied = playoff_field(ranks, divisions, season.settings.playoff_team_count)
        for team, schedule in [(a, b)] if a == b else [(a, b), (b, a)]:
            cells[team][schedule] = records[team]
            qualifying[team] += team in field
            unresolved[team] += team in tied
    rows = []
    for m in managers:
        values = [cells[m][schedule] for schedule in managers]
        best = max(values, key=lambda r: r.win_pct)
        worst = min(values, key=lambda r: r.win_pct)
        rows.append(ScheduleRow(m, values, best, worst, qualifying[m], unresolved[m]))
    return ScheduleGrid(weeks[-1].week, managers, rows)
