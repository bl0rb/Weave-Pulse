import random
import tracemalloc
from collections import Counter
from datetime import date, timedelta
from itertools import combinations, product

import pytest

from app.services import disclosure
from app.services.disclosure import (
    BOT,
    COLLECTION,
    METADATA_KEY,
    METADATA_VALUE,
    PopulationDisclosure,
    PopulationRow,
)
from tests.conftest import new_uuid
from tests.test_analytics import (
    bot_failed,
    completed_event,
    feedback_event,
    ingest,
    is_hidden,
    reader,
    summary_ok,
)

TARGET = {'input_tokens': 777, 'output_tokens': 333, 'n': 1}
TARGET_EVENT = {'input_tokens': 777, 'output_tokens': 333, 'outcome': 'clarify', 'duration_ms': 98765}
COLLECTIONS = ('service', 'hr', 'legal')


def usual(count: int, **event) -> list[dict]:
    return [completed_event(**{'input_tokens': 10, 'output_tokens': 10, **event}) for _ in range(count)]


def target(**event) -> dict:
    return completed_event(**{**TARGET_EVENT, **event})


def at(day: str) -> dict:
    return {'occurred_at': f'{day}T10:00:00Z'}


def everything() -> str:
    return reader(allowed_collections=COLLECTIONS)


def combined_tokens(*signed_reports: tuple[int, dict]) -> dict | None:
    if any(is_hidden(report['tokens']) for _, report in signed_reports if 'suppressed' in report['tokens']):
        return None
    return {key: sum(sign * (report['tokens'][key] or 0) for sign, report in signed_reports) for key in TARGET}


def by_value(report: dict) -> dict[str, dict]:
    return {group['value']: group for group in report['groups']}


def by_start(report: dict) -> dict[str, dict]:
    return {bucket['period_start'][:10]: bucket for bucket in report['buckets']}


def test_shifting_the_time_window_does_not_isolate_an_answer(writer_token):
    ingest(
        writer_token,
        *usual(6, **at('2026-11-01')),
        target(occurred_at='2026-11-05T10:00:00Z'),
        *usual(6, **at('2026-11-10')),
    )
    token = everything()
    for first, second in (
        ('2026-11-05T10:00:00Z', '2026-11-05T10:00:01Z'),
        ('2026-11-05T00:00:00Z', '2026-11-06T00:00:00Z'),
    ):
        for boundary, sign in (('from', 1), ('to', -1)):
            reports = summary_ok(token, **{boundary: first}), summary_ok(token, **{boundary: second})
            assert combined_tokens((sign, reports[0]), (-sign, reports[1])) != TARGET
    assert summary_ok(token)['requests'] == 13


def test_time_windows_cover_whole_utc_days(writer_token):
    ids = [new_uuid() for _ in range(13)]
    ingest(
        writer_token,
        *(
            completed_event(answer_id=answer_id, occurred_at=f'2026-11-01T10:{minute:02d}:00Z', cited=minute != 6)
            for minute, answer_id in enumerate(ids)
        ),
        *(
            feedback_event(answer_id, rating='wrong' if minute == 6 else 'helpful', occurred_at='2026-11-01T12:00:00Z')
            for minute, answer_id in enumerate(ids)
        ),
    )
    token = everything()
    report = summary_ok(token, **{'from': '2026-11-01T10:06:00Z', 'to': '2026-11-01T10:07:00Z'})
    assert (report['from'], report['to']) == ('2026-11-01T00:00:00Z', '2026-11-02T00:00:00Z')
    assert report['requests'] == 13
    assert report['citation_rate']['n'] == report['positive_feedback_rate']['n'] == 13

    aligned = summary_ok(token, **{'from': '2026-11-01T00:00:00Z', 'to': '2026-11-02T00:00:00Z'})
    assert (aligned['from'], aligned['to']) == (report['from'], report['to'])
    offset = summary_ok(token, **{'from': '2026-11-01T01:30:00+02:00'})
    assert offset['from'] == '2026-10-31T00:00:00Z'


