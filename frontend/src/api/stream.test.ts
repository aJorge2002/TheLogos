import { afterEach, describe, expect, it, vi } from "vitest";
import { readNdjson } from "./stream";
import { api, ApiError, BACKEND_UNREACHABLE } from "./client";

function streamOf(...chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

async function collect<T>(iterable: AsyncIterable<T>): Promise<T[]> {
  const out: T[] = [];
  for await (const item of iterable) out.push(item);
  return out;
}

describe("readNdjson", () => {
  it("parses lines split across chunks and several lines per chunk", async () => {
    const events = await collect(
      readNdjson(
        streamOf('{"type":"delta","te', 'xt":"Hel"}\n{"type":"delta","text":"lo"}\n', '\n{"type":"done"}'),
      ),
    );
    expect(events).toEqual([
      { type: "delta", text: "Hel" },
      { type: "delta", text: "lo" },
      { type: "done" },
    ]);
  });

  it("handles multi-byte characters split between chunks", async () => {
    const bytes = new TextEncoder().encode('{"type":"delta","text":"λόγος"}\n');
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(bytes.slice(0, 26));
        controller.enqueue(bytes.slice(26));
        controller.close();
      },
    });
    expect(await collect(readNdjson(stream))).toEqual([{ type: "delta", text: "λόγος" }]);
  });
});

describe("api client", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("surfaces structured backend errors", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify({ detail: "Model x not available", status: 400, code: "model_unavailable" }), {
          status: 400,
        }),
      ),
    );
    await expect(api.models()).rejects.toMatchObject({
      message: "Model x not available",
      status: 400,
      code: "model_unavailable",
    });
  });

  it("reports an unreachable backend with status 0", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
    const error = await api.status().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(0);
    expect(error.message).toBe(BACKEND_UNREACHABLE);
  });

  it("streams message events", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(streamOf('{"type":"delta","text":"Hi"}\n{"type":"done","content":"Hi"}\n'))),
    );
    const events = await collect(api.sendMessage(1, { content: "hello" }, new AbortController().signal));
    expect(events.map((e) => e.type)).toEqual(["delta", "done"]);
  });
});
