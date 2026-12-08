import assert from "node:assert/strict";
import { test } from "node:test";

import { readEvents } from "../src/api.ts";

test("SSE parser keeps frames and multi-line data across binary boundaries", async () => {
  const fragments = ["event: pro", "gress\r\nda", "ta: first\r\ndata: second\r\n\r", "\nevent: final\n", "data: {\u0022result\u0022:1}\n\n"];
  const stream = new ReadableStream({
    start(controller) {
      const encoder = new TextEncoder();
      for (const fragment of fragments) controller.enqueue(encoder.encode(fragment));
      controller.close();
    },
  });
  const received = [];
  for await (const event of readEvents(stream)) received.push(event);
  assert.deepEqual(received, [
    { event: "progress", data: "first\nsecond" },
    { event: "final", data: '{"result":1}' },
  ]);
});

test("incomplete SSE frame produces no validated event", async () => {
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('event: final\ndata: {"incomplete":'));
      controller.close();
    },
  });
  const events = [];
  for await (const event of readEvents(stream)) events.push(event);
  assert.deepEqual(events, []);
});
