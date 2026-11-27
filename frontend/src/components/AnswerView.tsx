import { Fragment, type ReactNode } from "react";
import type { Guard, Source } from "../types";

type Open = (s: Source) => void;

function inline(text: string, sources: Source[], open: Open, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /\*\*(.+?)\*\*|\[(\d{1,2})\]/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1]) out.push(<strong key={`${key}b${i}`}>{m[1]}</strong>);
    else {
      const src = sources.find((s) => s.n === Number(m![2]));
      if (src)
        out.push(
          <button type="button" key={`${key}c${i}`} className="cite" onClick={() => open(src)}
            title={`${src.designation}, стр. ${src.pdf_page}`}>
            {src.n}
          </button>,
        );
    }
    last = m.index + m[0].length;
    i++;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** Ответ агента: разделы, пункты, ссылки [n] открывают страницу руководства с подсвеченными числами. */
export function AnswerView({ text, sources, open }: { text: string; sources: Source[]; open: Open }) {
  const blocks: ReactNode[] = [];
  let list: ReactNode[] = [];
  const flush = (k: string) => {
    if (list.length) {
      blocks.push(<ul key={`ul${k}`}>{list}</ul>);
      list = [];
    }
  };
  text.split("\n").forEach((raw, idx) => {
    const line = raw.trim();
    if (!line) {
      flush(String(idx));
      return;
    }
    const h = line.match(/^#{1,4}\s*(.+)$/) || line.match(/^\*\*([^*]+)\*\*:?$/);
    if (h) {
      flush(String(idx));
      blocks.push(<h4 key={`h${idx}`}>{h[1].replace(/\*\*/g, "").replace(/:$/, "")}</h4>);
      return;
    }
    const li = line.match(/^(?:[-•*]|\d{1,2}[.)])\s+(.*)$/);
    if (li) {
      list.push(<li key={`li${idx}`}>{inline(li[1], sources, open, String(idx))}</li>);
      return;
    }
    flush(String(idx));
    blocks.push(<p key={`p${idx}`}>{inline(line, sources, open, String(idx))}</p>);
  });
  flush("end");
  return <div className="answer">{blocks}</div>;
}

export function SourcesList({ sources, open }: { sources: Source[]; open: Open }) {
  if (!sources.length) return null;
  return (
    <ol className="sources">
      {sources.map((s) => (
        <li key={s.n}>
          <button type="button" className="link" onClick={() => open(s)}>
            {s.designation}, стр. {s.pdf_page}
          </button>
        </li>
      ))}
    </ol>
  );
}

export function GuardLine({ guard }: { guard?: Guard }) {
  if (!guard) return null;
  const { numbers_checked: n, numbers_verified: v, removed } = guard;
  return (
    <div className="guard">
      <span>По документации {guard.engine_model}.</span>{" "}
      {n > 0 ? (
        <span className={v === n ? "ok" : "warn"}>
          Цифры сверены со страницами руководства: {v} из {n}.
        </span>
      ) : (
        <span>Числовых нормативов в ответе нет.</span>
      )}
      {removed.length > 0 && (
        <details>
          <summary>Снято при проверке: {removed.length}</summary>
          {removed.map((r, i) => (
            <p key={i} className="removed">
              {r.text} <em>(нет на страницах руководства: {r.numbers.join(", ")})</em>
            </p>
          ))}
        </details>
      )}
    </div>
  );
}

export function Paragraphs({ lines }: { lines: string[] }) {
  return (
    <>
      {lines.map((l, i) => (
        <Fragment key={i}>
          <p>{l}</p>
        </Fragment>
      ))}
    </>
  );
}
