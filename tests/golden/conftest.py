"""Fixed parameter set for golden tests: independent of seed/model_parameters.yaml,
so recalibrating the seed never moves a golden number."""

from typing import Any

import pytest

from engine.params import ParameterSet

GOLDEN_VALUES: dict[str, Any] = {
    "day_count_basis": 365,
    "scenario_weights": {"base": 0.50, "upside": 0.15, "downside": 0.30, "severe": 0.05},
    "downturn_lgd_scenarios": ["downside", "severe"],
    "pd_grade_table": [
        {"grade": 3, "pd_12m": 0.001, "sp_equivalent": "A-"},
        {"grade": 5, "pd_12m": 0.004, "sp_equivalent": "BBB-"},
        {"grade": 6, "pd_12m": 0.008, "sp_equivalent": "BB+"},
        {"grade": 7, "pd_12m": 0.016, "sp_equivalent": "BB-"},
    ],
    "fi_rating_pd": {"AAA": 0.0001, "AA-": 0.0002, "A": 0.0005, "BBB-": 0.0028, "BB": 0.0070},
    "low_credit_risk_floor_rating": "BBB-",
    "lgd": {
        "trade_receivables": {"base": 0.85, "downturn": 0.92},
        "bank_senior_unsecured": {"base": 0.45, "downturn": 0.60},
        "central_bank": {"base": 0.0, "downturn": 0.0},
        "capital": {"base": 0.70, "downturn": 0.80},
        "issuing_negative_balance": {"base": 0.85, "downturn": 0.92},
        "merchant_unsecured": {"base": 0.90, "downturn": 0.95},
        "settlement_merchant": {"base": 0.90, "downturn": 0.95},
    },
    "pre_default_volume_factor": {"base": 1.3, "upside": 1.2, "downside": 1.4, "severe": 1.6},
    "undelivered_claim_share": {"travel_airlines": 1.0, "default": 0.80},
    "dispute_windows_days": {
        "card_ecom": {"normal": 120, "longest": 540},
        "card_pos": {"normal": 120, "longest": 540},
        "sepa_dd": {"normal": 56, "longest": 395},
        "bank_transfer": {"normal": 0, "longest": 0},
    },
    "default_claim_uplift": {"low": 3.0, "medium": 4.0, "high": 5.0},
    "merchant_liability": {
        "reversible_methods": ["card_ecom", "card_pos", "wallet", "sepa_dd", "ach"],
        "volume_lookback_days": 90,
        "future_settlement_withhold_days": 1,
        "refund_window_days": 30,
        "refund_default_uplift": 1.5,
        "probable_outflow_events": ["insolvent", "fraud_investigation"],
    },
    "deposit_appetite": {
        "scenario": "severe",
        "coverage_by_grade": {
            str(g): c
            for g, c in zip(
                range(1, 11), [0, 0, 0, 0.05, 0.10, 0.25, 0.40, 0.60, 0.80, 1.0], strict=True
            )
        },
    },
    "merchant_limits": {
        "single_name_nead_eur": 500000000,
        "sector_nead_eur": {"travel_airlines": 300000000, "default": 5000000000},
    },
    "early_warning": {
        "recent_days": 30,
        "prior_days": 90,
        "volume_spike_ratio": 1.5,
        "chargeback_trend_ratio": 1.5,
        "fulfilment_lengthening_ratio": 1.2,
        "negative_balance_days": 7,
    },
    "merchant_negative_balance_horizon_days": 180,
    "satellite_betas": {
        "gdp_growth": -0.12,
        "unemployment": 0.15,
        "consumer_spending": -0.05,
        "insolvency_rate": 0.35,
    },
    "sector_index_betas": {"travel_airlines": 0.20, "retail": 0.08},
    "sector_index_map": {"travel_airlines": "airline_index", "retail": "retail_index"},
    "macro_long_run": {
        "emea": {
            "gdp_growth": 1.3,
            "unemployment": 6.2,
            "consumer_spending": 1.2,
            "insolvency_rate": 1.0,
        },
    },
    "satellite_horizon_quarters": 4,
    "staging_thresholds": {
        "pace_deficit_ratio": 0.50,
        "pace_deficit_days": 30,
        "no_repayment_stage2_days": 30,
        "no_repayment_stage3_days": 90,
        "sales_drop_ratio": 0.40,
        "sales_drop_lookback_days": 90,
        "pd_multiple_since_origination": 2.0,
        "pd_absolute_floor": 0.01,
        "issuing_dpd_stage2": 30,
        "issuing_dpd_stage3": 90,
        "sales_recent_days": 30,
        "min_history_days": 30,
        "stage3_credit_events": ["insolvent", "fraud_investigation"],
    },
    "capital_behavioural_betas": {
        "pace_shortfall": 1.5,
        "days_without_payment_per_30": 0.7,
        "sales_decline": 1.0,
    },
    "capital_term_structure": {"period_days": 30, "max_life_days": 540},
    "issuing_negative_balance_horizon_days": 180,
    "credit_impaired_dpd": 90,
    "trade_receivable_horizon_days": 90,
    "write_off_policy": {"max_days_past_due": 365, "closed_account_no_recovery": True},
    "individual_assessment": {
        "top_n": 50,
        "net_exposure_threshold_eur": 5000000,
        "trade_receivable_threshold_eur": 250000,
    },
    "provision_matrix_base_rates": {
        "current": 0.002,
        "1-30": 0.006,
        "31-60": 0.02,
        "61-90": 0.05,
        "91-180": 0.15,
        "181-365": 0.40,
        "365+": 1.0,
    },
    "provision_matrix_segment_multipliers": {"enterprise": 0.8, "mid_market": 1.0, "smb": 1.3},
    "us_gaap": {
        "forecast_period_days": 365,
        "reversion_period_days": 180,
        "zero_loss_fi_types": ["central_bank"],
        "cash_contractual_life_days": 30,
        "unconditionally_cancellable_commitments": ["undrawn_capital_offer"],
        "asc450_probable_events": ["insolvent"],
    },
    "provision_matrix_forward_looking": {
        "base": 1.0,
        "upside": 0.9,
        "downside": 1.25,
        "severe": 1.6,
    },
}


def make_params(**overrides: Any) -> ParameterSet:
    return ParameterSet("golden", {**GOLDEN_VALUES, **overrides})


@pytest.fixture
def params() -> ParameterSet:
    return make_params()
