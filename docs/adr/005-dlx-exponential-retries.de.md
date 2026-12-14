# ADR-005 · Wiederholungen mit TTL-Warteschlangen und Datenbankabsicherung

Angenommen am 20. Juli 2026 · Aktualisiert am 14. Dezember 2026

## Kontext

Ein Prozess kann nach dem Speichern eines Fehlers und vor dem Senden der nächsten Nachricht ausfallen. Ein unterbrochener Auftrag kann im Status `running` verbleiben.

## Entscheidung

Die Worker verwenden TTL-Warteschlangen mit exponentiellen Wartezeiten von 1 bis 64 Sekunden. Beim Übergang zu `pending` entsteht ein Outbox-Eintrag, der 60 Sekunden nach der regulären Wartezeit fällig wird. Der nächste Start löscht ihn. Der Publisher prüft laufende Aufträge nach 90 Sekunden. Endgültige Fehler gehen über `tasks.dlx` und `failed` an die Fehlerwarteschlange.

## Folgen

GET, PUT und DELETE können im Rahmen des Limits wiederholt werden. POST und PATCH mit unbekanntem Ergebnis erfordern eine manuelle Prüfung. Duplikate bleiben möglich. Die Worker berücksichtigen `Retry-After` derzeit nicht.
