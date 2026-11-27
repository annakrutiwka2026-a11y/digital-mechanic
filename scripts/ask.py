"""Проверка агента из консоли: python -m scripts.ask <госномер> <проверка> "вопрос" """
import json
import sys

import httpx

BASE = "http://127.0.0.1:8000"


def ask(vehicle_id, session_id, message, history=None, sources=None, mode="mechanic", base=BASE, quiet=False):
    events = []
    with httpx.stream("POST", f"{base}/api/chat", json={"vehicle_id": vehicle_id, "session_id": session_id,
                      "message": message, "history": history or [], "mode": mode, "sources": sources or []},
                      timeout=120) as r:
        for line in r.iter_lines():
            if line.startswith("data: "):
                ev = json.loads(line[6:])
                events.append(ev)
                if quiet:
                    continue
                t = ev["type"]
                if t == "tool":
                    print("ИНСТРУМЕНТ", ev["name"], json.dumps(ev["args"], ensure_ascii=False))
                elif t == "verdict":
                    v = ev["verdict"]
                    print("ВЕРДИКТ", v["headline"], "|", v["summary"], "|", v.get("risk"), "|", v["release"], "|", v.get("reliability"), "| флаги:", [f["kind"] for f in v.get("flags", [])])
                elif t == "search":
                    print("ПОИСК", ev["query"], [(p["document"][:20], p["pdf_page"]) for p in ev["pages"]])
                elif t == "answer":
                    print("ОТВЕТ:\n" + ev["text"])
                    for s in ev["sources"]:
                        print(f"  [{s['n']}] {s['designation'][:40]} стр. {s['pdf_page']} числа {s['terms']}")
                    print("  ПРОВЕРКА ЦИФР", {k: ev["guard"][k] for k in ("numbers_checked", "numbers_verified", "removed", "corrected")})
                elif t == "usage":
                    print("РАСХОД", ev["usage"], ev["seconds"], "с")
                elif t not in ("done",):
                    print(t.upper(), json.dumps(ev, ensure_ascii=False)[:400])
    return events


if __name__ == "__main__":
    ask(sys.argv[1], sys.argv[2], sys.argv[3])
