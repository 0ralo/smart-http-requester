# ADR-004 · Gemeinsame Zugriffslimits mit Redis

Angenommen am 20. Juli 2026 · Aktualisiert am 14. Dezember 2026

## Kontext

Lokale Zähler würden das zulässige Anfragevolumen mit jedem Granian-Prozess erhöhen.

## Entscheidung

Ein Lua-Skript prüft atomar das laufende 60-Sekunden-Fenster und das gewichtete vorherige Fenster. Eine zugelassene Anfrage erhöht den Zähler der Client-IP. Er verfällt 120 Sekunden nach der letzten Erhöhung. Ein Paket zählt als eine Anfrage und hat eine eigene Größenbegrenzung.

## Folgen

Dieses Verfahren nähert ein gleitendes Zeitfenster an. Gemeinsame IP-Adressen teilen sich das Limit. Ein Redis-Ausfall führt zu HTTP 503. Vertrauenswürdige Proxys und die vorübergehende Speicherung von IP-Adressen sind zu berücksichtigen.
