# GTWR for QGIS

A QGIS Processing algorithm for **Geographically and Temporally Weighted
Regression** (GTWR). It estimates a separate regression coefficient for every
observation using both spatial and temporal proximity, so you can see how the
effect of a variable varies across places *and* over time.

## What it does

Ordinary regression fits one global coefficient. GWR fits one coefficient per
location. GTWR adds a temporal kernel: points close in space **and** close in
time get more weight. The result is a map of local coefficients that can also
be compared between years.

This differs from the GWR / MGWR plugins already in the QGIS plugin repository
(they use a single time cross-section) and from hot spot / LISA tools (they
report clusters of high or low values rather than regression coefficients).

## Installation

Install "GTWR" from the QGIS Plugin Manager, or copy the `gtwr_qgis` folder
into your QGIS user plugin folder and restart QGIS. Open the Processing Toolbox
and search for `GTWR`. Requires QGIS 3.22 or newer.

Only `numpy` is required and it ships with QGIS. There are no external
dependencies, no pip installs and no network access.

## Input data

A **point** layer with:

| What | Requirement |
|---|---|
| Geometry | points, preferably in a projected CRS (metres) |
| Dependent variable y | numeric field |
| Independent variable x | one numeric field |
| Time | numeric field, e.g. a year; months, days or timestamps also work |

Rows with NULL or non-numeric values are skipped, and at least 6 valid points
are needed. A projected CRS is recommended because distances are computed
directly from the layer coordinates.

## Parameters

| Parameter | Meaning |
|---|---|
| Input point layer | the layer described above |
| Dependent variable (y) | field to explain |
| Independent variable (x) | the explanatory field |
| Time field (numeric) | time of each observation |
| Kernel function | Gaussian, fixed bandwidth (only kernel in 0.1.0) |
| Bandwidth | Automatic (leave-one-out CV) or Manual |
| Spatial bandwidth | manual only, in CRS units |
| Temporal bandwidth | manual only, in time-field units |
| GTWR coefficient map | output point layer |
| CSV report | output report path |

Only the first four need to be filled in; everything else has a default.

## Output

The output layer keeps the original fields and adds:

- `gtwr_b0`, `gtwr_b1` - local intercept and local slope
- `gtwr_t_b1` - approximate t value of the slope
- `gtwr_local_r2` - local R squared
- `gtwr_y_hat`, `gtwr_residual` - fitted value and residual
- `gtwr_weight_sum` - sum of weights for that observation

The layer is styled automatically with five classes on `gtwr_b1`. The CSV
report records the kernel, bandwidths, cross-validation error and one row per
point.

## Sample data

`sample_data.csv` contains 30 synthetic points (`id,x,y,year,income,price`).
Load it with **Layer > Add Layer > Add Delimited Text Layer**, set the X field
to `x` and the Y field to `y`, then run GTWR with y = `price`, x = `income`
and time = `year`.

The data were generated with a known slope
`b1 = 0.8 + 1.2 * (x / 10000) + 0.05 * (year - 2015)`, so estimated
coefficients should increase from west to east and in later years. This makes
the sample useful for checking that the algorithm behaves as expected.

## Method and limitations

Weight = Gaussian spatial kernel multiplied by Gaussian temporal kernel.
Coefficients come from weighted least squares at each observation; bandwidths
are chosen by leave-one-out cross validation over a small grid, or supplied
manually. The t values are approximate weighted-least-squares standard errors,
not the hat-matrix based values of full GWR inference.

Limitations in 0.1.0: one explanatory variable, fixed Gaussian kernels and
full n x n distance matrices (small to medium datasets).

Reference: Fotheringham A.S., Crespo R., Yao J. (2015), *Geographical and
Temporally Weighted Regression*, Geographical Analysis 47(4): 431-452.

## License

GNU General Public License v2 or later (see `LICENSE`).
