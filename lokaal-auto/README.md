# VIT AI system

Eén app op je Mac. Chat, lokale modellen, bots en import zitten in hetzelfde venster. Auto kiest bij **elke vraag** opnieuw welk model antwoordt.

## Installeren

Op de Mac:

```bash
cd lokaal-auto
bash mac/build-dmg.sh
open dist/VIT-AI-system.dmg
```

Sleep **VIT AI system** naar Programma's. Zet het icoon in het Dock. Openen start de chat en de lokale modellen. Het venster sluiten stopt alles weer.

De eerste keer heeft de app de lokale modelruntime van LM Studio nodig. Daarna downloadt, laadt en stopt VIT AI system de modellen zelf. De app kijkt naar het geheugen van de Mac en kiest de chat- en codemodellen uit de geheugentabel.

## Wat het koppelt

- LM Studio, voor lokale modellen op `http://127.0.0.1:1234/v1`
- Claude, via Claude Code als die al is ingelogd
- ChatGPT, via Codex als die al is ingelogd met ChatGPT
- Cursor, via de Cursor CLI als die al is ingelogd
- Grok, via het officiële `grok`-programma als dat al is ingelogd met `grok login`
- Een Gemini-abonnement, via de officiële Antigravity CLI (`agy`) als die al is ingelogd
- Skills, regels en routers uit Claude, Cursor en de gekozen werkmap
- Meerdere abonnementen van Claude, ChatGPT, Cursor of de Gemini CLI. Elk extra abonnement krijgt een eigen map. Jij logt zelf in met het getoonde commando. Antigravity houdt één login per computer. Bij een limiet neemt het volgende abonnement het over.
- Een privacyfilter dat altijd aan staat. Namen, telefoonnummers, e-mail, BSN, IBAN en adres gaan versleuteld naar de AI. In het antwoord worden ze weer teruggezet. De AI zelf blijft gewoon bruikbaar.
- ServiceHub, als bron voor mail, WhatsApp en gesprekken. De app haalt het bericht uit ServiceHub, zonder plakken. Een antwoord wordt klaargezet als Saskia, Richard of Rick. Eerst zie je de klanttekst. Versturen kan pas na ja. Automatisch versturen staat standaard uit.
- MCP, SSH, terminal en bestanden, dezelfde soort koppelingen als Claude, ChatGPT en Cursor. MCP komt uit de bestaande instellingen van die programma's. SSH alleen naar hosts in `~/.ssh/config`. Login doe je zelf.
- DirectAdmin, VIT Kluis, VIT Remote Manager en de andere VIT-systemen op deze Mac. De app kent de adressen en gebruikt bestaande geheimen. Ontbreekt een bestand, dan blijft dat systeem los. Wachtwoorden worden niet getoond en niet gewijzigd.

Een login in de browser is niet genoeg. Voor een abonnement gebruikt deze tool het officiële programma op je computer: `claude`, `codex`, `agent` of `agy`. Er worden geen sleutels gevraagd en geen cookies of verborgen tokens uitgelezen.

Op Skills staan de hoogste GitHub-skills voor codering, webdesign, security, SEO, GEO en marketing. Per vak zijn dat de tien skillbestanden uit de repositories met de meeste sterren, voor zover de licentie overnemen toestaat. Overnemen haalt daarnaast skills uit Claude, Cursor en de werkmap. De chat gebruikt per vraag alleen de skills en routers die bij die vraag passen.

De chat neemt tekst, pdf, Word, Excel, PowerPoint en afbeeldingen mee, kan zoeken, spreken en iets onthouden. Modus Chat, Plan of Agent bepaalt of Claude, ChatGPT, Cursor en Gemini alleen antwoorden of ook in de werkmap werken. Vaste instructies staan bij Instellingen.

De chat heeft ook de werkfuncties van Claude en Claude Code: projecten met eigen instructies, stijlen, onderzoek met bronnen, nadenken, gesprekken zoeken, een gesprek zonder geschiedenis, geheugen bekijken en aanpassen, en een resultaat kopiëren of bewaren. Typ `/` voor de commando's, zoals `/plan`, `/compact`, `/init`, `/memory`, `/resume` en `/permissions`. `CLAUDE.md` in de werkmap gaat mee in het gesprek. Dit zijn functies in VIT AI system. De Claude-app en Claude Code zelf blijven hun eigen programma. Login blijft via het officiële `claude`-programma. Er worden geen sleutels gebruikt. Chrome waarin je al bent ingelogd, wordt niet bediend.

