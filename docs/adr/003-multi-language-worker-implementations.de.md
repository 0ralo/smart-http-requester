# ADR-003 · Ein gemeinsamer Vertrag für Go und Rust

Angenommen am 20. Juli 2026 · Aktualisiert am 14. Dezember 2026

## Kontext

Wiederholungen können zwischen den Implementierungen wechseln. Ein Abbruch kann mit dem Start einer Ausführung zusammenfallen.

## Entscheidung

Beide Worker wechseln anhand von UUID und erwartetem Zähler bedingt von `pending` zu `running`. Sie erhöhen den Zähler genau einmal und bestätigen die Transaktion vor dem HTTP-Aufruf. Beim Speichern prüfen sie Status und Versuchsnummer. Nur der Eigentümer darf wartende Aufträge ändern. Worker prüfen die Zieladresse erneut und folgen keinen Umleitungen.

## Folgen

Ein veraltetes Ergebnis kann keinen neuen Versuch überschreiben. Die Ausführung verwendet Zähler und UTC-Zeitstempel. Eine eigene UUID-Reservierung gibt es für Outbox-Ereignisse. Bei betroffenen SQL-Änderungen sind die SQLx-Metadaten zu aktualisieren.
