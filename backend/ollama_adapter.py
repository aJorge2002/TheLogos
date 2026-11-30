import httpx
from fastapi import HTTPException

OLLAMA_URL = "http://127.0.0.1:11434"

async def get_tags():
    async with httpx.AsyncClient(base_url=OLLAMA_URL) as client:
        try:
            resp = await client.get("/api/tags")
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict) or "models" not in data:
                raise HTTPException(status_code=502, detail="Invalid upstream response")
            return data
        except httpx.ConnectError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except httpx.ReadTimeout as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except Exception as exc:
            # Covers JSON decoding errors etc.
            raise HTTPException(status_code=502, detail=str(exc))
