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

## Install manually

1. Open `winecfg` for the same Proton prefix used by Wyrd.
2. Open **Desktop Integration**.
3. If a visual style such as Wine's built-in Light theme is selected, first
   choose **(No Theme)** so it does not override the imported system colors.
4. Select **Install theme…** and choose `wyrd-nordic-brass.theme`.
5. Set **WinRT theme** to **Dark** if that option is available in this Wine build.
6. Apply the change and restart the Windows applications in that prefix.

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