def test_periods_with_enough_answers_stay_selectable(writer_token):
    days = ['2026-11-02', '2026-11-03', '2026-11-04']
    ingest(writer_token, *(event for day in days for event in usual(5, **at(day))))
    token = everything()
    daily = summary_ok(token, granularity='day')
    assert [bucket['requests'] for bucket in daily['buckets']] == [5, 5, 5]
    window = summary_ok(token, **{'from': '2026-11-03T00:00:00Z', 'to': '2026-11-04T00:00:00Z'})
    assert window['requests'] == 5 and window['tokens']['n'] == 5


def test_sibling_filters_hide_the_same_values_as_the_grouping(writer_token):
    ingest(writer_token, *usual(6, bot_id='A'), *usual(6, bot_id='B'), target(bot_id='C'))
    token = everything()
    total = summary_ok(token)
    filtered = {bot: summary_ok(token, bot_id=bot) for bot in 'ABC'}
    assert combined_tokens((1, total), (-1, filtered['A']), (-1, filtered['B'])) is None
    assert total['requests'] == 13 and filtered['A']['requests'] == 6

    groups = by_value(summary_ok(token, group_by='bot'))
    for bot in 'ABC':
        assert groups[bot]['suppressed'] == filtered[bot]['suppressed']
        assert groups[bot]['tokens'] == filtered[bot]['tokens']


def test_siblings_with_different_windows_do_not_isolate_an_answer(writer_token):
    ingest(
        writer_token,
        *(event for bot in 'ABC' for event in usual(6, bot_id=bot, **at('2026-11-02'))),
        *(event for bot in 'AB' for event in usual(6, bot_id=bot, **at('2026-11-03'))),
        target(bot_id='C', **at('2026-11-03')),
        *usual(6, bot_id='C', **at('2026-11-04')),
    )
    token = everything()
    shifted = {'from': '2026-11-03T00:00:00Z'}
    total, first, second = (summary_ok(token, **shifted, **bot) for bot in ({}, {'bot_id': 'A'}, {'bot_id': 'B'}))
    later = summary_ok(token, bot_id='C', **{'from': '2026-11-04T00:00:00Z'})
    assert total['requests'] == 19
    assert combined_tokens((1, total), (-1, first), (-1, second), (-1, later)) is None


def test_combining_filters_on_two_dimensions_does_not_isolate_an_answer(writer_token):
    ingest(
        writer_token,
        *usual(5, bot_id='A', collection_scope=('service',)),
        *usual(5, bot_id='A', collection_scope=('hr',)),
        *usual(5, bot_id='B', collection_scope=('service',)),
        target(bot_id='B', collection_scope=('hr',)),
    )
    token = everything()
    total = summary_ok(token)
    bot = summary_ok(token, bot_id='A')
    collection = summary_ok(token, collection='service')
    both = summary_ok(token, bot_id='A', collection='service')
    assert combined_tokens((1, total), (-1, bot), (-1, collection), (1, both)) is None
    assert (total['requests'], bot['requests'], collection['requests']) == (16, 10, 10)
    assert both['suppressed'] is True


def test_a_bot_and_a_collection_with_almost_the_same_answers_are_not_both_visible(writer_token):
    ingest(
        writer_token,
        *usual(10, bot_id='A', collection_scope=('service',)),
        *usual(10, bot_id='B', collection_scope=('hr',)),
        target(bot_id='B', collection_scope=('service',)),
    )
    token = everything()
    bot, collection = summary_ok(token, bot_id='A'), summary_ok(token, collection='service')
    assert combined_tokens((1, collection), (-1, bot)) is None


def identified(events: list[dict]) -> list[dict]:
    for position, event in enumerate(events):
        event['data'].update(input_tokens=2**position, output_tokens=0)
    return events


def visible_answers(report: dict) -> set[int] | None:
    tokens = report['tokens']
    if tokens.get('suppressed'):
        return None
    members = {position for position in range(63) if (tokens['input_tokens'] or 0) >> position & 1}
    assert len(members) == tokens['n']
    return members


