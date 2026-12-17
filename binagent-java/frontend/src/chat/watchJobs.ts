export function watchJobs(ids: string[], refresh: () => void) {
  const streams: EventSource[] = [];
  let timer = window.setInterval(refresh, 2500);
  let fallback = false;
  function poll() {
    if (fallback) return;
    fallback = true;
    streams.forEach((stream) => stream.close());
    window.clearInterval(timer);
    timer = window.setInterval(refresh, 2500);
    refresh();
  }
  // Leave HTTP/1.1 connections free for history, images and new messages.
  const unique = [...new Set(ids)];
  if (typeof EventSource !== "undefined" && unique.length <= 3) {
    const connected = new Set<string>();
    for (const id of unique) {
      const stream = new EventSource(
        `/api/generation/jobs/${encodeURIComponent(id)}/events`,
      );
      streams.push(stream);
      stream.onerror = poll;
      stream.onopen = () => {
        connected.add(id);
        if (!fallback && connected.size === unique.length) {
          window.clearInterval(timer);
          // Worker events only report terminal states. Refresh queue positions too.
          timer = window.setInterval(refresh, 15000);
        }
      };
      stream.addEventListener("job", (event) => {
        try {
          const { status } = JSON.parse(event.data);
          if (status === "succeeded" || status === "failed") {
            stream.close();
            refresh();
          }
        } catch {
          poll();
        }
      });
    }
  }
  return () => {
    window.clearInterval(timer);
    streams.forEach((stream) => stream.close());
  };
}