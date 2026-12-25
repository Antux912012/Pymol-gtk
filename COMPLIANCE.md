# Global Software Regulatory & Compliance Statement — PyMOL-GTK

**Effective Date:** 2026-12-25  
**Licenses:** Open-Source PyMOL License (`LICENSE`) for core PyMOL code; `BSD-3-Clause` (`LICENSE.packaging`) for GTK4 UI, EGL bridge, packaging, and CI. See `NOTICE` for full license boundaries and trademark notices.  
**Disclaimer:** This document summarizes good-faith technical and open-source compliance measures. It is **not** formal legal advice and does not substitute for qualified legal counsel in your jurisdiction.

## 1. Software Classification & Scientific/Medical Disclaimer
- PyMOL-GTK is **unofficial, experimental, non-commercial, open-source scientific visualization software**.
- It is **NOT** intended for **clinical, medical, diagnostic, therapeutic, or patient-care use**, and is **not** cleared/approved by FDA (US), EMA/MDR (EU), Health Canada, ANVISA (BR), PMDA (JP), TGA (AU), Medsafe (NZ), COFEPRIS (MX), or any other medical regulator.
- Provided **"AS IS"**, without warranty of any kind to the maximum extent permitted by applicable law, preserving any non-excludable statutory consumer guarantees.

## 2. Jurisdiction Alignment Matrix

| Jurisdiction | Key Frameworks | How PyMOL-GTK Aligns |
|---|---|---|
| **EU / EEA** | GDPR, Cyber Resilience Act (CRA), MDR (N/A — non-medical), AI Act (N/A) | Zero telemetry; portal-only Flatpak; clear vulnerability reporting (`SECURITY.md`); explicit non-medical disclaimer; full source & license notices (`LICENSE`, `LICENSE.packaging`, `NOTICE`). |
| **United States (US)** | CCPA/CPRA, FTC Act, FDA (N/A — non-medical), Trademark Law | Zero sale/sharing of personal info; explicit PyMOL/Schrödinger non-affiliation & trademark notice; clear non-clinical scientific-use disclaimer. |
| **Canada (CA)** | PIPEDA, Quebec Law 25, Health Canada (N/A) | Local-only processing; zero tracking; explicit non-medical disclaimer. |
| **Brazil (BR)** | LGPD, ANVISA (N/A) | Zero remote personal data processing; explicit non-medical disclaimer. |
| **Montenegro / MENA (ME)** | ZZPL (Montenegro), UAE PDPL & regional equivalents | GDPR-aligned local-only architecture; zero cross-border transfers by maintainer. |
| **Japan (JP)** | APPI, PMD Act (N/A) | Zero personal information collection by maintainer; explicit non-medical disclaimer. |
| **Australia (AU)** | Privacy Act 1988 (APPs), ACL, TGA (N/A) | Zero remote collection; preserves non-excludable statutory consumer guarantees. |
| **New Zealand (NZ)** | Privacy Act 2020, Consumer Guarantees Act, Medsafe (N/A) | Zero remote collection; respects non-excludable statutory rights. |
| **Mexico (MX)** | LFPDPPP, COFEPRIS (N/A) | Zero remote collection or transfer of personal data; explicit non-medical disclaimer. |

## 3. Non-Affiliation, Security & Privacy
- **Non-affiliation & trademarks:** PyMOL is a trademark of Schrödinger, LLC. PyMOL-GTK is not affiliated with, endorsed by, or supported by Schrödinger, LLC (see `NOTICE`).
- **Vulnerability disclosure:** See `SECURITY.md` (separates PyMOL-GTK community port reporting from upstream Schrödinger reporting).
- **Privacy details:** See `PRIVACY.md`.
- **Limitations:** Nothing in this repository limits rights or liabilities that cannot legally be excluded under mandatory local law.