@pytest.mark.parametrize(
    'days',
    [
        {'2026-10-26': 5, '2026-10-28': 5, '2026-11-01': 1, '2026-11-02': 5, '2026-11-04': 5},
        {'2026-11-20': 10, '2026-11-29': 1, '2026-12-02': 5, '2026-12-05': 10},
    ],
)
def test_granularities_cannot_be_subtracted_from_each_other(writer_token, days):
    ingest(writer_token, *identified([event for day, count in days.items() for event in usual(count, **at(day))]))
    token = everything()
    reports = [summary_ok(token, granularity=granularity) for granularity in ('day', 'week', 'month')]
    visible = [visible_answers(block) for report in reports for block in (report, *report['buckets'])]
    visible = [members for members in visible if members is not None]
    assert len(visible) > len(reports)
    assert all(len(first ^ second) not in range(1, 5) for first in visible for second in visible)


@pytest.mark.parametrize('seed', range(6))
def test_no_two_visible_reports_differ_by_fewer_answers_than_the_minimum(writer_token, seed):
    choice = random.Random(seed)
    events = [
        completed_event(
            occurred_at=f'2026-11-{choice.choice((1, 2, 2, 3, 9, 30)):02d}T10:00:00Z',
            bot_id=choice.choice('AAAABBBC'),
            collection_scope=choice.choice((('service',), ('service',), ('hr',), ('service', 'hr'))),
            metadata={'region': choice.choice(('eu', 'eu', 'us', ['eu', 'us']))} if choice.random() < 0.8 else None,
        )
        for _ in range(60)
    ]
    ingest(writer_token, *identified(events))
    token = everything()
    filters = [
        {},
        {'bot_id': 'A'},
        {'collection': 'service'},
        {'bot_id': 'A', 'collection': 'service'},
        {'metadata_key': 'region'},
        {'metadata_key': 'region', 'metadata_value': 'eu'},
    ]
    windows = [
        {},
        {'from': '2026-11-02T00:00:00Z'},
        {'from': '2026-11-03T00:00:00Z'},
        {'to': '2026-11-09T00:00:00Z'},
        {'to': '2026-11-10T00:00:00Z'},
        {'from': '2026-11-02T00:00:00Z', 'to': '2026-11-30T00:00:00Z'},
    ]
    visible = set()
    for selection in filters:
        for window in windows:
            for granularity in ('day', 'month'):
                for group_by in ('bot',) if 'collection' in selection else ('bot', 'collection'):
                    report = summary_ok(token, **selection, **window, granularity=granularity, group_by=group_by)
                    for block in (report, *report['buckets'], *report['groups']):
                        members = visible_answers(block)
                        if members is not None:
                            visible.add(frozenset(members))
    assert len(visible) > 3
    assert all(len(first ^ second) not in range(1, 5) for first in visible for second in visible)


def test_overlapping_collection_groups_cannot_be_subtracted_from_the_total(writer_token):
    ingest(
        writer_token,
        *usual(6, collection_scope=('service',)),
        *usual(6, collection_scope=('service', 'hr')),
        target(collection_scope=('hr',)),
    )
    token = everything()
    report = summary_ok(token, group_by='collection')
    assert report['requests'] == 13
    assert is_hidden(by_value(report)['service']['tokens'])
    assert is_hidden(summary_ok(token, collection='service')['tokens'])


def test_overlapping_groups_do_not_count_as_cover_for_a_small_group(writer_token):
    ingest(
        writer_token,
        *usual(6, collection_scope=('service', 'legal')),
        *usual(4, collection_scope=('service',)),
        target(collection_scope=('hr',)),
    )
    groups = by_value(summary_ok(everything(), group_by='collection'))
    assert is_hidden(groups['hr']['tokens']) and is_hidden(groups['service']['tokens'])


