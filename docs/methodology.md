# Methodology

How each number in the report is defined and computed. The SQL file that produces it is named
in brackets. Every parameter mentioned here is set in [`config/pipeline.toml`](../config/pipeline.toml).

## 1. From raw files to clean order lines

**Loading** (`warehouse.py`). Every CSV part is read as text. Headers are mapped to one canonical
set of 23 columns, so both of Iowa's schemas (the current Iowa Data Hub names and the older portal
names) load the same way. A required column that cannot be mapped stops the build.

**Typing** (`01_stage_order_lines.sql`). Values are trimmed, upper-cased where they are names, and
cast with `try_cast`. A value that is present but cannot be read as its type is counted by rule
DQ04, which is part of the data contract.

**De-duplication** (`02_dedupe_order_lines.sql`). A line's fingerprint is an MD5 hash of all 23
raw fields. Lines with the same fingerprint are exact copies; the first copy in file order is kept.
Keeping "first in file order" does not change any number, because the copies are identical. The
pipeline also records whether the kept copy sits in another export file, which separates
overlapping export parts from repeats within one file.

The yearly extracts are re-cut into parts on every download: the same rows can arrive in different
files and in a different order. No result depends on that order; only the per-file breakdown of
duplicates can change between downloads.

**Field health** (`03_field_health.sql`). For each month the pipeline measures:

| Measure | Healthy month | Incident month |
|---|---|---|
| Share of retail prices that are whole dollars | low (prices carry cents) | at or above `price_rounding_threshold` |
| Share of lines where invoice total = bottles × list price | close to 100% | low |
| Share of reported liters that are whole numbers | mixed | at or above the threshold |
| Distinct invoice ids per line | 1 | below 1 when one id covers a whole invoice |

A month is *price-reliable* when it has price fields and fails the whole-dollar test. Months are
classified by this test on every build; nothing is hard-coded.

## 2. Measures

| Measure | Definition |
|---|---|
| Net sales | The invoice total the store paid the state (`sales_dollars`). Returns are negative. |
| Bottles | Bottles ordered; negative on returns. |
| Volume (liters) | Bottles × bottle size ÷ 1000, recomputed for every line because the reported field is truncated in some months. |
| Cost of goods | Bottles × state bottle cost in price-reliable months. Elsewhere it is imputed as net sales ÷ (1 + *m*), where *m* is the median markup observed in price-reliable months. |
| Gross margin | Net sales − cost of goods. This is the state's wholesale margin, not a retailer's. |
| Split case | A line whose bottles are not a whole number of cases (bottles mod pack ≠ 0). |

Iowa Code §123.24 requires one price for every licensee, with a markup of up to 50% on the state's
cost. In price-reliable months the observed markup is exactly 50% on almost every line, which is
why imputing cost from the invoice total is accurate, and why margin moves in proportion to sales.

## 3. Windows

The windows come from the data (`windows.py`). A month is *complete* when the data reaches its last
day. The **trailing window** is the last `ttm_months` complete months; the **prior window** is the
same length immediately before it. Forecasts only use complete months, so a partial current month
never looks like a fall in demand.

## 4. Margin concentration (ABC)

`08_sku_performance.sql` ranks SKUs by gross margin in the trailing window (ties broken by item
number) and computes the cumulative share of positive margin.

- Class **A**: SKUs whose cumulative share *before* them is below `abc_a_share` (80%).
- Class **B**: below `abc_b_share` (95%).
- Class **C**: the rest, plus any SKU with zero or negative margin.

Using the share *before* each SKU means the SKU that crosses 80% is still class A, so class A
covers at least 80% of margin.

## 5. Long-tail delisting scenario

A **delisting candidate** (`09_long_tail.sql`) is a class-C SKU that, in the trailing window, was
ordered by at most `long_tail_max_stores` stores in at most `long_tail_max_weeks` distinct weeks.
Two kinds of slow SKU are never candidates because they are slow by design:

