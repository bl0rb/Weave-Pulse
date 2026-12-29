from bisect import bisect_left, insort
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import date
from functools import reduce
from itertools import accumulate, chain, combinations, islice, pairwise, product
from operator import add, sub
from struct import pack
from typing import NamedTuple

BOT = 'bot'
COLLECTION = 'collection'
METADATA_KEY = 'metadata_key'
METADATA_VALUE = 'metadata_value'
DIMENSIONS = (BOT, COLLECTION, METADATA_KEY, METADATA_VALUE)

DAY_CUT_WEIGHT = 1
WEEK_CUT_WEIGHT = 10**5
MONTH_CUT_WEIGHT = 10**9
LANE_BITS = 32
MAX_VALUES_WITH_TIME_CUTS = 250

Condition = tuple[str, str]
Conditions = tuple[Condition, ...]


class PopulationRow(NamedTuple):
    day: date
    bot: str
    collections: frozenset[str]
    metadata: frozenset[str] | None


Member = tuple[int, PopulationRow, int]
Series = tuple[int, ...]


class Guard(NamedTuple):
    counts: Series
    mixing: Series | None = None


def total(first: Sequence[int], second: Sequence[int]) -> Series:
    return tuple(map(add, first, second))


def difference(first: Sequence[int], second: Sequence[int]) -> Series:
    return tuple(map(sub, first, second))


def cut_weight(before: date, after: date) -> int:
    weight = DAY_CUT_WEIGHT
    if before.isocalendar()[:2] != after.isocalendar()[:2]:
        weight += WEEK_CUT_WEIGHT
    if (before.year, before.month) != (after.year, after.month):
        weight += MONTH_CUT_WEIGHT
    return weight


def without_implied_key(conditions: Iterable[Condition]) -> Conditions:
    remaining = tuple(conditions)
    if any(dimension == METADATA_VALUE for dimension, _ in remaining):
        return tuple(condition for condition in remaining if condition[0] != METADATA_KEY)
    return remaining


def packed(values: Sequence[int]) -> int:
    return int.from_bytes(pack(f'<{len(values)}I', *values), 'little')


def protected_cuts(guards: Sequence[Guard], weights: Sequence[int | None], minimum: int) -> list[int]:
    whole_range = len(weights) + 1
    unmixed = (0,) * whole_range
    guards = list(dict.fromkeys(guards)) or [Guard(unmixed)]
    counts, mixing = (
        list(accumulate(map(packed, zip(*series)), initial=0))
        for series in ([guard.counts for guard in guards], [guard.mixing or unmixed for guard in guards])
    )
    ones = packed((1,) * len(guards))
    threshold = ones * minimum
    flags = ones << LANE_BITS - 1

    def is_blocked(start: int, end: int) -> bool:
        inside = counts[end] - counts[start] | flags
        mixed = mixing[end] - mixing[start] | flags
        return bool(inside - ones & ~(inside - threshold) & ~(mixed - threshold) & flags)

    candidates = [(0, 0)]
    previous: dict[int, int] = {}
    for end, weight in enumerate((*weights, 0), start=1):
        if weight is None:
            continue
        for score, start in reversed(candidates):
            if not is_blocked(start, end):
                previous[end] = start
                insort(candidates, (score + weight, end))
                break
    if whole_range not in previous:
        raise ValueError('the whole range is not publishable')
    cuts = [whole_range]
    while cuts[-1] > 0:
        cuts.append(previous[cuts[-1]])
    return cuts[::-1]


