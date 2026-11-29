"""Deja en revision.json el resultado de la revisión semanal (lo lee la actualización de Arcane Atlas)."""
import datetime
import json
import sys
from pathlib import Path

code = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].strip().lstrip("-").isdigit() else -1
delta = Path("delta.txt")
leyes = [l.strip() for l in delta.read_text(encoding="utf-8").splitlines() if l.strip()] if delta.exists() else []
if code == 2:
    resultado = "no se pudo consultar a la Cámara de Diputados"
elif leyes:
    resultado = f"reformas aplicadas en {len(leyes)} ley(es)"
elif code in (0, 10):
    resultado = "sin reformas nuevas"
else:
    resultado = f"error (código {code})"
hoy = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
p = Path("revision.json")
prev = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
historial = ([{"fecha": prev["fecha"], "resultado": prev["resultado"]}] if prev.get("fecha") else []) + prev.get("historial", [])
p.write_text(json.dumps({"fecha": hoy, "resultado": resultado, "codigo": code, "leyes": leyes, "historial": historial[:25]},
                        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(hoy, resultado)