- groups in `long_tail_excluded_groups` (gift packs and special orders);
- single-barrel store picks, matched by `one_off_item_pattern` on the item description.

For a substitution rate *s* (the share of a delisted SKU's demand that moves to SKUs that stay):

```text
net margin lost        = margin of candidates × (1 − s)
break-even cost per SKU = net margin lost ÷ number of candidates
```

Delisting pays off when carrying one of these SKUs (catalog upkeep, a warehouse slot, slow stock)
costs more than the break-even amount per year. The report shows the result for 0%, 50% and 80%
substitution and for store thresholds of 5, 10 and 20.

## 6. Price-volume-mix bridge

`12_price_volume_mix.sql` splits the change in net sales between the prior and trailing windows.
For SKUs sold in both windows (*continuing* SKUs), with *Q* = net bottles, *S* = net sales and
*P = S ÷ Q*:

```text
volume = (Q1 − Q0) × S0 / Q0                  change in bottles at the old average price
mix    = Σ Q1,i × P0,i − Q1 × S0 / Q0         shift between SKUs at old prices
price  = Σ Q1,i × (P1,i − P0,i) = S1 − Σ Q1,i × P0,i
```

SKUs sold in only one window enter whole, as **new SKUs** or **discontinued SKUs**. The pipeline
asserts that prior sales + every effect = current sales, to the cent.

## 7. Order volatility

`10_order_volatility.sql` builds a grid of every store × category group × full week in the trailing
window, with zero where a store ordered nothing. The coefficient of variation (standard deviation ÷
mean of weekly bottles) is computed per store and category, and the report shows its median per
category group. Returns are left out.

## 8. Reorder points

For the top `top_n_skus` class-A SKUs, statewide weekly demand (zero-filled) gives a mean *μ* and a
sample standard deviation *σ*. With lead time *L* weeks and cycle service level *α*:

```text
z             = Φ⁻¹(α)                (1.645 for 95%)
safety stock  = z × σ × √L
reorder point = μ × L + safety stock
value         = safety stock × average unit cost
```

Lead time and service level are assumptions: Iowa publishes no inventory or lead-time data. The
Excel model lets a reviewer change both.

## 9. Forecasts

`forecasting.py` forecasts monthly net sales for every category group and for the total.

1. **Backtest.** At each of `cv_folds` rolling origins, every model is fit on the months before the
   origin and forecasts the next `holdout_months`. Three folds of four months cover a full year,
   peak season included.
2. **Models.** Five exponential-smoothing (ETS) specifications from statsmodels compete inside each
   fit, and the one with the lowest AICc is used. The baseline is seasonal naive: each month equals
   the same month a year earlier.
3. **Score.** WAPE = Σ|actual − forecast| ÷ Σ actual over all backtest months. MAPE and bias are
   reported too.
4. **Champion.** The model with the lower WAPE is used for that group's forecast. The total is
   forecast as its own series.
5. **Interval.** The band is ± the 80th percentile (`interval`) of the champion's absolute
   percentage errors in the backtest: an empirical interval that reflects how wrong the method has
   actually been, not a model assumption.

A series is skipped when it is shorter than 2 × 12 + folds × holdout months, has missing months, or
has a month with zero or negative sales.

## 10. Key accounts

Stores are grouped into chains by matching their latest name against the ordered patterns in
[`seeds/chains.csv`](../seeds/chains.csv); unmatched stores are *Independent & other*. Growth
compares the trailing window with the prior window.

## 11. Verification

A build fails if any of these is false (`pipeline.verify` and `pipeline._check_*`):

- staged rows = loaded rows, and distinct lines + duplicates = staged rows;
- the fact table ties to the distinct lines, year by year, in lines and dollars;
- data-contract rules DQ03 (required fields), DQ04 (unreadable values) and DQ21 (future dates)
  find nothing;
- the price-volume-mix bridge closes;
- every SKU has class A, B or C.

The Excel model's Checks sheet repeats the key results with formulas and compares them with
`metrics.json`.
