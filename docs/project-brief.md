# merkle-city — project brief

## Fase 1 — Decisioni di sviluppo (confermate)

### Obiettivo
Impronta visiva deterministica di un dataset: una città lowpoly generata in Blender a partire dalla merkle root dei dati inseriti. Progetto generativo/portfolio, personale, nessuna scadenza. Licenza MIT.

### Input e merkle tree
- Input: righe di testo, file, cartella, oppure `--root <hex>` diretta.
- Foglie = `sha256(contenuto)`; albero SHA-256 stile RFC 6962 (prefisso `0x00` foglie, `0x01` nodi interni), nodo dispari promosso. Vettori di test noti.
- Privacy: si conservano solo hash (foglie e root), mai il contenuto.

### Seed → città
- Root = seed globale (layout, palette, ora del giorno).
- Dimensione ∝ log2(numero foglie), max 64 quartieri, budget < 500k triangoli; foglie in eccesso raggruppate.
- Hash di ogni foglia semina il proprio quartiere: dataset simili → città largamente simili.
- PRNG custom (non `random` di Blender/numpy), determinismo bit-per-bit a parità di Blender major.minor.

### Generazione
- Layout: suddivisione ricorsiva dei lotti (BSP), parametro "regolarità" dal seed. Tensor field / L-system in futuro.
- Asset tutti procedurali via bmesh, nessun file esterno: case, condomini, grattacieli, negozi; strade, marciapiedi, incroci; ponti (travata/arco/sospeso, solo su acqua); terreno, acqua (fiume/costa), alberi, parchi; lampioni; veicoli statici (auto, furgone, bus, taxi); landmark 1–3 nel quartiere centrale (torre, stadio, cattedrale, faro solo con costa, ruota panoramica, obelisco). Niente persone.
- Stile: flat shading, vertex color con un unico materiale, palette 5–8 colori dal seed (HSL/OKLCH), ora del giorno dal seed (notte → finestre accese).
- Il piano salva già i percorsi stradali per una futura animazione dei veicoli.

### Architettura
- Python + `uv` + `typer`.
- `core/`: Python puro (merkle, PRNG, pianificazione) → piano JSON deterministico, testabile senza Blender.
- `blender/`: script eseguito con `blender --background --python`, traduzione 1:1 piano → geometria.
- Blender 4.5 LTS installato dall'utente, trovato via `BLENDER_PATH` (`.env`) con fallback al PATH.

### Output
- `.blend`, render PNG isometrico EEVEE con overlay (root, n. foglie), `.glb` con root in `extras`.

### Test
- Golden test: input fissi → hash del piano atteso.
- Hash del `.glb` tra due run, in locale e in CI con Blender headless.
- Niente test visivi.

### Criteri di successo MVP
- Stesso input → stesso piano e stesso `.glb`.
- ~100 foglie → città in < 60 s su questo PC.
- 10 seed → città visibilmente diverse e sensate (nessuna sovrapposizione, ogni lotto raggiungibile da una strada).
- Render PNG da portfolio.

### Futuro
Tensor field, veicoli animati + turntable, viewer web three.js su GitHub Pages (stile del sito personale), add-on Blender.

### Repo
`C:\Users\bissochan\Desktop\coding\github\merkle-city`, solo `git init` locale per ora.

## Fase 2 — Requisiti di dominio (confermati)

### Artista generativo
- Tratti con rarità esplicite (ora del giorno, stagione, terreno, palette, stile architettonico), salvati nel piano e negli `extras` del glb.
- Stagioni (neve, fogliame autunnale, alberi spogli) e nebbia leggera; niente pioggia.
- Inquadratura canonica: diorama isometrico ortografico su zolla di terra tagliata con strati visibili.
- Render 2048×2048, sfondo a gradiente dalla palette, overlay mono discreto (root, n. foglie), `--no-overlay`.
- Atmosfera (luce, palette, stagione) dipende dalla root; la struttura resta stabile aggiungendo dati.

