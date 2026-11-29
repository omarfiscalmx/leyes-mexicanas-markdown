"""Rendering of law notes for Arcane Atlas, shared with the vault build.

Generated from the build scripts of Arcane Atlas so an update writes exactly what the build wrote. Do not edit by hand:
change the build and regenerate. It reads the corpus of this repository (canonical/, archive/, estado.json, catalogo.json).
"""
import datetime
import hashlib
import json
import re
from pathlib import Path

R = Path(__file__).resolve().parent.parent


def set_corpus(path):
    global R, _CAT
    R = Path(path)
    _CAT = None


def _scalar(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (datetime.date, datetime.datetime)):
        return v.isoformat()[:10]
    s = str(v)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    return json.dumps(s, ensure_ascii=False)



def dump_fm(fm):
    out = ["---"]
    for k, v in fm.items():
        if isinstance(v, list):
            if not v:
                out.append(f"{k}: []")
            else:
                out.append(f"{k}:")
                out += [f"  - {_scalar(x)}" for x in v]
        elif v is None or v == "":
            out.append(f"{k}:")
        else:
            out.append(f"{k}: {_scalar(v)}")
    out.append("---")
    return "\n".join(out) + "\n"



def note_name(acr, ident):
    m = re.match(r"(\d+)(.*)", ident)
    return f"{acr} {int(m.group(1)):03d}{m.group(2)}"



MONTHS = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']



def fecha_larga(iso):
    y, m, d = iso.split("-")
    return f"{int(d)} de {MONTHS[int(m) - 1]} de {y}"



RAW_SECTIONS = '## Comentario frase por frase\n> [!quote] Frase\n>\n\n**Comentario.**\n\n## Aplicación\n### Personas morales\n### Personas físicas\n## Cumplimiento\n## Defensa y litigio\n## Estrategia, planeación y prevención\n## Fiscal internacional\n## Correlaciones\n- Otros artículos:\n- Reglamento:\n- RMF:\n## Jurisprudencia y criterios\n## Para abogados y para contadores\n'

BLOCK_FIX = {('LISR', '93'): ('La exención aplicable a los ingresos obtenidos por concepto de prestaciones de previsión social', 'limit')}



def table_md(p, src):
    """A table from the repository: a Markdown table with a reminder to check it against the official PDF."""
    def esc(x):
        return re.sub(r"\s+", " ", "" if x is None else str(x)).replace("|", "\\|").strip()
    headers = [esc(h) for h in (p.get("headers") or [])]
    rows = [[esc(c) for c in r] for r in (p.get("rows") or [])]
    width = max([len(headers)] + [len(r) for r in rows] + [1])
    page = p.get("page") or p.get("source_page")
    where = f"[PDF oficial, página {page}]({src}#page={page})" if page and src.startswith("http") else f"[PDF oficial]({src})" if src.startswith("http") else f"[[{src}]]"
    if p.get("source_method") == "ocr":
        out = ["> [!warning] Tabla leída con OCR", f"> Puede traer errores en las cifras: cotéjala con el {where} antes de usarla.", ""]
    else:
        out = ["> [!note] Tabla", f"> Extraída del {where}; cotéjala antes de usar sus cifras.", ""]
    head = headers + [""] * (width - len(headers)) if headers else [""] * width
    out += ["| " + " | ".join(head) + " |", "|" + " --- |" * width]
    out += ["| " + " | ".join(r + [""] * (width - len(r))) + " |" for r in rows]
    return out + [""]



