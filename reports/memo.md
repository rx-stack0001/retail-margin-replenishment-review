# Memo: assortment, replenishment and data trust

**To:** Director, Category Management & Supply Planning *(fictional role; this is a portfolio project)*\
**From:** Ryan Xian, Analyst\
**Date:** December 2, 2026\
**Data:** Iowa wholesale spirits orders, January 2, 2023 to November 30, 2026. Trailing window: Dec 2025 to Nov 2026.

## Bottom line

Licensees bought **$418.1M** of spirits from the state in Dec 2025 to Nov 2026, down 1.5% on the prior twelve months, for an estimated **$139.5M** wholesale margin. Margin is concentrated: **13% of SKUs earn 80% of it**, while 978 slow SKUs (19% of the catalog) earn 0.35%. The published extract can't be used as is: it repeats **1,509,047 lines worth $264.0M**, and its price fields are blank or rounded in 33 of its 47 months.

## Recommendations

### 1. Fix the published extract before anyone reports from it

- **Why:** summing the files as published overstates sales by 15.6% overall and counts Dec 2025 twice. Cost and retail prices are blank from Jan 2023 to Jun 2025. They are rounded to whole dollars in Nov 2025, Dec 2025 and Jan 2026.
- **Effect:** removes $264.0M of phantom sales and makes the trailing year's margin measurable.
- **Confidence:** high. Every removed line matches another on all 23 columns, and the rounding incident is detected month by month from the data.
- **Next step:** send the Iowa Data Hub team the duplicates-by-file table and the incident months from the data-quality report, then rerun this pipeline when they republish.

### 2. Put the slowest SKUs up for delisting review

- **Why:** 978 class-C SKUs were ordered by no more than 10 stores, in no more than 13 weeks, in Dec 2025 to Nov 2026. Together they earned $489K (0.35% of margin) on 3,198 order lines. Another 41 slow SKUs ($158K of margin) are single-barrel store picks, which are bought once by design, so they are left off the list, as are packages & special orders.
- **Effect:** if 50% of their demand moves to other SKUs, the state gives up $244K a year. Delisting pays off if carrying one of these SKUs costs more than **$250 a year** (catalog upkeep, a warehouse slot, slow-moving stock).
- **Confidence:** medium. The substitution rate and carrying cost are assumptions, so the list is a starting point, not a decision.
- **Next step:** get the per-SKU carrying cost from the warehouse team, then pilot with the bottom quarter of the list.

### 3. Set reorder points for the 50 most profitable SKUs

- **Why:** statewide weekly demand for class-A SKUs swings: the median coefficient of variation is 0.38.
- **Effect:** $1.9M of safety stock at cost covers a 95% cycle service level with a 2-week supplier lead time.
- **Confidence:** medium. The lead time is an assumption; the demand statistics are measured.
- **Next step:** replace the assumed lead time with supplier-specific lead times and rerun.

### 4. Plan the next quarter on "same month last year"

- **Why:** in a 12-month rolling backtest, same month last year missed total sales by 2.8% (WAPE). The best exponential-smoothing model missed by 4.2%. Each category group is planned on its own champion; ETS won in 4 of 10.
- **Effect:** expected sales of $41.7M in Dec 2026, $28.6M in Jan 2027, $30.1M in Feb 2027, $100.4M in total. The 80% band is about ±3.8%.
- **Confidence:** medium to high for the total; lower for small category groups.
- **Next step:** rescore every month as data arrives, and add a promotions calendar before trying richer models.

### 5. Measure what split cases cost

- **Why:** 36% of order lines split a case. The share is highest in Packages & special orders (63%).
- **Effect:** not yet quantified, because the state's handling cost per split case isn't public.
- **Confidence:** low.
- **Next step:** get the handling cost per split case from the warehouse operator, then estimate what a case-only minimum or a split-case fee would save.

## What the numbers do and don't say

- These are stores' orders from the state, not consumer sales at the till.
- Margin is the state's markup, not a retailer's profit. The markup is exactly 50% on 99.96% of lines with healthy price fields, so margin moves in proportion to sales. Assortment decisions should therefore weigh carrying and handling cost, not margin rate.
- 16.8% of the trailing year's margin is imputed, because price fields are missing or rounded on some of its lines.
- There's no inventory, lead-time or promotion data, so the replenishment policy is illustrative.

## Definitions

- **Net sales:** the invoice total licensees paid the state; returns are negative.
- **Gross margin:** net sales minus bottles × state cost. Where prices are missing or rounded, cost is net sales ÷ (1 + the observed markup).
- **ABC classes:** SKUs ranked by margin. A covers the first 80% of margin, B the next 15%, and C the rest.
- **WAPE:** sum of absolute forecast errors ÷ sum of actual sales.

---
*Data: State of Iowa, CC BY 4.0. Independent analysis, not affiliated with the State of Iowa. Every number above is generated from `reports/metrics.json` by the pipeline. Prepared with AI assistance.*
