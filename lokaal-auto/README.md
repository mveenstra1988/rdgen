# Lokaal Auto

Eén app op je Mac. Chat, lokale modellen, bots en import zitten in hetzelfde venster. Auto kiest bij **elke vraag** opnieuw welk model antwoordt.

## Installeren

Op de Mac:

```bash
cd lokaal-auto
bash mac/build-dmg.sh
open dist/Lokaal-Auto.dmg
```

Sleep **Lokaal Auto** naar Programma's. Zet het icoon in het Dock. Openen start de chat en de lokale modellen. Het venster sluiten stopt alles weer.

De eerste keer heeft de app de lokale modelruntime van LM Studio nodig. Daarna downloadt, laadt en stopt Lokaal Auto de modellen zelf. De app kijkt naar het geheugen van de Mac en kiest de chat- en codemodellen uit de geheugentabel.

## Wat het koppelt

- LM Studio, voor lokale modellen op `http://127.0.0.1:1234/v1`
- Claude, via een API-sleutel of via Claude Code als die al is ingelogd
- ChatGPT, via een API-sleutel of via Codex als die al is ingelogd met ChatGPT
- Cursor, via een Cursor API-sleutel of via de Cursor CLI als die al is ingelogd
- Gemini, via een API-sleutel uit Google AI Studio
- Een Gemini-abonnement, via de officiële Antigravity CLI (`agy`) als die al is ingelogd. De oudere Gemini CLI blijft bruikbaar voor een enterprise- of API-login
- Skills, regels en routers uit Claude, Cursor en de gekozen werkmap
- Meerdere sleutels van dezelfde aanbieder. Bij een limiet neemt de volgende het over.
- Meerdere abonnementen van Claude, ChatGPT of de Gemini CLI. Elk extra abonnement krijgt een eigen map. Jij logt zelf in met het getoonde commando. Antigravity houdt één login per computer. Een extra Cursor-abonnement gaat via een extra API-sleutel.
- Een privacyfilter dat altijd aan staat. Klantdata zoals e-mail, telefoon, BSN, IBAN en adres gaat niet naar een AI. Als de data niet veilig te scheiden is, stopt de vraag.

Een ChatGPT Plus-, Claude Pro- of Gemini-login in de browser is niet hetzelfde als een API-sleutel. Voor een abonnement gebruikt deze tool het officiële programma op je computer: `claude`, `codex`, `agent` of `agy`. Er worden geen cookies of verborgen tokens uitgelezen.

Skills overnemen doe je op het tabblad Skills. De chat gebruikt daarna per vraag alleen de skills en routers die bij die vraag passen.

## Starten

```bash
cd lokaal-auto
chmod +x start.sh
./start.sh
```

Open [http://127.0.0.1:8788](http://127.0.0.1:8788).

In LM Studio: Developer, server starten, en een model laden.

## Telefoon

1. Laat de Mac aan staan en start Lokaal Auto.
2. Open Instellingen, vul een pincode in, zet **Bereikbaar voor mijn telefoon** aan.
3. Open op je telefoon het adres dat daar verschijnt, op hetzelfde wifi.

Zonder pincode blijft de chat dicht voor andere apparaten. Alleen deze computer zelf heeft geen pincode nodig.

De Mac-firewall kan één keer vragen of Python verbindingen mag ontvangen. Sta dat toe voor je eigen netwerk.

## Snel en goed

Auto kijkt alleen naar de huidige vraag en stuurt die meteen door. Er gaat geen extra modelronde overheen, tenzij je **nakijken** zelf aanzet. Het eerste antwoord verschijnt terwijl het binnenkomt.

Korte vragen gaan naar een lokaal model als LM Studio draait. Code, tekst en zoekvragen gaan naar het sterkste gekoppelde model.

## Later als server

De chat, de instellingen en de modellen lopen al via een eigen API (`/api/...`). De pagina is alleen de bediening. Later kan dezelfde API op een server, met dezelfde pincode en dezelfde sleutels. Nu luistert hij op poort 8788.

Geheimen staan in `~/.config/lokaal-auto/settings.json`, alleen leesbaar voor jouw gebruiker.
