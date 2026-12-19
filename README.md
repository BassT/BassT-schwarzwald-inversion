# Schwarzwald-Inversion

Kleiner Check, ob im Rheintal Nebel oder tiefe Bewölkung liegt und die Höhen des Nordschwarzwalds darüber frei sind. Läuft lokal auf einem Ubuntu-ThinkPad, zweimal am Tag, und schickt eine deutsche Kurzmitteilung an [ntfy](https://ntfy.sh). Das Topic bleibt in der lokalen `.env` und kommt nicht nach GitHub.

Python 3.9+ und die Standardbibliothek. Keine Pakete, kein API-Key für Open-Meteo.

## Was gemeldet wird

Ausgewertet werden die nächsten drei Mittagsfenster, 10–15 Uhr Europe/Berlin. Läuft der Check ab 15 Uhr, ist der heutige Tag vorbei und es zählen morgen bis übermorgen.

Pro Tag ein Score von 0 bis 100:

| Anteil | Punkte | Signal |
| --- | ---: | --- |
| Tal | 0–40 | Karlsruhe: hohe tiefe Bewölkung, wenig Sonne |
| Berge | 0–35 | mindestens eine klare, strahlungsreiche Höhenlage; mehrere sonnige Gipfel zählen extra |
| Temperatur | 0–25 | deutlich wärmere Höhen wiegen stark, ein flacher oder negativer Gradient bleibt klein; dazu ein kleiner Bonus aus 925 hPa und 850 hPa über Karlsruhe |

Eine Meldung gibt es nur, wenn der Score die Schwelle erreicht (Standard 65), Tal und Berge jeweils mindestens 15 Punkte haben und wirklich eine Höhenlage sonnig ist. Geschlossene Wolken überall, auch bei einer Temperaturumkehr, bleiben stumm. Ein sonniger Tag im Tal ebenfalls.

Berg- und Temperaturpunkte zählen nur anteilig zum Talnebel. Volle Wertung gibt es ab 28 Talpunkten, das ist eine geschlossene tiefe Wolkendecke. Darunter fällt der Faktor quadratisch gegen null. Wenig Wolken oder mehrere Sonnenstunden in Karlsruhe drücken den Score deshalb gegen 0, auch wenn die Höhen klar sind oder wärmer als das Tal. Im Temperaturanteil bleibt Isothermie klein; ein deutlich positives Gefälle (Höhen spürbar wärmer als das Tal, voll nahe +0,40 °C/100 m) schöpft ihn aus.

Die Nebelobergrenze ist die Höhe, an der es von bedeckt zu sonnig wechselt, zum Beispiel „ca. 910 m (zwischen Kaltenbronn und Unterstmatt)“. Liegt der nächste sonnige Punkt weit über dem Tal, heißt es „spätestens auf Dobel-Höhe“.

Die Alarmmeldung führt darunter jede Höhenlage auf: Temperatur, Sonnenscheindauer, Gesamtbewölkung, tiefe Bewölkung und ein Status (sonnig, bewölkt, Nebel/bedeckt oder wechselnd). Liegen über der Nebelgrenze noch hohe Wolken, steht das in der Zeile.

DWD-ICON setzt die Sonnenscheindauer gelegentlich auf eine volle Stunde, obwohl die Bewölkung hoch ist. Sonnig zählt eine Lage deshalb nur bei niedriger Bewölkung und passender Direktstrahlung. Die Druckflächen-Temperaturen sind auf `/v1/dwd-icon` verfügbar und gehen als Bonus ein. Fehlen sie, bleibt der Höhengradient zwischen Karlsruhe und den Bergen.

## Orte

Höhen sind die Werte, die Open-Meteo für diese Koordinaten liefert. Wo der zuerst genannte Punkt im Geländemodell am Hang lag, ist er um wenige hundert Meter verschoben, damit die Höhe zur Ortslage passt. Zur Laufzeit gilt die Höhe aus der Antwort; weicht sie um mehr als 80 m ab, steht ein Hinweis im Protokoll.

| Ort | Rolle | Breite | Länge | Höhe |
| --- | --- | ---: | ---: | ---: |
| Karlsruhe | Tal | 49.0069 | 8.4037 | 122 m |
| Dobel | Höhe | 48.7945 | 8.4953 | 716 m |
| Kaltenbronn | Höhe | 48.7036 | 8.4369 | 888 m |
| Unterstmatt | Höhe | 48.6237 | 8.2126 | 931 m |
| Mehliskopf | Höhe | 48.6482 | 8.2384 | 1009 m |
| Hornisgrinde | Höhe | 48.6061 | 8.2022 | 1158 m |

Daten: `https://api.open-meteo.com/v1/dwd-icon`, Zeitzone `Europe/Berlin`, stündlich `temperature_2m`, `cloud_cover`, `cloud_cover_low`, `sunshine_duration`, `direct_radiation`, dazu `temperature_925hPa` und `temperature_850hPa`.

## Deduplizierung

Der Zustand liegt in `~/.local/state/schwarzwald-inversion/state.json` (oder `STATE_FILE`). Ein Tag wird erneut gemeldet, wenn er neu ist, der Score um mindestens 15 Punkte springt oder die unterste sonnige Höhenlage wechselt. Dieselbe Lage am Abend noch einmal zu schicken, entfällt.

Fällt ein bereits gemeldeter Tag später im aktuellen Vorhersagefenster unter die Alarmbedingung, geht einmal eine Entwarnung raus: welches Datum, der aktuelle Score, das Tal und die Höhen. Weitere Läufe, solange der Tag unten bleibt, bleiben still. Steigt er wieder darüber, gibt es einen neuen Alarm, und eine erneute Entwarnung, wenn er danach wieder fällt. Tage, die schon vorbei sind oder nicht mehr im Fenster liegen, lösen keine Entwarnung aus. `--dry-run` schreibt die Datei nicht und schickt auch keine Entwarnung.

## Konfiguration

```bash
cp .env.example .env
chmod 600 .env
```

`.env.example` schlägt `NTFY_TOPIC=schwarzwald-inversion-ka7m` vor. Themen auf ntfy.sh sind lesbar, sobald jemand den Namen kennt; ein längeres eigenes Suffix ist ruhiger. `NTFY_TOKEN` bleibt leer, außer bei einer eigenen Instanz mit Zugangsschutz. `NTFY_SERVER` ist standardmäßig `https://ntfy.sh`. `INVERSION_THRESHOLD` ist 65.

Die `.env` wird beim direkten Start gelesen und überschreibt keine schon gesetzten Variablen. systemd lädt sie über `EnvironmentFile=`, bevor der Prozess startet.

## Lokal ausprobieren

Im Checkout:

```bash
python3 -m schwarzwald_inversion --dry-run
python3 -m schwarzwald_inversion --force-notify
```

`--dry-run` zeigt den Bericht und die ntfy-Meldung, sendet nichts. `--force-notify` schickt auch ohne Inversion eine Statusmeldung, zum Prüfen des Topics. Schwelle und Zustand lassen sich überschreiben:

```bash
python3 -m schwarzwald_inversion --dry-run --threshold 80 --state-file /tmp/inversion-state.json
```

## systemd auf dem ThinkPad

Der Timer feuert um 07:00 und 18:00 Europe/Berlin. `Persistent=true` holt einen verpassten Lauf nach, wenn das Notebook geschlafen hat oder aus war — einmal, nicht für jede versäumte Uhrzeit. Das reicht, weil jeder Lauf die nächsten drei Tage neu bewertet.

```bash
git clone https://github.com/BassT/schwarzwald-inversion.git ~/schwarzwald-inversion
cd ~/schwarzwald-inversion
cp .env.example .env
chmod 600 .env
python3 -m schwarzwald_inversion --dry-run
./deploy/install-systemd.sh
sudo loginctl enable-linger "$USER"
```

`install-systemd.sh` ist mehrfach aufrufbar. Es schreibt die Units nach `~/.config/systemd/user/`, lädt systemd neu und aktiviert den Timer. Nach einem verschobenen Checkout einfach erneut ausführen. sudo braucht nur der einmalige Linger; die Units und das Update laufen ohne sudo.

Vor jedem Lauf aktualisiert `ExecStartPre` den Checkout mit `deploy/update-checkout.sh`. Das Skript holt `origin/main` und führt nur einen Fast-Forward aus. Schlägt das fehl, weil kein Netz da ist, versionierte Dateien lokal geändert sind oder `main` nicht per Fast-Forward zu `origin/main` passt, steht eine Warnung im Journal und der Check läuft mit dem Code, der schon da ist. Das Skript setzt nichts zurück, verwirft keine lokalen Änderungen und liest oder schreibt `.env` nicht. Liegt `.env` im lokalen `main` oder in `origin/main`, bleibt das Update aus. Das Minus vor dem Befehl (`ExecStartPre=-…`) sorgt dafür, dass ein Fehler im Update den Check nicht abbricht.

Damit das wirkt, muss die Unit einmal neu installiert werden (`./deploy/install-systemd.sh`). Danach kommen Merges nach `main` mit dem nächsten Lauf an, um 07:00 oder 18:00, oder beim manuellen Start. Änderungen an den Vorlagen unter `deploy/systemd/` brauchen wieder den Installer. Der Checkout soll dafür sauber auf `main` bleiben; lokale Commits oder Änderungen an versionierten Dateien halten das automatische Update an, der Check läuft trotzdem.

```bash
systemctl --user start schwarzwald-inversion.service
journalctl --user -u schwarzwald-inversion.service -n 50 --no-pager
systemctl --user list-timers schwarzwald-inversion.timer
```

Ohne `enable-linger` läuft der Benutzer-Timer nur in einer angemeldeten Sitzung.

### cron, falls gewünscht

cron holt verschlafene Läufe nicht nach und zieht auch kein `origin/main`. Für ein Notebook ist der systemd-Timer die passendere Variante. Wer trotzdem cron will, trägt in die Benutzer-crontab (`crontab -e`):

```
CRON_TZ=Europe/Berlin
0 7 * * * cd /pfad/zum/schwarzwald-inversion && /usr/bin/python3 -m schwarzwald_inversion
0 18 * * * cd /pfad/zum/schwarzwald-inversion && /usr/bin/python3 -m schwarzwald_inversion
```

Das Programm liest `.env` aus dem Arbeitsverzeichnis. Ein vorheriges `source` ist nicht nötig.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Die Tests sprechen weder Open-Meteo noch ntfy an. GitHub Actions (`.github/workflows/ci.yml`) macht auf Push und Pull Request genau das, ohne Secrets und ohne Live-Aufruf.

## Webcams in der Meldung

Alle Links stehen im Text. Ein Tippen auf die Benachrichtigung öffnet diesen Text in der ntfy-App. Die Alarmmeldung hängt die ersten drei Links zusätzlich als Ansicht-Schaltflächen an; mehr als drei Aktionen erlaubt ntfy nicht.

- Hornisgrinde, Blick in die Rheinebene: https://www.grindehuette.de/webcams
- Mehliskopf: https://mehliskopf.de/mehliskopf/media/webcam
- Dobel: https://www.dobel.de/gemeinde-dobel/gemeinde-dobel/webcam
- Kaltenbronn: https://www.skilifte-kaltenbronn.de/
