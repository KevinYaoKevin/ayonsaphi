export type Link = "fiber" | "cellular" | "offline";

export interface Box {
  box_id: string;
  active_link: Link;
  lat?: number;
  lon?: number;
  operator?: string;
  signal_dbm?: number;
  fiber_latency_ms?: number | null;
  cellular_latency_ms?: number | null;
  outage_started_at?: string | null;
  received_at?: string;
}

export interface Incident {
  cell: string;
  lat: number;
  lon: number;
  status: "open" | "closed";
  box_count: number;
  boxes: string[];
  opened_at: string;
  closed_at?: string | null;
}

export interface Failover {
  box_id: string;
  type: string;
  from_link: string;
  to_link: string;
  switch_duration_s: number;
  received_at: string;
}

export interface Stats {
  boxes_total: number;
  by_link: Record<Link, number>;
  failovers_total: number;
  failover_median_s: number | null;
  open_incidents: number;
}

const BASE = import.meta.env.VITE_API_URL ?? "";

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`);
  if (!res.ok) throw new Error(`${path}: ${res.status}`);
  return res.json() as Promise<T>;
}

export const api = {
  boxes: () => get<Box[]>("/api/boxes"),
  incidents: () => get<Incident[]>("/api/incidents"),
  failovers: () => get<Failover[]>("/api/failovers?limit=20"),
  stats: () => get<Stats>("/api/stats"),
};