### Tech artist 3D
- Varianti limitate per tipo (es. 8 alberi, 6 auto) istanziate: linked duplicates in Blender, mesh condivise / `EXT_mesh_gpu_instancing` nel glb. Edifici unici da moduli riusabili.
- Finestre: vertex color su facce a griglia (default); `--detail high` per inset geometrico.
- 2 materiali: base + emissivo (finestre accese di notte).
- 1 unità = 1 m, Z-up in Blender, città centrata nell'origine, lotto standard 20×30 m, piano ~3 m.
- Niente bevel/outline nell'MVP (Freestyle eventualmente come opzione di render).
- Export deterministico: nomi stabili (`bldg_q03_l12`), creazione in ordine canonico; se il glb grezzo non è stabile, hash su forma canonica.

### Urbanista
- Quartieri disposti a spirale nell'ordine delle foglie (foglia 0 al centro); forma del quartiere dalla propria foglia.
- Terreno e acqua seminati dalla prima foglia; atmosfera dalla root.
- Gerarchia stradale: viali (4 corsie, alberati), strade di quartiere (2 corsie), vicoli/pedonali. Veicoli solo sui primi due livelli.
- Zoning a gradiente: centro (grattacieli, uffici, landmark) → misto → residenziale → verde/agricolo; ~10% eccezioni seminate.
- Validatore nel `core/` + property test (Hypothesis): nessuna intersezione, ogni lotto su strada, grafo stradale connesso (ponti inclusi), niente edifici sull'acqua, ponti perpendicolari ±30°.
- Piazza in ogni quartiere centrale, parco grande ogni 3–4 quartieri, landmark affacciati su piazze/parchi.

### Crypto / data engineer
- Ordine foglie: cartelle per path relativo (byte UTF-8, separatore `/`), righe nell'ordine del file; `--sort-by-hash` opzionale.
- Righe: newline rimosso, UTF-8 così com'è, niente trim né NFC, righe vuote saltate (`--keep-empty`). File in byte grezzi.
- Foglia file = `sha256(0x00 || len(path) || path || content)`.
- Spec in `docs/merkle-spec.md` con vettori di test; comando `merkle-city root`.
- `merkle-city prove` (proof + quartiere evidenziato) dopo l'MVP; il piano ha già il mapping foglia → quartiere.
- Quartieri = sottoalberi del merkle tree a una certa profondità (max 64).

## Fase 3 — Revisione esperti (tutte le azioni adottate)

Profili approvati: software architect, QA/test engineer, performance engineer, security engineer.
Esclusi: privacy/GDPR e legale (solo hash, MIT), compliance, ML, DevOps, FinOps, UX (solo CLI), data analyst/PM.

### Azioni consolidate
| # | Priorità | Azione | Fonte |
|---|---|---|---|
| 1 | must | Quartiere = blocco allineato di 2^k foglie, k = max(0, ceil(log2(n/64))); seed = hash del sottoalbero. Re-grouping solo alle soglie 64·2^k, documentato | architect |
| 2 | must | PRNG con stream separati per scopo: `sha256(seed ‖ label)` | architect |
| 3 | must | Piano JSON con coordinate intere in mm, niente trig di libm nel core (tabelle o calcolo intero) | architect, QA |
| 4 | must | `plan_version` + versione generatore nel piano; cambi di algoritmo = bump esplicito dei golden | architect |
| 5 | must | Script Blender autonomo (solo stdlib + bpy/bmesh), legge solo il JSON; niente `bpy.ops` | architect, perf |
| 6 | must | Blender lanciato con `--background --factory-startup --disable-autoexec`, args in lista senza shell, versione 4.5.x verificata | security, QA |
| 7 | must | Vettori merkle: n = 0 (errore), 1, 2, 3, 5, 7, 64, 65; input vuoto = errore | QA |
| 8 | must | Determinismo glb: forte sulla stessa macchina; cross-OS su forma canonica quantizzata | QA |
| 9 | should | CI Linux + Windows con Blender 4.5 portable pinnato e in cache | QA |
| 10 | should | Hashing in streaming a chunk; limite configurabile di foglie | perf, security |
| 11 | should | Symlink non seguiti di default; scrittura solo dentro `--out` | security |
| 12 | should | Tempi per fase loggati (merkle, piano, geometria, render, export) | perf |
| 13 | should | Geometria aggregata per quartiere + mesh condivise per le varianti; misurare prima di introdurre geometry nodes | perf |
| 14 | could | Fallback render (Workbench o Cycles CPU) se EEVEE headless non è disponibile | perf |

## Fase 4 — Scaffolding

