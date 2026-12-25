# Koi-Teich

Öffnet einen animierten ASCII-Teich in einem eigenen Fenster außerhalb von VS Code.
Von oben sieht man Kois in sechs Farbschlägen, Goldfische, Schleierschwänze, einen Wels
am Grund und einen Schwarm Elritzen.

- Klick auf **Koi-Teich** rechts unten in der Statusleiste,
- `Strg+Alt+T` oder
- Befehlspalette (`F1`): **Koi-Teich: In eigenem Fenster öffnen**

Unter Windows kommen die Kois neugierig zum Mauszeiger, ein Klick ins Wasser wirft Futter.
Weitere Tasten: `f` Futter, Leertaste erschrecken, `+`/`-` Kois, `r` Regen, `t` Tageszeit,
`m` Maus an/aus, `b` Zeichen, `p` Pause, `q` Ende.

Benötigt Python 3.10 oder neuer. Fehlt das Paket numpy, richtet die Extension es beim
ersten Start in einer eigenen Umgebung ein; dafür ist einmalig Internet nötig.
Unter macOS und Linux öffnet sich ein VS-Code-Terminal in einem eigenen Fenster.

Tageszeit, Zahl der Kois, Regen, Maus, Zeichen und Bildrate stehen in den Einstellungen
unter „Koi-Teich“.
