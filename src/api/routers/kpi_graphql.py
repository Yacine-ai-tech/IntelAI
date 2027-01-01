"""Read-only GraphQL over the KPI table, at /api/v1/graphql.

Same sign-in, role scoping and visitor scoping as the REST KPI routes. There are no mutations.
"""
import asyncio
from typing import List, Optional

import strawberry
from fastapi import Depends
from strawberry.extensions import MaxAliasesLimiter, QueryDepthLimiter
from strawberry.fastapi import GraphQLRouter

from src.core.jwt_auth import TokenData, get_current_user, get_user_data_categories

MAX_ROWS = 500


@strawberry.type
class Kpi:
    period: str
    category: Optional[str]
    metric: str
    value: Optional[float]
    segment: Optional[str]
    unit: Optional[str]


async def _allowed_categories(user: TokenData) -> List[str]:
    from src.services.pg_store import get_available_categories

    every = await asyncio.to_thread(get_available_categories)
    allowed = get_user_data_categories(user.role, every)
    return every if "*" in allowed else [c for c in every
                                         if c.lower() in {a.lower() for a in allowed}]


@strawberry.type
class Query:
    @strawberry.field(description="KPI categories the signed-in role may read.")
    async def categories(self, info: strawberry.Info) -> List[str]:
        return await _allowed_categories(info.context["user"])

    @strawberry.field(description=f"KPI values, newest kept first when capped at {MAX_ROWS}.")
    async def kpis(
        self,
        info: strawberry.Info,
        category: Optional[str] = None,
        metric: Optional[str] = None,
        start_period: Optional[str] = None,
        end_period: Optional[str] = None,
        limit: int = 100,
    ) -> List[Kpi]:
        from src.services.pg_store import get_kpi_metrics

        allowed = await _allowed_categories(info.context["user"])
        wanted = [c for c in allowed if category is None or c.lower() == category.lower()]
        if not wanted:
            # An empty list would mean "no filter" to the store, so stop here.
            return []
        frame = await asyncio.to_thread(
            get_kpi_metrics, categories=wanted, metrics=[metric] if metric else None,
            start_period=start_period, end_period=end_period,
            limit=max(1, min(limit, MAX_ROWS)))
        rows = frame.astype(object).where(frame.notna(), None).to_dict(orient="records")
        return [Kpi(**{field: row.get(field) for field in Kpi.__annotations__}) for row in rows]


async def _context(user: TokenData = Depends(get_current_user)) -> dict:
    return {"user": user}


schema = strawberry.Schema(
    query=Query,
    extensions=[lambda: QueryDepthLimiter(max_depth=5),
                lambda: MaxAliasesLimiter(max_alias_count=5)],
)
router = GraphQLRouter(schema, context_getter=_context, graphql_ide=None,
                       allow_queries_via_get=False)