def render_paras(acr, art, pdfname):
    lines, used = [], set()
    cur_roman = cur_letter = cur_ap = None

    def unique(b):
        base, n = b, 2
        while b in used:
            b = f"{base}-{n}"
            n += 1
        used.add(b)
        return b

    fix = BLOCK_FIX.get((acr, art["id"]))
    if art.get("epigraph"):
        epi = " ".join(art["epigraph"].split())
        lines += [f"*{epi}*", ""]
    for p in art["paras"]:
        k = p["kind"]
        if k == "table":
            lines += table_md(p, pdfname)
            continue
        if k == "image":
            lines += ["> [!note] Tabla o imagen",
                      f"> En el PDF oficial esta parte es una imagen: [[{pdfname}#page={p['page']}|ver la página {p['page']}]].", ""]
            continue
        text = p["text"].strip()
        bid = None
        if k == "head":
            sep = "" if text.startswith((".", ",", "-")) or not text else " "
            body = f"**{p['bold']}**{sep}{text}"
        else:
            lab = p.get("label", "")
            if k == "roman":
                cur_roman, cur_letter = lab.rstrip(".").lower(), None
                bid = (f"{cur_ap}-" if cur_ap else "") + cur_roman
            elif k == "letter":
                cur_letter = lab.rstrip(")").lower()
                bid = (f"{cur_roman}-" if cur_roman else "") + cur_letter
            elif k == "upper":
                cur_ap, cur_roman = lab.rstrip(".").lower(), None
                bid = f"ap-{cur_ap}"
            body = f"**{lab}** {text}".rstrip() if lab else text
        if fix and text.startswith(fix[0]):
            bid = fix[1]
        if body.startswith(("#", ">", "|", "+ ", "- ", "* ")):
            body = "\\" + body
        if bid:
            bid = unique(re.sub(r"[^a-z0-9-]", "", bid))
            body += f" ^{bid}"
        lines += [body, ""]
        for n in p["notes"]:
            lines += [f"*{n.strip()}*", ""]
    return lines



MARK_START = '%% inicio del texto oficial: las actualizaciones reescriben lo que está entre estas marcas %%'

MARK_END = '%% fin del texto oficial %%'



def nav_line(names, i):
    nav = []
    if i > 0:
        nav.append(f"Anterior: [[{names[i - 1]}]]")
    if i + 1 < len(names):
        nav.append(f"Siguiente: [[{names[i + 1]}]]")
    return " · ".join(nav) + "\n" if nav else ""



def tail_sections(law, name, derogated, comments, related_extra):
    lines = []
    if not derogated:
        own = comments.get(name, [])
        if own:
            lines += ["## Tus comentarios y estudios"] + [f"- [[{c}]]" for c in own] + [""]
        lines += [RAW_SECTIONS]
    lines += ["## Relacionadas", f"- [[{law}]]"] + [f"- [[{r}]]" for r in related_extra.get(name, [])] + [""]
    return lines



def structure_md(law, inf):
    """Titles, chapters and sections with links to every article note."""
    out, cur, row = [], {"title": None, "chapter": None, "section": None}, []
    arts = inf["parsed"]["articles"]

    def flush():
        if row:
            out.append(" · ".join(row))
            out.append("")
            row.clear()
    for a, name in zip(arts, inf["names"]):
        for level, hdr in (("title", "###"), ("chapter", "####"), ("section", "#####")):
            val = a[level]
            if val and val != cur[level]:
                flush()
                out.append(f"{hdr} {val}")
                cur[level] = val
                if level == "title":
                    cur["chapter"] = cur["section"] = None
                elif level == "chapter":
                    cur["section"] = None
        row.append(f"[[{name}]]" + (" (derogado)" if a["derogated"] else ""))
    flush()
    return out



UPSTREAM = 'JoshuaPozos/leyes-mexicanas-markdown'

ART_RX = re.compile('^(?:ART[ÍI]CULO|Art[íi]culo)\\s+(\\d+\\s*o?\\s*\\.?(?:\\s*-\\s*(?:LL|[A-ZÑ])(?![a-záéíóúñ]))?(?:\\s*-?\\s*(?:Bis|BIS|Ter|TER|Qu[áa]ter|QU[ÁA]TER|Quintus|QUINTUS|Quinquies|QUINQUIES|Sexies|Septies|Octies))?)\\s*\\.?\\s*(?:-|–|\\.)?\\s*(.*)$', 16)

LEAD_RX = re.compile('^\\s*\\.?\\s*-((?:LL|[A-ZÑ]))(?=\\s*(?:\\.|-|BIS\\b|Bis\\b|TER\\b|Ter\\b|QU[ÁA]TER\\b|Qu[áa]ter\\b|QUINTUS\\b|Quintus\\b|QUINQUIES\\b|Quinquies\\b))\\s*((?:BIS|Bis|TER|Ter|QU[ÁA]TER|Qu[áa]ter|QUINTUS|Quintus|QUINQUIES|Quinquies)\\b)?\\s*\\.?\\s*-?\\s*', 0)

LEAD_SUF_RX = re.compile('^\\s*\\.?\\s*-?\\s*(bis|ter|qu[áa]ter|quintus|quinquies|sexies|septies|octies)\\b(?:\\s*(\\d{1,2})\\b)?\\s*\\.?\\s*-?\\s*', 2)

