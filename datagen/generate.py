"""Synthetic portfolio generator.

Pure: seed configuration in, pandas DataFrames out (no database access).
Shapes come from seed/generator.yaml; totals are rescaled to the calibration
targets in seed/calibration_targets.yaml. Money is integer cents (EUR).
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from datagen.config import SeedConfig

PILLARS = ("digital", "unified_commerce", "platforms")
REGIONS = ("emea", "north_america", "asia_pacific", "latin_america")
TIERS = ("enterprise", "mid_market", "smb")
SCENARIOS = ("base", "upside", "downside", "severe")
AGING_BUCKETS = ("current", "1-30", "31-60", "61-90", "91-180", "181-365", "365+")
BUCKET_DPD = {
    "current": (0, 0),
    "1-30": (1, 30),
    "31-60": (31, 60),
    "61-90": (61, 90),
    "91-180": (91, 180),
    "181-365": (181, 365),
    "365+": (366, 900),
}
CENTS = 100
DAILY_CHUNK_PAIRS = 8000

FloatArr = npt.NDArray[np.float64]
IntArr = npt.NDArray[np.int64]
Rng = np.random.Generator


# ---------------------------------------------------------------- helpers


def _probs(mix: dict[str, float], keys: Sequence[str]) -> FloatArr:
    p: FloatArr = np.array([float(mix.get(k, 0.0)) for k in keys])
    out: FloatArr = p / p.sum()
    return out


def allocate_cents(total_cents: int, weights: FloatArr) -> IntArr:
    """Split total_cents across weights exactly (largest-remainder rounding)."""
    w = np.asarray(weights, dtype=np.float64)
    if w.sum() <= 0:
        raise ValueError("weights must have a positive sum")
    raw = w / w.sum() * total_cents
    floor = np.floor(raw).astype(np.int64)
    remainder = int(total_cents - floor.sum())
    if remainder:
        order = np.argsort(-(raw - floor), kind="stable")[:remainder]
        floor[order] += 1
    return floor


def _eur_cents(value: float) -> int:
    return int(round(float(value) * CENTS))


def _date(d: Any) -> date:
    return d if isinstance(d, date) else date.fromisoformat(str(d))


def _quarter_label(start: str, offset: int) -> str:
    year, q = int(start[:4]), int(start[-1])
    idx = (q - 1) + offset
    return f"{year + idx // 4}Q{idx % 4 + 1}"


@dataclass
class Portfolio:
    """Generated tables. merchant_daily is streamed in chunks (about 12M rows)."""

    tables: dict[str, pd.DataFrame]
    pairs: pd.DataFrame
    days: pd.DatetimeIndex
    seed: int
    daily_sigma: float
    spike_factor: float

    def merchant_daily_chunks(self) -> Iterator[pd.DataFrame]:
        n = len(self.pairs)
        for i, start in enumerate(range(0, n, DAILY_CHUNK_PAIRS)):
            chunk = self.pairs.iloc[start : start + DAILY_CHUNK_PAIRS]
            rng = np.random.default_rng([self.seed, 7, i])
            yield _daily_rows(chunk, self.days, rng, self.daily_sigma, self.spike_factor)


# ---------------------------------------------------------------- merchants


def _merchants(rng: Rng, cfg: SeedConfig) -> pd.DataFrame:
    g = cfg.generator["merchants"]
    cats: dict[str, dict[str, Any]] = cfg.generator["categories"]
    cat_names = np.array(list(cats))
    cat_p = _probs({k: v["share"] for k, v in cats.items()}, list(cats))
    store_names = np.array([c for c in cats if cats[c]["in_store"]])
    store_p = _probs({c: cats[c]["share"] for c in store_names}, list(store_names))
    end = _date(cfg.targets["reporting_date"])
    start = _date(cfg.targets["period_start"])

    frames = []
    next_id = 1
    for tier in TIERS:
        n = int(g["count"][tier])
        pillar = rng.choice(PILLARS, size=n, p=_probs(g["pillar_mix"][tier], PILLARS))
        region = rng.choice(REGIONS, size=n, p=_probs(g["region_mix"], REGIONS))
        category = rng.choice(cat_names, size=n, p=cat_p)
        uc = pillar == "unified_commerce"
        category[uc] = rng.choice(store_names, size=int(uc.sum()), p=store_p)
        years_back = g["onboarding_years_back"] if tier != "smb" else 4
        days_back = rng.integers(60, int(years_back * 365), size=n)
        rating = rng.choice(np.arange(1, 11), size=n, p=np.array(g["rating_probs"][tier]))
        watch_p = g["watchlist_share"] * np.where(rating >= 8, 4.0, 0.5)
        status = rng.choice(
            list(g["account_status_mix"]),
            size=n,
            p=_probs(g["account_status_mix"], list(g["account_status_mix"])),
        )
        weight = rng.lognormal(0.0, g["volume_sigma"][tier], size=n)
        weight = weight / weight.sum() * g["tier_volume_share"][tier]
        partners = np.array(g["platform_partners"])
        drawn = rng.choice(partners, size=n)
        partner = [
            str(d) if pl == "platforms" else None for d, pl in zip(drawn, pillar, strict=True)
        ]
        in_store_ok = np.isin(category, store_names) & (pillar != "digital")
        pos_share = np.where(
            in_store_ok,
            np.where(uc, rng.beta(4, 3, size=n), rng.beta(2, 4, size=n)),
            0.0,
        )
        ids = np.arange(next_id, next_id + n)
        next_id += n
        frames.append(
            pd.DataFrame(
                {
                    "merchant_id": ids,
                    "name": [
                        f"M{i:05d} {c.replace('_', ' ').title()}"
                        for i, c in zip(ids, category, strict=True)
                    ],
                    "pillar": pillar,
                    "region": region,
                    "merchant_category": category,
                    "risk_tier": [cats[c]["risk_tier"] for c in category],
                    "size_tier": tier,
                    "platform_partner": partner,
                    "onboarding_date": [start - timedelta(days=int(d)) for d in days_back],
                    "internal_rating": rating.astype(np.int64),
                    "watchlist_flag": rng.random(n) < watch_p,
                    "account_status": status,
                    "take_rate_bps": 0.0,
                    # latent generator attributes (not stored in merchants)
                    "_weight": weight,
                    "_pos_share": pos_share,
                }
            )
        )
    m = pd.concat(frames, ignore_index=True)
    assert m["onboarding_date"].max() < end
    # credit events are drawn in proportion to the merchant's grade PD (defaults follow risk)
    events = g["credit_event_share"]
    grade_pd = _grade_pd(cfg, m["internal_rating"].to_numpy())
    chosen = rng.choice(
        len(m),
        size=int(round(sum(events.values()) * len(m))),
        replace=False,
        p=grade_pd / grade_pd.sum(),
    )
    kinds = rng.choice(list(events), size=len(chosen), p=_probs(events, list(events)))
    ev: list[str | None] = [None] * len(m)
    for i, k in zip(chosen, kinds, strict=True):
        ev[int(i)] = str(k)
    m["credit_event"] = ev
    return m


def _grade_pd(cfg: SeedConfig, ratings: npt.NDArray[np.int64]) -> FloatArr:
    table = {
        int(r["grade"]): float(r["pd_12m"])
        for r in cfg.model_parameters["parameters"]["pd_grade_table"]["value"]
    }
    out: FloatArr = np.array([table[int(x)] for x in ratings])
    return out


# ---------------------------------------------------------------- volume pairs


def _pairs(rng: Rng, cfg: SeedConfig, m: pd.DataFrame) -> pd.DataFrame:
    """One row per merchant x payment method with calibrated half-year volume."""
    v = cfg.generator["volume"]
    cats: dict[str, dict[str, Any]] = cfg.generator["categories"]
    t = cfg.targets["targets"]
    rows: list[tuple[int, str, str, float]] = []
    for mid, tier, region, weight, pos in zip(
        m["merchant_id"],
        m["size_tier"],
        m["region"],
        m["_weight"],
        m["_pos_share"],
        strict=True,
    ):
        if pos > 0:
            rows.append((int(mid), "card_pos", "in_store", float(weight * pos)))
        mix: dict[str, float] = v["ecom_method_mix"][region]
        methods = list(mix)
        if tier == "smb":
            methods = [x for x in methods if x in ("card_ecom", "wallet")]
        base = np.array([mix[x] for x in methods])
        shares = rng.dirichlet(base / base.sum() * 30.0)
        for meth, s in zip(methods, shares, strict=True):
            rows.append((int(mid), meth, "ecom", float(weight * (1 - pos) * s)))
    p = pd.DataFrame(rows, columns=["merchant_id", "payment_method", "channel", "raw"])
    p = p.merge(
        m[["merchant_id", "pillar", "region", "merchant_category", "risk_tier", "size_tier"]],
        on="merchant_id",
    )

    # rescale per pillar x channel to the processed-volume and in-store targets
    vol = t["processed_volume_eur"]
    store_share = v["in_store_share"]
    pos_target = {
        "digital": 0.0,
        "unified_commerce": store_share["unified_commerce"] * vol["unified_commerce"],
    }
    pos_target["platforms"] = t["in_store_volume_eur"] - sum(pos_target.values())
    p["volume_cents"] = 0.0
    for pillar in PILLARS:
        for channel, target in (
            ("in_store", pos_target[pillar]),
            ("ecom", vol[pillar] - pos_target[pillar]),
        ):
            sel = (p["pillar"] == pillar) & (p["channel"] == channel)
            if target == 0:
                continue
            p.loc[sel, "volume_cents"] = (
                p.loc[sel, "raw"] / p.loc[sel, "raw"].sum() * (target * CENTS)
            )

    # latent per-merchant behaviour
    n_m = len(m)
    merchant_attr = pd.DataFrame(
        {
            "merchant_id": m["merchant_id"],
            "trend": rng.normal(0.0, v["trend_sigma"], size=n_m),
            "spike": rng.random(n_m) < v["pre_default_spike_share"],
            "cb_mult": rng.lognormal(0.0, 0.4, size=n_m),
            "rf_mult": rng.lognormal(0.0, 0.3, size=n_m),
            "fraud_mult": rng.lognormal(0.0, 0.5, size=n_m),
            "ticket_mult": rng.lognormal(0.0, 0.3, size=n_m),
            "fulfil": [
                int(rng.integers(cats[c]["fulfil"][0], cats[c]["fulfil"][1] + 1))
                for c in m["merchant_category"]
            ],
        }
    )
    p = p.merge(merchant_attr, on="merchant_id")
    p["cb_rate"] = p["merchant_category"].map({k: c["cb"] for k, c in cats.items()}) * p["cb_mult"]
    p["rf_rate"] = p["merchant_category"].map({k: c["rf"] for k, c in cats.items()}) * p["rf_mult"]
    p["fraud_rate"] = (
        p["merchant_category"].map({k: c["fraud"] for k, c in cats.items()}) * p["fraud_mult"]
    )
    is_pos = p["payment_method"] == "card_pos"
    p.loc[is_pos, "cb_rate"] *= 0.3
    p.loc[is_pos, "rf_rate"] *= 0.5
    p.loc[p["payment_method"] == "bank_transfer", "cb_rate"] = 0.0
    p.loc[is_pos, "fulfil"] = 0
    p["avg_ticket_cents"] = p["payment_method"].map(v["avg_ticket_eur"]) * CENTS * p["ticket_mult"]
    p["weekend_factor"] = p["pillar"].map(v["weekend_factor"])
    return p.sort_values(["merchant_id", "payment_method"]).reset_index(drop=True)


def _calibrate_take_rates(rng: Rng, cfg: SeedConfig, m: pd.DataFrame, p: pd.DataFrame) -> None:
    """Set take_rate_bps so net revenue matches the pillar AND region targets (raking)."""
    rev = cfg.targets["targets"]["net_revenue_eur"]
    base_bps: dict[str, float] = cfg.generator["volume"]["base_take_rate_bps"]
    tr = m["size_tier"].map(base_bps).to_numpy() * rng.lognormal(0.0, 0.2, size=len(m))
    vol = p.groupby("merchant_id")["volume_cents"].sum().reindex(m["merchant_id"]).to_numpy()
    pi = m["pillar"].map({k: i for i, k in enumerate(PILLARS)}).to_numpy()
    ri = m["region"].map({k: i for i, k in enumerate(REGIONS)}).to_numpy()
    cell = np.zeros((len(PILLARS), len(REGIONS)))
    np.add.at(cell, (pi, ri), vol * tr / 1e4)
    row_t = np.array([rev["by_pillar"][k] for k in PILLARS]) * CENTS
    col_t = np.array([rev["by_region"][k] for k in REGIONS]) * CENTS
    a = np.ones(len(PILLARS))
    b = np.ones(len(REGIONS))
    for _ in range(500):
        a = row_t / (cell * b[None, :]).sum(axis=1)
        b = col_t / (cell * a[:, None]).sum(axis=0)
    m["take_rate_bps"] = tr * a[pi] * b[ri]
    p["take_rate_bps"] = p["merchant_id"].map(
        dict(zip(m["merchant_id"], m["take_rate_bps"], strict=True))
    )


def _daily_rows(
    chunk: pd.DataFrame, days: pd.DatetimeIndex, rng: Rng, sigma: float, spike_factor: float
) -> pd.DataFrame:
    n, t = len(chunk), len(days)
    weekend = np.asarray(days.dayofweek >= 5)
    wf = np.where(weekend[None, :], chunk["weekend_factor"].to_numpy()[:, None], 1.0)
    pos = np.linspace(-0.5, 0.5, t)[None, :]
    trend = np.exp(chunk["trend"].to_numpy()[:, None] * pos)
    noise = rng.lognormal(-(sigma**2) / 2, sigma, size=(n, t))
    shape = wf * trend * noise
    spike = chunk["spike"].to_numpy()
    shape[np.ix_(spike, np.arange(t - 30, t))] *= spike_factor
    shape /= shape.sum(axis=1, keepdims=True)
    vol = np.rint(shape * chunk["volume_cents"].to_numpy()[:, None])

    def rate(col: str, s: float) -> FloatArr:
        r = chunk[col].to_numpy()[:, None] * rng.lognormal(-(s**2) / 2, s, size=(n, t))
        out: FloatArr = np.rint(vol * r)
        return out

    cb = rate("cb_rate", 0.5)
    rf = rate("rf_rate", 0.3)
    fraud = rate("fraud_rate", 0.6)
    fee = np.rint(vol * chunk["take_rate_bps"].to_numpy()[:, None] / 1e4)
    tx = np.rint(vol / chunk["avg_ticket_cents"].to_numpy()[:, None])
    return pd.DataFrame(
        {
            "merchant_id": np.repeat(chunk["merchant_id"].to_numpy(), t),
            "business_date": np.tile(days.date, n),
            "payment_method": np.repeat(chunk["payment_method"].to_numpy(), t),
            "volume_cents": vol.ravel().astype(np.int64),
            "transactions": tx.ravel().astype(np.int32),
            "chargebacks_cents": cb.ravel().astype(np.int64),
            "refunds_cents": rf.ravel().astype(np.int64),
            "fraud_cents": fraud.ravel().astype(np.int64),
            "fulfilment_days": np.repeat(chunk["fulfil"].to_numpy(), t).astype(np.int32),
            "settlement_cents": (vol - cb - rf - fee).ravel().astype(np.int64),
        }
    )


# ---------------------------------------------------------------- coverage


def _coverage(
    rng: Rng, cfg: SeedConfig, m: pd.DataFrame, p: pd.DataFrame, n_days: int
) -> pd.DataFrame:
    c = cfg.generator["coverage"]
    t = cfg.targets["targets"]
    daily = (
        p.assign(
            net=p["volume_cents"] * (1 - p["cb_rate"] - p["rf_rate"] - p["take_rate_bps"] / 1e4)
        )
        .groupby("merchant_id")[["volume_cents", "net"]]
        .sum()
        .reindex(m["merchant_id"])
        / n_days
    )
    n = len(m)
    delay = np.array(
        [
            rng.integers(c["settlement_delay_days"][s][0], c["settlement_delay_days"][s][1] + 1)
            for s in m["size_tier"]
        ]
    )
    payables = allocate_cents(
        _eur_cents(t["payables_merchants_and_fi_eur"]), daily["net"].to_numpy() * delay
    )
    risk = m["risk_tier"].to_numpy()
    dep_p = pd.Series(risk).map(c["deposit_share_by_risk_tier"]).to_numpy()
    has_dep = rng.random(n) < dep_p
    dep_days = rng.uniform(*c["deposit_days_of_volume"], size=n)
    deposit = np.where(has_dep, np.rint(daily["volume_cents"].to_numpy() * dep_days), 0)
    g_p = pd.Series(risk).map(c["guarantee_share_by_risk_tier"]).to_numpy()
    has_g = rng.random(n) < g_p
    g_amt = np.where(
        has_g,
        np.rint(
            daily["volume_cents"].to_numpy() * rng.uniform(*c["guarantee_days_of_volume"], size=n)
        ),
        0,
    )
    is_lc = rng.random(n) < c["lc_share_of_guarantees"]
    return pd.DataFrame(
        {
            "merchant_id": m["merchant_id"].to_numpy(),
            "payables_held_cents": payables,
            "deposit_cents": deposit.astype(np.int64),
            "guarantees_cents": np.where(is_lc, 0, g_amt).astype(np.int64),
            "letters_of_credit_cents": np.where(is_lc, g_amt, 0).astype(np.int64),
            "settlement_delay_days": delay.astype(np.int64),
        }
    )


# ---------------------------------------------------------------- capital


def _capital(
    rng: Rng, cfg: SeedConfig, m: pd.DataFrame, p: pd.DataFrame, n_days: int
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    c = cfg.generator["capital"]
    tgt = cfg.targets["targets"]["capital_book"]
    params = cfg.model_parameters["parameters"]
    end = _date(cfg.targets["reporting_date"])
    max_cents = _eur_cents(tgt["max_advance_eur"])
    min_cents = _eur_cents(c["min_advance_eur"])
    n_open, n_closed = int(tgt["open_advances"]), int(c["closed_advances"])

    eligible = m.loc[(m["size_tier"] == "smb") & (m["account_status"] == "active"), "merchant_id"]
    open_m = rng.choice(eligible.to_numpy(), size=n_open, replace=False)
    closed_m = rng.choice(eligible.to_numpy(), size=n_closed, replace=True)
    sales_by_m = p.groupby("merchant_id")["volume_cents"].sum() / n_days

    def simulate(merchants: IntArr, horizon: int, is_open: bool) -> dict[str, Any]:
        n = len(merchants)
        daily_sales = sales_by_m.reindex(merchants).to_numpy()
        amount = np.clip(
            daily_sales * 30 * rng.uniform(*c["advance_to_monthly_sales"], size=n),
            min_cents,
            max_cents,
        )
        fee_rate = rng.uniform(*c["fee_rate"], size=n)
        d_draw = rng.integers(c["expected_term_days"][0], c["expected_term_days"][1] + 1, size=n)
        day_idx = np.arange(horizon)[None, :]  # 0 = oldest, horizon-1 = reporting date
        dates = np.array([end - timedelta(days=horizon - 1 - i) for i in range(horizon)])
        weekday = np.array([d.weekday() for d in dates])
        wk = np.where(weekday >= 5, c["weekend_sales_factor"], 1.0)[None, :]
        wk = wk / wk.mean()
        sig = float(c["daily_sales_sigma"])
        sales = daily_sales[:, None] * wk * rng.lognormal(-(sig**2) / 2, sig, size=(n, horizon))
        eff = np.ones((n, horizon))
        behaviour = np.full(n, "performing", dtype=object)
        age = np.zeros(n, dtype=np.int64)
        tail = np.zeros(n, dtype=np.int64)
        if is_open:
            u = rng.random(n)
            cuts = np.cumsum(
                [
                    c["behaviour"][k]
                    for k in ("slow_pace", "sales_drop", "no_repayment_30", "no_repayment_90")
                ]
            )
            behaviour = np.select(
                [u < cuts[0], u < cuts[1], u < cuts[2], u < cuts[3]],
                ["slow_pace", "sales_drop", "no_repayment_30", "no_repayment_90"],
                "performing",
            )
            tail = np.select(
                [
                    behaviour == "slow_pace",
                    behaviour == "sales_drop",
                    behaviour == "no_repayment_30",
                    behaviour == "no_repayment_90",
                ],
                [
                    rng.integers(30, 61, n),
                    rng.integers(45, 91, n),
                    rng.integers(30, 90, n),
                    rng.integers(90, 151, n),
                ],
                0,
            )
            total0 = amount * (1 + fee_rate)
            hb0 = np.minimum(total0 / (d_draw * daily_sales), c["max_holdback_pct"])
            term0 = np.ceil(total0 / (hb0 * daily_sales))
            age = np.where(
                behaviour == "performing",
                np.ceil(rng.uniform(0.05, 0.8, n) * term0),
                tail + np.maximum(30, np.ceil(rng.uniform(0.2, 0.7, n) * term0)),
            ).astype(np.int64)
            age = np.minimum(age, horizon - 1)
            in_tail = day_idx >= (horizon - tail)[:, None]
            slow = (behaviour == "slow_pace")[:, None] & in_tail
            eff[slow] = rng.uniform(0.25, 0.45, size=int(slow.sum()))
            drop = (behaviour == "sales_drop")[:, None] & in_tail
            sales[drop] *= rng.uniform(0.3, 0.6, size=int(drop.sum()))
            stop = np.isin(behaviour, ["no_repayment_30", "no_repayment_90"])[:, None] & in_tail
            sales[stop] = 0.0
        else:
            written = rng.random(n) < c["closed_written_off_share"]
            behaviour = np.where(written, "written_off", "repaid")
            total0 = amount * (1 + fee_rate)
            hb0 = np.minimum(total0 / (d_draw * daily_sales), c["max_holdback_pct"])
            term0 = np.ceil(total0 / (hb0 * daily_sales))
            # old enough to have run their course before the reporting date
            age = np.minimum(np.ceil(term0 * rng.uniform(1.2, 1.6, n)) + 30, horizon - 1)
            age = age.astype(np.int64)
        active = day_idx >= (horizon - 1 - age)[:, None]
        sales = np.where(active, sales, 0.0)

        # rescale amounts so open outstanding hits the target (holdback cap breaks linearity)
        for _ in range(8):
            total = amount * (1 + fee_rate)
            holdback = total / (d_draw * daily_sales)
            capped = holdback > c["max_holdback_pct"]
            holdback = np.minimum(holdback, c["max_holdback_pct"])
            term = np.where(capped, np.ceil(total / (holdback * daily_sales)), d_draw)
            collect = holdback[:, None] * sales * eff
            if not is_open:
                stop_frac = rng.uniform(0.2, 0.7, n)
                cum_raw = np.cumsum(collect, axis=1)
                stopped = (behaviour == "written_off")[:, None] & (
                    cum_raw > (stop_frac * total)[:, None]
                )
                collect = np.where(stopped, 0.0, collect)
            cum = np.minimum(
                np.cumsum(collect, axis=1), (total * (0.995 if is_open else 1.0))[:, None]
            )
            collected = np.diff(np.concatenate([np.zeros((n, 1)), cum], axis=1), axis=1)
            outstanding = total - cum[:, -1]
            if not is_open:
                break
            factor = _eur_cents(tgt["outstanding_eur"]) / outstanding.sum()
            if abs(factor - 1) < 1e-6:
                break
            amount = np.clip(amount * factor, min_cents, max_cents)
        return {
            "merchants": merchants,
            "amount": amount,
            "fee_rate": fee_rate,
            "holdback": holdback,
            "term": term,
            "daily_sales": daily_sales,
            "sales": sales,
            "collected": collected,
            "cum": cum,
            "total": total,
            "age": age,
            "behaviour": behaviour,
            "dates": dates,
            "active": active,
        }

    sims = [simulate(open_m, 360, True), simulate(closed_m, 720, False)]
    adv_frames, rep_frames = [], []
    next_id = 1
    for s, is_open in zip(sims, (True, False), strict=True):
        n = len(s["merchants"])
        ids = np.arange(next_id, next_id + n)
        next_id += n
        horizon = len(s["dates"])
        amount = np.rint(s["amount"]).astype(np.int64)
        fee = np.rint(s["amount"] * s["fee_rate"]).astype(np.int64)
        # recompute exact integer collections against the rounded total
        total = amount + fee
        collected = np.rint(s["collected"]).astype(np.int64)
        # the day the float simulation repaid in full; repaid advances that ran out of
        # history settle the remainder on their last day
        done_f = s["cum"] >= (s["total"] - 0.5)[:, None]
        done_day = np.where(done_f.any(axis=1), done_f.argmax(axis=1), -1)
        if not is_open:
            force = (s["behaviour"] == "repaid") & (done_day < 0)
            done_day = np.where(force, horizon - 1, done_day)
        cols = np.arange(horizon)[None, :]
        collected = np.where((done_day[:, None] >= 0) & (cols > done_day[:, None]), 0, collected)
        cum = np.cumsum(collected, axis=1)
        rows_i = np.nonzero(done_day >= 0)[0]
        prior = np.where(done_day[rows_i] > 0, cum[rows_i, done_day[rows_i] - 1], 0)
        collected[rows_i, done_day[rows_i]] = np.maximum(total[rows_i] - prior, 0)
        cum = np.minimum(np.cumsum(collected, axis=1), total[:, None])
        collected = np.diff(np.concatenate([np.zeros((n, 1), dtype=np.int64), cum], axis=1), axis=1)
        last_day = np.full(n, horizon - 1)
        status = np.full(n, "active", dtype=object)
        closed_date: list[date | None] = [None] * n
        if not is_open:
            done = cum >= total[:, None]
            repaid_day = np.where(done.any(axis=1), done.argmax(axis=1), -1)
            paid = np.where(collected > 0, cols, -1).max(axis=1)
            wo_day = np.minimum(paid + int(c["write_off_after_days_without_payment"]), horizon - 1)
            repaid = (s["behaviour"] == "repaid") & (repaid_day >= 0)
            last_day = np.where(repaid, repaid_day, wo_day)
            status = np.where(repaid, "repaid", "written_off")
            closed_date = [s["dates"][d] for d in last_day]
        start_idx = horizon - 1 - s["age"]
        expected_pace = np.rint(s["holdback"] * s["daily_sales"]).astype(np.int64)
        adv_frames.append(
            pd.DataFrame(
                {
                    "advance_id": ids,
                    "merchant_id": s["merchants"].astype(np.int64),
                    "amount_cents": amount,
                    "fee_cents": fee,
                    "holdback_pct": s["holdback"],
                    "origination_date": [s["dates"][i] for i in start_idx],
                    "expected_daily_pace_cents": expected_pace,
                    "expected_term_days": s["term"].astype(np.int64),
                    "status": status,
                    "closed_date": closed_date,
                    "stage": pd.array([None] * n, dtype="Int64"),
                    "_behaviour": s["behaviour"],
                    "_outstanding": total - cum[np.arange(n), last_day],
                }
            )
        )
        mask = s["active"] & (np.arange(horizon)[None, :] <= last_day[:, None])
        r, d = np.nonzero(mask)
        rep_frames.append(
            pd.DataFrame(
                {
                    "advance_id": ids[r],
                    "business_date": s["dates"][d],
                    "collected_cents": collected[r, d],
                    "sales_cents": np.rint(s["sales"][r, d]).astype(np.int64),
                }
            )
        )
    advances = pd.concat(adv_frames, ignore_index=True)
    repayments = pd.concat(rep_frames, ignore_index=True)

    # undrawn Capital offers (off-balance commitments)
    k = int(c["undrawn_offer_count"])
    issue = [end - timedelta(days=int(x)) for x in rng.integers(0, c["undrawn_offer_term_days"], k)]
    offers = pd.DataFrame(
        {
            "commitment_type": "undrawn_capital_offer",
            "beneficiary": "Merchant",
            "merchant_id": rng.choice(eligible.to_numpy(), size=k).astype(np.int64),
            "notional_cents": np.rint(rng.uniform(*c["undrawn_offer_eur"], size=k) * CENTS).astype(
                np.int64
            ),
            "ccf": params["credit_conversion_factors"]["value"]["undrawn_capital_offer"],
            "issue_date": issue,
            "expiry_date": [d + timedelta(days=int(c["undrawn_offer_term_days"])) for d in issue],
        }
    )
    # rating at origination: deteriorated advances were rated 1-3 notches better
    current = (
        advances["merchant_id"].map(dict(zip(m["merchant_id"], m["internal_rating"], strict=True)))
    ).to_numpy()
    drift = c["performing_rating_drift"]
    notches = rng.choice([int(k) for k in drift], size=len(advances), p=_probs(drift, list(drift)))
    lo, hi = c["deteriorated_rating_drift"]
    deteriorated = ~np.isin(advances["_behaviour"].to_numpy(), ["performing", "repaid"])
    notches = np.where(deteriorated, rng.integers(lo, hi + 1, len(advances)), notches)
    advances["origination_rating"] = np.clip(current - notches, 1, 10).astype(np.int64)
    return advances, repayments, offers


# ---------------------------------------------------------------- receivables & FIs


def _aged_rows(
    rng: Rng, n: int, total_cents: int, mix: dict[str, float], end: date, terms: int
) -> pd.DataFrame:
    buckets = rng.choice(AGING_BUCKETS, size=n, p=_probs(mix, AGING_BUCKETS))
    amount = np.zeros(n, dtype=np.int64)
    bucket_totals = allocate_cents(total_cents, _probs(mix, AGING_BUCKETS))
    for b, bt in zip(AGING_BUCKETS, bucket_totals, strict=True):
        sel = np.nonzero(buckets == b)[0]
        if len(sel):
            amount[sel] = allocate_cents(int(bt), rng.lognormal(0.0, 1.3, size=len(sel)))
    dpd = np.array([rng.integers(BUCKET_DPD[b][0], BUCKET_DPD[b][1] + 1) for b in buckets])
    due = [
        end + timedelta(days=int(rng.integers(0, terms + 1)))
        if b == "current"
        else end - timedelta(days=int(x))
        for b, x in zip(buckets, dpd, strict=True)
    ]
    return pd.DataFrame(
        {
            "amount_cents": amount,
            "invoice_date": [d - timedelta(days=terms) for d in due],
            "due_date": due,
            "days_past_due": dpd.astype(np.int64),
            "aging_bucket": buckets,
        }
    )


def _fi_counterparties(rng: Rng, cfg: SeedConfig) -> pd.DataFrame:
    f = cfg.generator["fi_counterparties"]
    t = cfg.targets["targets"]
    cbs = f["central_banks"]
    cb_bal = allocate_cents(
        _eur_cents(t["cash_central_banks_eur"]), np.array([x["share"] for x in cbs])
    )
    rows: list[dict[str, Any]] = [
        {
            "name": x["name"],
            "fi_type": "central_bank",
            "country": x["country"],
            "rating": x["rating"],
            "balance_cents": int(b),
        }
        for x, b in zip(cbs, cb_bal, strict=True)
    ]
    k = int(f["commercial_bank_count"])
    ratings = rng.choice(
        list(f["commercial_bank_ratings"]),
        size=k,
        p=_probs(f["commercial_bank_ratings"], list(f["commercial_bank_ratings"])),
    )
    countries = rng.choice(
        ["NL", "DE", "GB", "US", "FR", "ES", "IT", "SG", "AU", "BR", "JP", "CA"], size=k
    )
    bal = allocate_cents(_eur_cents(t["cash_commercial_banks_eur"]), rng.lognormal(0, 0.9, size=k))
    rows += [
        {
            "name": f"Commercial Bank {i + 1:02d}",
            "fi_type": "commercial_bank",
            "country": str(cc),
            "rating": str(r),
            "balance_cents": int(b),
        }
        for i, (r, cc, b) in enumerate(zip(ratings, countries, bal, strict=True))
    ]
    pr = f["partner_ratings"]
    rows += [
        {"name": s, "fi_type": "scheme", "country": "US", "rating": pr[s], "balance_cents": 0}
        for s in f["schemes"]
    ]
    rows += [
        {
            "name": s,
            "fi_type": "bnpl" if s in ("Klarna", "Afterpay") else "settlement_partner",
            "country": "INT",
            "rating": pr[s],
            "balance_cents": 0,
        }
        for s in f["settlement_partners"]
    ]
    out = pd.DataFrame(rows)
    out.insert(0, "fi_id", np.arange(1, len(out) + 1))
    return out


def _late_payer_counterparties(
    rng: Rng, pool: pd.DataFrame, w: FloatArr, dpd: npt.NDArray[np.int64], floors: dict[str, int]
) -> IntArr:
    """Invoices past a DPD floor go only to merchants rated at least the floor's rating (or
    with an inactive account): late payment concentrates in weaker payers."""
    weak = pool["account_status"].to_numpy() != "active"
    rating = pool["internal_rating"].to_numpy()
    ids = pool["merchant_id"].to_numpy()
    cp = np.zeros(len(dpd), dtype=np.int64)
    assigned = np.zeros(len(dpd), dtype=bool)
    for min_dpd, min_rating in sorted(floors.items(), key=lambda kv: -int(kv[0])):
        sel = ~assigned & (dpd > int(min_dpd))
        ok = (rating >= int(min_rating)) | weak
        cp[sel] = rng.choice(ids[ok], size=int(sel.sum()), p=w[ok] / w[ok].sum())
        assigned |= sel
    # recent invoices (not past the lowest floor) go to active accounts only: an offboarded
    # or dormant account is not invoiced new fees
    active = ~weak
    cp[~assigned] = rng.choice(
        ids[active], size=int((~assigned).sum()), p=w[active] / w[active].sum()
    )
    return cp


def _receivables(
    rng: Rng,
    cfg: SeedConfig,
    m: pd.DataFrame,
    p: pd.DataFrame,
    fi: pd.DataFrame,
    excluded: Sequence[int],
) -> pd.DataFrame:
    r = cfg.generator["receivables"]
    t = cfg.targets["targets"]
    end = _date(cfg.targets["reporting_date"])
    vol = p.groupby("merchant_id")["volume_cents"].sum()

    # trade receivables: invoiced fees to enterprise and mid-market merchants
    tr_cfg = r["trade"]
    pool = m[m["size_tier"].isin(["enterprise", "mid_market"]) & ~m["merchant_id"].isin(excluded)]
    w = np.sqrt(vol.reindex(pool["merchant_id"]).to_numpy())
    trade = _aged_rows(
        rng,
        int(tr_cfg["invoice_count"]),
        _eur_cents(t["trade_receivables_eur"]),
        tr_cfg["aging_mix"],
        end,
        int(tr_cfg["payment_terms_days"]),
    )
    trade["counterparty_type"] = "merchant"
    cp = _late_payer_counterparties(
        rng, pool, w, trade["days_past_due"].to_numpy(), tr_cfg["late_payer_min_rating"]
    )
    trade["counterparty_id"] = cp
    trade["receivable_type"] = "trade"
    trade["product"] = "acquiring"

    # settlement receivables from schemes and partners (short-dated)
    total = _eur_cents(t["receivables_merchants_and_fi_eur"])
    fi_total = int(round(total * r["settlement_fi_share"]))
    partners = fi[fi["fi_type"].isin(["scheme", "bnpl", "settlement_partner"])]
    per = 3
    n_fi = len(partners) * per
    fi_w = np.repeat(rng.lognormal(0, 1.0, size=len(partners)), per) * rng.uniform(0.7, 1.3, n_fi)
    settle = pd.DataFrame(
        {
            "amount_cents": allocate_cents(fi_total, fi_w),
            "due_date": [
                end + timedelta(days=int(d)) for d in np.tile(np.arange(1, per + 1), len(partners))
            ],
            "days_past_due": 0,
            "aging_bucket": "current",
        }
    )
    settle["invoice_date"] = end
    settle["counterparty_type"] = "financial_institution"
    settle["counterparty_id"] = np.repeat(partners["fi_id"].to_numpy(), per)
    settle["receivable_type"] = "settlement"
    settle["product"] = "acquiring"

    # negative merchant balances (acquiring and issuing)
    neg = _aged_rows(
        rng,
        int(r["negative_balance_count"]),
        total - fi_total,
        r["negative_balance_aging_mix"],
        end,
        0,
    )
    neg_pool = m[m["size_tier"].isin(["mid_market", "smb"])]
    old = neg["days_past_due"].to_numpy() > 180
    legacy = neg_pool[neg_pool["account_status"] != "active"]["merchant_id"].to_numpy()
    neg["counterparty_type"] = "merchant"
    neg["counterparty_id"] = np.where(
        old & (rng.random(len(neg)) < 0.6),
        rng.choice(legacy, size=len(neg)),
        rng.choice(neg_pool["merchant_id"].to_numpy(), size=len(neg)),
    )
    neg["receivable_type"] = "negative_balance"
    neg["product"] = np.where(
        rng.random(len(neg)) < r["negative_balance_issuing_share"], "issuing", "acquiring"
    )

    out = pd.concat([trade, settle, neg], ignore_index=True)
    out.insert(0, "receivable_id", np.arange(1, len(out) + 1))
    return out[
        [
            "receivable_id",
            "counterparty_type",
            "counterparty_id",
            "receivable_type",
            "product",
            "amount_cents",
            "invoice_date",
            "due_date",
            "days_past_due",
            "aging_bucket",
        ]
    ]


def _guarantees(rng: Rng, cfg: SeedConfig) -> pd.DataFrame:
    g = cfg.generator["commitments"]
    params = cfg.model_parameters["parameters"]["credit_conversion_factors"]["value"]
    end = _date(cfg.targets["reporting_date"])
    n = int(g["guarantee_count"])
    kind = np.where(rng.random(n) < g["lc_share"], "letter_of_credit", "bank_guarantee")
    issue = [end - timedelta(days=int(d)) for d in rng.integers(30, 3 * 365, n)]
    term = rng.integers(g["term_years"][0], g["term_years"][1] + 1, n)
    expiry = [
        max(d + timedelta(days=int(y) * 365), end + timedelta(days=30))
        for d, y in zip(issue, term, strict=True)
    ]
    return pd.DataFrame(
        {
            "commitment_type": kind,
            "beneficiary": rng.choice(g["beneficiaries"], size=n),
            "merchant_id": pd.array([None] * n, dtype="Int64"),
            "notional_cents": allocate_cents(
                _eur_cents(cfg.targets["targets"]["guarantees_and_lcs_issued_eur"]),
                rng.lognormal(0, 1.0, n),
            ),
            "ccf": [params[k] for k in kind],
            "issue_date": issue,
            "expiry_date": expiry,
        }
    )


# ---------------------------------------------------------------- write-offs


def _half_bounds(label: str) -> tuple[date, date]:
    half, year = label.split("_")
    y = int(year)
    return (date(y, 1, 1), date(y, 6, 30)) if half == "H1" else (date(y, 7, 1), date(y, 12, 31))


def _write_offs(
    rng: Rng, cfg: SeedConfig, m: pd.DataFrame, advances: pd.DataFrame
) -> tuple[pd.DataFrame, int]:
    w = cfg.generator["write_offs"]
    pool_m = m[m["size_tier"].isin(["mid_market", "smb"])]
    pool = pool_m["merchant_id"].to_numpy()
    # business-as-usual write-offs hit merchants in proportion to their grade PD
    pool_p = _grade_pd(cfg, pool_m["internal_rating"].to_numpy())
    pool_p = pool_p / pool_p.sum()
    legacy = m[m["account_status"] != "active"]["merchant_id"].to_numpy()
    # the single counterparty: a mid-rated enterprise merchant with a large invoiced balance
    cands = m[(m["size_tier"] == "enterprise") & m["internal_rating"].between(5, 7)]
    single_id = int(rng.choice(cands["merchant_id"].to_numpy()))
    rows: list[pd.DataFrame] = []

    def events(
        n: int,
        total: int,
        start: date,
        end: date,
        ids: IntArr,
        reason: str,
        p: FloatArr | None = None,
    ) -> pd.DataFrame:
        span = (end - start).days
        return pd.DataFrame(
            {
                "write_off_date": [
                    start + timedelta(days=int(d)) for d in rng.integers(0, span + 1, n)
                ],
                "exposure_class": "trade_receivables",
                "counterparty_type": "merchant",
                "counterparty_id": rng.choice(ids, size=n, p=p),
                "amount_cents": allocate_cents(total, rng.lognormal(0, 1.2, n)),
                "recovery_cents": 0,  # no reversals in the H1 2025 or H1 2026 targets
                "reason": reason,
            }
        )

    n_ev = int(w["events_per_half"])
    for label, total_eur in w["halves"].items():
        start, end = _half_bounds(label)
        total = _eur_cents(total_eur)
        if label == "H1_2026":
            bau = _eur_cents(w["h1_2026_business_as_usual_eur"])
            single = _eur_cents(w["h1_2026_single_counterparty_eur"])
            rows.append(events(n_ev, bau, start, end, pool, "business_as_usual", pool_p))
            rows.append(
                pd.DataFrame(
                    {
                        "write_off_date": [date(2026, 5, 14)],
                        "exposure_class": "trade_receivables",
                        "counterparty_type": "merchant",
                        "counterparty_id": [single_id],
                        "amount_cents": [single],
                        "recovery_cents": [0],
                        "reason": "single_counterparty_event",
                    }
                )
            )
            rows.append(
                events(1200, total - bau - single, date(2026, 6, 1), end, legacy, "legacy_clean_up")
            )
        else:
            rows.append(events(n_ev, total, start, end, pool, "business_as_usual", pool_p))

    # Capital write-offs (closed advances); not part of the reported trade-receivable line
    wo = advances[advances["status"] == "written_off"]
    rows.append(
        pd.DataFrame(
            {
                "write_off_date": wo["closed_date"].to_numpy(),
                "exposure_class": "capital",
                "counterparty_type": "merchant",
                "counterparty_id": wo["merchant_id"].to_numpy(),
                "exposure_id": wo["advance_id"].to_numpy(),
                "amount_cents": wo["_outstanding"].to_numpy().astype(np.int64),
                "recovery_cents": 0,
                "reason": "capital_write_off",
            }
        )
    )
    out = pd.concat(rows, ignore_index=True)
    out.insert(0, "write_off_id", np.arange(1, len(out) + 1))
    return out, single_id


# ---------------------------------------------------------------- macro & parameters


def _macro(cfg: SeedConfig) -> pd.DataFrame:
    mc = cfg.macro
    weights = cfg.model_parameters["parameters"]["scenario_weights"]["value"]
    n_q, trough = int(mc["quarters"]), int(mc["trough_quarter"])
    region_scale = {"emea": 1.0, "north_america": 0.9, "asia_pacific": 0.8, "latin_america": 1.3}
    rows = []
    for s in SCENARIOS:
        shock = mc["shocks"][s]
        for region in REGIONS:
            lr = cfg.model_parameters["parameters"]["macro_long_run"]["value"][region]
            k = region_scale[region]
            for q in range(1, n_q + 1):
                prof = q / trough if q <= trough else max(0.0, (n_q - q) / (n_q - trough))
                rows.append(
                    {
                        "scenario": s,
                        "region": region,
                        "quarter": _quarter_label(str(mc["start_quarter"]), q - 1),
                        **{
                            d: round(lr[d] + k * shock[d] * prof, 4)
                            for d in (
                                "gdp_growth",
                                "unemployment",
                                "consumer_spending",
                                "insolvency_rate",
                            )
                        },
                        **{
                            ix: round(100 + k * shock[ix] * prof, 2)
                            for ix in ("airline_index", "travel_index", "retail_index")
                        },
                        "weight": float(weights[s]),
                    }
                )
    return pd.DataFrame(rows)


def _model_parameters(cfg: SeedConfig) -> pd.DataFrame:
    mp = cfg.model_parameters
    approved = datetime.fromisoformat(str(mp["approved_at"]))
    return pd.DataFrame(
        [
            {
                "version": mp["version"],
                "name": name,
                "value": json.dumps(spec["value"], sort_keys=True),
                "description": spec["description"],
                "approved_by": mp["approved_by"],
                "approved_at": approved,
            }
            for name, spec in mp["parameters"].items()
        ]
    )


# ---------------------------------------------------------------- history (opening position)


def _between(rng: Rng, start: date, end: date, n: int) -> list[date]:
    span = max(0, (end - start).days)
    return [start + timedelta(days=int(d)) for d in rng.integers(0, span + 1, n)]


def _history(
    rng: Rng,
    cfg: SeedConfig,
    m: pd.DataFrame,
    receivables: pd.DataFrame,
    write_offs: pd.DataFrame,
    fi: pd.DataFrame,
    pairs: pd.DataFrame,
    single_id: int,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Make the data reconstructible at the opening date (31 Dec 2025).

    Returns (receivables with history, write_offs linked to exposures, fi_balances,
    opening Capital offers). Also stamps the dates merchant states took effect.
    """
    h = cfg.generator["history"]
    ob = cfg.targets["targets"]["opening_balance_sheet"]
    opening = _date(ob["date"])
    end = _date(cfg.targets["reporting_date"])
    r = cfg.generator["receivables"]
    n_m = len(m)

    # -- merchant state dates
    inactive = m["account_status"].to_numpy() != "active"
    status_dates = _between(rng, _date(h["status_dates_from"]), end, n_m)
    m["status_date"] = [d if x else None for d, x in zip(status_dates, inactive, strict=True)]
    watch_dates = _between(rng, _date(h["watchlist_dates_from"]), end, n_m)
    m["watchlist_date"] = [
        d if x else None for d, x in zip(watch_dates, m["watchlist_flag"], strict=True)
    ]
    before = rng.random(n_m) < h["credit_event_before_opening_share"]
    ev_dates = np.where(
        before,
        np.array(_between(rng, opening - timedelta(days=180), opening, n_m), dtype=object),
        np.array(_between(rng, opening + timedelta(days=1), end, n_m), dtype=object),
    )
    m["credit_event_date"] = [
        d if isinstance(e, str) else None for d, e in zip(ev_dates, m["credit_event"], strict=True)
    ]
    event_day = _date(h["single_counterparty_event_date"])
    sel = m["merchant_id"] == single_id
    m.loc[sel, "status_date"] = event_day
    m.loc[sel, "watchlist_date"] = event_day

    receivables = receivables.assign(settled_date=None, written_off_date=None)
    next_id = int(receivables["receivable_id"].max()) + 1
    new_rows: list[pd.DataFrame] = []

    # -- receivables behind the H1 2026 trade write-offs (open at opening)
    wo = write_offs.copy()
    wo["exposure_id"] = wo.get("exposure_id", pd.Series([None] * len(wo))).astype("Int64")
    h1 = (wo["exposure_class"] == "trade_receivables") & (
        pd.to_datetime(wo["write_off_date"]) > pd.Timestamp(opening)
    )
    idx = np.nonzero(h1.to_numpy())[0]
    terms = int(r["trade"]["payment_terms_days"])
    dues = []
    for reason, wd in zip(wo.loc[idx, "reason"], wo.loc[idx, "write_off_date"], strict=True):
        if reason == "single_counterparty_event":
            dues.append(_date(h["single_counterparty_due_date"]))
        else:
            lo, hi = (
                h["legacy_write_off_dpd"] if reason == "legacy_clean_up" else h["bau_write_off_dpd"]
            )
            dues.append(wd - timedelta(days=int(rng.integers(lo, hi + 1))))
    ids = np.arange(next_id, next_id + len(idx))
    next_id += len(idx)
    wo.loc[idx, "exposure_id"] = ids
    new_rows.append(
        pd.DataFrame(
            {
                "receivable_id": ids,
                "counterparty_type": "merchant",
                "counterparty_id": wo.loc[idx, "counterparty_id"].to_numpy(),
                "receivable_type": "trade",
                "product": "acquiring",
                "amount_cents": wo.loc[idx, "amount_cents"].to_numpy(),
                "invoice_date": [d - timedelta(days=terms) for d in dues],
                "due_date": dues,
                "days_past_due": [
                    (w - d).days for w, d in zip(wo.loc[idx, "write_off_date"], dues, strict=True)
                ],
                "aging_bucket": "written_off",
                "settled_date": None,
                "written_off_date": wo.loc[idx, "write_off_date"].to_numpy(),
            }
        )
    )

    def open_at(df: pd.DataFrame) -> pd.Series:
        inv = pd.to_datetime(df["invoice_date"]) <= pd.Timestamp(opening)
        settled = pd.to_datetime(df["settled_date"])
        written = pd.to_datetime(df["written_off_date"])
        return (
            inv
            & (settled.isna() | (settled > pd.Timestamp(opening)))
            & (written.isna() | (written > pd.Timestamp(opening)))
        )

    def settled_flow(
        n: int,
        total: int,
        ages: npt.NDArray[np.int64],
        due_offset: int,
        cps: IntArr,
        rtype: str,
        product: npt.NDArray[np.object_] | str,
        ctype: str,
        lag: tuple[int, int],
    ) -> pd.DataFrame:
        nonlocal next_id
        inv = [opening - timedelta(days=int(a)) for a in ages]
        due = [d + timedelta(days=due_offset) for d in inv]
        settle = [
            min(end, max(d, opening + timedelta(days=1)) + timedelta(days=int(x)))
            for d, x in zip(due, rng.integers(lag[0], lag[1] + 1, n), strict=True)
        ]
        ids_ = np.arange(next_id, next_id + n)
        next_id += n
        return pd.DataFrame(
            {
                "receivable_id": ids_,
                "counterparty_type": ctype,
                "counterparty_id": cps,
                "receivable_type": rtype,
                "product": product,
                "amount_cents": allocate_cents(total, rng.lognormal(0, 1.2, n)),
                "invoice_date": inv,
                "due_date": due,
                "days_past_due": 0,
                "aging_bucket": "settled",
                "settled_date": settle,
                "written_off_date": None,
            }
        )

    vol = pairs.groupby("merchant_id")["volume_cents"].sum()
    trade_pool = m[
        m["size_tier"].isin(["enterprise", "mid_market"]) & (m["merchant_id"] != single_id)
    ]
    w = np.sqrt(vol.reindex(trade_pool["merchant_id"]).to_numpy())

    # -- trade invoices open at opening and settled during H1, built as a steady state:
    # (1) the overdue tail mirrors the closing book (same names and days past due: late payers
    #     persist), paid during H1; (2) the rest are recent invoices with the closing mix.
    all_rows = pd.concat([receivables, *new_rows], ignore_index=True)
    trade_open = all_rows[(all_rows["receivable_type"] == "trade") & open_at(all_rows)]
    total = _eur_cents(ob["trade_receivables_eur"])
    closing_trade = receivables[receivables["receivable_type"] == "trade"]
    scale = total / float(closing_trade["amount_cents"].sum())
    recent_dpd = int(min(int(k) for k in r["trade"]["late_payer_min_rating"]))
    tail = closing_trade[closing_trade["days_past_due"] > recent_dpd]
    k = len(tail)
    tail_amount = np.rint(tail["amount_cents"].to_numpy() * scale).astype(np.int64)
    due = [opening - timedelta(days=int(x)) for x in tail["days_past_due"]]
    lag = rng.integers(h["settlement_lag_days"][0], h["settlement_lag_days"][1] + 1, k)
    ids_ = np.arange(next_id, next_id + k)
    next_id += k
    new_rows.append(
        pd.DataFrame(
            {
                "receivable_id": ids_,
                "counterparty_type": "merchant",
                "counterparty_id": tail["counterparty_id"].to_numpy(),
                "receivable_type": "trade",
                "product": "acquiring",
                "amount_cents": tail_amount,
                "invoice_date": [d - timedelta(days=terms) for d in due],
                "due_date": due,
                "days_past_due": 0,
                "aging_bucket": "settled",
                "settled_date": [opening + timedelta(days=1 + int(x)) for x in lag],
                "written_off_date": None,
            }
        )
    )
    residual = total - int(trade_open["amount_cents"].sum()) - int(tail_amount.sum())
    recent = closing_trade[closing_trade["days_past_due"] <= recent_dpd]
    n = max(1, int(round(len(recent) * scale)))
    rd = rng.choice(recent["days_past_due"].to_numpy(), size=n)
    age = np.where(rd == 0, rng.integers(0, terms + 1, n), rd + terms).astype(np.int64)
    new_rows.append(
        settled_flow(
            n,
            residual,
            age,
            terms,
            _late_payer_counterparties(
                rng, trade_pool, w, rd.astype(np.int64), r["trade"]["late_payer_min_rating"]
            ),
            "trade",
            "acquiring",
            "merchant",
            tuple(h["settlement_lag_days"]),
        )
    )

    # -- receivables from merchants and FIs at opening
    total_open = _eur_cents(ob["receivables_merchants_and_fi_eur"])
    fi_open = int(round(total_open * r["settlement_fi_share"]))
    partners = fi[fi["fi_type"].isin(["scheme", "bnpl", "settlement_partner"])]
    per = 3
    k = len(partners) * per
    ids_ = np.arange(next_id, next_id + k)
    next_id += k
    due = [opening + timedelta(days=int(d)) for d in np.tile(np.arange(1, per + 1), len(partners))]
    new_rows.append(
        pd.DataFrame(
            {
                "receivable_id": ids_,
                "counterparty_type": "financial_institution",
                "counterparty_id": np.repeat(partners["fi_id"].to_numpy(), per),
                "receivable_type": "settlement",
                "product": "acquiring",
                "amount_cents": allocate_cents(fi_open, rng.lognormal(0, 1.0, k)),
                "invoice_date": opening,
                "due_date": due,
                "days_past_due": 0,
                "aging_bucket": "settled",
                "settled_date": due,
                "written_off_date": None,
            }
        )
    )
    all_rows = pd.concat([receivables, *new_rows], ignore_index=True)
    neg_open = all_rows[(all_rows["receivable_type"] == "negative_balance") & open_at(all_rows)]
    residual = total_open - fi_open - int(neg_open["amount_cents"].sum())
    n = int(h["opening_negative_balance_count"])
    mix = r["negative_balance_aging_mix"]
    buckets = rng.choice(AGING_BUCKETS, size=n, p=_probs(mix, AGING_BUCKETS))
    ages = np.array([rng.integers(BUCKET_DPD[b][0], BUCKET_DPD[b][1] + 1) for b in buckets])
    neg_pool = m[m["size_tier"].isin(["mid_market", "smb"])]["merchant_id"].to_numpy()
    product = np.where(rng.random(n) < r["negative_balance_issuing_share"], "issuing", "acquiring")
    new_rows.append(
        settled_flow(
            n,
            residual,
            ages,
            0,
            rng.choice(neg_pool, size=n),
            "negative_balance",
            product.astype(object),
            "merchant",
            tuple(h["negative_balance_resolution_days"]),
        )
    )
    receivables = pd.concat([receivables, *new_rows], ignore_index=True)

    # -- cash balances at both dates
    cb = fi["fi_type"] == "central_bank"
    cbank = fi["fi_type"] == "commercial_bank"
    noise = rng.lognormal(0, h["bank_balance_noise_sigma"], len(fi))
    open_bal = np.zeros(len(fi), dtype=np.int64)
    open_bal[cb.to_numpy()] = allocate_cents(
        _eur_cents(ob["cash_central_banks_eur"]),
        fi.loc[cb, "balance_cents"].to_numpy() * noise[cb.to_numpy()],
    )
    open_bal[cbank.to_numpy()] = allocate_cents(
        _eur_cents(ob["cash_commercial_banks_eur"]),
        fi.loc[cbank, "balance_cents"].to_numpy() * noise[cbank.to_numpy()],
    )
    banks = fi[cb | cbank]
    fi_balances = pd.concat(
        [
            pd.DataFrame(
                {
                    "fi_id": banks["fi_id"],
                    "as_of_date": opening,
                    "balance_cents": open_bal[(cb | cbank).to_numpy()],
                }
            ),
            pd.DataFrame(
                {
                    "fi_id": banks["fi_id"],
                    "as_of_date": end,
                    "balance_cents": banks["balance_cents"],
                }
            ),
        ],
        ignore_index=True,
    )

    # -- Capital offers outstanding at opening (expired during H1)
    c = cfg.generator["capital"]
    n = int(h["opening_offer_count"])
    eligible = m.loc[(m["size_tier"] == "smb") & (m["account_status"] == "active"), "merchant_id"]
    term = int(c["undrawn_offer_term_days"])
    issue = [opening - timedelta(days=int(x)) for x in rng.integers(0, term, n)]
    offers = pd.DataFrame(
        {
            "commitment_type": "undrawn_capital_offer",
            "beneficiary": "Merchant",
            "merchant_id": rng.choice(eligible.to_numpy(), size=n).astype(np.int64),
            "notional_cents": np.rint(rng.uniform(*c["undrawn_offer_eur"], size=n) * CENTS).astype(
                np.int64
            ),
            "ccf": cfg.model_parameters["parameters"]["credit_conversion_factors"]["value"][
                "undrawn_capital_offer"
            ],
            "issue_date": issue,
            "expiry_date": [d + timedelta(days=term) for d in issue],
        }
    )
    return receivables, wo, fi_balances, offers


