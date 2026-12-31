# Racconta la base con la voce

> «Una trap lenta e cupa. Il basso fa così: *mmm mm mmm*. E la cassa: *bum, bum bum, tcha*.»

Puoi parlare, canticchiare o fare la batteria con la bocca. Studio conserva la registrazione sul computer. La tua AI la analizza con Roccia MCP quando glielo chiedi.

## In Studio

1. Collega la cartella Roccia MCP sul computer. In **I tuoi progetti** scegli **Audio → Registra**. Puoi registrare anche senza un brano. In un progetto vuoto usa direttamente **Registra**.
2. Premi il pulsante rosso, canta il ritmo del beat e premi di nuovo per fermarti. Hai fino a cinque minuti.
3. Scegli **Rifai** per riprovare o **Salva** per conservare la registrazione. Da Audio il salvataggio crea un progetto chiamato **Voce**, **Voce 2** e così via. Il WAV resta sul computer. Nessuna analisi parte da sola.
4. Quando compare **Registrazione salvata**, indica nella tua chat il file mostrato. Puoi scrivere «Ho registrato il ritmo in progetti/voce/references/idea-1.wav. Analizzalo e proponi un beat con cassa asciutta, basso caldo e archi. Lasciami ascoltare la prima versione in Studio».

Se hai già una base e vuoi incidere una traccia musicale, usa **+ Voce** in Tela. In chat indica progetto, versione e numero della take che vuoi far analizzare. Il registratore di Audio salva invece il riferimento separato dal mix.

Con MCP, per un riferimento già salvato usa `voice_idea` con `action="list"` nel progetto corrispondente. Controlla il percorso e invoca `action="listen"` con `idea=N` sul numero indicato. Conserva la registrazione originale e chiedi conferma se la scelta fra più take è ambigua.

Il titolo può cambiare senza spostare la cartella. Quando la tua AI salva la prima versione, la trovi in Tela.

## In chat

| Cosa chiedi | Cosa succede |
| --- | --- |
| «Fammi un progetto vuoto» | Il progetto compare in Studio e basta. |
| «Fammi un progetto dove registro l’idea a voce» | L’AI crea il progetto e ti dà il link del registratore. |
| «Ho un memo vocale, ecco il file» | L’AI lo importa nel progetto e lo ascolta. Vanno bene M4A, MP3, WAV, FLAC. |

Un messaggio dettato in chat arriva all’AI soltanto come testo. Per farle sentire una melodia o un ritmo serve la registrazione.

## Farsi capire meglio

- **Di’ cosa stai per fare.** «Il basso fa così» prima di canticchiare assegna quelle note al basso. Funziona con cassa, piano, violini, melodia, ritornello.
- **Lascia una pausa** fra una cosa e l’altra. Mezzo secondo basta.
- **Una linea alla volta.** Se fai basso e batteria insieme con la bocca, le note si confondono.
- **Ripeti il giro due volte.** Il tempo si legge meglio.
- **Di’ anche cosa non vuoi.** «Senza hi-hat», «niente voci», «lascia spazio per cantare».

## Cosa controllare

L’ascolto è una stima. Una voce scivola fra le note e il tempo può risultare la metà o il doppio. La tua AI può segnalarti le letture incerte e chiederti un chiarimento prima di comporre. Il genere dedotto è un punto di partenza che puoi cambiare.

Se scegli una registrazione fra tante, l’anteprima proposta in chat indica il suo numero. Puoi chiedere «Prima di salvare, dimmi cosa hai tenuto della mia voce e cosa hai aggiunto». Se correggi tempo o tonalità durante l’ascolto, la bozza conserva la correzione. A parità di registrazione il tempo indicato da te ha la precedenza sul metronomo, che a sua volta precede il numero riconosciuto nel parlato.

Se mancano parole, note e colpi utilizzabili, il motore suggerisce come riprovare. Nel silenzio controlla il microfono. Se il parlato è rimasto senza trascrizione, puoi ripetere l’analisi dello stesso file. Puoi anche indicare tu un genere o scrivere la tua idea in chat per partire da una base di stile.

La registrazione originale resta in `references/idea-1.wav` dentro il progetto. Non entra nel brano e non viene esportata. L’analisi avviene sul computer. Il testo di quello che hai detto arriva al modello collegato solo quando l’AI in chat legge l’idea.
