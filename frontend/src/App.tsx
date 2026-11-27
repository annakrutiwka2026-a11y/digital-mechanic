import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type { Vehicle, ViewerTarget } from "./types";
import { FleetView } from "./components/FleetView";
import { MechanicView } from "./components/MechanicView";
import { PageViewer } from "./components/PageViewer";

type Mode = "mechanic" | "chief";

function readHash(): { mode: Mode; vehicle?: string } {
  const h = window.location.hash.replace(/^#\/?/, "");
  const [mode, vehicle] = h.split("/");
  return { mode: mode === "chief" ? "chief" : "mechanic", vehicle: vehicle || undefined };
}

export default function App() {
  const [mode, setMode] = useState<Mode>(readHash().mode);
  const [vehicles, setVehicles] = useState<Vehicle[]>([]);
  const [vehicleId, setVehicleIdState] = useState<string>(readHash().vehicle ?? "");
  const [viewer, setViewer] = useState<ViewerTarget | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.vehicles().then((r) => {
      setVehicles(r.vehicles);
      setVehicleIdState((cur) => (cur && r.vehicles.some((v) => v.vehicle_id === cur) ? cur : r.vehicles[0]?.vehicle_id ?? ""));
    }).catch((e) => setError(String(e)));
    const onHash = () => {
      const h = readHash();
      setMode(h.mode);
      if (h.vehicle) setVehicleIdState(h.vehicle);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const setVehicleId = useCallback((v: string) => {
    setVehicleIdState(v);
    window.history.replaceState(null, "", `#/mechanic/${v}`);
  }, []);

  const go = (m: Mode) => {
    setMode(m);
    window.history.replaceState(null, "", m === "chief" ? "#/chief" : `#/mechanic/${vehicleId}`);
  };

  return (
    <>
      <header className="top">
        <div className="top-in">
          <a className="logo" href="#/mechanic" aria-label="Цифровой механик">
            <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7.2" /><path d="M12 2.8v3.4M12 17.8v3.4M2.8 12h3.4M17.8 12h3.4" /><circle cx="12" cy="12" r="2.2" className="hub" /></svg>
            <span>Цифровой механик</span>
          </a>
          <nav className="seg" aria-label="Режим">
            <button type="button" className={mode === "mechanic" ? "on" : ""} onClick={() => go("mechanic")}>Механик</button>
            <button type="button" className={mode === "chief" ? "on" : ""} onClick={() => go("chief")}>Парк</button>
          </nav>
        </div>
      </header>
      <main className={mode === "chief" ? "wide" : ""}>
        {error && <p className="v-flag injection">Сервис недоступен: {error}</p>}
        {vehicles.length > 0 && mode === "mechanic" && (
          <MechanicView vehicles={vehicles} vehicleId={vehicleId} setVehicleId={setVehicleId} openViewer={setViewer} />
        )}
        {mode === "chief" && <FleetView openMechanic={(v) => { setVehicleId(v); setMode("mechanic"); }} />}
      </main>
      {viewer && <PageViewer target={viewer} onClose={() => setViewer(null)} />}
    </>
  );
}
