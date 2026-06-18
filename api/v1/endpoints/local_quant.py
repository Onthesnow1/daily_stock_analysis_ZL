# -*- coding: utf-8 -*-
"""Local historical quant screening API routes."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.deps import get_config_dep
from api.v1.errors import api_error
from src.config import Config
from src.services.local_quant_service import LocalQuantService

router = APIRouter()


class LocalQuantScreenRequest(BaseModel):
    trade_date: str = Field(..., min_length=8, max_length=10)
    strategy: str = Field("ma_momentum", min_length=1, max_length=64)
    max_results: int = Field(20, ge=1, le=100)
    stock_pool: Optional[List[str]] = None
    lookback_days: int = Field(120, ge=40, le=500)


def _service(config: Config) -> LocalQuantService:
    refresh = getattr(config, "refresh_stock_list", None)
    if callable(refresh):
        refresh()
    return LocalQuantService(stock_list=getattr(config, "stock_list", []) or [])


@router.get("/strategies")
def local_quant_strategies(config: Config = Depends(get_config_dep)) -> Dict[str, Any]:
    return _service(config).strategies()


@router.post("/screen")
def local_quant_screen(
    request: LocalQuantScreenRequest,
    config: Config = Depends(get_config_dep),
) -> Dict[str, Any]:
    try:
        return _service(config).screen(
            trade_date=request.trade_date,
            strategy=request.strategy,
            max_results=request.max_results,
            stock_pool=request.stock_pool,
            lookback_days=request.lookback_days,
        )
    except ValueError as exc:
        raise api_error(400, "local_quant_invalid_request", str(exc)) from exc
