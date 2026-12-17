from __future__ import annotations

from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, PlainTextResponse

from community.consents import (
    PERSONAL_DATA_CONSENT_DOCUMENT,
    PERSONAL_DATA_CONSENT_DOCUMENT_SHA256,
    PERSONAL_DATA_CONSENT_VERSION,
)


router = APIRouter(tags=["legal"])
DOCUMENT_PATH = f"/legal/consent-personal-data/{PERSONAL_DATA_CONSENT_VERSION}"
DOCUMENT_HEADERS = {
    "Cache-Control": "public, max-age=31536000, immutable",
    "ETag": f'"{PERSONAL_DATA_CONSENT_DOCUMENT_SHA256}"',
    "X-Document-SHA256": PERSONAL_DATA_CONSENT_DOCUMENT_SHA256,
    "X-Content-Type-Options": "nosniff",
}


@router.get(DOCUMENT_PATH, response_class=HTMLResponse, include_in_schema=False)
async def personal_data_consent_document() -> HTMLResponse:
    document = escape(PERSONAL_DATA_CONSENT_DOCUMENT)
    return HTMLResponse(
        content=f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex,follow">
  <title>Согласие на обработку персональных данных · ITAM Community</title>
  <style>
    :root {{ color-scheme: dark; font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; background: #0b0b0e; color: #f7f7f8; }}
    main {{ width: min(100% - 32px, 820px); margin: 0 auto; padding: 48px 0 80px; }}
    .brand {{ color: #9d83ff; font-weight: 800; letter-spacing: .08em; }}
    article {{ margin-top: 24px; padding: clamp(20px, 5vw, 40px); border: 1px solid #2b2932; border-radius: 28px; background: #151419; box-shadow: 0 20px 70px rgba(0,0,0,.25); }}
    pre {{ margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; font: 400 16px/1.65 Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
    footer {{ margin-top: 20px; color: #aaa6b2; font-size: 13px; line-height: 1.5; }}
    code {{ color: #c8baff; }}
  </style>
</head>
<body>
  <main>
    <div class="brand">ITAM COMMUNITY</div>
    <article><pre>{document}</pre></article>
    <footer>Контрольная сумма документа: <code>{PERSONAL_DATA_CONSENT_DOCUMENT_SHA256}</code></footer>
  </main>
</body>
</html>""",
        headers=DOCUMENT_HEADERS,
    )


@router.get(
    f"{DOCUMENT_PATH}.txt",
    response_class=PlainTextResponse,
    include_in_schema=False,
)
async def personal_data_consent_document_text() -> PlainTextResponse:
    return PlainTextResponse(
        PERSONAL_DATA_CONSENT_DOCUMENT,
        media_type="text/plain; charset=utf-8",
        headers=DOCUMENT_HEADERS,
    )
