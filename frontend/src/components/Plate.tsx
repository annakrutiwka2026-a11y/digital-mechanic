const LAT2CYR: Record<string, string> = {
  A: "А", B: "В", E: "Е", K: "К", M: "М", H: "Н", O: "О", P: "Р", C: "С", T: "Т", Y: "У", X: "Х",
};

export function splitPlate(id: string): { main: string; region: string } | null {
  const m = id.toUpperCase().match(/^([A-Z])(\d{3})([A-Z]{2})(\d{2,3})$/);
  if (!m) return null;
  const cyr = (s: string) => s.split("").map((c) => LAT2CYR[c] ?? c).join("");
  return { main: `${cyr(m[1])} ${m[2]} ${cyr(m[3])}`, region: m[4] };
}

/** Госномер в виде таблички: механик узнаёт машину по номеру, а не по строке в списке. */
export function Plate({ id, size = "m" }: { id: string; size?: "s" | "m" | "l" }) {
  const p = splitPlate(id);
  if (!p) return <span className={`plate-raw ${size}`}>{id}</span>;
  return (
    <span className={`plate ${size}`} aria-label={`Госномер ${id}`}>
      <span className="plate-main">{p.main}</span>
      <span className="plate-reg">
        <span className="plate-reg-n">{p.region}</span>
        <span className="plate-rus">RUS<i className="flag" /></span>
      </span>
    </span>
  );
}
