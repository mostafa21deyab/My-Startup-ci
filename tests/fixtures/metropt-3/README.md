MetroPT-3 fixture: real rows in the dataset's own file format, for the offline test suite.

- Source: "MetroPT-3 Dataset", UCI Machine Learning Repository dataset 791, N. Davari, B. Veloso, R. Ribeiro,
  J. Gama (2021), doi:10.24432/C5VW3R. Licence CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). Header and
  rows copied verbatim from `MetroPT3(AirCompressor).csv`; no values changed.
- Rows: 2020-03-31 21:00:00 to 23:59:59 (the last 3 h of the training split) and 2020-07-15 13:00:00 to 19:29:59
  (around failure report 4, an air leak from 14:30 to 19:00 on the dataset page), 3437 rows in all.
- The failure windows are not in the file: the adapter (`embodiq/metropt3.py`, `FAILURES`) holds them.
