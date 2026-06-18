# -*- coding: utf-8 -*-
"""Local historical quant screening service.

This module is intentionally independent from AlphaSift. It screens a bounded
stock pool against historical daily bars so the result can be used for backtest
work without depending on today's snapshot data.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd


@dataclass(frozen=True)
class LocalQuantStrategy:
    id: str
    name: str
    description: str
    category: str = "local_quant"


STRATEGIES: List[LocalQuantStrategy] = [
    LocalQuantStrategy(
        id="ma_momentum",
        name="MA 趋势动量",
        description="按指定历史日期计算 MA5/MA20、20 日涨幅和成交活跃度，筛选短均线强于长均线的候选。",
    ),
    LocalQuantStrategy(
        id="pullback_rebound",
        name="回调企稳",
        description="寻找历史日期前出现回调、近 5 日重新走强且收盘价站上 MA5 的候选。",
    ),
]


class LocalQuantService:
    def __init__(self, stock_list: Optional[Iterable[str]] = None):
        self.stock_list = [normalize_stock_code(code) for code in stock_list or [] if normalize_stock_code(code)]

    def strategies(self) -> Dict[str, Any]:
        return {
            "enabled": True,
            "strategies": [
                {
                    "id": item.id,
                    "name": item.name,
                    "title": item.name,
                    "description": item.description,
                    "category": item.category,
                    "market_scope": ["cn"],
                    "market": "cn",
                }
                for item in STRATEGIES
            ],
            "strategy_count": len(STRATEGIES),
        }

    def screen(
        self,
        *,
        trade_date: str,
        strategy: str,
        max_results: int,
        stock_pool: Optional[Iterable[str]] = None,
        lookback_days: int = 120,
    ) -> Dict[str, Any]:
        normalized_date = normalize_trade_date(trade_date)
        if not normalized_date:
            raise ValueError("trade_date must be YYYYMMDD or YYYY-MM-DD")

        strategy_ids = {item.id for item in STRATEGIES}
        if strategy not in strategy_ids:
            raise ValueError(f"Unsupported local quant strategy: {strategy}")

        pool = [normalize_stock_code(code) for code in stock_pool or [] if normalize_stock_code(code)]
        if not pool:
            pool = self.stock_list
        if not pool:
            raise ValueError("stock_pool is empty. Configure STOCK_LIST or pass stock_pool.")

        end_dt = datetime.strptime(normalized_date, "%Y%m%d")
        start_date = (end_dt - timedelta(days=max(lookback_days, 40) * 2)).strftime("%Y%m%d")

        candidates: List[Dict[str, Any]] = []
        source_errors: List[str] = []

        for code in pool:
            try:
                bars = fetch_daily_bars(code, start_date, normalized_date)
                candidate = evaluate_candidate(code, bars, strategy, normalized_date)
            except Exception as exc:  # noqa: BLE001 - keep batch screening best-effort.
                source_errors.append(f"{code}: {exc}")
                continue
            if candidate:
                candidates.append(candidate)

        candidates.sort(key=lambda item: float(item.get("score") or 0), reverse=True)
        selected = candidates[:max_results]
        for index, candidate in enumerate(selected, start=1):
            candidate["rank"] = index

        return {
            "enabled": True,
            "candidates": selected,
            "candidate_count": len(selected),
            "strategy": strategy,
            "market": "cn",
            "trade_date": normalized_date,
            "snapshot_count": len(pool),
            "after_filter_count": len(candidates),
            "source_errors": source_errors[:20],
            "warnings": build_warnings(pool, source_errors),
        }


def normalize_trade_date(value: str) -> str:
    text = str(value or "").strip().replace("-", "")
    if len(text) == 8 and text.isdigit():
        return text
    return ""


def normalize_stock_code(value: str) -> str:
    text = str(value or "").strip().upper()
    if not text:
        return ""
    if "." in text:
        return text
    if text.startswith(("6", "9")):
        return f"{text}.SH"
    if text.startswith(("0", "2", "3")):
        return f"{text}.SZ"
    if text.startswith(("4", "8")):
        return f"{text}.BJ"
    return text


def to_akshare_symbol(ts_code: str) -> str:
    return normalize_stock_code(ts_code).split(".", 1)[0]


def fetch_daily_bars(ts_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError("akshare is required for local quant historical screening") from exc

    symbol = to_akshare_symbol(ts_code)
    df = ak.stock_zh_a_hist(symbol=symbol, period="daily", start_date=start_date, end_date=end_date, adjust="qfq")
    if df is None or df.empty:
        return pd.DataFrame()

    rename_map = {
        "日期": "date",
        "开盘": "open",
        "收盘": "close",
        "最高": "high",
        "最低": "low",
        "成交量": "volume",
        "成交额": "amount",
        "涨跌幅": "pct_chg",
        "换手率": "turnover_rate",
    }
    df = df.rename(columns={key: value for key, value in rename_map.items() if key in df.columns}).copy()
    if "date" not in df.columns:
        return pd.DataFrame()
    df["date"] = df["date"].astype(str).str.replace("-", "", regex=False)
    for column in ("open", "close", "high", "low", "volume", "amount", "pct_chg", "turnover_rate"):
        if column in df.columns:
            df[column] = pd.to_numeric(df[column], errors="coerce")
    return df.sort_values("date").reset_index(drop=True)


def evaluate_candidate(ts_code: str, bars: pd.DataFrame, strategy: str, trade_date: str) -> Optional[Dict[str, Any]]:
    if bars.empty:
        return None

    history = bars[bars["date"] <= trade_date].copy()
    if len(history) < 25:
        return None

    history["ma5"] = history["close"].rolling(5).mean()
    history["ma20"] = history["close"].rolling(20).mean()
    latest = history.iloc[-1]
    close = safe_float(latest.get("close"))
    ma5 = safe_float(latest.get("ma5"))
    ma20 = safe_float(latest.get("ma20"))
    pct_chg = safe_float(latest.get("pct_chg"))
    turnover_rate = safe_float(latest.get("turnover_rate"))
    amount = safe_float(latest.get("amount"))

    if not close or not ma5 or not ma20:
        return None

    close_20 = safe_float(history.iloc[-20].get("close")) if len(history) >= 20 else 0.0
    momentum_20 = ((close / close_20) - 1) * 100 if close_20 else 0.0
    ma_gap = ((ma5 / ma20) - 1) * 100 if ma20 else 0.0

    recent_5 = history.tail(5)
    low_20 = safe_float(history.tail(20)["low"].min())
    high_20 = safe_float(history.tail(20)["high"].max())
    rebound_5 = ((close / safe_float(recent_5.iloc[0].get("close"))) - 1) * 100 if len(recent_5) >= 2 else 0.0
    drawdown_20 = ((close / high_20) - 1) * 100 if high_20 else 0.0

    if strategy == "ma_momentum":
        if ma5 <= ma20 or momentum_20 <= 0:
            return None
        score = 50 + min(ma_gap * 4, 20) + min(momentum_20, 20) + min(max(turnover_rate, 0), 10)
        reason = f"{trade_date} MA5 高于 MA20 {ma_gap:.2f}%，20日涨幅 {momentum_20:.2f}%。"
    elif strategy == "pullback_rebound":
        if close <= ma5 or rebound_5 <= 0 or drawdown_20 > -2:
            return None
        low_position = ((close / low_20) - 1) * 100 if low_20 else 0.0
        score = 50 + min(rebound_5 * 4, 20) + min(abs(drawdown_20), 15) + min(max(turnover_rate, 0), 10)
        reason = f"{trade_date} 收盘站上 MA5，5日反弹 {rebound_5:.2f}%，距20日高点 {drawdown_20:.2f}%。"
        ma_gap = low_position
    else:
        return None

    return {
        "rank": 0,
        "code": ts_code,
        "name": ts_code,
        "score": round(float(score), 2),
        "screen_score": round(float(score), 2),
        "reason": reason,
        "risk_level": "medium",
        "price": round(close, 3),
        "change_pct": round(pct_chg, 3),
        "amount": amount,
        "factor_scores": {
            "ma_gap": round(ma_gap, 3),
            "momentum_20": round(momentum_20, 3),
            "rebound_5": round(rebound_5, 3),
            "turnover_rate": round(turnover_rate, 3),
        },
        "raw": {
            "trade_date": trade_date,
            "ma5": round(ma5, 3),
            "ma20": round(ma20, 3),
            "drawdown_20": round(drawdown_20, 3),
        },
    }


def safe_float(value: Any) -> float:
    try:
        if pd.isna(value):
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def build_warnings(pool: List[str], source_errors: List[str]) -> List[str]:
    warnings: List[str] = []
    if len(pool) > 50:
        warnings.append("当前版本逐只拉取历史日线，股票池过大会较慢；建议先用 50 只以内验证策略。")
    if source_errors:
        warnings.append(f"{len(source_errors)} 只股票拉取或计算失败，已跳过。")
    return warnings
