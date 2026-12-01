from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse


router = APIRouter(prefix="/news", tags=["News"])
NEWS_API_URL = "https://api.spaceflightnewsapi.net/v4/articles/"


@router.get("/feed")
async def latest_news():
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.get(
                NEWS_API_URL,
                params={"limit": 48, "ordering": "-published_at"},
                headers={"Accept": "application/json", "Cache-Control": "no-cache"},
            )
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="Space news is temporarily unavailable") from exc

    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list):
        raise HTTPException(status_code=502, detail="Space news returned an invalid response")

    articles = [
        item for item in results
        if isinstance(item, dict)
        and item.get("id") is not None
        and item.get("title")
        and item.get("url")
        and item.get("published_at")
    ]
    articles.sort(key=lambda item: item["published_at"], reverse=True)

    return JSONResponse(
        {"items": articles, "fetched_at": datetime.now(timezone.utc).isoformat()},
        headers={"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"},
    )