SUF_CANON = {'bis': 'Bis', 'ter': 'Ter', 'quater': 'Quáter', 'quáter': 'Quáter', 'quintus': 'Quintus', 'quinquies': 'Quinquies', 'sexies': 'Sexies', 'septies': 'Septies', 'octies': 'Octies'}

LEAD_LOWER_RX = re.compile('^\\s*([a-zñ])\\s*(bis|ter)?\\s*\\.?\\s*-\\s*', 0)

IDENT_RX = re.compile('(\\d+)\\s*o?\\s*\\.?\\s*(?:[-\\s]?\\s*(LL|[A-ZÑa-zñ])(?![a-záéíóúñA-ZÁÉÍÓÚÑ]))?\\s*(?:-\\s*(\\d{1,2})\\b)?\\s*(?:-?\\s*(bis|ter|qu[áa]ter|quintus|quinquies|sexies|septies|octies)\\b)?\\s*(\\d{1,2})?', 2)



def ident_of(heading):
    """'Artículo 4o.-A' -> ('4-A', 4); 'Artículo 15 A' -> ('15-A', 15); 'Artículo 31-A-1' -> ('31-A-1', 31); 'Artículo 5 Bis 1' -> ('5 Bis 1', 5)."""
    t = re.sub(r"^\s*Art[íi]culo\s+", "", heading or "", flags=re.I).strip()
    m = IDENT_RX.match(t)
    if not m:
        return None, None
    num, letter, sub, suf, n = int(m.group(1)), m.group(2), m.group(3), m.group(4), m.group(5)
    ident = str(num) + (f"-{letter.upper()}" if letter else "") + (f"-{int(sub)}" if sub else "")
    if suf:
        ident += f" {SUF_CANON[suf.lower()]}" + (f" {int(n)}" if n else "")
    return ident, num



MID_RX = re.compile('(?<![A-Za-zÁÉÍÓÚáéíóúñÑ])ART[ÍI]CULO\\s+\\d+\\s*o?\\s*\\.?\\s*(?:-\\s*(?:LL|[A-ZÑ])(?![a-záéíóúñ]))?(?:\\s*-?\\s*(?:BIS|Bis|TER|Ter))?\\s*\\.?\\s*[-–.]', 0)

NOTE_RX = re.compile('^(?:Reforma DOF|Párrafo|Fracci[óo]n|Inciso|Apartado|Art[íi]culo (?:reformado|adicionado|derogado)|Denominaci[óo]n|Reformad[oa]|Adicionad[oa]|Derogad[oa]|Fe de erratas|Cantidad(?:es)? actualizada)', 2)

ORD = '(?:PRIMER[OA]|SEGUND[OA]|TERCER[OA]|CUART[OA]|QUINT[OA]|SEXT[OA]|S[ÉE]PTIM[OA]|OCTAV[OA]|NOVEN[OA]|D[ÉE]CIM[OA]|UND[ÉE]CIM[OA]|DUOD[ÉE]CIM[OA]|VIG[ÉE]SIM[OA]|[ÚU]NIC[OA]|PRELIMINAR|[IVXLC]+|\\d+)'

HEAD_RX = re.compile('(?<![A-Za-zÁÉÍÓÚÑáéíóúñ])(LIBRO|T[ÍI]TULO|CAP[ÍI]TULO|SECCI[ÓO]N)\\s+((?:PRIMER[OA]|SEGUND[OA]|TERCER[OA]|CUART[OA]|QUINT[OA]|SEXT[OA]|S[ÉE]PTIM[OA]|OCTAV[OA]|NOVEN[OA]|D[ÉE]CIM[OA]|UND[ÉE]CIM[OA]|DUOD[ÉE]CIM[OA]|VIG[ÉE]SIM[OA]|[ÚU]NIC[OA]|PRELIMINAR|[IVXLC]+|\\d+)(?:\\s+(?:PRIMER[OA]|SEGUND[OA]|TERCER[OA]|CUART[OA]|QUINT[OA]|SEXT[OA]|S[ÉE]PTIM[OA]|OCTAV[OA]|NOVEN[OA]|D[ÉE]CIM[OA]|UND[ÉE]CIM[OA]|DUOD[ÉE]CIM[OA]|VIG[ÉE]SIM[OA]|[ÚU]NIC[OA]|PRELIMINAR|[IVXLC]+|\\d+))?(?:\\s+(?:BIS|TER))?)(?![A-Za-zÁÉÍÓÚÑáéíóúñ])', 0)