De chat heeft ook de werkfuncties van ChatGPT en Codex: studiemodus, een antwoord opnieuw maken, een vraag bewerken, goed of niet goed, gesprek archiveren, een tijdelijk gesprek bewaren, geplande taken, een bibliotheek van bijlagen en beelden, en projectgeheugen dat alleen in dat project blijft. `/init` maakt ook `AGENTS.md`. Codex-commando's zoals `/fork`, `/mention`, `/cd`, `/goal`, `/approve` en `/permissions alleen-lezen` werken in dezelfde chat. De ChatGPT-app, de eigen ChatGPT-stem, en Codex zelf blijven hun eigen programma. Het verbruik van het ChatGPT-abonnement staat in dat programma.

De chat heeft ook de werkfuncties van Grok en Grok Bot: zoeken, DeepSearch met bronnen van internet en X, samen laten antwoorden, een directe of luchtige toon, een lokale metgezel met eigen geheugen, een kort filmpje van een beeld, een vraag bewaren als skill, en voorlezen stoppen. Grok zelf, Grok Imagine, de Grok-stem en de cloudcomputer van Grok Bot blijven bij die producten. Een extra Grok-abonnement krijgt een eigen map. Log in met `GROK_HOME=... grok login`. De app leest die login niet uit.

**Beeld maken** gebruikt eerst het Gemini-abonnement via `agy`, daarna het ChatGPT-abonnement via `codex`. Staat geen van die twee klaar, dan maakt de app een lokaal schetsbeeld en zegt dat erbij.

**Gesprek** luistert, stuurt de vraag, en leest het antwoord voor met de stem van deze computer. De eigen stem van ChatGPT of Gemini zit in die producten zelf en komt niet uit hun abonnementsprogramma.

De **Editor** opent en bewaart bestanden in de werkmap. De volledige Cursor-app blijft Cursor.

Elk gewoon gesprek ziet wat andere gesprekken al deden. In een project is er één leider. Die geeft de sub-agents hun opdrachten in de leiderchat, kiest de volgende stap en rondt het project zelf af. Zet **Leider mag de werkmap wijzigen** aan als de leider en de sub-agents bestanden mogen aanpassen. Klantwerk en een gesprek zonder geschiedenis gaan niet naar de andere gesprekken.

Als je iets aangeeft of mist, past de tool zich aan. Die aanwijzing blijft staan voor latere gesprekken. Met **Wijzigingen toestaan** mag de tool ook zijn eigen app-bestanden aanpassen. Het privacyfilter blijft zoals het is.

Deze app bedient niet de Chrome waarin jij al bent ingelogd.

## Starten

```bash
cd lokaal-auto
chmod +x start.sh
./start.sh
```

Open [http://127.0.0.1:8788](http://127.0.0.1:8788). Is die poort bezet door iets anders, dan kiest de app zelf een vrije poort. De volledige uitleg staat in de app bij Handleiding. Menu klapt het linkermenu in. Meer opties klapt ook in. Projectinstellingen, taken en de bibliotheek staan bij Instellingen. Het chatscherm houdt alleen wat nodig is om te vragen en te antwoorden.

Op het tabblad Modellen zoek je modellen op Hugging Face, filter je op GGUF of MLX, download je, laad je met contextlengte en GPU-stand, schat je het geheugen, importeer je een eigen modelbestand, start en stop je de server, bekijk je de runtime en vergelijk je twee modellen. LM Studio zelf hoef je één keer te installeren. Een runtime kiezen vraagt in de officiële opdrachtregel om een keuze. MCP, LM Link en publiceren naar de LM Studio Hub blijven in LM Studio.

## Telefoon

1. Laat de Mac aan staan en start VIT AI system.
2. Open Instellingen, vul een pincode in, zet **Bereikbaar voor mijn telefoon** aan.
3. Open op je telefoon het adres dat daar verschijnt, op hetzelfde wifi.

Zonder pincode blijft de chat dicht voor andere apparaten. Alleen deze computer zelf heeft geen pincode nodig.

De Mac-firewall kan één keer vragen of Python verbindingen mag ontvangen. Sta dat toe voor je eigen netwerk.

## Snel en goed

Auto kijkt alleen naar de huidige vraag en stuurt die meteen door. Er gaat geen extra modelronde overheen, tenzij je **nakijken** zelf aanzet. Het eerste antwoord verschijnt terwijl het binnenkomt.

Korte vragen gaan naar een lokaal model als LM Studio draait. Code, tekst en zoekvragen gaan naar het sterkste gekoppelde model.

## Later als server

De chat, de instellingen en de modellen lopen al via een eigen API (`/api/...`). De pagina is alleen de bediening. Later kan dezelfde API op een server, met dezelfde pincode en dezelfde sleutels. Nu luistert hij standaard op poort 8788, of op de vrije poort die bij het starten is gekozen.

Geheimen staan in `~/.config/lokaal-auto/settings.json`, alleen leesbaar voor jouw gebruiker.
