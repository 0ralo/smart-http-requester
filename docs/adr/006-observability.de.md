# ADR-006 · Annahme und Zustellung getrennt messen

Angenommen am 20. Juli 2026 · Aktualisiert am 14. Dezember 2026

## Kontext

Mehrere API-Prozesse und unabhängige Worker machen einen lokalen Warteschlangenzähler ungenau. Beliebige Pfade als Labels erzeugen zu viele Zeitreihen.

## Entscheidung

Prometheus fasst API-Zähler und Histogramme aller Prozesse zusammen. Neue Aufträge zählen erst nach dem Commit. Bei jeder Abfrage werden zustellbare Nachrichten in RabbitMQ und Outbox-Einträge in PostgreSQL ermittelt. Die Labels verwenden vorgegebene Routen und Methoden.

## Folgen

Bei einem Ausfall liefert die betroffene Quelle `NaN`. Die Outbox enthält auch reservierte Einträge und verzögerte Wiederholungen. Zugestellte, noch unbestätigte Nachrichten fehlen in der Warteschlangentiefe. Der Abschlusszähler erfasst nur Abbrüche durch die API. Für Worker sind eigene Metriken erforderlich.