LEVEL_OF = {'LIBRO': 'libro', 'TITULO': 'titulo', 'TÍTULO': 'titulo', 'CAPITULO': 'capitulo', 'CAPÍTULO': 'capitulo', 'SECCION': 'seccion', 'SECCIÓN': 'seccion'}



def split_heads(text):
    """'TITULO SEGUNDO Relaciones ... CAPITULO I Disposiciones generales' -> [('titulo', 'TITULO SEGUNDO · Relaciones ...'), ...]."""
    ms = list(HEAD_RX.finditer(text))
    if not ms or ms[0].start() != 0:
        return None
    out = []
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        desc = text[m.end():end].strip(" .-–")
        head = f"{m.group(1)} {m.group(2)}"
        out.append((LEVEL_OF[m.group(1)], f"{head} · {desc}" if desc else head))
    return out



SUF_ORDER = {'': 0, 'Bis': 1, 'Ter': 2, 'Quáter': 3, 'Quintus': 4, 'Quinquies': 5, 'Sexies': 6, 'Septies': 7, 'Octies': 8}



def iso(raw):
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", raw or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None



def catalog():
    est = {x["md_slug"]: x for x in json.loads((R / "estado.json").read_text(encoding="utf-8"))}
    cat = {x["md_slug"]: x for x in json.loads((R / "catalogo.json").read_text(encoding="utf-8"))}
    laws = {}
    for slug, e in est.items():
        c = cat.get(slug, {})
        laws[slug] = {
            "slug": slug, "abbr": slug.split("_")[0], "name": c.get("nombre") or slug, "url": e.get("pdf_url") or c.get("pdf_url"),
            "reform_raw": e.get("ultima_reforma_raw") or c.get("ultima_reforma") or "", "reform": iso(e.get("ultima_reforma_raw")),
            "published": iso((c.get("dof") or "").replace("DOF", "DOF ")), "numero": c.get("numero"), "archived": False,
        }
    for f in sorted(list((R / "archive").glob("*.json")) + list((R / "archive" / "canonical").glob("*.json"))):
        d = json.loads(f.read_text(encoding="utf-8"))
        src = d.get("source", {})
        laws[f.stem] = {"slug": f.stem, "abbr": f.stem.split("_")[0], "name": d.get("name") or f.stem, "url": src.get("pdf_url"),
                        "reform_raw": src.get("last_reform") or "", "reform": iso(src.get("last_reform")),
                        "published": iso((src.get("dof_publication") or "").replace("DOF", "DOF ")), "numero": None, "archived": True}
    return laws



_CAT = None


def catalog_cached():
    global _CAT
    if _CAT is None:
        _CAT = catalog()
    return _CAT



def load(slug):
    f = R / "canonical" / f"{slug}.json"
    if not f.exists():
        f = R / "archive" / "canonical" / f"{slug}.json"
        if not f.exists():
            f = R / "archive" / f"{slug}.json"
    return json.loads(f.read_text(encoding="utf-8"))



def clean(text, header_rx=None):
    t = re.sub(r"\s+", " ", text or "").strip()
    if header_rx:
        t = header_rx.sub(" ", " " + t + " ").strip()
    return t



def sort_key(a):
    m = re.match(r"(\d+)(?:-(LL|[A-ZÑ]))?(?: ([A-Za-zá]+))?(?: (\d+))?(?:-(\d+))?", a["id"])
    if not m:
        return (a["num"], 0, 0, 0, 0)
    letter = m.group(2) or ""
    lord = 0 if not letter else (ord(letter[0]) - 64) * 2 + (1 if len(letter) > 1 else 0)
    return (int(m.group(1)), lord, SUF_ORDER.get(m.group(3) or "", 9), int(m.group(4) or 0), int(m.group(5) or 0))



