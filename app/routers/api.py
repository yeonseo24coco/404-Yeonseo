from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import EntryIn, EntryListOut, EntryOut, SearchHitOut, Status, TagOut
from app.security import require_api_user
from app.services import entries as svc
from app.services.search import SearchParams, Sort, search_entries

router = APIRouter(prefix="/api", dependencies=[Depends(require_api_user)])


def _get_or_404(db: Session, entry_id: int):
    entry = svc.get_entry(db, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "기록을 찾을 수 없습니다")
    return entry


@router.get("/entries", response_model=EntryListOut)
def list_entries(
    q: str = "",
    tag: list[str] = Query(default_factory=list),
    status_: Status | None = Query(None, alias="status"),
    date_from: date | None = None,
    date_to: date | None = None,
    sort: Sort = "relevance",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    params = SearchParams(
        q=q,
        tags=tuple(svc.normalize_tags(tag)),
        status=status_,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    result = search_entries(db, params)
    return EntryListOut(
        total=result.total,
        items=[
            SearchHitOut(entry=svc.to_out(h.entry), title_html=h.title_html, snippet_html=h.snippet_html)
            for h in result.hits
        ],
    )


@router.post("/entries", response_model=EntryOut, status_code=status.HTTP_201_CREATED)
def create_entry(body: EntryIn, db: Session = Depends(get_db)):
    return svc.to_out(svc.create_entry(db, body))


@router.get("/entries/{entry_id}", response_model=EntryOut)
def get_entry(entry_id: int, db: Session = Depends(get_db)):
    return svc.to_out(_get_or_404(db, entry_id))


@router.put("/entries/{entry_id}", response_model=EntryOut)
def update_entry(entry_id: int, body: EntryIn, db: Session = Depends(get_db)):
    entry = _get_or_404(db, entry_id)
    return svc.to_out(svc.update_entry(db, entry, body))


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(entry_id: int, db: Session = Depends(get_db)):
    svc.delete_entry(db, _get_or_404(db, entry_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/tags", response_model=list[TagOut])
def list_tags(db: Session = Depends(get_db)):
    return [TagOut(name=n, count=c) for n, c in svc.list_tags(db)]
