const HELP = [
  {
    id: "help-start",
    title: "Starten",
    body: "Open VIT AI system. De app start de chat en de lokale modellen. Het venster sluiten stopt alles weer. Op de Mac bouw je de installatie met bash mac/build-dmg.sh en sleep je VIT AI system naar Programma's. De eerste keer heeft de app de lokale modelruntime van LM Studio nodig. Daarna downloadt, laadt en stopt de app de modellen zelf.",
  },
  {
    id: "help-chat",
    title: "Chat",
    body: "Typ een vraag en druk op Stuur. Auto kiest bij elke vraag opnieuw het model. Korte vragen gaan naar een lokaal model als dat klaarstaat. Code, tekst en zoekvragen gaan naar het sterkste gekoppelde model. Tijdens het antwoord zie je de tussenstappen. Daarna klappen ze dicht tot één regel, en je opent ze weer als je wilt. Een vraag stopt niet als één model mislukt. Als geen model antwoordt, blijft de vraag staan en kun je Hervat drukken. Een lang gesprek wordt vanzelf ingekort. Vragen, besluiten, bestanden en correcties blijven vastgelegd. Per vraag gaat alleen mee wat bij die vraag past: afspraken, projectgegevens en eerdere punten die erbij horen. Andere gesprekken gaan alleen mee als de vraag daarover gaat. Een afspraak die je in de chat zegt, bijvoorbeeld met voortaan of vanaf nu, blijft bij dit gesprek staan. Onder Wat deze vraag meekrijgt zie je de tekst die bij die vraag is meegestuurd. Een wijziging via een commando verschijnt ook meteen. Vraag je om een diagram of een beeld, dan maakt de chat dat zelf. Dagstart toont open klussen. Kijk mee leest het scherm. Splits klanttekst zet de klanttekst apart. Twee antwoorden laat je kiezen waar twee modellen verschillen. Het werkdossier staat bij het project. Bijlage stuurt tekst, pdf, Word, Excel, PowerPoint of een afbeelding mee. Bestand uit werkmap, Spreken, Klantwerk en Uitleg staan bij Meer opties. Typ / voor de commando's.",
  },
  {
    id: "help-mode",
    title: "Modus, rechten en wijzigingen",
    body: "Chat antwoordt alleen. Plan kijkt eerst en wijzigt niets. Agent mag in de werkmap werken. Zonder Wijzigingen toestaan blijft Agent bij kijken. Rechten Eerst vragen wacht op jouw ja. Alleen plan wijzigt niets. Wijzigingen staat aanpassen toe als Wijzigingen toestaan ook aan staat. Klantwerk blijft gescheiden. Dan zie je eerst wat er naar de AI gaat. Daarna druk je op Versturen. Wachtwoorden komen niet terug in het antwoord.",
  },
  {
    id: "help-options",
    title: "Meer opties",
    body: "Ticket, Storing, Offerte en Overdracht geven de vraag een vaste vorm. Voorlezen leest het laatste antwoord voor. Stop voorlezen stopt dat. Beeld maken probeert eerst het Gemini-abonnement, daarna ChatGPT. Staat geen van die twee klaar, dan maakt de app een lokaal schetsbeeld. Gesprek luistert, stuurt de vraag en leest het antwoord voor met de stem van deze computer. Video maken maakt een kort filmpje van een beeld. Stijl kiest gewoon, kort, uitleg, formeel of eigen. Toon kiest gewoon, direct of luchtig. Metgezel geeft een lokale metgezel met eigen geheugen. Onderzoek en Zoeken halen bronnen op. DeepSearch zoekt ook op X. Samen laat meerdere modellen antwoorden. Nadenken laat het model eerst nadenken. Studiemodus geeft hints in plaats van meteen het hele antwoord. Zonder geschiedenis bewaart het gesprek niet bij de andere gesprekken. Gesprek bewaren zet zo'n tijdelijk gesprek alsnog vast. Opnieuw maakt het laatste antwoord opnieuw. Antwoord kopiëren zet het antwoord op het klembord. Archiveren haalt het gesprek uit de lijst. Bewaar als skill maakt van je vraag een skill.",
  },
  {
    id: "help-project",
    title: "Projecten en leider",
    body: "Kies een project of maak een nieuw project in het menu. De instructies, bestanden en de projectleider staan bij Instellingen. Een project heeft eigen instructies, bestanden en geheugen. Alleen dit project houdt het geheugen binnen dat project. Gewone gesprekken zien wat andere gesprekken al deden. Klantwerk en een gesprek zonder geschiedenis blijven erbuiten. In een project is er één leider. Zet het doel, en zet Leider mag de werkmap wijzigen aan als de leider bestanden mag aanpassen. Project laten afronden start de leider. Die geeft sub-agents opdrachten en rondt het project zelf af.",
  },
  {
    id: "help-memory",
    title: "Geheugen, aanpassingen en privacy",
    body: "Instellingen bewaart de werkmap, vaste instructies, eigen stijl, het gekozen project, taken, de bibliotheek, geheugen, aanpassingen, abonnementen, ServiceHub, telefoon en het logboek. Het chatscherm houdt alleen wat nodig is om te vragen en te antwoorden. Als je iets aangeeft of mist, bijvoorbeeld met de woorden ik mis of voortaan, past de tool zich aan. Die aanwijzing blijft staan voor latere gesprekken. Met Wijzigingen toestaan mag de tool ook zijn eigen app-bestanden aanpassen. Het privacyfilter staat altijd aan. Namen, telefoonnummers, e-mail, BSN, IBAN en adres gaan versleuteld naar de AI. In het antwoord worden ze weer teruggezet. Een vraag wordt daardoor niet tegengehouden.",
  },
  {
    id: "help-models",
    title: "Modellen",
    body: "Op Modellen zie je welk chatmodel en welk codemodel bij het geheugen van deze Mac passen. Je zoekt op Hugging Face, filtert op GGUF of MLX, downloadt een model, laadt het met contextlengte en GPU-stand, importeert een eigen modelbestand, start en stopt de server, bekijkt de runtime en vergelijkt twee modellen. Alles uit geheugen haalt geladen modellen weg. LM Studio zelf installeer je één keer. Een runtime kiezen, MCP, LM Link en publiceren naar de LM Studio Hub blijven in LM Studio.",
  },
  {
    id: "help-bots",
    title: "Bots, import, skills en editor",
    body: "Een bot doet één taak. Een team laat meerdere bots na elkaar werken. Importeren haalt gesprekken, projecten, skills, regels en geheugen uit Claude, ChatGPT, Codex en Cursor op deze Mac. Er worden geen wachtwoorden of tokens gelezen. Skills toont de meegeleverde skills voor codering, webdesign, security, SEO, GEO en marketing. Overnemen haalt ook skills uit Claude, Codex, Cursor en de werkmap. Per vraag gaan alleen passende instructies mee. Bouwen is de werkplek voor websites en applicaties. Alles blijft lokaal. Je start een preview, maakt een screenshot, ziet wijzigingen, gebruikt lokale git zonder GitHub, kiest een startpunt, bewaart de huisstijl, draait de oplevercheck, zoekt in de code, bekijkt de terminal, opent een lokale database, houdt geheimen uit .env bij het model weg, hergebruikt onderdelen, en zet eerst staging klaar. Productie gaat alleen naar een map op deze computer, en pas na ja.",
  },
  {
    id: "help-servicehub",
    title: "ServiceHub",
    body: "Mail, WhatsApp en gesprekken blijven in ServiceHub. Deze app maakt geen tweede inbox. Kies mail, WhatsApp of gesprek, haal het bericht op uit ServiceHub, en kies Saskia, Richard of Rick. Eerst zie je de klanttekst. Daarna het concept. Versturen kan pas na ja. Automatisch versturen staat standaard uit. Die schakelaar zit bij Instellingen en blijft uit tot je hem later zelf aanzet. Rick is geen ServiceHub-antwoordnaam. Er gaat geen echt klantbericht weg zonder ja, en zonder een ServiceHub-medewerkersessie gaat er ook na ja niets weg.",
  },
  {
    id: "help-koppelingen",
    title: "Koppelingen",
    body: "VIT AI system gebruikt dezelfde soorten koppelingen als Claude, ChatGPT en Cursor. MCP-servers komen uit de bestaande instellingen van die programma's. SSH gebruikt alleen hosts uit ~/.ssh/config. Terminal en bestanden blijven in de werkmap. DirectAdmin, VIT Kluis, VIT Remote Manager en de andere VIT-systemen gebruiken de geheimen die al op deze Mac staan. Ontbreekt een bestand, dan blijft dat systeem losgekoppeld. /mcp, /ssh, /koppelingen en /systemen tonen wat er klaarstaat. Login doe je zelf met claude auth login, agent login, agy login of grok login. Sitebeheer is de beheer-app. Er worden geen sleutels getoond. Wachtwoorden worden niet gewijzigd.",
  },
  {
    id: "help-accounts",
    title: "Abonnementen",
    body: "De app gebruikt alleen abonnementen. Er worden geen sleutels gevraagd. Claude loopt via claude, ChatGPT via codex, Cursor via agent, Gemini via agy, en Grok via grok login. Een extra abonnement van dezelfde aanbieder krijgt een eigen map. Jij logt zelf in met het getoonde commando. Antigravity houdt één login per computer. Bij een limiet neemt het volgende abonnement het over. De vraag en een half antwoord blijven bewaard. Hervat gaat daarmee verder. De limiet van het abonnement zelf blijft bij Claude, ChatGPT of Cursor. Een login in de browser is niet genoeg.",
  },
  {
    id: "help-phone",
    title: "Telefoon, menu en taken",
    body: "Laat de Mac aan staan. Open Instellingen, vul een pincode van minstens 4 cijfers in en zet Bereikbaar voor mijn telefoon aan. Open op je telefoon het adres dat daar verschijnt, op hetzelfde wifi. Zonder pincode blijft de chat dicht voor andere apparaten. Menu klapt het linkermenu in tot een smalle balk met iconen. Cmd-K of Ctrl-K zoekt een gesprek. Esc sluit een paneel. Meer opties klapt ook in. Taken en de bibliotheek staan bij Instellingen. Een taak start vanzelf zolang de app open is. Die leest en maakt een concept. Versturen en klantsystemen wijzigen doet een taak niet. Chat, project en ontwerp openen in een eigen venster. Spreken blijft op deze Mac. De bibliotheek bewaart bijlagen en gemaakte beelden.",
  },
  {
    id: "help-commands",
    title: "Commando's",
    body: "/help toont de lijst. /clear start een nieuw gesprek. /compact maakt het gesprek korter. /plan zet de modus op Plan. /init schrijft CLAUDE.md en AGENTS.md als die ontbreken. /memory toont of wijzigt het geheugen. /aanpassen toont of bewaart een aanpassing. /model kiest het model. /permissions toont de rechten. /resume opent een eerder gesprek. /rename geeft het gesprek een naam. /export zet het gesprek als tekst. /status toont werkmap, project, stijl en modus. /context toont hoe vol het gesprek is. /diff toont wijzigingen in de werkmap. /doctor controleert de gekoppelde programma's. /mcp toont de MCP-servers. /ssh toont de SSH-hosts. /koppelingen toont CLI, MCP, SSH en terminal. /systemen toont de VIT-systemen. /skills toont de skills die aan staan. /style kiest de stijl. /project koppelt het gesprek. /research zoekt bronnen. /effort zet nadenken aan of uit. /branch en /fork kopiëren het gesprek. /rewind haalt de laatste beurt weg. /btw beantwoordt een zijvraag. /agents wijst naar Bots. /copy toont het laatste antwoord. /archive archiveert. /delete wist het gesprek. /mention neemt een bestand mee. /cd zet de werkmap. /pwd toont de werkmap. /goal zet een doel. /recap vat het gesprek samen. /memories zet het geheugen aan of uit. /approve staat de volgende vraag toe om te wijzigen. /usage toont hoeveel gesprekken er zijn.",
  },
  {
    id: "help-limits",
    title: "Wat bij de andere programma's blijft",
    body: "Dit zijn werkfuncties in VIT AI system. De Claude-app, Claude Code, de ChatGPT-app, Codex, Grok, Grok Bot, de eigen stem van ChatGPT, Gemini of Grok, Grok Imagine, de cloudcomputer van Grok Bot, de volledige Cursor-app, en de Chrome waarin jij al bent ingelogd, blijven bij die producten. Het verbruik van het ChatGPT-abonnement staat in dat programma.",
  },
];