def parse_repo(slug, law_name):
    """Articles of a law, in the same shape laws_parse.parse() gives for a PDF."""
    d = load(slug)
    up = re.sub(r"\s+", " ", law_name.upper()).strip()
    header_rx = re.compile(r"(?<=\s)" + re.escape(up) + r"(?=\s)") if len(up) > 8 else None
    arts, stray, seq = [], 0, []
    ctx = {"libro": None, "titulo": None, "capitulo": None, "seccion": None}
    state = {"cur": None}

    def lab(n):
        h = clean(n.get("heading"))
        ds = clean(n.get("descriptor"))
        return f"{h} · {ds}" if ds and h else (h or ds or None)

    def title_text():
        parts = [x for x in (ctx["libro"], ctx["titulo"]) if x]
        return " › ".join(parts) if parts else ""

    def new_article(ident, num, heading_text, origin):
        a = {"id": ident, "num": num, "label": f"Artículo {ident}", "page": None, "title": title_text(),
             "chapter": ctx["capitulo"] or "", "section": ctx["seccion"] or "", "paras": [], "derogated": False, "origin": origin}
        arts.append(a)
        seq.append(("art", a))
        state["cur"] = a
        return a

    def add_para(a, kind, text, label="", bold=None):
        a["paras"].append({"kind": kind, "label": label, "bold": bold, "text": text, "notes": [], "page": None})

    def where_now():
        return " · ".join(x for x in (title_text(), ctx["capitulo"], ctx["seccion"]) if x)

    def item(c, in_article):
        nonlocal stray
        t = c.get("type")
        a = state["cur"]
        if a is None and in_article is None and t in ("paragraph", "fraccion", "inciso", "table", "reform_note") and not state.get("restart"):
            txt0 = clean(c.get("text"), header_rx) if t != "table" else ""
            if t == "table" or (txt0 and not (t == "paragraph" and (ART_RX.match(txt0) or MID_RX.search(txt0)))):
                seq.append(("orphan", where_now(), dict(c, text=txt0) if t != "table" else c))
                if t != "reform_note":
                    stray += 1
                return
        if t == "reform_note":
            if a and in_article is not False:
                txt = clean(c.get("text"), header_rx)
                if a["paras"]:
                    a["paras"][-1]["notes"].append(txt)
                else:
                    a.setdefault("pre_notes", []).append(txt)
            return
        if t == "table":
            if a:
                a["paras"].append({"kind": "table", "label": "", "bold": None, "text": "", "notes": [], "page": None,
                                   "headers": c.get("headers") or [], "rows": c.get("rows") or [], "title": c.get("title")})
            return
        txt = clean(c.get("text"), header_rx)
        if not txt:
            return
        if t == "paragraph" and len(txt) < 300 and not state.get("restart"):
            heads = split_heads(txt) if txt[:3].isupper() else None
            if heads:
                for level, label in heads:
                    if level == "libro":
                        ctx.update(libro=label, titulo=None, capitulo=None, seccion=None)
                    elif level == "titulo":
                        ctx.update(titulo=label, capitulo=None, seccion=None)
                    elif level == "capitulo":
                        ctx.update(capitulo=label, seccion=None)
                    else:
                        ctx.update(seccion=label)
                state["cur"] = None
                return
        if t == "paragraph":
            mm = MID_RX.search(txt)
            if mm and mm.start() > 0 and not state.get("restart"):
                prefix, rest = txt[:mm.start()].strip(), txt[mm.start():]
                if prefix and NOTE_RX.match(prefix) and a is not None:
                    (a["paras"][-1]["notes"] if a["paras"] else a.setdefault("pre_notes", [])).append(prefix)
                    prefix = ""
                before = len(arts)
                item(dict(c, text=rest), None)
                if prefix and len(arts) > before:
                    arts[-1]["epigraph"] = prefix
                elif prefix and a is not None:
                    add_para(a, "par", prefix)
                return
            m = ART_RX.match(txt)
            upper_head = bool(m) and txt[:8].isupper()
            if m and (not in_article or upper_head) and not state.get("restart"):
                ident, num = ident_of("Artículo " + m.group(1))
                if ident and num <= 3 and state.get("max", 0) > 20:
                    state["restart"] = True
                    ident = None
                if ident:
                    state["max"] = max(state.get("max", 0), num)
                    a = new_article(ident, num, m.group(0), "split")
                    add_para(a, "head", m.group(2).strip(), bold=f"Artículo {ident}.")
                    return
            if a is None:
                stray += 1
                return
            if not a["paras"] and a["origin"] == "node":
                add_para(a, "head", re.sub(r"^[\s.\-–]+", "", txt), bold=f"{a['label']}.")
            else:
                add_para(a, "par", txt)
        elif t == "fraccion":
            if a is None:
                stray += 1
                return
            if not a["paras"]:
                add_para(a, "head", "", bold=f"{a['label']}.")
            add_para(a, "roman", txt, label=f"{c.get('ordinal', '').strip()}.")
        elif t == "inciso":
            if a is None:
                stray += 1
                return
            if not a["paras"]:
                add_para(a, "head", "", bold=f"{a['label']}.")
            add_para(a, "letter", txt, label=f"{c.get('ordinal', '').strip()})")

    def walk(n):
        t = n.get("type")
        if t in ("transitorios", "transitorio_articulo"):
            state["cur"] = None
            return
        if t in ("libro", "parte"):
            ctx.update(libro=lab(n), titulo=None, capitulo=None, seccion=None)
        elif t == "titulo":
            ctx.update(titulo=lab(n), capitulo=None, seccion=None)
        elif t == "capitulo":
            ctx.update(capitulo=lab(n), seccion=None)
        elif t == "seccion":
            ctx.update(seccion=lab(n))
        if t == "articulo":
            heading = clean(n.get("heading"))
            content = list(n.get("content", []))
            if content and content[0].get("type") == "paragraph":
                first = content[0].get("text") or ""
                m = LEAD_RX.match(first)
                if m:
                    heading += f"-{m.group(1)}" + (f" {m.group(2)}" if m.group(2) else "")
                    content[0] = dict(content[0], text=first[m.end():])
                elif LEAD_SUF_RX.match(first):
                    m = LEAD_SUF_RX.match(first)
                    heading += f" {SUF_CANON[m.group(1).lower()]}" + (f" {int(m.group(2))}" if m.group(2) else "")
                    content[0] = dict(content[0], text=first[m.end():])
                elif LEAD_LOWER_RX.match(first) and re.fullmatch(r"Art[íi]culo \d+\s*o?", heading):
                    m = LEAD_LOWER_RX.match(first)
                    heading += f" {m.group(1)}" + (f" {m.group(2)}" if m.group(2) else "")
                    content[0] = dict(content[0], text=first[m.end():])
            ident, num = ident_of(heading)
            if ident and state.get("restart"):
                ident = None
            elif ident:
                if num <= 3 and state.get("max", 0) > 20:
                    state["restart"] = True      # numbering starts again: the original transitory articles
                    ident = None
                else:
                    state["max"] = max(state.get("max", 0), num)
            if ident:
                new_article(ident, num, n.get("heading"), "node")
            else:
                state["cur"] = None
            for c in content:
                item(c, True if ident else False)
            for ch in n.get("children", []):
                walk(ch)
            return
        level = {"libro": "libro", "parte": "libro", "titulo": "titulo", "capitulo": "capitulo", "seccion": "seccion"}.get(t)
        items = list(n.get("content", []))
        if level:
            state["cur"] = None
            # leading short lines under a heading are the rest of the heading (a long name or "Se deroga")
            while items and items[0].get("type") == "paragraph" and not ART_RX.match(clean(items[0].get("text"))) \
                    and not MID_RX.search(clean(items[0].get("text"))) and len(clean(items[0].get("text"))) < 250:
                extra = clean(items.pop(0).get("text"))
                ctx[level] = f"{ctx[level]} {extra}".strip() if ctx[level] else extra
            while items and items[0].get("type") == "reform_note":
                items.pop(0)
        for c in items:
            item(c, None)
        for ch in n.get("children", []):
            walk(ch)

    for n in d.get("structure", []):
        walk(n)
    # keep one article per number (a split heading can repeat a node article); the longer text wins
    best = {}
    for a in arts:
        k = a["id"]
        size = sum(len(p["text"]) for p in a["paras"])
        if k not in best or size > best[k][0]:
            best[k] = (size, a)
    out = sorted((a for _s, a in best.values()), key=sort_key)
    for a in out:
        head = next((p for p in a["paras"] if p["kind"] == "head"), None)
        body = " ".join(p["text"] for p in a["paras"] if p["kind"] in ("head", "par")).strip()
        a["derogated"] = bool(re.fullmatch(r"\(?\s*(?:se\s+deroga|derogad[oa])\s*\.?\s*\)?\s*\.?", body, flags=re.I)) or (
            head is not None and len(a["paras"]) == 1 and bool(re.match(r"\(?\s*(?:se\s+deroga|derogad[oa])\b", head["text"], flags=re.I)))
        if a.get("pre_notes") and a["paras"]:
            a["paras"][0]["notes"] = a.pop("pre_notes") + a["paras"][0]["notes"]
    keep = {id(a) for a in out}
    seq = [e for e in seq if e[0] == "orphan" or id(e[1]) in keep]
    return {"articles": out, "stray": stray, "dups": len(arts) - len(out), "split": sum(1 for a in out if a["origin"] == "split"), "seq": seq}



