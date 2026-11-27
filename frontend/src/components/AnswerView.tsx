import type { ReactNode } from "react";
import type { Guard, Source } from "../types";

type Open = (s: Source) => void;

/** Короткая метка документа: «РК», «РЭ»; у руководств ЗМЗ один документ на двигатель — метка не нужна. */
export function docTag(designation: string): string {
  const m = designation.match(/(?:^|\s)(РЭ|РК)\s*$/);
  return m ? m[1] : "";
}

function chip(src: Source, open: Open, key: string) {
  const tag = docTag(src.designation);
  return (
    <button type="button" key={key} className="cite" onClick={() => open(src)}
      title={`${src.designation}, страница ${src.pdf_page}`}>
      {tag && <span className="cite-doc">{tag}</span>}с.&nbsp;{src.pdf_page}
    </button>
  );
}

function inline(text: string, sources: Source[], open: Open, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /\*\*(.+?)\*\*|\[(\d{1,2})\]/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  let prevCite = -1;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1]) out.push(<strong key={`${key}b${i}`}>{m[1]}</strong>);
    else {
      const n = Number(m[2]);
      const src = sources.find((s) => s.n === n);
      if (src && n !== prevCite) out.push(chip(src, open, `${key}c${i}`));
      prevCite = n;
    }
    last = m.index + m[0].length;
    i++;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** Ответ агента: разделы, пункты; метки «с. N» открывают страницу руководства с подсвеченными числами. */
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
    const h = line.match(/^#{1,4}\s*(.+)$/) || line.match(/^\*\*([^*]+)\*\*:?\s*$/);
    if (h) {
      flush(String(idx));
      blocks.push(<h4 key={`h${idx}`}>{h[1].replace(/\*\*/g, "").replace(/:\s*$/, "")}</h4>);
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

/** Раздел «Источник» из рекомендуемого порядка ответа (F4): документы и страницы, на которые опирается ответ. */
export function SourcesLine({ sources, open }: { sources: Source[]; open: Open }) {
  if (!sources.length) return null;
  return (
    <div className="srcline">
      <span className="srcline-h">Источники</span>
      {sources.map((s) => chip(s, open, `src${s.n}`))}
    </div>
  );
}

export function GuardLine({ guard }: { guard?: Guard }) {
  if (!guard || guard.numbers_checked === 0) return null;
  const { numbers_checked: n, numbers_verified: v, removed } = guard;
  return (
    <div className={`guard ${v === n && !removed.length ? "ok" : "warn"}`}>
      <span className="guard-mark" aria-hidden="true" />
      Цифры сверены со страницами: {v} из {n}
      {removed.length > 0 && (
        <details>
          <summary>снято: {removed.length}</summary>
          {removed.map((r, i) => (
            <p key={i} className="removed">{r.text} <em>({r.numbers.join(", ")} нет на странице)</em></p>
          ))}
        </details>
      )}
    </div>
  );
}
