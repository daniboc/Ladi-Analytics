# Ladi Analytics — Data Pipeline, Statistical Modeling & Automated Content Engine

Pipeline analitica e laboratorio statistico collegato all'ecosistema **Ladi Champions League** (`MySQL 8.4 → DuckDB → Python`).

Il progetto separa il database transazionale di produzione (OLTP su WordPress/MySQL) dall'ambiente analitico locale (OLAP su DuckDB), alimentando due flussi distinti:
1. **Statistical Research & Game Design (`src/research/`):** calibrazione probabilistica del Predictor 1/X/2 (Brier Score), stima dei bias cognitivi dei tifosi, ottimizzazione vincolata delle rose Fantasy (budget `<= 100`, modulo `3-2-2-2`) e test sul consenso nei voti MVP.
2. **Automated Social Content Engine (`src/social/`):** generazione automatica di digest JSON post-giornata e card grafiche ad alta risoluzione coerenti con il design system della PWA.

## Architettura

```text
[MySQL 8.4 (LadiCL v1.4)] ──(READ-ONLY Views)──▶ [ETL: extract.py / simulate.py]
                                                           │
                                                           ▼
                                               [DuckDB Local Warehouse]
                                                  ├──▶ src/research/ (Econometria & Bias)
                                                  └──▶ src/social/   (JSON & Card PNG)