def winsafe(name):
    t = re.sub(r'[<>:"/\\|?*“”]', "", name)
    return re.sub(r"\s+", " ", t).strip(" .")



def nice_name(raw):
    w = (raw or "").split(" ", 1)
    first = w[0].capitalize() if w and w[0].isupper() else (w[0] if w else "")
    return " ".join([first] + w[1:]).strip()



def fecha(iso_date):
    return el.fecha_larga(iso_date) if iso_date else None



def reform_text(l):
    if l["reform"] and l["reform_raw"].upper().startswith("DOF"):
        return f"con última reforma publicada en el DOF el {fecha(l['reform'])}"
    if l["reform"]:
        return f"con última modificación registrada el {fecha(l['reform'])} ({l['reform_raw']})"
    if l["published"]:
        return f"publicada en el DOF el {fecha(l['published'])}, sin reformas"
    return "según la Cámara de Diputados"



def by_abbr(cat):
    out = {}
    for slug, l in cat.items():
        if not l["archived"]:
            out.setdefault(l["abbr"], []).append(l)
    return out



def article_fm(law, acr, de, a, subject_link, reform):
    return {
        "tipo": "artículo", "instrumento": [f"[[{law}]]"], "artículo": a["id"], "título": a["title"] or "", "capítulo": a["chapter"] or "",
        "sección": a["section"] or "", "materia": [subject_link] if subject_link else [], "origen": "oficial", "redacción": "propia",
        "derogado": bool(a["derogated"]), "última_reforma_dof": reform, "revisada": None, "estado": "borrador",
        "aliases": [f"artículo {a['id']} {de} {acr}", f"art. {a['id']} {acr}"],
    }



