
import json
import httpx

from typing import List
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from backend.ollama_adapter import get_tags

app = FastAPI()

OLLAMA_URL = "http://127.0.0.1:11434"


class HealthResponse(BaseModel):
    status: str


class Message(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: List[Message]
    model: str = "logos-reasoning:latest"


class ModelInfo(BaseModel):
    name: str
    details: dict


class ModelsResponse(BaseModel):
    status: str
    models: List[ModelInfo]


@app.get("/api/health", response_model=HealthResponse)
async def health():
    await get_tags()
    return HealthResponse(status="ok")


@app.get("/api/models", response_model=ModelsResponse)
async def get_models():
    data = await get_tags()
    models = [
        ModelInfo(name=m["name"], details=m)
        for m in data.get("models", [])
    ]
    return ModelsResponse(status="ok", models=models)


@app.post("/api/chat")
async def chat(request: ChatRequest):
    model = request.model
    messages = request.messages

    tags = await get_tags()
    available = {
        m["name"] for m in tags.get("models", [])
    }

    if model not in available:
        raise HTTPException(
            status_code=400,
            detail=f"Model {model} not available"
        )

    async def chat_generator():
        try:
            async with httpx.AsyncClient(
                base_url=OLLAMA_URL,
                timeout=httpx.Timeout(120.0, connect=5.0)
            ) as client:
                async with client.stream(
                    "POST",
                    "/api/chat",
                    json={
                        "model": model,
                        "messages": [
                            m.model_dump() for m in messages
                        ],
                        "stream": True
                    }
                ) as resp:
                    resp.raise_for_status()

                    async for line in resp.aiter_lines():
                        if line:
                            yield line + "\n"

        except httpx.HTTPError:
            yield json.dumps({
                "error": "Ollama streaming connection failed",
                "done": True
            }) + "\n"

    return StreamingResponse(
        chat_generator(),
        media_type="application/x-ndjson"
    )
