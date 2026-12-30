import { useEffect, useState } from "react";
import { Circle, CircleMarker, MapContainer, Popup, TileLayer } from "react-leaflet";
import { api, Box, Failover, Incident, Link, Stats } from "./api";

const COLORS: Record<Link, string> = { fiber: "#1f9d55", cellular: "#e8890c", offline: "#d64545" };
const LABELS: Record<Link, string> = { fiber: "Fibre", cellular: "4G (secours)", offline: "Hors ligne" };
const ABIDJAN: [number, number] = [5.345, -4.02];
const REFRESH_MS = 5000;

function time(iso?: string | null) {
  return iso ? new Date(iso).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" }) : "–";
}

export default function App() {
  const [boxes, setBoxes] = useState<Box[]>([]);
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [failovers, setFailovers] = useState<Failover[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const [b, i, f, s] = await Promise.all([api.boxes(), api.incidents(), api.failovers(), api.stats()]);
        if (!alive) return;
        setBoxes(b); setIncidents(i); setFailovers(f); setStats(s); setError(null);
      } catch (e) {
        if (alive) setError("API injoignable : lancez le backend (cloud/api).");
      }
    };
    load();
    const t = setInterval(load, REFRESH_MS);
    return () => { alive = false; clearInterval(t); };
  }, []);

  return (
    <div className="page">
      <header>
        <h1>AyonsaPhi <span>Supervision opérateur</span></h1>
        {error && <div className="error">{error}</div>}
      </header>

      <section className="cards">
        <Card label="Box suivies" value={stats?.boxes_total ?? "–"} />
        <Card label="Sur fibre" value={stats?.by_link.fiber ?? "–"} color={COLORS.fiber} />
        <Card label="Sur 4G" value={stats?.by_link.cellular ?? "–"} color={COLORS.cellular} />
        <Card label="Hors ligne" value={stats?.by_link.offline ?? "–"} color={COLORS.offline} />
        <Card label="Pannes de zone" value={stats?.open_incidents ?? "–"} color={COLORS.offline} />
        <Card label="Bascule médiane" value={stats?.failover_median_s != null ? `${stats.failover_median_s} s` : "–"} />
      </section>

      <section className="main">
        <div className="map">
          <MapContainer center={ABIDJAN} zoom={12} style={{ height: "100%", width: "100%" }}>
            <TileLayer attribution="&copy; OpenStreetMap" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
            {incidents.map((i) => (
              <Circle key={i.cell} center={[i.lat, i.lon]} radius={700}
                      pathOptions={{ color: COLORS.offline, fillOpacity: 0.15 }}>
                <Popup>Panne de zone : {i.box_count} box sur 4G<br />depuis {time(i.opened_at)}</Popup>
              </Circle>
            ))}
            {boxes.filter((b) => b.lat != null && b.lon != null).map((b) => (
              <CircleMarker key={b.box_id} center={[b.lat!, b.lon!]} radius={6}
                            pathOptions={{ color: COLORS[b.active_link] ?? "#888", fillOpacity: 0.9 }}>
                <Popup>
                  <b>{b.box_id}</b><br />
                  {LABELS[b.active_link]}<br />
                  {b.operator ?? ""} {b.signal_dbm != null ? `· ${b.signal_dbm} dBm` : ""}
                </Popup>
              </CircleMarker>
            ))}
          </MapContainer>
        </div>

        <aside>
          <h2>Pannes de zone ouvertes</h2>
          {incidents.length === 0 ? <p className="muted">Aucune panne de zone.</p> : (
            <ul>{incidents.map((i) => (
              <li key={i.cell}><b>{i.box_count} box</b> touchées · zone {i.cell} · depuis {time(i.opened_at)}</li>
            ))}</ul>
          )}

          <h2>Dernières bascules</h2>
          {failovers.length === 0 ? <p className="muted">Aucune bascule.</p> : (
            <table>
              <thead><tr><th>Heure</th><th>Box</th><th>Vers</th><th>Durée</th></tr></thead>
              <tbody>{failovers.map((f, k) => (
                <tr key={k}>
                  <td>{time(f.received_at)}</td>
                  <td>{f.box_id}</td>
                  <td style={{ color: COLORS[f.to_link as Link] }}>{LABELS[f.to_link as Link] ?? f.to_link}</td>
                  <td>{f.switch_duration_s} s</td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </aside>
      </section>
    </div>
  );
}

function Card({ label, value, color }: { label: string; value: string | number; color?: string }) {
  return (
    <div className="card">
      <div className="value" style={color ? { color } : undefined}>{value}</div>
      <div className="label">{label}</div>
    </div>
  );
}