def article_block(acr, a, l, names, i, rtxt):
    """The lines between the two markers of an article note."""
    src = f"[PDF oficial]({l['url']})" if l["url"] else "PDF oficial"
    if a["derogated"]:
        lines = ["> [!info] Artículo derogado", f"> Según el texto de la Cámara de Diputados, {rtxt}: {src}.", ""]
    else:
        lines = ["> [!info] Texto vigente", f"> Texto de la Cámara de Diputados, {rtxt}: {src}. Llega por tu copia del repositorio "
                 "leyes-mexicanas-markdown y las actualizaciones lo reescriben aquí.", ""]
    return lines + el.render_paras(acr, a, l["url"] or "") + [el.nav_line(names, i)]



def article_note_text(law, acr, de, a, l, names, i, rtxt, subject_link, comments, related_extra):
    name = names[i]
    lines = [f"# {name}", "", MARK_START] + article_block(acr, a, l, names, i, rtxt) + [MARK_END, ""]
    lines += el.tail_sections(law, name, a["derogated"], comments, related_extra)
    return dump_fm(article_fm(law, acr, de, a, subject_link, l["reform"])) + "\n".join(lines)



def article_fp(a):
    """Fingerprint of an article's official text, to tell later whether a reform changed it."""
    parts = []
    for p in a["paras"]:
        parts.append(f"{p.get('label') or ''} {p.get('text') or ''}")
        parts += p.get("notes") or []
        for r in p.get("rows") or []:
            parts.append(" ".join("" if c is None else str(c) for c in r))
    if a.get("epigraph"):
        parts.insert(0, a["epigraph"])
    t = re.sub(r"\s+", " ", " ".join(parts)).strip().lower()
    return hashlib.sha1(t.encode("utf-8")).hexdigest()[:16]



def law_fp(parsed):
    h = hashlib.sha1()
    for kind, *rest in parsed["seq"]:
        if kind == "art":
            h.update(f"{rest[0]['id']}={article_fp(rest[0])};".encode("utf-8"))
        else:
            c = rest[1]
            h.update(re.sub(r"\s+", " ", str(c.get("text") or c.get("rows") or "")).encode("utf-8"))
    return h.hexdigest()[:16]