function renderHelp(query) {
  const body = document.getElementById("help-body");
  if (!body) return;
  const needle = (query || "").trim().toLowerCase();
  body.innerHTML = "";
  for (const item of HELP) {
    const hay = (item.title + " " + item.body).toLowerCase();
    if (needle && !hay.includes(needle)) continue;
    const block = document.createElement("details");
    block.className = "fold";
    block.id = item.id;
    block.open = Boolean(needle) || item.id === "help-start";
    const summary = document.createElement("summary");
    summary.textContent = item.title;
    const text = document.createElement("p");
    text.textContent = item.body;
    block.append(summary, text);
    body.appendChild(block);
  }
  if (!body.children.length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = "Niets gevonden in de handleiding.";
    body.appendChild(empty);
  }
}

function openHelp(id) {
  const button = document.querySelector('.modes button[data-view="help"]');
  if (button) button.click();
  renderHelp("");
  const block = document.getElementById(id);
  if (block) {
    block.open = true;
    block.scrollIntoView({ block: "start" });
  }
}

document.getElementById("help-search")?.addEventListener("input", (event) => {
  renderHelp(event.target.value);
});

document.querySelectorAll(".help-jump").forEach((button) => {
  button.addEventListener("click", () => openHelp(button.dataset.helpTarget || "help-chat"));
});

renderHelp("");