# ---------------------------------------------------------------- entry point


def generate(cfg: SeedConfig) -> Portfolio:
    streams = [np.random.default_rng(s) for s in np.random.SeedSequence(cfg.seed).spawn(9)]
    start = _date(cfg.targets["period_start"])
    end = _date(cfg.targets["reporting_date"])
    days = pd.date_range(start, end, freq="D")

    merchants = _merchants(streams[0], cfg)
    pairs = _pairs(streams[1], cfg, merchants)
    _calibrate_take_rates(streams[2], cfg, merchants, pairs)
    coverage = _coverage(streams[3], cfg, merchants, pairs, len(days))
    advances, repayments, offers = _capital(streams[4], cfg, merchants, pairs, len(days))
    fi = _fi_counterparties(streams[5], cfg)
    write_offs, single_id = _write_offs(streams[6], cfg, merchants, advances)
    # the failed counterparty is offboarded and on the watchlist after the event
    merchants.loc[merchants["merchant_id"] == single_id, ["account_status", "watchlist_flag"]] = (
        "offboarded",
        True,
    )
    receivables = _receivables(streams[7], cfg, merchants, pairs, fi, excluded=[single_id])
    receivables, write_offs, fi_balances, opening_offers = _history(
        streams[8], cfg, merchants, receivables, write_offs, fi, pairs, single_id
    )
    commitments = pd.concat(
        [_guarantees(streams[7], cfg), offers, opening_offers], ignore_index=True
    )
    commitments.insert(0, "commitment_id", np.arange(1, len(commitments) + 1))

    return Portfolio(
        tables={
            "merchants": merchants.drop(
                columns=[c for c in merchants.columns if str(c).startswith("_")]
            ),
            "coverage": coverage,
            "capital_advances": advances.drop(
                columns=[c for c in advances.columns if str(c).startswith("_")]
            ),
            "capital_repayments": repayments,
            "receivables": receivables,
            "fi_counterparties": fi,
            "commitments": commitments,
            "macro_scenarios": _macro(cfg),
            "model_parameters": _model_parameters(cfg),
            "write_offs": write_offs,
            "fi_balances": fi_balances,
        },
        pairs=pairs,
        days=days,
        seed=cfg.seed,
        daily_sigma=float(cfg.generator["volume"]["daily_noise_sigma"]),
        spike_factor=float(cfg.generator["volume"]["pre_default_spike_factor"]),
    )
