# Storm skill per event and gauge

Storm run: tide_surge boundary + ERA5 wind and pressure; twin: tide only (same window). Peak and RMSE against observed water level (m NAP); surge: storm minus twin vs observations minus a hatyan tidal prediction of the year. Timing: model minus observed peak time (positive = model late). * = gauge at or behind the Oosterscheldekering, open in the model (no closure control) but closed during the event: not judged.

## ciara_2020 (run_20261203_008 vs run_20261203_003)

| Gauge                               |   Peak obs (m) |   Peak model (m) |   Peak error (m) |   Timing (min) |   Surge peak obs (m) |   Surge peak model (m) |   Surge RMSE (m) |   RMSE storm run (m) |   RMSE tide run (m) |
|:------------------------------------|---------------:|-----------------:|-----------------:|---------------:|---------------------:|-----------------------:|-----------------:|---------------------:|--------------------:|
| Vlissingen                          |           3.59 |             2.87 |            -0.72 |          20.00 |                 1.75 |                   1.50 |             0.12 |                 0.30 |                0.66 |
| Terneuzen                           |           3.86 |             3.07 |            -0.79 |          50.00 |                 1.92 |                   1.54 |             0.14 |                 0.34 |                0.73 |
| Hansweert                           |           4.09 |             3.40 |            -0.69 |          40.00 |                 1.96 |                   1.61 |             0.15 |                 0.35 |                0.77 |
| Rilland, Bath                       |           4.42 |             3.73 |            -0.69 |           0.00 |                 2.17 |                   1.75 |             0.17 |                 0.45 |                0.84 |
| Oosterschelde Roompotsluis buiten * |           3.11 |             2.62 |            -0.49 |          60.00 |                 1.88 |                   1.46 |             0.12 |                 0.21 |                0.62 |
| Stavenisse *                        |           2.93 |             2.84 |            -0.09 |         -30.00 |                 1.65 |                   1.53 |             0.25 |                 0.44 |                0.69 |
| Cadzand, 2                          |           3.36 |             2.74 |            -0.62 |          30.00 |                 1.68 |                   1.42 |             0.11 |                 0.30 |                0.63 |
| Westkapelle                         |           3.26 |             2.72 |            -0.54 |          40.00 |                 1.72 |                   1.43 |             0.11 |                 0.26 |                0.61 |
| Brouwersdam Brouwershavense Gat 2   |           2.65 |             2.59 |            -0.06 |           0.00 |                 1.59 |                   1.50 |             0.09 |                 0.14 |                0.54 |

## corrie_2022 (run_20261203_009 vs run_20261203_005)

| Gauge                               |   Peak obs (m) |   Peak model (m) |   Peak error (m) |   Timing (min) |   Surge peak obs (m) |   Surge peak model (m) |   Surge RMSE (m) |   RMSE storm run (m) |   RMSE tide run (m) |
|:------------------------------------|---------------:|-----------------:|-----------------:|---------------:|---------------------:|-----------------------:|-----------------:|---------------------:|--------------------:|
| Vlissingen                          |           3.57 |             2.75 |            -0.82 |          30.00 |                 1.48 |                   1.31 |             0.12 |                 0.33 |                0.59 |
| Terneuzen                           |           3.91 |             3.03 |            -0.88 |          40.00 |                 1.56 |                   1.35 |             0.13 |                 0.36 |                0.63 |
| Hansweert                           |           4.15 |             3.30 |            -0.85 |          20.00 |                 1.52 |                   1.35 |             0.14 |                 0.36 |                0.65 |
| Rilland, Bath                       |           4.46 |             3.63 |            -0.83 |         -10.00 |                 1.63 |                   1.47 |             0.15 |                 0.48 |                0.74 |
| Oosterschelde Roompotsluis buiten * |           3.24 |             2.58 |            -0.66 |          60.00 |                 1.63 |                   1.30 |             0.13 |                 0.25 |                0.55 |
| Stavenisse *                        |           2.66 |             2.41 |            -0.25 |         -20.00 |                 1.42 |                   1.36 |             0.28 |                 0.42 |                0.57 |
| Cadzand, 2                          |           3.34 |             2.63 |            -0.71 |          30.00 |                 1.39 |                   1.31 |             0.12 |                 0.34 |                0.57 |
| Westkapelle                         |           3.27 |             2.56 |            -0.71 |          30.00 |                 1.39 |                   1.27 |             0.10 |                 0.31 |                0.56 |
| Brouwersdam Brouwershavense Gat 2   |           3.00 |             2.41 |            -0.59 |          50.00 |                 1.53 |                   1.22 |             0.12 |                 0.20 |                0.53 |

## pia_2023 (run_20261203_010 vs run_20261203_007)

| Gauge                               |   Peak obs (m) |   Peak model (m) |   Peak error (m) |   Timing (min) |   Surge peak obs (m) |   Surge peak model (m) |   Surge RMSE (m) |   RMSE storm run (m) |   RMSE tide run (m) |
|:------------------------------------|---------------:|-----------------:|-----------------:|---------------:|---------------------:|-----------------------:|-----------------:|---------------------:|--------------------:|
| Vlissingen                          |           3.48 |             2.77 |            -0.71 |          30.00 |                 1.55 |                   1.45 |             0.09 |                 0.36 |                0.59 |
| Terneuzen                           |           3.79 |             2.97 |            -0.82 |          40.00 |                 1.64 |                   1.51 |             0.10 |                 0.43 |                0.67 |
| Hansweert                           |           3.99 |             3.23 |            -0.76 |           0.00 |                 1.63 |                   1.52 |             0.11 |                 0.45 |                0.71 |
| Rilland, Bath                       |           4.23 |             3.60 |            -0.63 |         -40.00 |                 1.72 |                   1.57 |             0.13 |                 0.53 |                0.79 |
| Oosterschelde Roompotsluis buiten * |           3.27 |             2.61 |            -0.66 |          50.00 |                 1.92 |                   1.45 |             0.08 |                 0.27 |                0.53 |
| Stavenisse *                        |           2.41 |             2.16 |            -0.25 |         720.00 |                 1.31 |                   1.51 |             0.29 |                 0.44 |                0.55 |
| Cadzand, 2                          |           3.30 |             2.64 |            -0.66 |          20.00 |                 1.49 |                   1.41 |             0.09 |                 0.36 |                0.56 |
| Westkapelle                         |           3.21 |             2.60 |            -0.61 |          40.00 |                 1.48 |                   1.41 |             0.08 |                 0.32 |                0.54 |
| Brouwersdam Brouwershavense Gat 2   |           2.93 |             2.51 |            -0.42 |         -10.00 |                 1.52 |                   1.42 |             0.08 |                 0.22 |                0.48 |