def test_answers_with_several_metadata_values_are_not_isolated(writer_token):
    ingest(
        writer_token,
        *usual(6, metadata={'region': 'eu'}),
        *usual(6, metadata={'region': 'us'}),
        target(metadata={'region': ['eu', 'us']}),
    )
    token = everything()
    key = summary_ok(token, metadata_key='region', group_by='metadata')
    filtered = {value: summary_ok(token, metadata_key='region', metadata_value=value) for value in ('eu', 'us')}
    assert key['requests'] == 13
    for reports in (filtered, by_value(key)):
        assert combined_tokens((1, reports['eu']), (1, reports['us']), (-1, key)) is None


def test_bucket_of_a_filtered_report_cannot_be_subtracted(writer_token):
    ingest(
        writer_token,
        *usual(6, bot_id='A', **at('2026-11-01')),
        *usual(6, bot_id='A', **at('2026-11-02')),
        *usual(9, bot_id='B', **at('2026-11-01')),
        target(bot_id='B', **at('2026-11-02')),
    )
    token = everything()
    total = summary_ok(token, granularity='day')
    narrow = summary_ok(token, bot_id='A', granularity='day')
    assert (total['requests'], narrow['requests']) == (22, 12)
    assert [bucket['requests'] for bucket in total['buckets']] == [15, 7]
    assert combined_tokens((1, total['buckets'][1]), (-1, narrow['buckets'][1])) is None
    assert combined_tokens((1, narrow), (-1, narrow['buckets'][0])) is None


def test_group_of_a_filtered_report_cannot_be_subtracted(writer_token):
    ingest(
        writer_token,
        *usual(6, bot_id='A', collection_scope=('service',)),
        *usual(6, bot_id='B', collection_scope=('service',)),
        *usual(9, bot_id='A', collection_scope=('hr',)),
        target(bot_id='B', collection_scope=('hr',)),
    )
    token = everything()
    total = by_value(summary_ok(token, group_by='bot'))
    narrow = by_value(summary_ok(token, group_by='bot', collection='service'))
    assert (total['A']['requests'], total['B']['requests']) == (15, 7)
    assert combined_tokens((1, total['B']), (-1, narrow['B'])) is None


def test_counts_do_not_reveal_hidden_outcomes(writer_token):
    ingest(
        writer_token,
        *usual(6, bot_id='A'),
        target(bot_id='B'),
        *(bot_failed('B') for _ in range(5)),
    )
    token = everything()
    assert summary_ok(token)['clarify_rate'] == {'value': 1 / 7, 'n': 7}
    for bot in 'AB':
        report = summary_ok(token, bot_id=bot)
        assert report['requests'] == 6 and is_hidden(report['clarify_rate'])
        assert [report[key] for key in ('completed', 'failed', 'cancelled', 'answered')] == [None] * 4
        for key in ('citation_rate', 'feedback_coverage', 'latency_ms', 'ttft_ms', 'tokens'):
            assert is_hidden(report[key])


def test_counts_do_not_reveal_hidden_denominators(writer_token):
    rated = [new_uuid() for _ in range(6)]
    ingest(
        writer_token,
        *(event for answer_id in rated for event in usual(1, bot_id='A', answer_id=answer_id)),
        *usual(9, bot_id='B', input_tokens=None, output_tokens=None, cited=None),
        target(bot_id='B', outcome='answered'),
        *(feedback_event(answer_id, occurred_at='2026-12-01T12:00:00Z') for answer_id in rated[:4]),
    )
    report = summary_ok(everything(), bot_id='A')
    assert report['completed'] == report['answered'] == 6
    for cell, count in (
        ('tokens', 'token_usage_unknown'),
        ('citation_rate', 'citation_unknown'),
        ('positive_feedback_rate', 'feedback_unknown_rating'),
    ):
        assert is_hidden(report[cell]) and report[count] is None


