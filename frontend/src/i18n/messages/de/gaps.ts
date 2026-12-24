export const gaps = {
  title: 'Wissenslücken',
  description: 'Fragen, die Weave nicht oder nicht gut beantworten konnte, geordnet nach Wissensbereich.',

  'kind.no_context': 'Kein Wissen gefunden',
  'kind.clarify': 'Rückfrage gestellt',
  'kind.negative': 'Negativ bewertet',

  'groups.title': 'Nach Wissensbereich',
  'groups.hint':
    'Veränderung des Anteils gegenüber {from} bis {to}. Antworten aus mehreren Bereichen zählen in jedem davon. Ausgeblendet werden Gruppen unter {min} Antworten und Werte, die Rückschlüsse auf so wenige Antworten zuließen.',
  'groups.ofRatings': '{share} von {n} Bewertungen',
  'groups.collection': 'Wissensbereich',
  'groups.completed': 'Abgeschlossen',
  'groups.empty': 'Keine Antworten in diesem Zeitraum',
  'groups.showAll': 'Alle Bereiche zeigen',
  'groups.showAnswers': '{value} – {kind} in {collection}: Antworten zeigen',
  'groups.noAnalytics':
    'Anzahl und Entwicklung je Wissensbereich brauchen ein Token mit Zugriff auf Auswertungen. Die Antworten unten sind trotzdem vollständig.',

  'change.none': 'kein Vergleich',
  'change.suppressed': 'Vergleich ausgeblendet',

  'trend.title': 'Entwicklung',
  'trend.titleCollection': 'Entwicklung in {collection}',
  'trend.hint.day': 'Anzahl je Tag',
  'trend.hint.week': 'Anzahl je Woche',
  'trend.hint.month': 'Anzahl je Monat',

  'answers.title': 'Zu prüfende Antworten',
  'answers.titleCollection': 'Zu prüfende Antworten in {collection}',
  'answers.hint': 'Neueste zuerst, ohne Benchmark-Antworten',
  'answers.kind': 'Art der Lücke',
  'answers.time': 'Zeitpunkt',
  'answers.bot': 'Bot',
  'answers.collections': 'Wissensbereiche',
  'answers.outcome': 'Ergebnis',
  'answers.rating': 'Bewertung',
  'answers.sources': 'Gefundene Quellen',
  'answers.open': 'Antwort vom {time} öffnen',
  'answers.empty': 'Keine offenen Fälle',
  'answers.emptyHint': 'Für diese Auswahl gibt es keine passenden Antworten.',
} as const;
