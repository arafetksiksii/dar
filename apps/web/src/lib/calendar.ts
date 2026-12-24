/** A booking on a day, in minutes since midnight on the agency's clock. */
export type Span = { id: string; start: number; end: number };
export type Placed = Span & { lane: number; lanes: number };

/**
 * Side by side lanes for overlapping viewings, the way a calendar app draws them: each viewing
 * takes the first lane free at its start, and every viewing in a run of overlaps shares one width.
 * Spans are half open, like the API's, so back-to-back viewings stay full width.
 */
export function layoutDay(spans: Span[]): Placed[] {
  const sorted = [...spans].sort((a, b) => a.start - b.start || b.end - a.end);
  const placed: Placed[] = [];
  let cluster: Placed[] = [];
  let laneEnds: number[] = [];
  let clusterEnd = -Infinity;
  const close = () => {
    for (const item of cluster) item.lanes = laneEnds.length;
    cluster = [];
    laneEnds = [];
  };
  for (const span of sorted) {
    if (span.start >= clusterEnd) close();
    let lane = laneEnds.findIndex((end) => end <= span.start);
    if (lane === -1) lane = laneEnds.push(span.end) - 1;
    else laneEnds[lane] = span.end;
    const item = { ...span, lane, lanes: 1 };
    cluster.push(item);
    placed.push(item);
    clusterEnd = Math.max(clusterEnd, span.end);
  }
  close();
  return placed;
}

/** The hours a day view shows: the working day, stretched to fit any viewing outside it. */
export function visibleHours(spans: Span[], from = 8 * 60, to = 19 * 60): { start: number; end: number } {
  let start = from;
  let end = to;
  for (const span of spans) {
    start = Math.min(start, Math.floor(span.start / 60) * 60);
    end = Math.max(end, Math.ceil(span.end / 60) * 60);
  }
  return { start, end: Math.min(end, 24 * 60) };
}