- `.gitignore`: sezioni secrets, OS, editor, Claude Code, Python (+ `.hypothesis/`), Blender (`*.blend1`, portable), dati/output (`data/`, `out/`), log. Niente Node/Jupyter.
- `.env` / `.env.example`: `LOG_LEVEL`, `OUTPUT_DIR`, `MAX_LEAVES`, `BLENDER_PATH`, `BLENDER_VERSION`, `RENDER_ENGINE`.
- Nessun frontend nell'MVP; il futuro viewer web userà lo stile del sito personale (`personal-site/src/styles/global.css`).
- Blender installato: **5.2.3 LTS** (sostituisce la 4.5 LTS prevista in Fase 1). `.env`: `BLENDER_VERSION=5.2`.
- `.gitattributes` forza LF: i file di fixture vengono hashati byte per byte, quindi la conversione CRLF di Git su Windows cambierebbe le root attese.
- `uv` non è installato: va installato dall'utente prima di creare `pyproject.toml`.

## Ridisegno (planner/7) — decisioni confermate

Feedback dopo i primi render: città troppo dispersiva e stile anonimo. Riferimenti: diorami lowpoly "cartoon" (Sketchfab, Fab).

- Scala: da 1 a 9 isolati (3 × 3), isolati di 48 m, strade di 16 m (marciapiedi 3,5 m), ogni isolato circondato da strade con incroci e strisce pedonali. Ogni isolato è un sottoalbero del merkle tree (max 9 gruppi).
- Colori: palette curate scelte dalla root (mediterranean, pastel, pop, candy, nordic), un colore diverso per ogni edificio dentro l'isolato.
- Edifici a moduli: palazzine, condomini, uffici a vetrate, negozi, case a schiera; vetrine con tende a strisce e insegne, portoni con pensilina, cornici delle finestre, marcapiano, cornicioni, balconi, parapetti, tetti con condizionatori, serbatoi, antenne, lucernari o giardini pensili.
- Strade: marciapiedi con cordolo, mezzeria tratteggiata, strisce pedonali, lampioni, veicoli con ruote e fari, viali alberati (linee intere, una specie per via).
- Più natura: campagna alberata attorno alla città, parchi con laghetto e aiuole, giardinetti, cortili, giardini davanti alle case.
- Acqua alla nuova scala: canale con banchine e ponti di pietra, oppure lungomare con promenade (faro sul molo), oppure niente.
- Landmark: al massimo uno, sull'isolato centrale (fontana, ruota panoramica, chiesetta, torre dell'orologio), più il faro.
- Luce morbida: EEVEE con ray tracing e fast GI, sole a 5°, sfondo neutro chiaro; render 4:3.
- Tenuta tutta l'infrastruttura (merkle, PRNG, validatore, CLI, CI, determinismo); nessuna compatibilità con i piani precedenti.

## Strade, fiumi e landmark (planner/8) — decisioni confermate

