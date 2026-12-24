# Lokaal Auto

Eén chat op je eigen computer. Auto kiest bij **elke vraag** opnieuw welk model antwoordt. Een gesprek blijft hetzelfde, de modelkeuze niet.

## Wat het koppelt

- LM Studio, voor lokale modellen op `http://127.0.0.1:1234/v1`
- Claude, via een API-sleutel of via Claude Code als die al is ingelogd
- ChatGPT, via een API-sleutel of via Codex als die al is ingelogd met ChatGPT
- Cursor, via een Cursor API-sleutel of via de Cursor CLI als die al is ingelogd
- Meerdere sleutels van dezelfde aanbieder. Bij een limiet neemt de volgende het over.

Een ChatGPT Plus- of Claude Pro-login in de browser is niet hetzelfde als een API-sleutel. Voor een abonnement gebruikt deze tool het officiële programma op je computer: `claude`, `codex` of `agent`. Er worden geen cookies of verborgen tokens uitgelezen.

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
