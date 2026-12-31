# Dai contatti di Vision alle tracce di Audio

Nella stanza interattiva di [Roccia Vision](https://github.com/TheRealGalli/RocciaVision) scegli **Azzera** prima della prova e **Esporta per Audio** alla fine. Il browser salva `contacts.json`. Ogni evento riporta la zona, l’istante in secondi dal primo contatto e l’intensità. Il file non contiene registrazioni, immagini o campioni.

## Prova locale

Il [convertitore](../scripts/import_contacts.py) si usa dai sorgenti di Roccia Audio con Python 3.10 o successivo. Basta la libreria standard. Conserva i file della prova fuori dai repository.

Un esempio minimo di `contacts.json` con due zone è

```json
{"format":"roccia-contacts/1","hits":[{"t":0,"zone":"A","strength":0.8},{"t":0.137,"zone":"B","strength":0.45}]}
```

Prepara un secondo file, `sound-map.json`, con gli ID già presenti in `sounds` nell’arrangiamento scelto. Per esempio, se contiene `impact` e `clap`, puoi scrivere

```json
{"A":"impact","B":"clap","C":"impact"}
```

Il file `zones.json` di Vision descrive le forme e ha una funzione diversa. Puoi usare lo stesso suono per più zone. Le tracce rimangono indipendenti. Il campione assegnato nel browser resta sul dispositivo e va associato esplicitamente a un suono disponibile in Audio.

Dalla cartella `motore/` dello ZIP o dalla radice del repository Audio indica i percorsi dei due file e il tempo della versione di destinazione.

```sh
python3 scripts/import_contacts.py ../contacts.json --map ../sound-map.json --bpm 120
```

Il comando stampa su standard output un frammento di [arrangiamento](arrangement-format.md). Legge soltanto i due JSON. I campioni si verificano in Studio. Per l’esempio si ottiene

```json
{
  "bpm": 120.0,
  "bars": 1,
  "tracks": [
    {"id":"contact_01","description":"A","bus":"fx","sound":"impact","parts":[{"hits":[[0,0.0,0.8]]}]},
    {"id":"contact_02","description":"B","bus":"fx","sound":"clap","parts":[{"hits":[[0,1.096,0.45]]}]}
  ]
}
```

## Conservare il gesto o allinearlo

Ogni colpo è una terna `[battuta, passo, intensità]`. La prima battuta è 0 e ha 16 passi in 4/4. Senza quantizzazione, 137 ms a 120 BPM corrispondono al passo 1,096. Con `--grid 1/16` il contatto scatta al passo 1, cioè 125 ms. Sono disponibili `off`, `1/4`, `1/8`, `1/16`, `1/32` e `1/64`. A metà tra due passi si sceglie il successivo, anche oltre il confine della battuta. I colpi contemporanei restano distinti. L’intensità 0 mantiene un evento silenzioso.

Il bus predefinito è `fx`. Per scegliere un altro bus usa per esempio `--bus music`. Le zone ricevono ID progressivi nell’ordine alfabetico delle chiavi della mappa. Una zona senza contatti riserva il suo numero e non genera una traccia.

## Passaggio a Studio

1. Conferma progetto, versione, BPM e revisione della bozza con `studio_live(action="status")`. Confronta gli ID restituiti con quelli di `studio_rows`. Se un ID esiste già, scegli un nome libero per la nuova traccia.
2. Usa la lista `tracks` nella bozza concordata. `bars` è il minimo per includere l’ultimo colpo. Conserva la durata del brano esistente, allungandola solo se necessario. Verifica anche `end.bar`, la coda, le sezioni e i riferimenti in `sounds`.
3. Controlla la bozza con `studio_live(action="status", review=true)` prima di salvare una nuova versione. Il convertitore non modifica il progetto, non avvia la riproduzione e non esegue un render.

Si accettano da 1 a 4.096 eventi, 1–64 zone, 30–300 BPM e al massimo 8 MiB per file. La durata calcolata in battute intere, inclusa la coda predefinita di 1,5 s, deve rientrare in 10 ore. Gli ID di suono e bus ammettono fino a 96 lettere ASCII, cifre, trattini, trattini bassi e punti interni. Se manca un’associazione o un dato non è valido, il comando termina con errore senza stampare una partitura parziale.
