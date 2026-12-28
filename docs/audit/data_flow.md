# Actual Data Flow

```mermaid
flowchart TD
  A[CSV/Excel drop in incoming folder] -->|process_csv_file / csv_watcher.py| B[Read path and fingerprint]
  B -->|create_notification| C[(audit.notifications new)]
  D[Upload in Sources page] -->|save_and_register| E[Sanitize and write to incoming folder]
  E -->|process_csv_file| C
  F[Postgres source table change] -->|poll_once / check_table| G[Fingerprint table content]
  G -->|create_notification| C
  H[Unrecognized file or unsupported Excel state] -->|is_supported false| X0[No notification]
  C -->|Start processing / start_processing| I[(audit.runs started)]
  I -->|worker claim_next_run| J[run status profiling]
  J -->|run_pipeline / run_profiler| K[Load live source again]
  K -->|find_mapping_entry| L{Mapping found}
  L -->|no| X1[needs_help / no snapshot]:::broken
  L -->|yes| M[LLM profiler / propose_mapping]
  M -->|profile JSON| N[(audit.runs.profile)]
  N -->|generate_code| O[LLM-generated transform]
  O -->|check_code| P{Guard pass}
  P -->|no| Q[Healing feedback]:::broken
  P -->|yes| R[Docker sandbox network none]
  R -->|sandbox result| S[Deterministic QA]
  S -->|pass| T[(awaiting_approval)]
  S -->|fail| Q
  Q -->|up to 3 attempts| O
  Q -->|exhausted| X2[needs_help]:::broken
  T -->|Approve load / load_run| U[Create staging table]
  U -->|cast and upsert/insert_ignore| V[(staging, core, it, sales)]
  V -->|loaded| W[(audit.runs.loaded)]
  T -->|Ask data| Y[Query Agent]
  Y -->|build_catalog / reader role| Z[Read-only SELECT]
  Z -->|validation and execution| AA[Summary and rows]
  AC[Worker crash or Docker down]:::broken --> X3[Run stuck/failed with no reliable recovery]:::broken
  AD[Excel save/cell diff/connected workbook]:::broken --> X4[Not implemented]:::broken

  classDef broken fill:#fee2e2,stroke:#dc2626,color:#7f1d1d,stroke-width:3px
```
