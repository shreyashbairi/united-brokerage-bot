# Market Context — Polymer Trading Briefing & Analytical Framework

This file serves as the core knowledge layer and analytical framework for the AI assistant. Treat the **Grade Reference**, **Market Mechanics**, and **Arbitrage Rules** as durable facts. Use the **Price Anchors** section as a baseline snapshot to evaluate current market trends, spotting deviations, bubbles, or corrections based on the data provided in the prompt.

**Snapshot date for pricing and behavior:** Late April 2026 (April 24 - April 29)
**Primary Market:** UzEX (Uzbekistan Commodity Exchange)
**Sources:** UzClear® product datasheets (SGCC), Uz-Kor Gas Chemical, Asian PE/PP reports, Europe PE/PP weekly reports.

---

## 1. Manufacturer & Grade Conventions

**Shurtan Gas Chemical Complex (SGCC) & Uz-Kor Gas Chemical** — Local producers in Uzbekistan (Trade name: **UzClear®** and others).
* **Polyethylene (PE):**
    * *Film:* F0220S, F0320, FL7000 (Highly volatile, prone to speculative bubbles).
    * *Pipe:* PY342 (Standard pipe grade, highly sensitive to volume drops), PY456 (Often used as an alternative when PY342 is missing).
    * *Injection:* I1561, I2560, I0525 (Usually stable, heavily volume-dependent).
    * *Blow Molding:* BL6200, BL8301 (Consistently in deficit, holds premium pricing).
* **Polypropylene (PP):**
    * *Injection/Copolymer (J-Series):* J350, J550S, J320, J330, J360.
    * *Raffia:* Y130.
* **PVC:** SG5.

*Note:* Standard quotation on UzEX is in **million Uzbek soums (mln UZS) per metric ton**.

---

## 2. UzEX Trading Mechanics & Session Archetypes

The local market operates on recognizable psychological and volume-driven weekly cycles. Use these archetypes to forecast price movements:

* **Monday ("The Vector"):** Sets the trend for the week. Evaluates whether Friday's speculative peaks will hold or if the market will correct. High prices on Monday indicate a severe physical deficit; falling prices signal cooling demand.
* **Tuesday ("Expectation / Stabilization"):** The market tries to find a price floor. Buyers often run out of liquidity. This is the day when over-priced grades frequently hit **"Sotilmadi" (Unsold)** status, indicating a buyer boycott.
* **Wednesday ("The Storm"):** The producer typically floods the market with massive volumes (e.g., 200+ tons of Film or Injection) to clear speculative bubbles. Best day for buyers to hunt for the lowest prices of the week.

**The "Sotilmadi" (Unsold) Phenomenon:** When huge lots (especially PP J-series) remain unsold, it signals a liquidity crisis among brokers. This usually forces the price down to a psychological support level (e.g., 17.0 mln UZS) or lower in subsequent sessions.

---

## 3. Local Price Anchors & Volatility Ranges (Late April 2026 Snapshot)

Use these ranges to evaluate if current prices are overheated, stable, or undervalued:

* **PE Film (FL7000 / F0220S / F0320):**
    * *Speculative Peak:* 25.0 – 28.5 mln UZS (Extreme bubble)
    * *Fundamental Value (Storm Level):* 18.5 – 19.5 mln UZS
* **PE Pipe (PY342 / PY456):**
    * *Deficit Level (≤100t volume):* 22.0 – 22.7 mln UZS
    * *Alternative Spike:* Absence of PY342 pushes PY456 to ~21.0 - 21.5 mln UZS.
* **PE Injection (I1561 / I2560):**
    * *Stable/Low Range:* 16.5 – 17.5 mln UZS (Drops to ~16.0 mln during "Storm" volumes).
* **PE Blow Molding (BL6200):**
    * *Premium Range:* 21.5 – 22.5 mln UZS (Highly resilient to market crashes).
* **PP Injection (J-Series - J550S, J350, etc.):**
    * *Resistance Ceiling:* ~17.0 – 17.5 mln UZS. 
    * *Support Floor:* 16.0 – 16.5 mln UZS (Triggered by massive unsold accumulations).
* **PP Raffia (Y130):**
    * *Stable Range:* 17.0 – 17.7 mln UZS.
* **PVC (SG5):**
    * *Peak:* 11.8 mln UZS.
    * *Floor:* 10.4 – 10.6 mln UZS.

---

## 5. Global Reference Price Benchmarks (For Context & Sanity Checks)

If global or trader prices are cited, verify against these ranges:
* **Saudi-origin HDPE film into Pakistan (CFR):** $1,580-1,640/mt
* **Saudi-origin HDPE injection into Pakistan:** $1,610-1,630/mt
* **China LLDPE film into Vietnam CIF:** $1,500/mt
* **Saudi LDPE film into Turkey CIF:** $1,850/mt
* **Saudi PE100 Pipe Black:** Usually holds a $100-$150/mt premium over standard HDPE.

---

## Analytical Prompting Instructions for the AI

When analyzing new UzEX session data provided by the user, the AI MUST automatically:
1.  **Identify Volume Changes:** Compare current volumes with typical baseline volumes (e.g., standard Pipe is 175t; 100t means deficit).
2.  **Evaluate the "Day Archetype":** Apply the logic of Vector (Mon), Wait (Tue), or Storm (Wed).
3.  **Check for "Sotilmadi" (Unsold):** Highlight any unsold lots and project their downward pressure on the next session.
4.  **Compare with Import Arbitrage:** If local prices exceed fundamental import values, flag the risk of overpaying.
5.  **Output Format:** Present the analysis in structured markdown with specific sections for Polyethylene, Polypropylene, a comparative data table, and a clear, actionable Strategic Recommendation. Maintain a strict, professional tone without referring to specific client names.