class PopulationDisclosure:
    def __init__(self, rows: Mapping[PopulationRow, int], metadata_key: str | None, minimum: int) -> None:
        self._metadata_key = metadata_key
        self._minimum = minimum
        self._days = sorted({row.day for row in rows})
        day_index = {day: index for index, day in enumerate(self._days)}
        self._members: list[Member] = [(day_index[row.day], row, count) for row, count in rows.items()]
        self._splits: dict[tuple[Conditions, str], dict[str, list[Member]]] = {}
        self._sizes: dict[Conditions, list[int]] = {}
        self._series: dict[Conditions, Series] = {}
        self._value_series: dict[tuple[Conditions, str], dict[str, Series]] = {}
        self._part_series: dict[tuple[Conditions, str], dict[frozenset[str], Series]] = {}
        self._single_value_series: dict[tuple[Conditions, str], list[Series]] = {}
        self._rankings: dict[str, dict[str, int]] = {}
        self._publishable: dict[Conditions, bool] = {}
        self._cuts: dict[Conditions, frozenset[int] | None] = {}
        self._periods = self._total_periods()
        self._empty: Series = (0,) * (len(self._periods) - 1)
        self._period_of_day = [
            period for period, (start, end) in enumerate(pairwise(self._periods)) for _ in range(start, end)
        ]

    def is_hidden(self, conditions: Conditions, start: date | None, end: date | None) -> bool:
        first = 0 if start is None else bisect_left(self._days, start)
        last = len(self._days) if end is None else bisect_left(self._days, end)
        sizes = self._cumulative_sizes(conditions)
        size = sizes[last] - sizes[first]
        if size == 0:
            return False
        if size < self._minimum:
            return True
        if first == 0 and last == len(self._days):
            return not self._is_publishable(conditions)
        cuts = self._protected_cuts(conditions)
        return cuts is None or first not in cuts or last not in cuts

    def _values(self, row: PopulationRow, dimension: str) -> frozenset[str]:
        if dimension == BOT:
            return frozenset((row.bot,))
        if dimension == COLLECTION:
            return row.collections
        if row.metadata is None:
            return frozenset()
        return frozenset((self._metadata_key,)) if dimension == METADATA_KEY else row.metadata

    def _split(self, conditions: Conditions, dimension: str) -> dict[str, list[Member]]:
        if (conditions, dimension) not in self._splits:
            split: dict[str, list[Member]] = defaultdict(list)
            for member in self._region(conditions):
                for value in self._values(member[1], dimension):
                    split[value].append(member)
            self._splits[conditions, dimension] = dict(split)
        return self._splits[conditions, dimension]

    def _region(self, conditions: Conditions) -> list[Member]:
        if not conditions:
            return self._members
        dimension, value = conditions[-1]
        return self._split(conditions[:-1], dimension).get(value, [])

    def _cumulative_sizes(self, conditions: Conditions) -> list[int]:
        if conditions not in self._sizes:
            per_day = [0] * len(self._days)
            for day, _, count in self._region(conditions):
                per_day[day] += count
            self._sizes[conditions] = list(accumulate(per_day, initial=0))
        return self._sizes[conditions]

    def _total_periods(self) -> list[int]:
        sizes = self._cumulative_sizes(())
        if sizes[-1] < self._minimum:
            return [0, len(self._days)]
        weights = [cut_weight(before, after) for before, after in pairwise(self._days)]
        return protected_cuts([Guard(difference(sizes[1:], sizes))], weights, self._minimum)

    def _ranking(self, dimension: str) -> dict[str, int]:
        if dimension not in self._rankings:
            sizes = {
                value: sum(count for *_, count in members) for value, members in self._split((), dimension).items()
            }
            ordered = sorted(sizes, key=lambda value: (-sizes[value], value))
            self._rankings[dimension] = {value: rank for rank, value in enumerate(ordered)}
        return self._rankings[dimension]

    def _count_by_period(self, members: Iterable[Member]) -> Series:
        series = list(self._empty)
        for day, _, count in members:
            series[self._period_of_day[day]] += count
        return tuple(series)

    def _region_series(self, conditions: Conditions) -> Series:
        if conditions not in self._series:
            self._series[conditions] = self._count_by_period(self._region(conditions))
        return self._series[conditions]

    def _series_by_value(self, conditions: Conditions, dimension: str) -> dict[str, Series]:
        if (conditions, dimension) not in self._value_series:
            self._value_series[conditions, dimension] = {
                value: self._count_by_period(members) for value, members in self._split(conditions, dimension).items()
            }
        return self._value_series[conditions, dimension]

    def _series_by_part(self, conditions: Conditions, dimension: str) -> dict[frozenset[str], Series]:
        if (conditions, dimension) not in self._part_series:
            parts: dict[frozenset[str], list[Member]] = defaultdict(list)
            for member in self._region(conditions):
                parts[self._values(member[1], dimension)].append(member)
            self._part_series[conditions, dimension] = {
                part: self._count_by_period(members) for part, members in parts.items()
            }
        return self._part_series[conditions, dimension]

    def _series_with_one_of_the_largest(self, conditions: Conditions, dimension: str, rank: int) -> Series:
        if (conditions, dimension) not in self._single_value_series:
            ranking = self._ranking(dimension)
            changes = [list(self._empty) for _ in ranking]
            for day, row, count in self._region(conditions):
                ranks = sorted(ranking[value] for value in self._values(row, dimension))
                period = self._period_of_day[day]
                if ranks:
                    changes[ranks[0]][period] += count
                if len(ranks) > 1:
                    changes[ranks[1]][period] -= count
            self._single_value_series[conditions, dimension] = list(accumulate(map(tuple, changes), total))
        return self._single_value_series[conditions, dimension][rank]

    def _is_publishable(self, conditions: Conditions) -> bool:
        if not conditions:
            return self._cumulative_sizes(())[-1] >= self._minimum
        if conditions not in self._publishable:
            self._slice_guards(conditions)
        return self._publishable[conditions]

    def _slice_guards(self, conditions: Conditions) -> list[Guard] | None:
        relevant: dict[Guard, None] = {}
        for guard in chain(self._value_guards(conditions), self._overlap_guards(conditions)):
            if min(filter(None, guard.counts), default=self._minimum) >= self._minimum:
                continue
            if 0 < sum(guard.counts) < self._minimum and (
                guard.mixing is None or sum(guard.mixing) < self._minimum
            ):
                self._publishable[conditions] = False
                return None
            relevant[guard] = None
        self._publishable[conditions] = True
        return list(relevant)

    def _value_guards(self, conditions: Conditions) -> Iterator[Guard]:
        used = {dimension for dimension, _ in conditions}
        for index, condition in enumerate(conditions):
            dimension, value = condition
            others = conditions[:index] + conditions[index + 1 :]
            ranking = self._ranking(dimension)
            for flags in product((True, False), repeat=len(others)):
                excluded = {other[0] for other, chosen in zip(others, flags) if not chosen}
                if METADATA_KEY in excluded and METADATA_VALUE in used - excluded:
                    continue
                kept = [
                    (sign, without_implied_key(other for other, chosen in zip(others, choice) if chosen))
                    for choice in product((False, True), repeat=len(others))
                    if all(chosen or not flag for chosen, flag in zip(choice, flags))
                    for sign in ((-1) ** sum(chosen and not flag for chosen, flag in zip(choice, flags)),)
                ]
                matching = [
                    (sign, without_implied_key(entry for entry in conditions if entry in region or entry == condition))
                    for sign, region in kept
                ]

                def signed(regions: list[tuple[int, Conditions]], read: Callable[[Conditions], Series]) -> Series:
                    return reduce(
                        lambda series, entry: (total if entry[0] > 0 else difference)(series, read(entry[1])),
                        regions[1:],
                        read(regions[0][1]),
                    )

                context = signed(kept, self._region_series)
                matched = signed(matching, self._region_series)
                single = signed(
                    kept,
                    lambda region: self._series_with_one_of_the_largest(region, dimension, ranking[value]),
                )
                yield Guard(difference(context, single))
                for larger in islice(ranking, ranking[value]):

                    def read_larger(region: Conditions) -> Series:
                        return self._series_by_value(region, dimension).get(larger, self._empty)

                    present = signed(kept, read_larger)
                    both = signed(matching, read_larger)
                    disagreement = total(difference(matched, both), difference(present, both))
                    yield Guard(present)
                    yield Guard(disagreement)
                    yield Guard(difference(context, disagreement))

    def _overlap_guards(self, conditions: Conditions) -> Iterator[Guard]:
        depth = max(DIMENSIONS.index(dimension) for dimension, _ in conditions)
        chosen = without_implied_key(conditions)
        inside = self._region_series(chosen)
        for size in range(len(conditions)):
            for relaxed in combinations(conditions, size):
                excluded = difference(self._region_series(without_implied_key(relaxed)), inside)
                if not any(excluded):
                    continue
                yield Guard(tuple(map(min, inside, excluded)))
                lifted = {dimension for dimension, _ in set(conditions) - set(relaxed)}
                for dimension in (BOT, COLLECTION):
                    if dimension in lifted or DIMENSIONS.index(dimension) >= depth:
                        continue
                    inside_parts = self._series_by_part(chosen, dimension)
                    sides = [
                        (inside_part, difference(part_series, inside_part))
                        for part, part_series in self._series_by_part(without_implied_key(relaxed), dimension).items()
                        for inside_part in (inside_parts.get(part, self._empty),)
                    ]
                    mixing = tuple(sum(column) for column in zip(*(map(min, *side) for side in sides)))
                    for side in sides:
                        for series in side:
                            yield Guard(series, mixing)

    def _protected_cuts(self, conditions: Conditions) -> frozenset[int] | None:
        if not conditions:
            return frozenset(self._periods)
        if conditions not in self._cuts:
            self._cuts[conditions] = self._slice_cuts(conditions)
        return self._cuts[conditions]

    def _slice_cuts(self, conditions: Conditions) -> frozenset[int] | None:
        if self._publishable.get(conditions) is False:
            return None
        guards = self._slice_guards(conditions)
        if guards is None:
            return None
        if len(conditions) == 1:
            dimension, value = conditions[0]
            ranking = self._ranking(dimension)
            if ranking[value] >= MAX_VALUES_WITH_TIME_CUTS:
                return frozenset((0, len(self._days)))
            parents = [((dimension, larger),) for larger in islice(ranking, ranking[value])]
        else:
            parents = [conditions[:index] + conditions[index + 1 :] for index in range(len(conditions))]
        allowed = self._protected_cuts(())
        for parent in parents:
            parent_cuts = self._protected_cuts(parent)
            if parent_cuts is not None:
                allowed &= parent_cuts
        weights = [
            cut_weight(self._days[start - 1], self._days[start]) if start in allowed else None
            for start in self._periods[1:-1]
        ]
        return frozenset(self._periods[cut] for cut in protected_cuts(guards, weights, self._minimum))
