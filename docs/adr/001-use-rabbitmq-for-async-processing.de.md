# ADR-001 · HTTP-Aufträge über RabbitMQ und eine transaktionale Outbox veröffentlichen

Angenommen am 20. Juli 2026 · Aktualisiert am 14. Dezember 2026

## Kontext

Die API soll Aufträge auch bei einem vorübergehenden Ausfall von RabbitMQ annehmen. Bei zwei unabhängigen Schreibvorgängen kann der Prozess zwischen Datenbankzugriff und Veröffentlichung ausfallen.

## Entscheidung

Ein PostgreSQL-Trigger speichert den Outbox-Eintrag in derselben Transaktion wie den neuen Auftrag. Der Publisher reserviert bestätigte Einträge mit `FOR UPDATE SKIP LOCKED` und verwendet persistente Nachrichten, verpflichtendes Routing und Publisher-Confirms.

## Folgen

Bei einem Ausfall nach der Bestätigung sind Duplikate möglich. Die Worker prüfen Auftragskennung und Versuchszähler. Während eines Ausfalls wachsen die Outbox und der Speicherbedarf von PostgreSQL.
