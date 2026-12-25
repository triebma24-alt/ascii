# ASCII-Auge und Koi-Teich

Animierte ASCII-Bilder fürs Terminal, geschrieben in Python: ein [Koi-Teich](#koi-teich)
und ein [Auge](#das-auge) in zwei Versionen.

## Koi-Teich

![Koi-Teich im eigenen Fenster](docs/koi-teich.png)

Ein kleiner Gartenteich von oben (`src/koi_teich/`, benötigt numpy). Darin schwimmen Kois in
sechs Farbschlägen (Kohaku, Showa, Ogon, Tancho, Asagi, Sanke), Goldfische,
Schleierschwänze, ein Wels am Grund und ein Schwarm Elritzen. Jeder Fisch bekommt beim Start
sein eigenes Muster. Unter Windows kommen die Kois zum Mauszeiger, und ein Klick
ins Wasser wirft Futter.

Als VS-Code-Extension:

```powershell
code --install-extension extension-teich/koi-teich.vsix
```

Danach rechts unten auf **Koi-Teich** klicken oder `Strg+Alt+T` drücken. Fehlt numpy, richtet
die Extension es beim ersten Start selbst ein. Ohne VS Code:

```powershell
python -m pip install -r requirements.txt
python src/koi_teich/main.py --window
```

| Taste | Wirkung |
| --- | --- |
| Mausklick / `f` | Futter an der Maus / irgendwo |
| Leertaste | aufs Wasser klopfen, die Fische schießen davon |
| `+` / `-` | mehr / weniger Kois (1 bis 14) |
| `r` | Regen |
| `t` | Tageszeit: Tag, Abend, Nacht mit Glühwürmchen |
| `m` | Maus beachten an/aus |
| `b` | ASCII- oder Blockzeichen |
| `p` | Pause |
| `q`, `Esc` oder `Strg+C` | beenden |

Dieselben Einstellungen gibt es beim Start, zum Beispiel
`--light nacht --koi 10 --rain`; alle zeigt `--help`.

| Datei | Aufgabe |
| --- | --- |
| `src/koi_teich/fish.py` | Fischarten: Maße, Verhalten, gemalte Haut |
| `src/koi_teich/pond.py` | Teichform, Schwimmen, Schwarm, Futter, Wellenringe |
| `src/koi_teich/renderer.py` | Bildaufbau und Zeichenwahl |
| `src/koi_teich/window.py` | eigenes Fenster, Maus, Ausgabe im Hintergrund |
| `src/koi_teich/main.py` | Argumente, Tasten, Start |
| `extension-teich/` | VS-Code-Extension, neu bauen mit `npm test` und `npm run package` |

Tastatur, Hauptschleife, Zeichenformen und Konsolenausgabe nutzt der Teich aus dem Auge mit.

## Das Auge

Ein detailliertes, animiertes menschliches Auge fürs Terminal, geschrieben in Python. Es blinzelt, schaut umher, zittert leicht beim Fixieren
und verändert die Pupille je nach Licht und Stimmung.

Es gibt zwei Versionen:

- **Claude-Auge** (`src/eye_claude/`): hochaufgelöst, mit dem Claude-Stern als Pupille,
  auch als VS-Code-Extension mit eigenem Fenster. Benötigt numpy.
- **Einfaches Auge** (`src/eye_anim/`): läuft in jedem Terminal, ohne zusätzliche Pakete.

## Claude-Auge

![Claude-Auge im eigenen Fenster](docs/claude-auge.png)

Die Szene ist dunkel und läuft ins Schwarze aus, nur Iris und Stern leuchten. Im
Stern kreisen die Zeichen um die Mitte, während seine Form stehen bleibt. Unter Windows folgt das Auge dem Mauszeiger auf dem ganzen Bildschirm; `f` oder
`--no-mouse` schaltet das ab. Die Helligkeiten stehen in `Lighting` in
`src/eye_claude/layers.py`.

### Iris-Motive

![Yin-Yang, Koi, Galaxie, Feuer, Drache und Lotus](docs/iris-motive.png)

`i` blättert durch sechs bewegte Motive, `c` durch die natürlichen Farben Blau, Grün,
Braun und Grau. Direkt starten geht mit `--iris koi`; möglich sind `yinyang`, `koi`,
`galaxie`, `feuer`, `drache` und `lotus`. Bei Yin-Yang weiten sich die beiden Punkte statt
der Pupille, beim Drachen der Schlitz. Neue Motive kommen als Funktion in
`src/eye_claude/motifs.py`.

### Als VS-Code-Extension

```powershell
code --install-extension extension/claude-auge.vsix
```

Danach in VS Code rechts unten auf **Claude-Auge** klicken oder `Strg+Alt+A` drücken.
Das Auge öffnet sich in einem eigenen Fenster in passender Größe. Fehlt numpy, richtet
die Extension es beim ersten Start in einer eigenen Umgebung ein.

### Ohne VS Code

```powershell
python -m pip install -r requirements.txt
python src/eye_claude/main.py --window
```

Ohne `--window` läuft es im aktuellen Terminal. Je mehr Zeichen hineinpassen, desto
feiner wird das Bild; empfohlen sind 200 x 70. Die übrigen Tasten und Optionen sind
dieselben wie beim einfachen Auge.

### Extension neu bauen

```powershell
cd extension
npm test
npm run package
```

## Einfaches Auge

```text
                 .  ...........././...//.//====...===.===...........
              .......:../::::::////://==/===================::==...:...... .
            ....:::://://///////////////:==========================:::::.....
         ....:..://////////////////////===============================::.:....
         .....::.////////////////://::==:=--::::-:-:::---------:::==========....
        .......:./:////::://:/:::::::::::-----------=-----=----------=========...
       ......:.::.:.:::.:.:::::::::::::::::-:::::--:----:---:-----:---::::======
        .......:....:.::..::::::::.:..    /  / / /. /./::::::::::::::::::::.....
       ......:........:.::::::..   |.|-||-/-/-/-/-//:/. / ..::::::::::::::..:...
       . ..............:..... \.:|-|=|=|=|-////////=/=//=//./ /.:::::::::::::....
        ................. \.:\-\=|-|*****##########/#/-//-/-//:// .::::::::.....
         ...... .  . .. \.-\-|=|***=..:::.-:---:-:::.=#####/-//=-// .:::::.....
         ...... .     \:\\-\***+***.=:.#@@*++++*+:..-.***++####-/--// ..:::.....
        ........     .\--\*++*#%%#.=+++@@@@     -+-:.=.#%%#**++##//-//:-/-::.....
        ......:.   ::--\*=*###%%##-+==++         +*==+-##%%###**+=#/-=//.  -....
       . ....::. :---===+*++##%%##-===*+         *#***+##%######**+=#/-//-.  ....
        ......:::--==+==###%#%%%%#:+-:-*+       *#*+==:#%%#%%#+#****+=#:::.:.....
       .....:::..==-**##*####%%%%##:==++#%+*#**@#*==+-##%%%######**///-::::......
        .....::::_________####%#%%##-=+*=:=##++=###*=##%%%######///::\\:.::.:...
       .......:..::-:-:::-_______===##-==+*##+**+*=##%%%###====/\--\-:..:::....
         ...::.::::...::-::-::-/--|:=======================--\--\-:..:::::::....
        .....:::::::::.. ...::-::-|:||:|--|--|::|-|-:\--\--\:\:...::::::::::...
          ...:..::::::::::::.....:::--:---|--|--|-|--\--:::...::::::::::::... .
           .....::::::::::::::::::.:....:..::.:.::.::.::::---:::--:-:::.:...
             .....::::.::::::::::----:-:----:-------------------:::::.::...
              . . ........:.::..::::::::::::::--::::--::::::::::.::....  .
```

### Starten

Benötigt wird Python 3.10 oder neuer.

```powershell
git clone https://github.com/triebma24-alt/ascii.git
cd ascii
python src/eye_anim/main.py
```

Am besten wirkt es in Windows Terminal oder im VS-Code-Terminal mit mindestens
100 x 30 Zeichen auf dunklem Hintergrund. Die Mindestgröße ist 40 x 16.
Das Auge passt sich der Fenstergröße an.

## Steuerung

| Taste | Wirkung |
| --- | --- |
| `1` `2` `3` `4` | Stimmung: ruhig, wachsam, müde, neugierig |
| `m` | nächste Stimmung |
| Pfeile oder `w` `a` `s` `d` | Blick lenken, zwei Richtungen ergeben eine Diagonale |
| `0` | geradeaus schauen |
| Leertaste / `h` | blinzeln / Halblidschluss |
| `+` / `-` | Licht heller / dunkler, die Pupille reagiert |
| `c` | Irisfarbe wechseln |
| `b` | ASCII- oder Blockschattierung |
| `p` | Pause |
| `q`, `Esc` oder `Strg+C` | beenden |

Nach einem Tastendruck wandert der Blick nach 2,5 Sekunden wieder von selbst.

## Optionen

```powershell
python src/eye_anim/main.py --mood neugierig --iris grün --charset blocks --fps 40
python src/eye_anim/main.py --snapshot --size 100x30
python src/eye_anim/main.py --help
```

`--no-color` oder die Umgebungsvariable `NO_COLOR` schaltet die Farben ab.

## Aufbau

| Datei | Aufgabe |
| --- | --- |
| `src/eye_anim/layers.py` | Rig-Daten: Lider, Braue, Iris, Pupille, Glanzlichter, Farben |
| `src/eye_anim/states.py` | Bewegung: Stimmungen, Blinzeln, Blick, Pupillenreaktion |
| `src/eye_anim/renderer.py` | Bildaufbau und Terminal-Ausgabe |
| `src/eye_anim/main.py` | Argumente, Tastatur, FPS-Limiter, Hauptschleife |
| `src/eye_claude/layers.py` | Rig-Daten des Claude-Auges: Haare, Iris- und Adertextur, Stern |
| `src/eye_claude/motifs.py` | bewegte Iris-Motive |
| `src/eye_claude/shapes.py` | Umriss des Claude-Sterns und Formen der ASCII-Zeichen |
| `src/eye_claude/renderer.py` | 2 x 4 Bildpunkte pro Zelle, Zeichenwahl nach Dichte und Form |
| `src/eye_claude/window.py` | eigenes Fenster, Schrift und Größe unter Windows |
| `src/eye_claude/main.py` | Start; Bewegung und Tastatur kommen aus `eye_anim` |
| `extension/` | VS-Code-Extension |

Gegen Flackern vergleicht der Renderer jedes Bild mit dem vorherigen und schreibt
nur geänderte Zellen, gesammelt in einer einzigen Ausgabe. Gelöscht wird der
Bildschirm nur beim Start und wenn sich die Fenstergröße ändert.

## Tests

```powershell
python -m unittest discover -s tests
```

Ohne numpy werden die Tests des Claude-Auges und des Teichs übersprungen.

## Hinweis

Das Claude-Logo ist eine Marke von Anthropic. Dies ist ein privates Projekt ohne
Verbindung zu Anthropic. Der Umriss stammt aus [Simple Icons](https://simpleicons.org).
