"""Analytics by business domain: HR, logistics, IT, operations, growth and ESG."""
import asyncio
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends

from src.core.jwt_auth import TokenData, require_page

router = APIRouter()


def _domain_df_call(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    category: Optional[str] = None,
):
    from src.services.pg_store import get_kpi_metrics
    kw: Dict[str, Any] = {}
    if category:
        kw["categories"] = [category]
    if period:
        kw["end_period"] = period
    elif end_period:
        kw["end_period"] = end_period
    if start_period:
        kw["start_period"] = start_period
    return get_kpi_metrics(**kw)


@router.get("/api/v1/hr/summary")
async def get_hr_summary(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("hr")),
):
    from src.services.hr import HRService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="People")
    return HRService().get_workforce_summary(df)


@router.get("/api/v1/hr/departments")
async def get_hr_departments(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("hr")),
):
    from src.services.hr import HRService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="People")
    return {"departments": HRService().get_department_analytics(df)}


@router.get("/api/v1/hr/recruitment")
async def get_hr_recruitment(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("hr")),
):
    from src.services.hr import HRService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="People")
    return HRService().get_recruitment_pipeline(df)


@router.get("/api/v1/hr/training")
async def get_hr_training(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("hr")),
):
    from src.services.hr import HRService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="People")
    return HRService().get_training_overview(df)


@router.get("/api/v1/hr/health")
async def get_hr_health(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("hr")),
):
    from src.services.hr import HRService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="People")
    return HRService().compute_hr_health_score(df)


@router.get("/api/v1/logistics/summary")
async def get_logistics_summary(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("logistics")),
):
    from src.services.logistics import LogisticsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="Logistics")
    return LogisticsService().get_supply_chain_summary(df)


@router.get("/api/v1/logistics/inventory")
async def get_logistics_inventory(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("logistics")),
):
    from src.services.logistics import LogisticsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="Logistics")
    return LogisticsService().get_inventory_status(df)


@router.get("/api/v1/logistics/shipping")
async def get_logistics_shipping(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("logistics")),
):
    from src.services.logistics import LogisticsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="Logistics")
    return LogisticsService().get_shipping_analytics(df)


@router.get("/api/v1/logistics/suppliers")
async def get_logistics_suppliers(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("logistics")),
):
    from src.services.logistics import LogisticsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="Logistics")
    return {"suppliers": LogisticsService().get_supplier_metrics(df)}


@router.get("/api/v1/logistics/health")
async def get_logistics_health(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("logistics")),
):
    from src.services.logistics import LogisticsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="Logistics")
    return LogisticsService().compute_logistics_health(df)


@router.get("/api/v1/it/overview")
async def get_it_overview(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("it")),
):
    from src.services.it_ops import ITOpsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="IT")
    return ITOpsService().get_it_overview(df)


@router.get("/api/v1/it/tickets")
async def get_it_tickets(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("it")),
):
    from src.services.it_ops import ITOpsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="IT")
    return ITOpsService().get_ticket_analytics(df)


@router.get("/api/v1/it/security")
async def get_it_security(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("it")),
):
    from src.services.it_ops import ITOpsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="IT")
    return ITOpsService().get_security_dashboard(df)


@router.get("/api/v1/it/infrastructure")
async def get_it_infrastructure(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("it")),
):
    from src.services.it_ops import ITOpsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="IT")
    return ITOpsService().get_infrastructure_metrics(df)


@router.get("/api/v1/it/devops")
async def get_it_devops(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("it")),
):
    from src.services.it_ops import ITOpsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="IT")
    return ITOpsService().get_devops_metrics(df)


@router.get("/api/v1/it/health")
async def get_it_health(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("it")),
):
    from src.services.it_ops import ITOpsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="IT")
    return ITOpsService().compute_it_health(df)


@router.get("/api/v1/operations/summary")
async def get_ops_summary(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("operations")),
):
    from src.services.operations import OperationsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="Operations")
    return OperationsService().get_operations_summary(df)


@router.get("/api/v1/operations/quality")
async def get_ops_quality(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("operations")),
):
    from src.services.operations import OperationsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="Operations")
    return OperationsService().get_quality_metrics(df)


