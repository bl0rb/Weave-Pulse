import type { gaps as de } from '../de/gaps';

export const gaps: Record<keyof typeof de, string> = {
  title: 'Knowledge gaps',
  description: 'Questions Weave could not answer, or not answer well, by knowledge space.',

  'kind.no_context': 'No knowledge found',
  'kind.clarify': 'Asked to clarify',
  'kind.negative': 'Rated negatively',

  'groups.title': 'By knowledge space',
  'groups.hint':
    'Change in share compared with {from} to {to}. Answers from several knowledge spaces count in each of them. Groups below {min} answers are hidden, and so are values that would allow conclusions about so few answers.',
  'groups.ofRatings': '{share} of {n} ratings',
  'groups.collection': 'Knowledge space',
  'groups.completed': 'Completed',
  'groups.empty': 'No answers in this period',
  'groups.showAll': 'Show all knowledge spaces',
  'groups.showAnswers': '{value} – {kind} in {collection}: show answers',
  'groups.noAnalytics':
    'Counts and trends by knowledge space need a token with access to analytics. The answers below are still complete.',

  'change.none': 'no comparison',
  'change.suppressed': 'comparison hidden',

  'trend.title': 'Trend',
  'trend.titleCollection': 'Trend in {collection}',
  'trend.hint.day': 'Count per day',
  'trend.hint.week': 'Count per week',
  'trend.hint.month': 'Count per month',

  'answers.title': 'Answers to review',
  'answers.titleCollection': 'Answers to review in {collection}',
  'answers.hint': 'Newest first, without benchmark answers',
  'answers.kind': 'Type of gap',
  'answers.time': 'Time',
  'answers.bot': 'Bot',
  'answers.collections': 'Knowledge spaces',
  'answers.outcome': 'Outcome',
  'answers.rating': 'Rating',
  'answers.sources': 'Sources found',
  'answers.open': 'Open answer from {time}',
  'answers.empty': 'Nothing to review',
  'answers.emptyHint': 'No answers match this selection.',
};
