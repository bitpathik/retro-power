# Retro Power

Tray indicator for Linux Mint: is the AC adapter connected?
And a bit of more information on your battery and energy flow. 

![Retro Power Window](./retro-power-window.png)

## Install
    unzip retro-power.zip
    cd retro-power
    sh install.sh

## Use
| Icon | Meaning |
|---|---|
| Green plug | Adapter connected (even if the battery is not charging) |
| Amber battery | Adapter not connected; bars show charge |
| Red battery | Not connected, 20% or less |
| Red ? | The system does not report adapter state |

![Retro Power Icon Indicators](./retro-power-icons.jpeg)

Hover for details, left-click for the CRT window, right-click to quit.
Drag the window by its title bar; the square buttons minimise, maximise and close.
Closing keeps the tray icon running.
`/usr/bin/python3 retro_power.py --status` prints the same report in a terminal.

## About the watts
The figure is what flows out of or into the **battery**. Unplugged, that is
roughly what the whole laptop uses. Plugged in, it is only the charging power;
the battery cannot tell what the laptop draws from the wall.
Fields your laptop does not report are left out.

## Remove
    sh uninstall.sh