- Rete stradale non a scacchiera, dalla prima foglia (stabile quando si aggiungono dati): l'anello esterno è sempre carrabile (strade, stradine), i corridoi tra isolati possono essere vie pedonali o giardini lineari (super-isolati), intere linee possono essere viali con spartitraffico alberato.
- Fiume naturale con al massimo 5 curve (anse alternate), largo 10–16 m, scavato nel terreno; i lotti sull'acqua diventano giardini, isolati interamente bagnati diventano parchi, ponti dove le strade lo attraversano. Il canale resta come variante rara.
- Catalogo di landmark ampliato: 12 grandi sull'isolato (fontana, torre TV, ruota panoramica, chiesetta, torre dell'orologio, arco di trionfo, cattedrale, obelisco, statua, teatro, museo, stadio) e 4 in campagna (traliccio radio, mulino, serbatoio d'acqua, osservatorio), più il faro. Dalla root, **almeno uno per città**.
- Blender gira con un solo thread: lo scavo booleano del fiume altrimenti produce mesh diverse a ogni esecuzione e il glb non sarebbe deterministico.

## Migliorie visive (planner/9–12)

- Resa "miniatura", solo nel render: profondità di campo stretta sul centro della zolla
  (tilt-shift, anche in ortografica), bloom notturno dal compositor, foschia per il tratto
  `fog` (mist pass), nuvole lowpoly e uccelli posizionati in modo deterministico dalla
  root, cielo stellato di notte, look `Medium High Contrast` sul transform `Standard`
  (AgX desatura troppo la palette). Film trasparente: lo sfondo lo dipinge il compositor.
- Vita in strada e sull'acqua (planner/9): semafori, fermate bus, idranti, dehors davanti
  ai negozi nel colore dell'insegna, chioschi, fioriere, biciclette; moli, barche a remi,
  barche a vela, traghetto, anatre; schiuma lungo le rive e acqua lucida (terzo
  materiale). Niente persone. Ingombri a cerchi interi, controllati dal validatore.
- Terreno (planner/10): colline morbide sul bordo di campagna (30 m), città, acqua e
  landmark in piano; griglia di altezze intere nel piano; argini del fiume inclinati
  (taglio booleano a trapezio); il taglio della zolla segue il rilievo con gli strati.
- Edifici (planner/11): piante a L/U con ali più basse, torri d'angolo con cupoletta,
  mansarde e tetti a padiglione, terrazze, pannelli solari, serre, orti, facciate
  bicolori e murales. La volumetria dipende solo dal seme dell'isolato, lo stile dalla
  root.
- Inquadratura (planner/12): camera adattata alla geometria reale (margine 4 %) e
  vista dalla root tra quattro angoli (tratto `view`).

## Strade non a griglia (planner/16–17) — decisioni confermate

- Rete stradale come grafo (incroci = nodi, strade = polilinee larghe 16 m), isolati,
  lotti e strade come poligoni interi che condividono i vertici e coprono esattamente il
  sito; ogni edificio ha un proprio frame (origine e direzione a 1°).
- Layout dalla prima foglia, così la rete resta stabile quando si aggiungono dati:
  griglia, griglia deformata, organico, diagonali (isolati triangolari), radiale (piazza
  tonda e spicchi). Canale e lungomare restano su griglia fino a una fase successiva.
- Sugli isolati poligonali i lotti nascono da tagli successivi; gli edifici restano
  rettangoli ruotati lungo la strada. Edifici a cuneo, facciate curve, piazze tonde o
  triangolari, rotatorie e semafori più visibili sono le fasi successive.

## Lotti e edifici che seguono le strade (planner/18) — decisioni confermate

- Gli edifici restano squadrati come regola: sulle strade deformate lasciano più
  marciapiede o cortile. Solo alcuni seguono il lotto (cunei, spicchi, "flatiron" con la
  prua smussata, più spesso sui triangoli delle diagonali) e alcuni hanno la sola
  facciata su strada che segue la curva, squadrati sugli altri tre lati.
- Nella città radiale gli spicchi si dividono in lotti più piccoli, riempiti da più
  edifici squadrati di altezze diverse.
- I pezzi d'isolato piccoli e i triangoli tagliati dalle diagonali diventano piazzette
  (fontana, statua, obelisco o un grande albero); i parchi seguono la forma
  dell'isolato con viali dal centro.
- Gli edifici rettangolari si orientano sulla corda dell'intero fronte su strada.

## Rotatorie e semafori (planner/19) — decisioni confermate

- Rotatorie scelte sulla rete potenziale (stabili): incroci di 4+ strade, mai due vicine,
  mai sull'acqua; sempre dove si incrociano le diagonali, così i piazzali a 45° hanno
  un'isola grande. Isola con fontana, aiuole, albero o statua; auto che girano in senso
  antiorario; niente semafori.
- Semafori più visibili: palo alto con braccio sopra la strada e luci accese.

## Lungomare e strade di campagna (planner/20) — decisioni confermate

- Il lungomare vale per tutti i layout: il mare comincia dove finisce la rete potenziale
  su quel lato. Il canale resta sulla griglia, di cui segue le linee.
- Nella città radiale i raggi proseguono in campagna fino al bordo della zolla; le
  strade di campagna sono polilinee e il traffico tiene la destra anche lì.

## Laghi (planner/21) — decisioni confermate

- Nuovo terreno "lago" (15 %), per tutti i layout: una linea corta e larga con le
  estremità arrotondate, sul bordo della città o appena fuori, dalla prima foglia.
  Riusa tutto il fiume (argini, ponti, giardini e parchi sulla riva); il builder chiude
  la riva attorno alle estremità. Pontile, barche e anatre.

## Rete non a griglia: verifica finale (fase 6)

- Piani casuali da root (1–9 isolati) validati con Hypothesis; ogni layout compare con
  ogni acqua (il canale solo sulla griglia).
- Misure su una città per layout (la più fitta tra 200 root): 117k–142k triangoli,
  build completo 4–10 s; il più lento è il taglio booleano del lago (circa 2 s).

## Stili di città (cambiamento 2) — decisioni confermate

- Lo stile viene dalla root, con pesi uguali, uno per città; la grandezza del dataset agisce
  solo dentro lo stile (quanti edifici grandi, landmark). Aggiungere dati può quindi
  cambiare anche terreno e layout, perché i loro pesi dipendono dallo stile.
- Lo stile sposta ora e meteo; la pioggia solo per il cyberpunk. Ologrammi solo nel render,
  salvo un'opzione esplicita che li mette nel glb. Immagini solo come riferimento, tutto in
  bmesh; budget sotto 500k triangoli e circa 10 s.
- Stili, uno per fase: contemporanea (l'aspetto di oggi, planner/22), cyberpunk, metropoli,
  antica Roma, medievale, paese di campagna, rurale, solarpunk, futuristico, rovine (sul
  tracciato di un altro stile), orientale di montagna; poi Cinque Terre, medina, fiordo,
  steampunk, Petra, Marte, palafitte, art déco, brutalismo.

## Cyberpunk (planner/23) — decisioni confermate

- Notte quasi sempre, smog, pioggia una volta su due; nessun albero, campagna polverosa;
  torri molto più alte e fitte; palette neon, finestre accese ridotte.
- Neon sugli edifici (fasce, spigoli, insegne a bandiera, cartelloni), ologrammi pallidi e
  quasi acromatici in cielo, scritte rotanti delle corporazioni (Arasaka, Militech, Trauma
  Team, Kang Tao, BioTechnica, SoulKiller, NetWatch) su una torre, raramente due.
- Fogne (tombini con vapore, scarichi), porto sempre sul mare, treno sopraelevato sulle
  strade, passerelle tra le torri, ponti sospesi sul fiume.
- Torri abitative della malavita (finestre minuscole, luci malate, condizionatori, sporco,
  insegne rotte) e favelas su parchi, isolati di bordo e anello esterno.
- Sfocatura ridotta perché i neon restino nitidi. Vicoli dentro gli isolati: rimandati.

## Metropoli (planner/24) — decisioni confermate

- Torri di vetro dalle forme riconoscibili (tubi, anelli, cetriolo, vela, Taipei, art déco,
  One World, cupola, lesene, piramide), spesso su un podio; palazzine storiche in mattone
  con archi e serbatoi d'acqua; eliporti; parcheggi a raso; parchi alberati.
- Quasi sempre di giorno, cielo limpido, vetro lucido, finestre accese dimezzate. Niente
  allungamento degli edifici: le torri hanno già la loro altezza.

## Antica Roma (planner/25) — decisioni confermate

- Domus soprattutto (a schiera sui lotti lunghi, atrio aperto con la vasca per l'acqua
  piovana a terra), templi, tholoi, terme, basiliche; insulae di 4 piani con 1–2 piani
  posticci di legno; edifici che riempiono il lotto; parchi rari (1 su 20), a horti.
- Foro, anfiteatro, grande tempio, teatro, circo, arco, colonnato, colonna; ville e tholoi
  in campagna. Mura con porte, acquedotto in 5 città su 6 con il castello d'acqua, tombe e
  cipressi lungo le vie fuori dalle mura.
- Niente di moderno: carretti, bracieri, banchi del mercato, galee, ponti ad archi; strade
  di terra con lastre di basalto; campagna color fieno, vigneti e oliveti, pini e cipressi.

## Medievale (planner/26) — decisioni confermate

- Castello sempre; cattedrale gotica in metà dei borghi, sul lotto più grande; pievi col
  campanile e cimitero, torri civiche; forche frequenti, mulini e fattorie in campagna.
- Case piccole e povere (1–2 piani) a graticcio, in pietra o di paglia, sparse in file
  irregolari un po' distanziate; campi coltivati anche dentro il paese.
- Strade di terra senza marciapiedi, alcune ridotte a solchi nell'erba; ponti di assi;
  sentieri color terra. Mura col fossato solo nel 30% dei borghi di almeno 6 isolati.
  Pochi alberi in paese, foreste fitte attorno.

## Campagna (planner/27) — decisioni confermate

- Paese di campagna e rurale uniti in un solo stile, sulle immagini di fattorie: case di
  legno col portico, fienili rossi con silos, emporio, chiesetta bianca; campi, orti,
  frutteti, arnie, recinti e pascoli con pecore, maiali e mucche.
- Strade di terra arancione, ponti di legno, pali della luce, trattori e pick-up; elevatore
  del grano, pompe a vento, mulini e pale eoliche.

## Solarpunk (planner/28) — decisioni confermate

- Città fitta di torri verdi (bosco verticale, anelli, ciottoli, onde, moduli) e condomini
  con tetti a giardino, serre, pannelli e turbine; rampicanti; piazze d'acqua a vasche
  tonde con jacaranda; supertree, biodomi, cupole geodetiche, torri del vento.
- Metà delle città sono dense: quasi solo torri e condomini alti. Palme, cascate lungo le
  facciate e piscine sui tetti; tram bianco sopraelevato, passerelle, dirigibili nel render.

## Futuristico (planner/29) — decisioni confermate

- Città retrofuturista luminosa: torri di dieci forme (ago con dischi, cono, goccia,
  piramide, pagoda di vetro, canne d'organo, torre torta, lama, elica, fungo), cubi di vetro
  a costoloni, cupole, blocchi bianchi; Space Needle, sfera, fontana scultura, arco;
  spazioporti, radar, campi solari.
- Bianco, azzurro, turchese, viola e magenta; alberi verde mela in ogni stagione;
  monorotaia bianca e navette volanti nel render.

## Rovine (planner/30) — decisioni confermate

- Città antica invasa dalla natura: colonnati spezzati, muri crollati, archi isolati,
  torri spezzate, case senza tetto, terrazze a gradoni e vasche; piramide a gradoni,
  tempio con cascata, arena in rovina, grande porta; torri spezzate, cerchi di pietre e
  acquedotti crollati fuori città.
- Acqua dominante (fiumi e laghi larghi il 70% in più, niente porto), strade e piazze di
  sabbia, foreste e palme, verde in ogni stagione; niente traffico né lampioni; ponti
  spezzati con pietre di guado.

## Orientale di montagna (planner/31) — decisioni confermate

- Città fra Giappone, Cina e immaginario murim in una valle: montagne ripide ai bordi, con
  roccia nuda, muschio e terrazze, pinnacoli carsici con pini e padiglioni, case su
  palafitte aggrappate ai pendii; uno o due isolati possono essere essi stessi montagne.
- Case a schiera (machiya), capanne, case da tè e locande con balconate e lanterne, case a
  corte, templi, pagode, torri della campana e di guardia, santuari con torii, cortili di
  addestramento, palco da duello, giardini zen; villaggi di casette nei parchi; metà
  delle città dense.
- Monumenti: pagoda, castello, sala della setta, padiglione sul laghetto; fuori città
  monastero appeso, padiglione sul pinnacolo, santuario con cascata, paifang.
- Palette viva: tetti neri, verde acqua, arancio, blu, giada e rossi; lacca rossa, intonaco
  bianco, legno caldo; strade di terra ocra; ciliegi rosa in primavera, aceri rossi in
  autunno; torii rossi nell'acqua, ponti a schiena d'asino, sampan, risaie e tè.

## Dislivello e scogliere (planner/32) — decisioni confermate

- Una città su quattro sta su terreno in dislivello, in ogni stile: metà circa dolce, come
  una collina, metà rocciosa, come una montagna; altezze fino a 75 piani ammesse.
- Città dolce: tutta su un unico versante alto 58–70 m, che sale da un lato all'altro
  dell'immagine (mai verso la camera o in fuga, dove non si nota); case basse ai piedi,
  torri in cima, lotti ripidi aperti a gradoni con scalinate.
- Città rocciosa: una montagna di 20–75 m dentro la città, su mezzo isolato o su uno,
  due, tre o quattro isolati, con le strade comprese che la attraversano in galleria;
  strada a tornanti, case incastonate nella roccia, torri in cima e, se è piccola, una galleria su una strada accanto.
- Strade che salgono, incroci in piano, edifici sempre dritti su terrazze con muri di
  contenimento (muretti a secco o roccia).
- Una città sul mare in dislivello finisce in una scogliera alla Cinque Terre: lungomare
  in quota, borgo di pescatori colorato aggrappato alla roccia, faraglioni.
