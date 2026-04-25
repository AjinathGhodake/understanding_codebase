"""POST /index endpoint."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..services import index_repo
from .schemas import IndexRequest, IndexResponse

router = APIRouter(tags=["index"])


@router.post("/index", response_model=IndexResponse)
def index(req: IndexRequest) -> IndexResponse:
    try:
        report = index_repo(repo_path=req.repo_path, reset=req.reset)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return IndexResponse(**report.to_dict())
