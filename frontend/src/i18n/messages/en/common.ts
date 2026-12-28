import type { common as de } from '../de/common';

export const common: Record<keyof typeof de, string> = {
  appTitle: 'Weave Pulse',
  appDescription: 'Answer quality and benchmarks for Weave',
  language: 'Language',
  'language.auto': 'Auto',
  'language.autoHint': 'Use the browser language',
  'language.de': 'Deutsch',
  'language.en': 'English',
  loading: 'Loading …',
  retry: 'Try again',
  cancel: 'Cancel',
  close: 'Close',
  back: 'Back',
  all: 'All',
  yes: 'Yes',
  no: 'No',
  unknown: 'Unknown',
  empty: 'No entries',
  noCollection: 'No knowledge space',
  reset: 'Reset filters',

  'hint.recallFirst':
    'Share of expected sources that are ranked first. A question with several expected sources cannot reach 100%.',
  'hint.recall': 'Share of expected sources found among the first {k} hits. 100% means all were found.',
  'hint.median': 'Half of the answers were faster, half were slower.',
  'hint.p95': '95% of the answers were at least this fast. Reveals slow outliers.',
  'hint.measuredCases': 'Questions for which search and chat were measured without an error.',
  'hint.runCoverage': 'Share of the question set that was measured without an error.',
  'hint.outcomeAccuracy':
    'Share of questions where the bot reacted as expected, for example by answering or by reporting that no knowledge was found. Whether the answer is factually right is not checked.',
  'hint.sample': 'Number of questions the value is based on.',
  'hint.requests': 'All production requests in the period, including failed and cancelled ones.',
  'hint.clarify': 'Share of completed answers in which the bot asked a question back.',
  'hint.noContext': 'Share of completed answers for which Weave found no matching knowledge.',
  'hint.positive': 'Share of ratings that say “Helpful”.',
  'hint.feedbackCoverage':
    'Share of ratable answers that were actually rated. With few ratings, the rating shares say little.',
  'hint.ttft':
    'Time until the first piece of the answer appears. Only measured for answers that are streamed.',
  'hint.hit1One': 'Is the very first hit an expected source? 100% means yes, 0% means no.',
  'hint.mrr':
    'How high the first expected source ranks: first place gives 1, second 0.5, fourth 0.25, not found 0. Averaged over the questions with expected sources.',
  'hint.mrrOne':
    'How high the first expected source ranks: first place gives 1, second 0.5, fourth 0.25, not found 0.',
  'hint.hit1': 'Share of questions with expected sources whose very first hit is one of them.',
  'hint.comparableCases':
    'Questions with expected sources for which every source found has a stable ID. Only they can count towards the ranking metrics; single values may rest on fewer questions, see n.',
  'hint.minCoverage': 'At least this share of questions must be comparable. Below that, a comparison cannot pass.',
  'hint.pairedCases':
    'Questions that are the same in both runs and were measured. Only they count in the comparison. If there are fewer than required, the comparison cannot pass.',
  'hint.regressed': 'Questions whose expected outcome or a ranking metric is worse than in the baseline run.',
  'hint.incomplete': 'Questions for which a required measurement is missing in one of the runs.',
  'hint.improved': 'Questions where at least one value is better and none is worse than in the baseline run.',
  'hint.unchanged': 'Questions whose outcome and ranking metrics stayed the same.',
  'hint.citation':
    'Share of answered questions whose answer cites at least one source. Answers without sources or without citation information are left out.',
  'hint.latency': 'Time from the question to the complete answer.',
  'hint.searchLatency': 'Time taken by the search alone.',
  'hint.quantiles': 'P50: half were faster. P95: 95% were at least this fast.',
  'hint.tokens':
    'Usage of the language model. Input: everything sent to the model. Output: everything it generated, including intermediate steps such as rephrasing the question.',
  'hint.inputTokens':
    'Everything sent to the language model: question, instructions and sources, including intermediate steps.',
  'hint.outputTokens':
    'Everything the language model generated, including intermediate steps such as rephrasing the question.',
  'hint.gapNoContext':
    'Completed answers for which Weave found no matching knowledge. Below: share and change from the previous period.',
  'hint.gapClarify':
    'Completed answers in which the bot asked a question back. Below: share and change from the previous period.',
  'hint.gapNegative':
    'Ratings that say “Wrong” or “Outdated”. Below: share of all ratings and change from the previous period.',
  'hint.citedSources': 'Number of the sources found that are cited in the answer.',

  'kpi.sample': 'n = {n}',
  'kpi.noData': 'No data in this period',

  suppressed: 'Hidden',
  'suppressed.note': 'Protects small groups (below {min})',
  'suppressed.hint':
    'Hidden to protect small groups: there are fewer than {min} answers, or the value would allow conclusions about so few answers.',

  'pagination.label': 'Pages',
  'pagination.page': 'Page {page}',
  'pagination.previous': 'Previous',
  'pagination.next': 'Next',

  'filters.label': 'Filters',
  'filters.installation': 'Installation',
  'filters.range': 'Period',
  'filters.range.this-week': 'This week',
  'filters.range.last-week': 'Last week',
  'filters.range.this-month': 'This month',
  'filters.range.last-month': 'Last month',
  'filters.range.last-3-months': 'Last 3 months',
  'filters.range.custom': 'Custom period',
  'filters.from': 'From',
  'filters.to': 'To',
  'filters.utcDays': 'Days in UTC',
  'filters.bot': 'Bot',
  'filters.botExact': 'Bot ID (exact)',
  'filters.collection': 'Knowledge space',
  'filters.metadataKey': 'Metadata',
  'filters.metadataValue': 'Value',
  'filters.anyValue': 'Any value',

  'chart.table': 'Show as table',
  'chart.period': 'Period',
  'chart.noData': 'No data for this period',
  'chart.suppressedLegend': 'Hidden (protects small groups)',
  'chart.hiddenSeries': '{name}: hidden',
  'chart.gapLegend': 'Single value hidden',
  'chart.partialLegend': 'Incomplete period',
  'chart.partialPeriod': '{period} (incomplete)',
  'chart.keyboardHint': 'Use the arrow keys to step through the values',

  'answerStatus.completed': 'Completed',
  'answerStatus.failed': 'Failed',
  'answerStatus.cancelled': 'Cancelled',

  'outcome.answered': 'Answered',
  'outcome.clarify': 'Clarification',
  'outcome.no_context': 'No knowledge found',
  'outcome.refused': 'Refused',
  'outcome.other': 'Other',

  'rating.helpful': 'Helpful',
  'rating.wrong': 'Wrong',
  'rating.outdated': 'Outdated',

  'reason.incorrect': 'Incorrect content',
  'reason.incomplete': 'Incomplete',
  'reason.outdated_source': 'Outdated source',
  'reason.missing_source': 'Missing source',
  'reason.irrelevant': 'Not relevant',
  'reason.other': 'Other',

  'runStatus.queued': 'Queued',
  'runStatus.running': 'Running',
  'runStatus.completed': 'Completed',
  'runStatus.failed': 'Failed',
  'runStatus.cancelled': 'Cancelled',

  'runResult.pass': 'Passed',
  'runResult.regression': 'Regression',
  'runResult.inconclusive': 'Inconclusive',

  'caseStatus.regressed': 'Regressed',
  'caseStatus.incomplete': 'Incomplete',
  'caseStatus.improved': 'Improved',
  'caseStatus.unchanged': 'Unchanged',

  'checkStatus.pending': 'Pending',
  'checkStatus.running': 'Running',
  'checkStatus.completed': 'Checked',
  'checkStatus.failed': 'Failed',

  'channel.chat': 'Chat',
  'channel.chat_stream': 'Chat (stream)',
  'channel.openai': 'OpenAI interface',
  'channel.openai_stream': 'OpenAI interface (stream)',

  'error.title': 'That did not work',
  'error.unexpected': 'Unexpected error.',
  'error.generic': 'Unexpected error (status {status}).',
  'error.network_error': 'Weave Pulse cannot be reached right now. Please check your connection.',
  'error.api_unreachable': 'The Pulse service is not responding.',
  'error.unavailable': 'The data store is currently unavailable.',
  'error.session_expired': 'Your session has expired. Please sign in again.',
  'error.scope_required': 'This token does not have permission for that.',
  'error.content_scope_required': 'This token may not read content.',
  'error.installation_forbidden': 'This token is not valid for this installation.',
  'error.installation_required': 'Please select an installation.',
  'error.invalid_range': 'The start of the period must be before its end.',
  'error.metadata_key_required': 'The metadata value needs a key.',
  'error.invalid_cursor': 'This page is no longer valid. Please start from the beginning.',
  'error.not_found': 'Not found.',
  'error.validation_error': 'The input is invalid.',
  'error.too_large': 'The data is too large.',
  'error.golden_set_not_found': 'This version of the question set does not exist.',
  'error.golden_set_conflict': 'This version already exists with different content.',
  'error.golden_set_in_use':
    'A run with this version is queued or running. Please wait for it to finish or stop it.',
  'error.golden_set_used_elsewhere':
    'Other installations have runs with this version. Only a token that is valid for all installations can delete it.',
  'error.too_many_group_values':
    'This metadata key has too many different values for a breakdown. Please group differently; single values can be entered in the filter above.',
  'error.group_by_conflict':
    'Grouping by knowledge space is not possible while a knowledge space is set in the filter.',
  'error.report_not_found': 'This report link is no longer active.',
  'error.too_many_reports': 'This run already has 20 active links. Please revoke one first.',
  'error.run_not_found': 'This run was not found.',
  'error.run_finished': 'This run has already finished.',
  'error.run_not_completed': 'Both runs must be completed.',
  'error.unknown_target': 'No Weave target is configured for this installation.',
  'error.missing_baseline': 'Please select a baseline run.',
  'error.baseline_not_found': 'The baseline run was not found.',
  'error.invalid_baseline':
    'The baseline must be another completed run of the same installation and question set.',
  'error.cross_site_request': 'The request came from another site and was rejected.',
  'error.insecure_connection': 'Signing in is only possible over HTTPS or locally via localhost.',
  'error.invalid_token': 'The token is invalid, expired or revoked.',
  'error.no_view_scope': 'This token has no read permission for this interface.',
  'error.session_not_configured': 'Sign-in is not configured on this server.',
};