@router.get("/api/v1/operations/production")
async def get_ops_production(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("operations")),
):
    from src.services.operations import OperationsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="Operations")
    return OperationsService().get_production_metrics(df)


@router.get("/api/v1/operations/safety")
async def get_ops_safety(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("operations")),
):
    from src.services.operations import OperationsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="Operations")
    return OperationsService().get_safety_metrics(df)


@router.get("/api/v1/operations/health")
async def get_ops_health(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("operations")),
):
    from src.services.operations import OperationsService
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="Operations")
    return OperationsService().compute_ops_health(df)


@router.get("/api/v1/growth/summary")
async def get_growth_summary(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("analytics")),
):
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="Growth")
    if df.empty:
        return {"mrr": 0, "arr": 0, "cac": 0, "ltv": 0, "churn_rate": 0, "trends": [], "mrr_trend": 0, "cac_trend": 0, "churn_trend": 0}

    # Sort and grab latest
    df = df.sort_values(by="period")
    latest = df.drop_duplicates(subset=["metric"], keep="last")

    def _val(metric_name):
        row = latest[latest["metric"] == metric_name]
        return float(row["value"].iloc[0]) if not row.empty else 0

    def _trend(metric_name):
        m_df = df[df["metric"] == metric_name]
        if len(m_df) < 2: return 0
        v1 = m_df.iloc[-2]["value"]
        v2 = m_df.iloc[-1]["value"]
        return ((v2 - v1) / v1 * 100) if v1 else 0

    mrr_series = df[df["metric"] == "MRR"][["period", "value"]].tail(12).to_dict("records")

    return {
        "mrr": _val("MRR"),
        "arr": _val("ARR"),
        "cac": _val("CAC"),
        "ltv": _val("LTV"),
        "churn_rate": _val("Churn Rate"),
        "trends": mrr_series,
        "mrr_trend": _trend("MRR"),
        "cac_trend": _trend("CAC"),
        "churn_trend": _trend("Churn Rate")
    }


@router.get("/api/v1/esg/summary")
async def get_esg_summary(
    period: Optional[str] = None,
    start_period: Optional[str] = None,
    end_period: Optional[str] = None,
    user: TokenData = Depends(require_page("esg")),
):
    df = await asyncio.to_thread(_domain_df_call, period=period, start_period=start_period, end_period=end_period, category="ESG")
    if df.empty:
        return {"score": 0, "environment": {}, "social": {}, "governance": {}, "trends": []}

    latest = df.sort_values("period").groupby("metric").tail(1)

    def _val(keywords):
        mask = latest["metric"].str.lower().apply(lambda m: any(k in m for k in keywords))
        matched = latest[mask]
        return float(matched.iloc[0]["value"]) if not matched.empty else 0

    # Build trends
    trends = []
    for period_val in sorted(df["period"].unique()):
        p_df = df[df["period"] == period_val]
        score_rows = p_df[p_df["metric"].str.lower().str.contains("esg score")]
        carbon_rows = p_df[p_df["metric"].str.lower().str.contains("carbon")]
        trends.append({
            "period": period_val,
            "score": float(score_rows.iloc[0]["value"]) if not score_rows.empty else 0,
            "carbon": float(carbon_rows.iloc[0]["value"]) if not carbon_rows.empty else 0,
        })

    return {
        "score": _val(["esg score"]),
        "environment": {
            "carbon_emissions": _val(["carbon emissions"]),
            "renewable_energy_pct": _val(["renewables", "renewable"]),
            "water_usage": _val(["water usage", "water consumption"]),
            "waste_diverted": _val(["waste diverted", "waste recycled"]),
        },
        "social": {
            "community_investment": _val(["community investment"]),
            "diversity_index": _val(["diversity index", "diversity score"]),
            "gender_pay_gap": _val(["gender pay gap"]),
        },
        "governance": {
            "board_diversity": _val(["board diversity"]),
            "ethics_training": _val(["ethics training"]),
            "supplier_compliance": _val(["supplier esg", "supplier compliance"]),
            "data_privacy_incidents": int(_val(["data privacy"])),
        },
        "trends": trends,
    }
