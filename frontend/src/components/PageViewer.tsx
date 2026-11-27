import { useEffect, useState } from "react";
import { api } from "../api";
import type { ViewerTarget } from "../types";

/** Страница руководства в том виде, как в PDF, с подсветкой чисел, которые агент взял с неё. */
export function PageViewer({ target, onClose }: { target: ViewerTarget; onClose: () => void }) {
  const [page, setPage] = useState(target.page);
  const [info, setInfo] = useState<{ pages: number; boxes: number[][]; text: string } | null>(null);
  const [loaded, setLoaded] = useState(false);
  const terms = page === target.page ? target.terms : [];

  useEffect(() => {
    setLoaded(false);
    setInfo(null);
    api.page(target.doc_id, page, terms).then(setInfo).catch(() => setInfo({ pages: 0, boxes: [], text: "" }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target.doc_id, page]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="viewer" role="dialog" aria-modal="true" aria-label="Страница руководства">
      <div className="viewer-bar">
        <div className="viewer-title">
          <strong>{target.designation}</strong>
          <span>стр. {page}{info?.pages ? ` из ${info.pages}` : ""}</span>
        </div>
        <div className="viewer-nav">
          <button type="button" onClick={() => setPage(Math.max(1, page - 1))} disabled={page <= 1} aria-label="Предыдущая страница">‹</button>
          <button type="button" onClick={() => setPage(page + 1)} disabled={!!info?.pages && page >= info.pages} aria-label="Следующая страница">›</button>
          <button type="button" onClick={onClose}>Закрыть</button>
        </div>
      </div>
      <div className="viewer-body">
        <div className="sheet">
          <img src={`/api/pages/${target.doc_id}/${page}.webp`} alt={`${target.designation}, страница ${page}`}
            onLoad={() => setLoaded(true)} />
          {loaded && info?.boxes.map((b, i) => (
            <span key={i} className="hl" style={{ left: `${b[0] * 100}%`, top: `${b[1] * 100}%`,
              width: `${(b[2] - b[0]) * 100}%`, height: `${(b[3] - b[1]) * 100}%` }} />
          ))}
        </div>
        {terms.length > 0 && (
          <p className="viewer-note">
            {info && info.boxes.length > 0 ? "Подсвечены числа из ответа: " : "Числа из ответа: "}{terms.join(", ")}
          </p>
        )}
        {info?.text && (
          <details className="viewer-text"><summary>Текст страницы</summary><pre>{info.text}</pre></details>
        )}
      </div>
    </div>
  );
}
