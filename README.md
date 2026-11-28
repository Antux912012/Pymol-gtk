# PyMOL Open-Source (Community Flatpak)

Unofficial community Flatpak distribution of **[Open-Source PyMOL](https://github.com/schrodinger/pymol-open-source)** with a bundled **Python 3.12**, **PySide6 (Qt6)**, **NumPy**, **GLEW**, **GLM**, **msgpack-c**, **mmtf-cpp**, and **nlohmann-json** environment.

> **Trademark & Non-Affiliation Notice:** This is an independent, unofficial community Flatpak build based on the Open-Source PyMOL source code. It is not affiliated with, endorsed by, or supported by Schrödinger, LLC, and is distinct from Schrödinger's official Incentive PyMOL products. **PyMOL is a trademark of Schrödinger, LLC.**

---

## Installation

Download `io.github.antux912012.PyMOLOpenSource.flatpak` and `SHA256SUMS.txt` from [GitHub Releases](https://github.com/Antux912012/pymol-open-source/releases), verify the checksum, and install:

```bash
sha256sum -c SHA256SUMS.txt
flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user ./io.github.antux912012.PyMOLOpenSource.flatpak
flatpak run io.github.antux912012.PyMOLOpenSource
```

### Local Reproducible Podman Build
To build the Flatpak locally using the shared `localhost/debian-multi-builder:trixie` Podman image:

```bash
./flatpak/build-podman.sh
```

---

## Architecture & Automated Upstream Sync

* **`master` branch:** Clean fast-forward mirror of `schrodinger/pymol-open-source:master` and upstream tags (zero merge conflicts).
* **`flatpak` branch (Default):** Contains the Flatpak manifest ([`flatpak/io.github.antux912012.PyMOLOpenSource.yml`](flatpak/io.github.antux912012.PyMOLOpenSource.yml)), AppStream metadata, launcher, and automated GitHub Actions pipeline ([`.github/workflows/sync-build-release.yml`](.github/workflows/sync-build-release.yml)).
* **24/48h Release Automation:** Every 12 hours, GitHub Actions fetches upstream `master` and tags, fast-forwards the mirror, updates the pinned commit SHA, builds & smoke-tests the Flatpak (`python3 -c "import pymol"` and headless `pymol -cq`), and publishes a new `.flatpak` release.

---

## Licensing

* **Open-Source PyMOL Source Code:** Copyright (C) Schrödinger, LLC ([`LICENSE`](LICENSE)).
* **Flatpak Packaging & CI Workflows:** `BSD-3-Clause` ([`LICENSE.packaging`](LICENSE.packaging)).
* **Bundled Runtime & Libraries:** `org.kde.Platform//6.8` & `io.qt.PySide.BaseApp//6.8` (Python 3.12 `PSF-2.0`, PySide6 `LGPL-3.0-only`, NumPy `BSD-3-Clause`), `glm` (`MIT`), `nlohmann-json` (`MIT`), `msgpack-c` (`BSL-1.0`), `mmtf-cpp` (`MIT`), and `glew` (`BSD-3-Clause AND MIT`). See [`NOTICE`](NOTICE).
