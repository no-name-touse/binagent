import { afterEach, expect, it, vi } from "vitest";
import { watchJobs } from "./watchJobs";

class Stream extends EventTarget {
  static last: Stream;
  close = vi.fn();
  onopen = () => {};
  onerror = () => {};
  constructor(public url: string) {
    super();
    Stream.last = this;
  }
}
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
it("refreshes on terminal SSE and stops on cleanup", () => {
  vi.useFakeTimers();
  vi.stubGlobal("EventSource", Stream);
  const refresh = vi.fn();
  const stop = watchJobs(["abc"], refresh);
  const stream = Stream.last;
  expect(stream.url).toBe("/api/generation/jobs/abc/events");
  stream.onopen();
  vi.advanceTimersByTime(3000);
  expect(refresh).not.toHaveBeenCalled();
  stream.dispatchEvent(new MessageEvent("job", { data: '{"status":"succeeded"}' }));
  expect(refresh).toHaveBeenCalledTimes(1);
  expect(stream.close).toHaveBeenCalled();
  stop();
  expect(vi.getTimerCount()).toBe(0);
});
it("falls back to polling after a connection failure", () => {
  vi.useFakeTimers();
  vi.stubGlobal("EventSource", Stream);
  const refresh = vi.fn();
  const stop = watchJobs(["abc"], refresh);
  Stream.last.onopen();
  Stream.last.onerror();
  vi.advanceTimersByTime(2500);
  expect(refresh).toHaveBeenCalledTimes(2);
  stop();
});