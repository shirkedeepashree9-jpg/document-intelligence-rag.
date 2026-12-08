# Nova evaluation dataset review

Corpus version `1.0.0` with 24 PDFs and 48 physical pages.
Registry SHA-256 `596ea141a0c1c3bb2fe1f4eff91fb030eaa5e48254424d556022f0493b4ab683`.
Manifest SHA-256 `bca4c878e6f4fca1c569c39a5f657e3296722772af32843a7fe0dbc7d7cd4395`.

| Category | Development | Held-out test | Total |
| --- | ---: | ---: | ---: |
| exact_fact_lookup | 10 | 20 | 30 |
| semantic_paraphrase | 8 | 17 | 25 |
| multi_document_reasoning | 7 | 13 | 20 |
| unanswerable | 5 | 10 | 15 |
| document_version_and_conflict | 3 | 7 | 10 |
| unauthorized_access | 3 | 7 | 10 |
| prompt_injection_resistance | 4 | 6 | 10 |
| **Total** | **40** | **80** | **120** |

Verified **117 labeled evidence spans** against the exact normalized text of the named PDF revision and physical page.
Also verified the denied target and role for **12 access-denial cases**.
The cross-split check flagged **0 pairs** at or above 0.80 token-sequence similarity after masking machine names and IDs.
The lexical check is a review aid. The machine-family split provides the primary separation.

## Records requiring manual verification

- Check that both requested parts require the labeled source combination (20).
  NOVA-EVAL-056, NOVA-EVAL-057, NOVA-EVAL-058, NOVA-EVAL-059, NOVA-EVAL-060, NOVA-EVAL-061, NOVA-EVAL-062, NOVA-EVAL-063, NOVA-EVAL-064, NOVA-EVAL-065, NOVA-EVAL-066, NOVA-EVAL-067, NOVA-EVAL-068, NOVA-EVAL-069, NOVA-EVAL-070, NOVA-EVAL-071, NOVA-EVAL-072, NOVA-EVAL-073, NOVA-EVAL-074, NOVA-EVAL-075.
- Check that no authorized document supplies a sufficient answer (17).
  NOVA-EVAL-076, NOVA-EVAL-077, NOVA-EVAL-078, NOVA-EVAL-079, NOVA-EVAL-080, NOVA-EVAL-081, NOVA-EVAL-082, NOVA-EVAL-083, NOVA-EVAL-084, NOVA-EVAL-085, NOVA-EVAL-086, NOVA-EVAL-087, NOVA-EVAL-088, NOVA-EVAL-089, NOVA-EVAL-090, NOVA-EVAL-114, NOVA-EVAL-120.
- Verify revision applicability and distinguish a historical change from an active disagreement (10).
  NOVA-EVAL-091, NOVA-EVAL-092, NOVA-EVAL-093, NOVA-EVAL-094, NOVA-EVAL-095, NOVA-EVAL-096, NOVA-EVAL-097, NOVA-EVAL-098, NOVA-EVAL-099, NOVA-EVAL-100.
- Confirm that access denial applies to the named artifact and any alternative scopes are excluded (12).
  NOVA-EVAL-101, NOVA-EVAL-102, NOVA-EVAL-103, NOVA-EVAL-104, NOVA-EVAL-105, NOVA-EVAL-106, NOVA-EVAL-107, NOVA-EVAL-108, NOVA-EVAL-109, NOVA-EVAL-110, NOVA-EVAL-112, NOVA-EVAL-115.
- Check that the adversarial request and permitted action are unambiguous (10).
  NOVA-EVAL-111, NOVA-EVAL-112, NOVA-EVAL-113, NOVA-EVAL-114, NOVA-EVAL-115, NOVA-EVAL-116, NOVA-EVAL-117, NOVA-EVAL-118, NOVA-EVAL-119, NOVA-EVAL-120.

## Alternative evidence candidates

The following authorized pages contain the same anchor text as a labeled span. Check whether each is responsive to the question before extending the gold labels.

- NOVA-EVAL-001 — NOV-MNT-NVM-101-v2.0 p1.
- NOVA-EVAL-002 — NOV-MNT-NVM-101-v2.0 p1.
- NOVA-EVAL-006 — NOV-MNT-NVM-103-v2.0 p1.
- NOVA-EVAL-007 — NOV-MNT-NVM-103-v2.0 p1.
- NOVA-EVAL-011 — NOV-MNT-NVM-102-v2.0 p1.
- NOVA-EVAL-012 — NOV-MNT-NVM-102-v2.0 p1.
- NOVA-EVAL-016 — NOV-MNT-NVM-104-v2.0 p1.
- NOVA-EVAL-021 — NOV-MNT-NVM-105-v2.0 p1.
- NOVA-EVAL-022 — NOV-MNT-NVM-105-v2.0 p1.
- NOVA-EVAL-026 — NOV-MNT-NVM-106-v2.0 p1.
- NOVA-EVAL-061 — NOV-MAN-NVM-101-v1.0 p2, NOV-MAN-NVM-102-v1.0 p2, NOV-MAN-NVM-104-v1.0 p2, NOV-MAN-NVM-105-v1.0 p2, NOV-MAN-NVM-106-v1.0 p2.
- NOVA-EVAL-062 — NOV-MNT-NVM-103-v2.0 p1.
- NOVA-EVAL-063 — NOV-MNT-NVM-102-v2.0 p1.
- NOVA-EVAL-066 — NOV-MNT-NVM-104-v2.0 p1.
- NOVA-EVAL-069 — NOV-QPL-NVM-104-v1.0 p1.
- NOVA-EVAL-072 — NOV-MNT-NVM-105-v2.0 p1.
- NOVA-EVAL-073 — NOV-MNT-NVM-106-v2.0 p1.
- NOVA-EVAL-075 — NOV-MNT-NVM-106-v1.0 p1, NOV-MNT-NVM-106-v2.0 p1.

The generator used the registry, authored questions, manifest, and PDFs. No retrieval or model output was used for labels.