def test_quantiles_need_enough_answers_on_each_side(writer_token):
    ingest(
        writer_token,
        *(completed_event(duration_ms=1000 + index, ttft_ms=100 + index) for index in range(5)),
        completed_event(duration_ms=98765, ttft_ms=4321),
    )
    token = everything()
    report = summary_ok(token, granularity='day', group_by='bot')
    for block in (report, report['buckets'][0], report['groups'][0]):
        for key in ('latency_ms', 'ttft_ms'):
            assert block[key] == {
                'median': None, 'median_suppressed': True, 'p95': None, 'p95_suppressed': True, 'n': 6,
            }

    ingest(writer_token, *(completed_event(duration_ms=2000 + index, ttft_ms=200) for index in range(73)))
    assert summary_ok(token)['latency_ms'] == {'median': 2034, 'p95': None, 'p95_suppressed': True, 'n': 79}
    ingest(writer_token, completed_event(duration_ms=2073, ttft_ms=200))
    assert summary_ok(token)['latency_ms'] == {'median': 2034.5, 'p95': 2070, 'n': 80}


MINIMUM = 5
FIRST_DAY, NEXT_MONTH = date(2026, 10, 26), date(2026, 11, 9)
KEY = (METADATA_KEY, 'key')


def population(*groups: tuple[int, date, str, str, str | None]) -> list[PopulationRow]:
    return [
        PopulationRow(day, bot, frozenset(collections), None if metadata is None else frozenset(metadata))
        for count, day, bot, collections, metadata in groups
        for _ in range(count)
    ]


def matches(row: PopulationRow, conditions, start: date | None, end: date | None) -> bool:
    values = {BOT: {row.bot}, COLLECTION: row.collections, METADATA_VALUE: row.metadata or ()}
    values[METADATA_KEY] = () if row.metadata is None else ('key',)
    return (
        all(value in values[dimension] for dimension, value in conditions)
        and (start is None or row.day >= start)
        and (end is None or row.day < end)
    )


def disclosure_of(rows: list[PopulationRow]) -> PopulationDisclosure:
    return PopulationDisclosure(Counter(rows), 'key', MINIMUM)


