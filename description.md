## How requests and credentials are handled

Submit a task or an atomic batch and poll for the result. A 202 response means PostgreSQL committed the task and its outbox event. Delivery and execution happen later. Use destinations you are authorized to contact.

- The JSON authentication endpoints accept a SHA-256 password digest. This digest grants access just like the password. The interactive login form accepts the original password. Use HTTPS and keep both values and bearer tokens secret.
- PostgreSQL stores the username, a salted bcrypt or Argon2 hash, role information and current session data. Login reuses a valid session. Refresh rotates the token. Logout revokes it.
- Task URLs, headers, bodies and results are stored in PostgreSQL and can contain sensitive data. Workers read these fields and send the configured request to the destination. RabbitMQ receives task identifiers and retry or failure metadata. Cancellation keeps the record. This version has no automatic account or task retention policy.
- Rate limits use the client IP address as part of a Redis key. Each counter expires 120 seconds after its most recent increment. The included Redis configuration disables snapshots and append-only persistence.
- Metrics group routes and outcomes without task URLs, usernames or tokens. Infrastructure logs, backups and remote endpoints have independent storage policies. Operators should document retention and deletion procedures before inviting users.

## Umgang mit Anfragen und Zugangsdaten

Einzelne Aufträge und ganze Pakete werden zur späteren Ausführung angenommen. Bei HTTP 202 sind Auftrag und Outbox-Eintrag in PostgreSQL gespeichert. Der Status lässt sich anschließend abfragen. Verwenden Sie nur Ziele, die Sie kontaktieren dürfen.

- Die JSON-Anmeldung akzeptiert einen SHA-256-Hash des Passworts. Dieser Wert ermöglicht die Anmeldung und muss wie ein Passwort geschützt werden. Das interaktive Formular verarbeitet das ursprüngliche Passwort. Verwenden Sie HTTPS und schützen Sie auch die Bearer-Token.
- PostgreSQL speichert Benutzername, Passwort-Hash mit Salt (bcrypt oder Argon2), Rolle und Sitzungsdaten. Eine gültige Sitzung wird bei der Anmeldung wiederverwendet. Eine Aktualisierung ersetzt das Token und die Abmeldung widerruft es.
- URL, Header, Anfrageinhalt und Ergebnis können vertrauliche Daten enthalten. Sie liegen in PostgreSQL. Die Worker lesen diese Daten und senden die Anfrage an das Ziel. RabbitMQ erhält Auftragskennungen und Angaben zu Wiederholungen oder Fehlern. Ein Abbruch lässt den Datensatz bestehen. Konten und Aufträge werden nicht automatisch gelöscht.
- Redis verwendet die IP-Adresse für die Zugriffsbeschränkung. Jeder Zähler verfällt 120 Sekunden nach der letzten Erhöhung. Im mitgelieferten Redis-Dienst sind Snapshots und das Append-only-Protokoll deaktiviert.
- Metriken enthalten gruppierte Routen und Ergebnisse. Für Infrastrukturprotokolle, Sicherungskopien und Zielsysteme gelten eigene Speicherfristen. Betreiber sollten die Aufbewahrung und Löschung vor dem Einsatz dokumentieren.
