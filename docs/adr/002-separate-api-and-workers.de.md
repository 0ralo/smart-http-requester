# ADR-002 · API, Publisher und HTTP-Worker getrennt betreiben

Angenommen am 20. Juli 2026 · Aktualisiert am 14. Dezember 2026

## Kontext

Ein langsames Ziel soll weder eine API-Anfrage noch eine Datenbanktransaktion offen halten. Auch während eines API-Neustarts sollen Nachrichten veröffentlicht werden.

## Entscheidung

Compose startet die Python-API, einen eigenen Prozess mit `python -m outbox` und optional die Worker in Go und Rust. Lokal kann der ASGI-Lebenszyklus je API-Prozess eine asyncio-Task starten. Keine Datenbanksperre bleibt während eines HTTP- oder AMQP-Aufrufs bestehen.

## Folgen

Jeder Prozess hat einen eigenen Verbindungspool. Die API kann bei gestörter Zustellung weiter Aufträge annehmen. Deshalb müssen Outbox und Warteschlange getrennt überwacht werden.
