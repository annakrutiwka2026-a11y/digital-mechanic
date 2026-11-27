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
  const [synthetic, setSynthetic] = useState(false);
  const [vehicleId, setVehicleIdState] = useState<string>(readHash().vehicle ?? "");
  const [viewer, setViewer] = useState<ViewerTarget | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.vehicles().then((r) => {
      setVehicles(r.vehicles);
      setSynthetic(r.synthetic);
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
      <header className="mast">
        <div className="mast-in">
          <a className="brand" href="#/mechanic">Цифровой механик</a>
          <nav aria-label="Режим">
            <button type="button" className={mode === "mechanic" ? "on" : ""} onClick={() => go("mechanic")}>Механик</button>
            <button type="button" className={mode === "chief" ? "on" : ""} onClick={() => go("chief")}>Главный механик</button>
          </nav>
        </div>
      </header>
      <main className={mode === "chief" ? "wide" : ""}>
        {error && <p className="flag injection">Сервис недоступен: {error}</p>}
        {vehicles.length > 0 && mode === "mechanic" && (
          <MechanicView vehicles={vehicles} vehicleId={vehicleId} setVehicleId={setVehicleId} openViewer={setViewer} />
        )}
        {mode === "chief" && <FleetView openMechanic={(v) => { setVehicleId(v); setMode("mechanic"); }} />}
      </main>
      <footer className="foot">
        Результаты проверок — заглушка НейроДВС{synthetic ? ", данные синтетические" : ""}. Нормативы — руководства
        ЯМЗ и ЗМЗ, страницы по PDF. Решение о ремонте принимает механик.
      </footer>
      {viewer && <PageViewer target={viewer} onClose={() => setViewer(null)} />}
    </>
  );
}