def full_text_lines(l):
    """The whole law as one note, in document order: a heading for each title or chapter, one heading per article."""
    parsed = parse_repo(l["slug"], l["name"])
    url = l["url"] or ""
    out, cur = [], None

    def para_lines(kind, label, text, notes):
        body = f"**{label}** {text}".strip() if kind in ("roman", "letter") and label else text
        res = []
        if body:
            if body.startswith(("#", ">", "|", "+ ", "- ", "* ")):
                body = "\\" + body
            res += [body, ""]
        res += [f"*{n.strip()}*" for n in notes] + ([""] if notes else [])
        return res
    for kind, *rest in parsed["seq"]:
        where = rest[0]["title"] if kind == "art" else rest[0]
        if kind == "art":
            a = rest[0]
            where = " · ".join(x for x in (a["title"], a["chapter"], a["section"]) if x)
        if where and where != cur:
            out += [f"## {where}", ""]
            cur = where
        if kind == "art":
            out += [f"### Artículo {a['id']}", ""]
            if a.get("epigraph"):
                out += [f"*{' '.join(a['epigraph'].split())}*", ""]
            for p in a["paras"]:
                if p["kind"] == "table":
                    out += el.table_md(p, url)
                else:
                    out += para_lines(p["kind"], p.get("label") or "", p["text"].strip(), p["notes"])
        else:
            c = rest[1]
            t = c.get("type")
            if t == "table":
                out += el.table_md(c, url)
            elif t == "reform_note":
                out += [f"*{c['text']}*", ""]
            elif t == "fraccion":
                out += para_lines("roman", f"{c.get('ordinal', '').strip()}.", c["text"], [])
            elif t == "inciso":
                out += para_lines("letter", f"{c.get('ordinal', '').strip()})", c["text"], [])
            else:
                out += para_lines("par", "", c["text"], [])
    return out, parsed



def full_block(l):
    body, parsed = full_text_lines(l)
    src = f"[PDF oficial]({l['url']})" if l["url"] else "el PDF oficial"
    return ["> [!info] Texto completo", f"> Texto de la Cámara de Diputados, {reform_text(l)}: {src}. Llega por tu copia del repositorio "
            "leyes-mexicanas-markdown y las actualizaciones lo reescriben aquí. Sin artículos transitorios.", ""] + body, parsed




def write_full_text(path, title, l, abbr, extra_fm=None, intro=None):
    block, parsed = full_block(l)
    name = nice_name(l["name"])
    fm = {"tipo": "fuente", "subtipo": "instrumento", "siglas": abbr, "nombre": name, "materia": [], "origen": "oficial",
          "última_reforma_dof": l["reform"], "fuente_oficial": l["url"], "texto": "completo", "revisada": None, "estado": "borrador",
          "aliases": [name] if name != title else []}
    fm.update(extra_fm or {})
    lines = [f"# {title}", "", f"*{name}*", ""] + (intro or []) + [MARK_START] + block + [MARK_END, "",
             "## Notas", "", "## Relacionadas", "- [[14 Legislación]]", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_fm(fm) + "\n".join(lines), encoding="utf-8")
    return parsed


def set_section(text, heading, new_lines, after=None):
    """Replace the body of '## heading' (up to the next ## heading) or insert it."""
    lines = text.split("\n")
    start = next((i for i, l in enumerate(lines) if l.strip() == f"## {heading}"), None)
    block = [f"## {heading}"] + new_lines + [""]
    if start is not None:
        end = next((j for j in range(start + 1, len(lines)) if lines[j].startswith("## ")), len(lines))
        lines[start:end] = block
    else:
        pos = next((i for i, l in enumerate(lines) if after and l.strip() == f"## {after}"), None)
        if pos is None:
            pos = next((i for i, l in enumerate(lines) if l.startswith("## ")), len(lines))
        lines[pos:pos] = block
    return "\n".join(lines)


class _Namespace:
    pass


# the build modules call these through their module names
el = _Namespace()
for _n in ("render_paras", "nav_line", "tail_sections", "table_md", "fecha_larga", "structure_md"):
    setattr(el, _n, globals()[_n])
el.MARK_START, el.MARK_END = MARK_START, MARK_END
lp = _Namespace()
lp.note_name = note_name