EVERYTHING = ((), None, None)
SMALL_DIFFERENCES = {
    'overlap_with_a_wider_report': (
        [(1, FIRST_DAY, 'A', 's', None), (4, FIRST_DAY, 'B', 's', None),
         (4, NEXT_MONTH, 'A', 's', None), (1, NEXT_MONTH, 'B', 's', None)],
        [(((BOT, 'B'),), None, None), ((), None, NEXT_MONTH)],
    ),
    'bot_and_collection_with_almost_the_same_answers': (
        [(5, FIRST_DAY, 'A', 's', None), (5, FIRST_DAY, 'B', 'h', None), (1, FIRST_DAY, 'C', 's', None)],
        [(((BOT, 'A'),), None, None), (((COLLECTION, 's'),), None, None)],
    ),
    'collection_and_metadata_value_with_almost_the_same_answers': (
        [(5, FIRST_DAY, 'A', 'hs', 'y'), (5, FIRST_DAY, 'A', 's', 'x'), (1, FIRST_DAY, 'A', 's', 'y')],
        [(((COLLECTION, 'h'),), None, None), ((KEY, (METADATA_VALUE, 'y')), None, None)],
    ),
    'metadata_value_within_one_of_two_overlapping_collections': (
        [(3, FIRST_DAY, 'A', 'hs', 'x'), (2, FIRST_DAY, 'A', 'hs', 'y'),
         (2, FIRST_DAY, 'A', 's', 'x'), (3, FIRST_DAY, 'A', 's', 'y')],
        [(((COLLECTION, 'h'), KEY), None, None),
         (((COLLECTION, 's'), KEY, (METADATA_VALUE, 'x')), None, None)],
    ),
    'two_collections_with_almost_the_same_answers': (
        [(1, FIRST_DAY, 'A', 'h', None), (4, FIRST_DAY, 'A', 'l', None),
         (4, FIRST_DAY, 'A', 'hs', None), (1, FIRST_DAY, 'A', 's', None)],
        [(((COLLECTION, 'h'),), None, None), (((COLLECTION, 's'),), None, None)],
    ),
    'two_collections_that_almost_cover_the_total': (
        [(3, FIRST_DAY, 'A', 'hl', None), (2, FIRST_DAY, 'A', 'hs', None),
         (2, FIRST_DAY, 'A', 'l', None), (3, FIRST_DAY, 'A', 's', None)],
        [EVERYTHING, (((COLLECTION, 'h'),), None, None), (((COLLECTION, 's'),), None, None)],
    ),
    'metadata_values_that_almost_cover_a_bot': (
        [(1, FIRST_DAY, 'A', 's', None), (5, FIRST_DAY, 'A', 's', 'x'), (5, FIRST_DAY, 'A', 's', 'y')],
        [(((BOT, 'A'),), None, None), ((KEY, (METADATA_VALUE, 'x')), None, None),
         ((KEY, (METADATA_VALUE, 'y')), None, None)],
    ),
    'collection_split_by_two_bots': (
        [(5, FIRST_DAY, 'A', 'hs', None), (1, FIRST_DAY, 'A', 'h', None), (4, FIRST_DAY, 'A', 's', None),
         (5, FIRST_DAY, 'B', 'hs', None), (5, FIRST_DAY, 'B', 'h', None)],
        [(((COLLECTION, 's'),), None, None), (((BOT, 'B'), (COLLECTION, 's')), None, None),
         (((BOT, 'A'),), None, None)],
    ),
    'bot_and_a_slice_outside_of_it': (
        [(5, FIRST_DAY, 'B', 'h', None), (1, FIRST_DAY, 'C', 'l', None), (5, FIRST_DAY, 'D', 's', None)],
        [EVERYTHING, (((BOT, 'D'), (COLLECTION, 's')), None, None), (((BOT, 'B'),), None, None)],
    ),
    'time_window_not_available_for_the_wider_report': (
        [(5, FIRST_DAY, 'A', 'h', None), (5, FIRST_DAY, 'A', 'hs', None), (1, FIRST_DAY, 'A', 's', None),
         (5, NEXT_MONTH, 'A', 'h', None), (5, NEXT_MONTH, 'A', 's', None)],
        [EVERYTHING, (((COLLECTION, 'h'),), None, None),
         (((BOT, 'A'), (COLLECTION, 's')), NEXT_MONTH, None)],
    ),
    'time_window_not_available_for_the_larger_sibling': (
        [(5, FIRST_DAY, 'A', 'h', None), (5, FIRST_DAY, 'A', 's', None), (5, NEXT_MONTH, 'A', 'hs', None),
         (5, NEXT_MONTH, 'A', 'h', None), (1, NEXT_MONTH, 'A', 's', None)],
        [(((BOT, 'A'),), None, None), (((BOT, 'A'), (COLLECTION, 'h')), None, None),
         (((BOT, 'A'), (COLLECTION, 's')), None, NEXT_MONTH)],
    ),
}


@pytest.mark.parametrize('name', sorted(SMALL_DIFFERENCES))
def test_reports_that_isolate_a_few_answers_are_not_all_visible(name):
    groups, reports = SMALL_DIFFERENCES[name]
    rows = population(*groups)
    first, *others = reports
    isolated = [row for row in rows if matches(row, *first) != sum(matches(row, *other) for other in others)]
    assert 0 < len(isolated) < MINIMUM
    assert all(sum(matches(row, *report) for row in rows) >= MINIMUM for report in reports)
    assert any(disclosure_of(rows).is_hidden(*report) for report in reports)


def random_population(choice: random.Random) -> list[PopulationRow]:
    days = [date(2026, 11, 1) + timedelta(days=choice.randint(0, 40)) for _ in range(choice.randint(1, 5))]
    return [
        PopulationRow(
            choice.choice(days),
            choice.choice('AAAABBC'),
            frozenset(choice.sample('shl', choice.choice((1, 1, 1, 2)))),
            None if choice.random() < 0.2 else frozenset(choice.sample('xyz', choice.choice((1, 1, 1, 2)))),
        )
        for _ in range(choice.randint(12, 60))
    ]


