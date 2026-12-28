export const common = {
  appTitle: 'Weave Pulse',
  appDescription: 'Antwortqualität und Benchmarks für Weave',
  language: 'Sprache',
  'language.auto': 'Auto',
  'language.autoHint': 'Sprache des Browsers verwenden',
  'language.de': 'Deutsch',
  'language.en': 'English',
  loading: 'Wird geladen …',
  retry: 'Erneut versuchen',
  cancel: 'Abbrechen',
  close: 'Schließen',
  back: 'Zurück',
  all: 'Alle',
  yes: 'Ja',
  no: 'Nein',
  unknown: 'Unbekannt',
  empty: 'Keine Einträge',
  noCollection: 'Ohne Wissensbereich',
  reset: 'Filter zurücksetzen',

  'hint.recallFirst':
    'Anteil der erwarteten Quellen, die auf Platz 1 stehen. Hat eine Frage mehrere erwartete Quellen, sind keine 100 % möglich.',
  'hint.recall':
    'Anteil der erwarteten Quellen, die unter den ersten {k} Treffern sind. 100 % heißt: alle gefunden.',
  'hint.median': 'Die Hälfte der Antworten war schneller, die andere Hälfte langsamer.',
  'hint.p95': '95 % der Antworten kamen mindestens so schnell. Macht langsame Ausreißer sichtbar.',
  'hint.measuredCases': 'Fragen, bei denen Suche und Chat ohne Fehler gemessen wurden.',
  'hint.runCoverage': 'Anteil der Fragen des Fragensatzes, die ohne Fehler gemessen wurden.',
  'hint.outcomeAccuracy':
    'Anteil der Fragen, bei denen der Bot wie erwartet reagiert hat, zum Beispiel mit einer Antwort oder mit „Kein Wissen gefunden“. Ob die Antwort inhaltlich stimmt, wird nicht geprüft.',
  'hint.sample': 'Anzahl der Fragen, aus denen der Wert berechnet ist.',
  'hint.requests': 'Alle produktiven Anfragen im Zeitraum, auch fehlgeschlagene und abgebrochene.',
  'hint.clarify': 'Anteil der abgeschlossenen Antworten, bei denen der Bot zurückgefragt hat.',
  'hint.noContext': 'Anteil der abgeschlossenen Antworten, für die Weave kein passendes Wissen gefunden hat.',
  'hint.positive': 'Anteil der Bewertungen, die „Hilfreich“ lauten.',
  'hint.feedbackCoverage':
    'Anteil der bewertbaren Antworten, die tatsächlich bewertet wurden. Bei wenigen Bewertungen sind die Bewertungsquoten wenig aussagekräftig.',
  'hint.ttft':
    'Zeit, bis das erste Stück der Antwort erscheint. Wird nur bei Antworten gemessen, die schrittweise ausgegeben werden.',
  'hint.hit1One': 'Ist gleich der erste Treffer eine erwartete Quelle? 100 % heißt ja, 0 % heißt nein.',
  'hint.mrr':
    'Wie weit oben die erste erwartete Quelle steht: Platz 1 ergibt 1, Platz 2 ergibt 0,5, Platz 4 ergibt 0,25, nicht gefunden 0. Gemittelt über die Fragen mit erwarteten Quellen.',
  'hint.mrrOne':
    'Wie weit oben die erste erwartete Quelle steht: Platz 1 ergibt 1, Platz 2 ergibt 0,5, Platz 4 ergibt 0,25, nicht gefunden 0.',
  'hint.hit1':
    'Anteil der Fragen mit erwarteten Quellen, bei denen gleich der erste Treffer eine davon ist.',
  'hint.comparableCases':
    'Fragen mit erwarteten Quellen, bei denen jede gefundene Quelle eine feste ID hat. Nur sie können in die Rangkennzahlen einfließen; einzelne Werte beruhen teils auf weniger Fragen, siehe n.',
  'hint.minCoverage':
    'So viele Fragen müssen sich mindestens vergleichen lassen. Sind es weniger, kann der Vergleich nicht bestanden werden.',
  'hint.pairedCases':
    'Fragen, die in beiden Läufen gleich sind und gemessen wurden. Nur sie zählen im Vergleich. Sind es weniger als gefordert, kann der Vergleich nicht bestanden werden.',
  'hint.regressed':
    'Fragen, bei denen das erwartete Ergebnis oder eine Rangkennzahl schlechter ist als im Vergleichslauf.',
  'hint.incomplete': 'Fragen, bei denen in einem der Läufe eine nötige Messung fehlt.',
  'hint.improved':
    'Fragen, bei denen mindestens ein Wert besser und keiner schlechter ist als im Vergleichslauf.',
  'hint.unchanged': 'Fragen, bei denen Ergebnis und Rangkennzahlen gleich geblieben sind.',
  'hint.citation':
    'Anteil der beantworteten Fragen, in deren Antwort mindestens eine Quelle zitiert ist. Antworten ohne Quellen oder ohne Angabe zu Zitaten zählen nicht mit.',
  'hint.latency': 'Zeit von der Frage bis zur vollständigen Antwort.',
  'hint.searchLatency': 'Zeit, die die reine Suche gebraucht hat.',
  'hint.quantiles': 'P50: die Hälfte war schneller. P95: 95 % waren mindestens so schnell.',
  'hint.tokens':
    'Verbrauch des Sprachmodells. Eingabe: alles, was an das Modell ging. Ausgabe: alles, was es erzeugt hat, auch Zwischenschritte wie das Umformulieren der Frage.',
  'hint.inputTokens':
    'Alles, was an das Sprachmodell ging: Frage, Anweisungen und Quellen, auch für Zwischenschritte.',
  'hint.outputTokens':
    'Alles, was das Sprachmodell erzeugt hat, auch Zwischenschritte wie das Umformulieren der Frage.',
  'hint.gapNoContext':
    'Abgeschlossene Antworten, für die Weave kein passendes Wissen gefunden hat. Darunter: Anteil und Änderung zum Zeitraum davor.',
  'hint.gapClarify':
    'Abgeschlossene Antworten, bei denen der Bot zurückgefragt hat. Darunter: Anteil und Änderung zum Zeitraum davor.',
  'hint.gapNegative':
    'Bewertungen mit „Falsch“ oder „Veraltet“. Darunter: Anteil an allen Bewertungen und Änderung zum Zeitraum davor.',
  'hint.citedSources': 'So viele der gefundenen Quellen sind in der Antwort zitiert.',

  'kpi.sample': 'n = {n}',
  'kpi.noData': 'Keine Daten im Zeitraum',

  suppressed: 'Ausgeblendet',
  'suppressed.note': 'Schutz kleiner Gruppen (unter {min})',
  'suppressed.hint':
    'Ausgeblendet zum Schutz kleiner Gruppen: Es sind weniger als {min} Antworten, oder der Wert ließe Rückschlüsse auf so wenige Antworten zu.',

  'pagination.label': 'Seiten',
  'pagination.page': 'Seite {page}',
  'pagination.previous': 'Vorherige',
  'pagination.next': 'Nächste',

  'filters.label': 'Filter',
  'filters.installation': 'Installation',
  'filters.range': 'Zeitraum',
  'filters.range.this-week': 'Diese Woche',
  'filters.range.last-week': 'Letzte Woche',
  'filters.range.this-month': 'Dieser Monat',
  'filters.range.last-month': 'Letzter Monat',
  'filters.range.last-3-months': 'Letzte 3 Monate',
  'filters.range.custom': 'Eigener Zeitraum',
  'filters.from': 'Von',
  'filters.to': 'Bis',
  'filters.utcDays': 'Tagesgrenzen in UTC',
  'filters.bot': 'Bot',
  'filters.botExact': 'Bot-ID (exakt)',
  'filters.collection': 'Wissensbereich',
  'filters.metadataKey': 'Metadatum',
  'filters.metadataValue': 'Wert',
  'filters.anyValue': 'Beliebiger Wert',

  'chart.table': 'Als Tabelle anzeigen',
  'chart.period': 'Zeitraum',
  'chart.noData': 'Keine Daten für diesen Zeitraum',
  'chart.suppressedLegend': 'Ausgeblendet (Schutz kleiner Gruppen)',
  'chart.hiddenSeries': '{name}: ausgeblendet',
  'chart.gapLegend': 'Einzelner Wert ausgeblendet',
  'chart.partialLegend': 'Unvollständiger Zeitraum',
  'chart.partialPeriod': '{period} (unvollständig)',
  'chart.keyboardHint': 'Mit den Pfeiltasten durch die Werte blättern',

  'answerStatus.completed': 'Abgeschlossen',
  'answerStatus.failed': 'Fehlgeschlagen',
  'answerStatus.cancelled': 'Abgebrochen',

  'outcome.answered': 'Beantwortet',
  'outcome.clarify': 'Rückfrage',
  'outcome.no_context': 'Kein Wissen gefunden',
  'outcome.refused': 'Abgelehnt',
  'outcome.other': 'Sonstiges',

  'rating.helpful': 'Hilfreich',
  'rating.wrong': 'Falsch',
  'rating.outdated': 'Veraltet',

  'reason.incorrect': 'Inhaltlich falsch',
  'reason.incomplete': 'Unvollständig',
  'reason.outdated_source': 'Veraltete Quelle',
  'reason.missing_source': 'Quelle fehlt',
  'reason.irrelevant': 'Nicht passend',
  'reason.other': 'Sonstiges',

  'runStatus.queued': 'Wartet',
  'runStatus.running': 'Läuft',
  'runStatus.completed': 'Abgeschlossen',
  'runStatus.failed': 'Fehlgeschlagen',
  'runStatus.cancelled': 'Abgebrochen',

  'runResult.pass': 'Bestanden',
  'runResult.regression': 'Verschlechtert',
  'runResult.inconclusive': 'Nicht eindeutig',

  'caseStatus.regressed': 'Verschlechtert',
  'caseStatus.incomplete': 'Unvollständig',
  'caseStatus.improved': 'Verbessert',
  'caseStatus.unchanged': 'Unverändert',

  'checkStatus.pending': 'Ausstehend',
  'checkStatus.running': 'Läuft',
  'checkStatus.completed': 'Geprüft',
  'checkStatus.failed': 'Fehlgeschlagen',

  'channel.chat': 'Chat',
  'channel.chat_stream': 'Chat (Stream)',
  'channel.openai': 'OpenAI-Schnittstelle',
  'channel.openai_stream': 'OpenAI-Schnittstelle (Stream)',

  'error.title': 'Das hat nicht geklappt',
  'error.unexpected': 'Unerwarteter Fehler.',
  'error.generic': 'Unerwarteter Fehler (Status {status}).',
  'error.network_error': 'Weave Pulse ist gerade nicht erreichbar. Bitte Verbindung prüfen.',
  'error.api_unreachable': 'Der Pulse-Dienst antwortet nicht.',
  'error.unavailable': 'Der Datenspeicher ist gerade nicht verfügbar.',
  'error.session_expired': 'Die Anmeldung ist abgelaufen. Bitte neu anmelden.',
  'error.scope_required': 'Dieses Token hat dafür keine Berechtigung.',
  'error.content_scope_required': 'Dieses Token darf keine Inhalte lesen.',
  'error.installation_forbidden': 'Dieses Token gilt nicht für diese Installation.',
  'error.installation_required': 'Bitte eine Installation auswählen.',
  'error.invalid_range': 'Der Beginn des Zeitraums muss vor dem Ende liegen.',
  'error.metadata_key_required': 'Zum Metadaten-Wert fehlt der Schlüssel.',
  'error.invalid_cursor': 'Die Seite ist nicht mehr gültig. Bitte von vorn beginnen.',
  'error.not_found': 'Nicht gefunden.',
  'error.validation_error': 'Die Eingaben sind ungültig.',
  'error.too_large': 'Die Daten sind zu groß.',
  'error.golden_set_not_found': 'Diese Version des Fragensatzes gibt es nicht.',
  'error.golden_set_conflict': 'Diese Version gibt es bereits mit anderem Inhalt.',
  'error.golden_set_in_use':
    'Mit dieser Version läuft oder wartet gerade ein Lauf. Bitte sein Ende abwarten oder ihn stoppen.',
  'error.golden_set_used_elsewhere':
    'Mit dieser Version gibt es Läufe anderer Installationen. Löschen kann sie nur ein Token, das für alle Installationen gilt.',
  'error.too_many_group_values':
    'Dieses Metadatum hat zu viele verschiedene Werte für eine Aufschlüsselung. Bitte anders gruppieren; einzelne Werte lassen sich oben im Filter eingeben.',
  'error.group_by_conflict':
    'Nach Wissensbereich lässt sich nicht gruppieren, solange ein Wissensbereich im Filter steht.',
  'error.report_not_found': 'Dieser Report-Link ist nicht mehr aktiv.',
  'error.too_many_reports': 'Für diesen Lauf gibt es schon 20 aktive Links. Bitte zuerst einen sperren.',
  'error.run_not_found': 'Dieser Lauf wurde nicht gefunden.',
  'error.run_finished': 'Dieser Lauf ist bereits beendet.',
  'error.run_not_completed': 'Beide Läufe müssen abgeschlossen sein.',
  'error.unknown_target': 'Für diese Installation ist kein Weave-Ziel eingerichtet.',
  'error.missing_baseline': 'Bitte einen Vergleichslauf auswählen.',
  'error.baseline_not_found': 'Der Vergleichslauf wurde nicht gefunden.',
  'error.invalid_baseline':
    'Der Vergleichslauf muss ein anderer abgeschlossener Lauf derselben Installation und desselben Fragensatzes sein.',
  'error.cross_site_request': 'Die Anfrage kam von einer fremden Seite und wurde abgelehnt.',
  'error.insecure_connection': 'Anmelden ist nur über HTTPS oder lokal über localhost möglich.',
  'error.invalid_token': 'Das Token ist ungültig, abgelaufen oder widerrufen.',
  'error.no_view_scope': 'Dieses Token hat keine Leseberechtigung für die Oberfläche.',
  'error.session_not_configured': 'Die Anmeldung ist auf diesem Server nicht eingerichtet.',
} as const;
