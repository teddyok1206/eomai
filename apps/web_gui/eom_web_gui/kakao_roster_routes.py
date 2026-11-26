"""Studio session and CSRF transport for private Kakao student management."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Response

from eom_web_gui.contracts import StudioIdempotencyKey
from eom_web_gui.gateways import ApplicationGateway
from eom_web_gui.kakao_roster_contracts import RosterMutation, RosterQuery
from eom_web_gui.sessions import WebSession


def install_kakao_roster_routes(
    app: FastAPI,
    gateway: ApplicationGateway,
    require_csrf: Callable[..., WebSession],
) -> None:
    @app.post("/studio/api/v1/kakao-archive/roster/query")
    async def roster_query(
        response: Response,
        body: RosterQuery,
        session: Annotated[WebSession, Depends(require_csrf)],
    ) -> dict[str, object]:
        result = await gateway.kakao_roster(session, body)
        response.headers["Cache-Control"] = "no-store"
        return result.model_dump(mode="json")

    @app.post("/studio/api/v1/kakao-archive/roster/commands")
    async def roster_command(
        response: Response,
        body: RosterMutation,
        session: Annotated[WebSession, Depends(require_csrf)],
        idempotency_key: Annotated[StudioIdempotencyKey, Header(alias="Idempotency-Key")],
    ) -> dict[str, object]:
        result = await gateway.kakao_roster(session, body, idempotency_key=idempotency_key)
        response.headers["Cache-Control"] = "no-store"
        return result.model_dump(mode="json")
