# ASCII-Auge

Ein detailliertes, animiertes menschliches Auge fürs Terminal, in reinem Python
ohne zusätzliche Pakete. Es blinzelt, schaut umher, zittert leicht beim Fixieren
und verändert die Pupille je nach Licht und Stimmung.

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

## Starten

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

Gegen Flackern vergleicht der Renderer jedes Bild mit dem vorherigen und schreibt
nur geänderte Zellen, gesammelt in einer einzigen Ausgabe. Gelöscht wird der
Bildschirm nur beim Start und wenn sich die Fenstergröße ändert.

## Tests

```powershell
python -m unittest discover -s tests
```
