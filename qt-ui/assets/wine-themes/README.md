# Wyrd — Nordic Iron & Aged Brass (Wine theme)

A custom Wine color theme derived from Wyrd's application palette: cold Nordic
iron, deep blue-charcoal surfaces, warm parchment text, and aged-brass accents.

## What this is

`wyrd-nordic-brass.theme` is a Wine-compatible Windows theme file containing
the `[Control Panel\\Colors]` palette. Wine's `winecfg` can import this file
through **Desktop Integration → Install theme…**.

This is a color scheme, **not** a compiled `.msstyles` visual-style package.
It changes classic Windows system colors used by applications that respect
Wine's system color settings. It cannot force Qt applications such as MO2 or
Pandora to abandon their own widget styles.

## Install and apply through Wyrd

1. Open **Troubleshooting → WINE THEME**.
2. Click **Install Wyrd Theme** to copy the bundled file into the selected
   Skyrim AppID 489830 Proton prefix.
3. Click **Set Wyrd Theme** and confirm. Wyrd creates a byte-for-byte backup
   of the prefix's existing `user.reg`, imports the palette into Wine's
   `HKCU\\Control Panel\\Colors` key, and verifies the live registry export.
4. Restart Windows applications in that prefix to pick up the new colours.

Skyrim and MO2 must be closed for either action; Steam may remain open. The
Install action does not activate the palette. Set changes Wine's classic
system colours; Qt applications such as MO2 and Pandora may continue using
their own widget styles.

Use the same Proton runtime and compatdata prefix as the MO2 session. Do not
apply this to the default `~/.wine` prefix by accident.

## Palette

| Role | Color |
|---|---|
| Deep background | `#10191F` |
| Raised surface | `#1B2C35` |
| Blue-steel surface | `#314B58` |
| Parchment text | `#E7DFCF` |
| Muted text | `#B8B7AC` |
| Aged brass | `#806443` |
| Bright brass | `#C0A06A` |
| Selection | `#66563C` |

## Safety

This file is a passive theme asset. Wyrd does not install or apply it
automatically. Applying it manually changes color values in the selected
prefix's user registry. Back up the prefix before experimenting.


## Decorations-only and revert controls

**Set Decorations Only** applies the Wine title-bar and frame colour subset
(Active/Inactive title, border, gradient and frame colours). This remains a
Wine registry palette; it does not set Linux compositor/KWin decoration colours
and cannot force Qt applications to use Wine colours.

**Revert** restores the newest unused Wyrd registry backup. Before restoring,
Wyrd creates and verifies a separate safety copy of the current user.reg.
Original backups are retained; a sidecar marker prevents the same snapshot from
being selected repeatedly. Skyrim and MO2 must be closed.
