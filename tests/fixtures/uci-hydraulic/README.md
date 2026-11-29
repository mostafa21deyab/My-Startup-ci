UCI Hydraulic fixture: 15 real cycles in the dataset's own file format, for the offline test suite.

- Source: "Condition monitoring of hydraulic systems", UCI Machine Learning Repository dataset 447, ZeMA gGmbH;
  N. Helwig, E. Pignanelli, A. Schütze, I2MTC 2015, doi:10.1109/I2MTC.2015.7151267. Licence CC BY 4.0
  (https://creativecommons.org/licenses/by/4.0/). Rows copied verbatim; no values changed.
- Rows here are dataset cycles 1198-1209, 1219, 1229, 1239 (1-based row numbers of the full files), in that order:
  eleven cycles with optimal valve condition, then the first cycle at 73 %, 80 % and 90 % of the valve-lag run that
  starts at cycle 1209, then the first optimal cycle after it. The fixture's own cycle numbers are 1-15.
- Files: `profile.txt`, `PS2.txt` (100 Hz), `FS1.txt` (10 Hz), `TS1.txt` (1 Hz).
