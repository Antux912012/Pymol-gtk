# Security Policy — PyMOL-GTK

> **Important Distinction:** PyMOL-GTK is an **unofficial, independent community GTK4/Libadwaita port** of Open-Source PyMOL. It is **not** affiliated with or supported by Schrödinger, LLC.

## Reporting a Vulnerability

### 1. PyMOL-GTK Port, UI, EGL Bridge, Flatpak & Snap Issues
For vulnerabilities in `modules/pmg_gtk/`, `src/gtk_gl/`, packaging (`flatpak/`, `snap/`, `aur/`, `flake.nix`), or CI workflows, please report privately via **GitHub Private Vulnerability Reporting**:
- https://github.com/Antux912012/Pymol-gtk/security/advisories/new

### 2. Upstream Open-Source PyMOL Core Engine Issues
For vulnerabilities present in upstream Open-Source PyMOL core code (`layer0/`–`layer5/`, `.pse`/`.pdb`/`.cif` parsers), please also check upstream:
- Email: **[security+pymol@schrodinger.com](mailto:security+pymol@schrodinger.com)**
- Do not report vulnerabilities in public GitHub issues or pull requests.

Please include:
- Affected version and package format (Flatpak, Snap, AUR, Nix)
- Minimal reproduction steps (and a sanitized sample `.pse`/`.pdb`/`.cif` if applicable)
- Expected security impact

## Supported Versions

| Branch / Version | Supported |
|---|---|
| `gtk4` (`0.0.11+`) | Yes (best-effort community support) |
| Older `0.0.x` tags | No (please upgrade) |

## Scope

PyMOL is a scriptable application, and some features execute code by design. The following are **not** vulnerabilities:
- Running a Python (`.py`) or PyMOL (`.pml`) script the user chose to run
- Installing or loading a user-selected plugin
- Using `run`, `python`, or similar commands intentionally

Anything executing code or accessing data without user intent (e.g., when merely opening a structure, map, or session file) **is** in scope.

## Response & Bug Bounty

- PyMOL-GTK is volunteer-maintained; acknowledgement target is within 7 days.
- Neither PyMOL-GTK nor Schrödinger offers a monetary bug bounty program for Open-Source PyMOL.