REQUESTABLE_CONDITIONS = [
    (
        *(((BOT, bot),) if bot else ()),
        *(((COLLECTION, collection),) if collection else ()),
        *((KEY, *((METADATA_VALUE, value) for value in values)) if values is not None else ()),
    )
    for bot, collection, values in product(
        (None, *'ABC'), (None, *'shl'), (None, '', 'x', 'y', 'z', 'xy', 'xz', 'yz')
    )
]


def visible_selections(rows: list[PopulationRow]) -> dict[int, tuple]:
    days = sorted({row.day for row in rows})[1:]
    windows = [(None, None), *((day, None) for day in days), *((None, day) for day in days), *combinations(days, 2)]
    members = {
        report: sum(1 << index for index, row in enumerate(rows) if matches(row, *report))
        for report in (
            *(((condition,), None, None) for conditions in REQUESTABLE_CONDITIONS for condition in conditions),
            *(((), *window) for window in windows),
        )
    }
    subject = disclosure_of(rows)
    visible = {}
    for conditions, window in product(REQUESTABLE_CONDITIONS, windows):
        selected = members[(), *window]
        for condition in conditions:
            selected &= members[(condition,), None, None]
        if selected and selected not in visible and not subject.is_hidden(conditions, *window):
            visible[selected] = (conditions, *window)
    return visible


def test_no_pair_of_visible_reports_differs_by_a_few_answers():
    pairs = 0
    for seed in range(400):
        visible = visible_selections(random_population(random.Random(seed)))
        for first, second in combinations(visible, 2):
            pairs += 1
            assert (first ^ second).bit_count() >= MINIMUM, (seed, visible[first], visible[second])
    assert pairs > 5000


def test_week_boundaries_are_preferred_over_more_day_boundaries():
    thursday, friday, monday, tuesday = (date(2026, 11, day) for day in (5, 6, 9, 10))
    subject = disclosure_of(population(
        *((count, day, 'A', 's', None) for count, day in ((5, thursday), (3, friday), (3, monday), (5, tuesday)))
    ))
    assert not subject.is_hidden((), monday, None) and not subject.is_hidden((), None, monday)
    assert subject.is_hidden((), friday, None) and subject.is_hidden((), tuesday, None)


def test_values_beyond_the_time_cut_limit_are_only_visible_for_the_whole_time(monkeypatch):
    rows = population(*((count, day, bot, 's', None) for bot, count in (('A', 9), ('B', 7))
                        for day in (FIRST_DAY, NEXT_MONTH)))

    def visible(bot: str) -> list[bool]:
        subject = disclosure_of(rows)
        return [not subject.is_hidden(((BOT, bot),), start, None) for start in (None, NEXT_MONTH)]

    assert (visible('A'), visible('B')) == ([True, True], [True, True])
    monkeypatch.setattr(disclosure, 'MAX_VALUES_WITH_TIME_CUTS', 1)
    assert (visible('A'), visible('B')) == ([True, True], [True, False])


def test_checking_a_year_of_answers_needs_little_memory():
    choice = random.Random(1)
    rows = [
        PopulationRow(
            date(2026, 1, 1) + timedelta(days=choice.randrange(365)),
            choice.choice('AB'),
            frozenset(choice.sample('cdefghij', choice.randint(1, 4))),
            frozenset(choice.choice('wxyz')),
        )
        for _ in range(12_000)
    ]
    tracemalloc.start()
    try:
        subject = disclosure_of(rows)
        for value in 'wxyz':
            subject.is_hidden(((BOT, 'A'), KEY, (METADATA_VALUE, value)), date(2026, 5, 3), date(2026, 7, 5))
        assert tracemalloc.get_traced_memory()[1] < 25_000_000
    finally:
        tracemalloc.stop()
