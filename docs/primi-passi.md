# Roccia Audio · Studio

[Italiano](#italiano) · [English](#english)

## Italiano

L’interfaccia segue le preferenze del browser. Per passare da italiano a inglese o viceversa, usa **EN** o **IT** in alto. Puoi parlare con la tua AI nella lingua che preferisci. I nomi che hai già scelto rimangono invariati.

### 1 · Apri la cartella

Se hai già i tuoi brani, usa la cartella che contiene `motore/`, `progetti/` e `suoni-miei/`.
Se hai scaricato uno ZIP, estrailo una sola volta in una posizione vuota.

- **Roccia MCP.zip** contiene il portale e il modulo `Roccia MCP/Roccia Audio/`.
- **RocciaAudio.zip** contiene solo `Roccia Audio/`. Puoi usarlo anche da solo.
- **Installazione precedente** · Se trovi `Roccia MCP/motore/`, conserva la cartella così com’è.

In Chrome o Edge apri [rocciamcp.com](https://rocciamcp.com) oppure **Roccia MCP.html** dentro Audio.
Premi **Apri cartella** e scegli **Roccia Audio** o **Roccia MCP**. Puoi provare la demo e ascoltare i
suoni iniziali. Per scrivere musica in chat serve anche il collegamento al motore.

### 2 · Collega la tua AI

Copia questa richiesta in Claude o in una chat che possa usare file, terminale e MCP.

> Leggi AGENTS.md nella cartella che ho aperto. Trova Roccia Audio e segui le istruzioni in motore/AGENTS.md.
> Completa solo ciò che manca e verifica il collegamento di questo client a roccia-mcp.
> Controlla doctor e guide(topic="studio"). Conferma che Studio e il motore leggano gli stessi progetti.
> Conserva file, versioni, configurazione e registrazioni.

L’installazione completa richiede circa 8 GB, Python 3.10–3.13 e Node.js 22.12 o successivo.
Riavvia il client se richiesto. Per i dettagli leggi [la guida](https://github.com/TheRealGalli/RocciaAudio/blob/main/docs/install.md).

### 3 · Crea il primo brano

Chiedi in chat «Crea un progetto techno a 136 BPM. Fammi vedere prima la cassa e poi il basso». Apri il titolo appena compare. Un clic destro sul numero di una riga copia il riferimento da incollare in chat. Puoi registrare la voce e le doppie, salvare una nuova versione e chiedere un master della versione scelta.

Puoi anche partire dalla tua voce. Nella pagina dei progetti scegli **Audio → Registra**, canta il ritmo e salva. Indica il file mostrato nella tua chat e chiedi «Analizza la registrazione e proponi un beat con cassa asciutta e basso caldo».

### Dove trovi le cose dentro Audio

- **progetti/** contiene una cartella per brano, con note, versioni, registrazioni ed esportazioni.
- **suoni-miei/** contiene i suoni personali e le nuove stelle.
- **motore/** contiene il codice, l’ambiente Python e le librerie.
- **.studio/** conserva lo stato dell’interfaccia e le richieste. Può essere nascosta.

Per aggiornare, chiedi all’AI di seguire le istruzioni nella cartella esistente. Conserva i tuoi brani e le tue registrazioni.

## English

The interface follows your browser’s language preferences. Select **EN** or **IT** at the top to switch languages. You can chat with your AI in any language. Names you’ve already chosen stay the same.

### 1 · Open the folder

If you already have songs, use the folder containing `motore/`, `progetti/` and `suoni-miei/`.
If you downloaded a ZIP, extract it once into an empty location.

- **Roccia MCP.zip** contains the portal and the `Roccia MCP/Roccia Audio/` module.
- **RocciaAudio.zip** contains only `Roccia Audio/`. It works independently.
- **Earlier installation** · If you have `Roccia MCP/motore/`, keep that folder in place.

In Chrome or Edge, open [rocciamcp.com](https://rocciamcp.com) or **Roccia MCP.html** inside Audio.
Choose **Open folder** and select **Roccia Audio** or **Roccia MCP**. You can try the demo and
listen to starter sounds. To write music in chat, connect the engine next.

### 2 · Connect your AI

Copy this request into Claude or another chat with access to local files, a terminal and MCP.

> Read AGENTS.md in the folder I opened. Find Roccia Audio and follow motore/AGENTS.md.
> Complete only the missing setup steps and verify this client’s connection to roccia-mcp.
> Check doctor and guide(topic="studio"). Confirm that Studio and the engine see the same projects.
> Preserve all files, versions, settings and recordings.

A full installation takes about 8 GB and requires Python 3.10–3.13 and Node.js 22.12 or later.
Restart the client if prompted. See the [installation guide](https://github.com/TheRealGalli/RocciaAudio/blob/main/docs/install.md) for details.

### 3 · Make your first song

Ask in chat, “Create a techno track at 136 BPM. Show me the kick first, then the bass.” Open the project as soon as its title appears. Right-click a row number to copy a reference and paste it into chat. You can record vocals and doubles, save a new version and ask for a master of the one you choose.

You can also start with your voice. On the projects page choose **Audio → Record**, hum the rhythm and save. Give your AI the displayed file path and ask it to analyze the recording and suggest a beat with the sounds you want.

### Where to find your files inside Audio

- **progetti/** has one folder per song, with notes, versions, recordings and exports.
- **suoni-miei/** holds your personal sounds and new stars.
- **motore/** contains the code, Python environment and libraries.
- **.studio/** keeps the interface state and requests. This folder may be hidden.

For updates, ask your AI to follow the instructions in the existing folder and keep your songs and recordings.
