#!/usr/bin/env python3
"""Aplica a la bóveda Arcane Atlas las reformas que llegaron a este repositorio.

Uso:
    python3 atlas/actualizar_boveda.py --boveda "/ruta/a/Arcane Atlas"            # simulación: no escribe nada
    python3 atlas/actualizar_boveda.py --boveda "/ruta/a/Arcane Atlas" --aplicar  # aplica los cambios

Qué hace:
- Compara cada ley con la versión aplicada la última vez (`.atlas/leyes.json` en la bóveda).
- En las notas por artículo reescribe solo el texto que está entre las marcas; lo demás de la nota no se toca.
- Si una nota tiene el texto oficial editado a mano, no la sobrescribe y lo reporta.
- Guarda el texto anterior al final de la nota, plegado y con su fecha del DOF, y pone `texto_actualizado`.
- Crea las notas de artículos nuevos, las notas de leyes nuevas y pasa las abrogadas a `10 Abrogadas`.
- Convierte a notas por artículo las leyes que Omar agrega a «Leyes con nota por artículo».
- Escribe una bitácora en `10 Calendario/04 Bitácora` cuando algo cambió.
Solo usa la biblioteca estándar de Python.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render as rn  # noqa: E402

OTHER_GROUP = "09 Otras leyes federales"
REPEALED_GROUP = "10 Abrogadas"
CONTROL = "14 Legislación/Leyes con nota por artículo.md"
V_START = "%% inicio de versiones anteriores: las agrega la actualización %%"
V_END = "%% fin de versiones anteriores %%"
PENDING = ".atlas/actualización en curso.json"
FORMATO = 2          # sube cuando cambia la forma en que render.py escribe los bloques o calcula las huellas
ANNUAL_RX = re.compile(r"_ejercicio_fiscal(?:_de)?_(\d{4})$")      # LIF and PEF: one law per year


class Pausa(Exception):
    """Time is up: the run stops cleanly and the next run continues where this one stopped."""


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def get_block(t):
    i, j = t.find(rn.MARK_START), t.find(rn.MARK_END)
    if i < 0 or j < i:
        return None
    return t[i + len(rn.MARK_START):j]


def put_block(t, inner):
    i, j = t.find(rn.MARK_START), t.find(rn.MARK_END)
    return t[:i + len(rn.MARK_START)] + inner + t[j:]


def inner_of(lines):
    return "\n" + "\n".join(lines) + "\n"


def set_fm(t, key, value):
    if not t.startswith("---\n"):
        return t
    end = t.index("\n---\n", 4)
    fm = t[4:end].split("\n")
    line = f"{key}: {rn._scalar(value)}" if value not in (None, "") else f"{key}:"
    for i, l in enumerate(fm):
        if l.startswith(key + ":"):
            j = i + 1
            while j < len(fm) and fm[j].startswith("  - "):
                j += 1
            fm[i:j] = [line]
            break
    else:
        fm.append(line)
    return "---\n" + "\n".join(fm) + t[end:]


def old_text_lines(inner):
    """The official text of an old block, without its notice, its navigation line and its block ids."""
    lines = inner.strip("\n").split("\n")
    out, in_notice = [], True
    for l in lines:
        if in_notice and (l.startswith("> [!info]") or (l.startswith("> ") and out == [])):
            continue
        in_notice = False
        if l.startswith(("Anterior: [[", "Siguiente: [[")):
            continue
        out.append(re.sub(r" \^[a-z0-9-]+$", "", l))
    while out and not out[0].strip():
        out.pop(0)
    while out and not out[-1].strip():
        out.pop()
    return out


def add_version(t, old_inner, old_reform, fecha):
    body = old_text_lines(old_inner)
    head = f"> [!quote]- Texto anterior · {'DOF ' + old_reform if old_reform else 'versión anterior'} · reemplazado el {fecha}"
    entry = [head] + [("> " + l) if l else ">" for l in body] + [""]
    if V_START in t:
        i = t.index(V_START) + len(V_START)
        return t[:i] + "\n" + "\n".join(entry) + t[i:]
    return t.rstrip("\n") + "\n\n## Versiones anteriores\n" + V_START + "\n" + "\n".join(entry) + V_END + "\n"


def nav_only_changed(a, b):
    strip = lambda x: "\n".join(l for l in x.split("\n") if not l.startswith(("Anterior: [[", "Siguiente: [[")))
    return strip(a) == strip(b)


def replace_nav(inner, new_nav):
    lines = inner.split("\n")
    for i, l in enumerate(lines):
        if l.startswith(("Anterior: [[", "Siguiente: [[")):
            lines[i] = new_nav.rstrip("\n")
            return "\n".join(lines)
    return inner


def control_list(V):
    p = V / CONTROL
    if not p.exists():
        return set()
    t = p.read_text(encoding="utf-8")
    sec = t.split("## Lista", 1)[1] if "## Lista" in t else ""
    return {m.group(1).strip() for m in re.finditer(r"\[\[([^\]|#]+)", sec)}


def corpus_commit(C):
    try:
        out = subprocess.run(["git", "-C", str(C), "log", "-1", "--format=%H|%cs"], capture_output=True, text=True, check=True).stdout.strip()
        return out.split("|")
    except Exception:
        return [None, None]


class Updater:
    def __init__(self, V, C, apply, fecha, max_seconds=0, version=None, refresh=False):
        self.V, self.C, self.apply, self.fecha = V, C, apply, fecha
        self.version, self.refresh = version, refresh
        self.t0, self.max_seconds = time.time(), max_seconds
        rn.set_corpus(C)
        self.cat = rn.catalog_cached()
        self.ledger = json.loads((V / ".atlas/leyes.json").read_text(encoding="utf-8"))
        self.ledger.setdefault("textos", {})
        self.ledger.setdefault("bloques", {})
        self.r = {"cambiados": {}, "nuevos": {}, "editados": [], "sin_marcas": [], "ya_no_aparecen": {}, "leyes_nuevas": [],
                  "abrogadas": [], "promovidas": [], "texto_completo": [], "anuales": [], "errores": [], "sin_cambio": 0, "completo": True}
        self.corpus_key = hashlib.sha256((C / "estado.json").read_bytes() + (C / "catalogo.json").read_bytes()).hexdigest()[:16]
        self.done = set()
        pend = V / PENDING
        if apply and pend.exists():          # a previous run stopped halfway: keep what it had already reported
            try:
                old = json.loads(pend.read_text(encoding="utf-8"))
                if old.get("corpus") == self.corpus_key:
                    self.done = set(old.get("hechas", []))
                    self.r["sin_cambio"] = old.get("sin_cambio", 0)
                for k in ("cambiados", "nuevos", "ya_no_aparecen"):
                    self.r[k].update(old.get(k, {}))
                for k in ("editados", "sin_marcas", "leyes_nuevas", "abrogadas", "promovidas", "texto_completo", "anuales"):
                    self.r[k] += [x for x in old.get(k, []) if x not in self.r[k]]
            except Exception:
                pass

    def check_time(self):
        if self.max_seconds and time.time() - self.t0 > self.max_seconds:
            raise Pausa()

    def save_state(self, done):
        if not self.apply:
            return
        tmp = self.V / ".atlas/leyes.json.tmp"
        tmp.write_text(json.dumps(self.ledger, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.V / ".atlas/leyes.json")
        pend = self.V / PENDING
        if done:
            if pend.exists():
                os.replace(pend, self.V / ".atlas/última actualización.json")
        else:
            pend.write_text(json.dumps(dict(self.r, corpus=self.corpus_key, hechas=sorted(self.done)), ensure_ascii=False, indent=1), encoding="utf-8")

    # ------------------------------------------------------------ files
    def read(self, p):
        return p.read_text(encoding="utf-8")

    def write(self, p, text):
        if self.apply:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")

    def move(self, src, dst):
        if dst.exists():
            raise FileExistsError(dst)
        if self.apply:
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(src, dst)

    def rel(self, p):
        return p.relative_to(self.V).as_posix()

    def remember(self, p, text):
        b = get_block(text)
        if b is not None:
            self.ledger["bloques"][self.rel(p)] = sha(b)

    # ------------------------------------------------------------ article laws
    def update_articles(self, law, info, l, parsed):
        acr, de = info.get("prefijo") or law, info.get("de") or ("del" if law.startswith(("C", "R")) else "de la")
        key, law = law, info.get("instrumento") or law
        folder = self.V / info["carpeta"]
        arts = parsed["articles"]
        names = [rn.note_name(acr, a["id"]) for a in arts]
        rtxt = rn.reform_text(l)
        old_fp = self.ledger["textos"].get(key, {})
        new_fp = {"_ley": rn.law_fp(parsed)}

        def add(kind, name, group=None):
            lst = self.r[kind].setdefault(group, []) if group else self.r[kind]
            if name not in lst:
                lst.append(name)
        for i, a in enumerate(arts):
            self.check_time()
            new_fp[a["id"]] = fp = rn.article_fp(a)
            p = folder / f"{names[i]}.md"
            new_inner = inner_of(rn.article_block(acr, a, l, names, i, rtxt))
            if not p.exists():
                text = rn.article_note_text(law, acr, de, a, l, names, i, rtxt, info.get("materia"), {}, {})
                self.write(p, text)
                self.remember(p, text)
                add("nuevos", names[i], law)
                continue
            t = self.read(p)
            cur = get_block(t)
            if cur is None:
                add("sin_marcas", names[i])
                continue
            if cur == new_inner:                         # already up to date (for instance, from a run that stopped halfway)
                self.remember(p, t)
                continue
            edited = self.ledger["bloques"].get(self.rel(p)) not in (None, sha(cur))
            if fp == old_fp.get(a["id"]):
                if edited:
                    continue
                if info.get("origen") == "pdf":          # keep the PDF text; only the neighbours may have changed
                    new_cur = replace_nav(cur, rn.nav_line(names, i))
                    if new_cur != cur:
                        t = put_block(t, new_cur)
                        self.write(p, t)
                        self.remember(p, t)
                elif nav_only_changed(cur, new_inner):
                    t = put_block(t, new_inner)
                    self.write(p, t)
                    self.remember(p, t)
                continue
            if edited:
                add("editados", names[i])
                continue
            t = put_block(t, new_inner)
            t = add_version(t, cur, info.get("última_reforma"), self.fecha)
            t = set_fm(t, "texto_actualizado", self.fecha)
            t = set_fm(t, "última_reforma_dof", l["reform"])
            t = set_fm(t, "derogado", bool(a["derogated"]))
            self.write(p, t)
            self.remember(p, t)
            add("cambiados", names[i], law)
        gone = sorted(k for k in old_fp if k != "_ley" and k not in new_fp)
        if gone:
            self.r["ya_no_aparecen"][law] = [rn.note_name(acr, k) for k in gone]
        self.ledger["textos"][key] = new_fp
        info["última_reforma"] = l["reform"]
        if not info.get("instrumento"):
            self.update_index(law, info, {"parsed": {"articles": arts}, "names": names}, l, rtxt)

    def update_index(self, law, info, inf, l, rtxt):
        p = self.V / info["carpeta"] / f"{law}.md"
        if law == "LIF" or not p.exists():
            p = next((q for q in (self.V / info["carpeta"]).parent.glob(f"{law}.md")), p)
        if not p.exists():
            return
        t = self.read(p)
        t = set_fm(t, "última_reforma_dof", l["reform"])
        n_der = sum(a["derogated"] for a in inf["parsed"]["articles"])
        der = "" if not n_der else (" (1 es de un artículo derogado)" if n_der == 1 else f" ({n_der} son de artículos derogados)")
        struct = [f"{len(inf['names'])} notas, una por artículo{der}. Cada una trae el texto oficial y las secciones para tu comentario. "
                  f"Última actualización del texto: {self.fecha}.", ""] + rn.structure_md(law, inf)
        t = rn.set_section(t, "Estructura", struct)
        self.write(p, t)

    # ------------------------------------------------------------ full-text laws
    def update_full(self, law, info, l, parsed):
        p = self.V / info["nota"]
        if not p.exists():
            self.r["errores"].append(f"No encontré la nota {info['nota']}.")
            return
        t = self.read(p)
        cur = get_block(t)
        if cur is None:
            self.r["sin_marcas"].append(law)
            return
        if self.ledger["bloques"].get(self.rel(p)) not in (None, sha(cur)):
            self.r["editados"].append(law)
            return
        block, _ = rn.full_block(l)
        t = put_block(t, inner_of(block))
        t = set_fm(t, "última_reforma_dof", l["reform"])
        t = set_fm(t, "texto_actualizado", self.fecha)
        self.write(p, t)
        self.remember(p, t)
        self.ledger["textos"][law] = {"_ley": rn.law_fp(parsed)}
        info["última_reforma"] = l["reform"]
        self.r["texto_completo"].append(law)

    def promote(self, law, info, l, parsed):
        """A full-text law that Omar added to the list becomes a folder with one note per article."""
        used = {x.get("prefijo") for x in self.ledger["leyes"].values() if x.get("prefijo")}
        acr = info["abbr"] if info["abbr"] not in used and info["abbr"] == law else law
        group = info.get("grupo") or OTHER_GROUP
        folder = self.V / "14 Legislación" / group / law
        idx = folder / f"{law}.md"
        src = self.V / info["nota"]
        de = "del" if rn.nice_name(l["name"]).startswith(("Código", "Reglamento")) else "de la"
        arts = parsed["articles"]
        names = [rn.note_name(acr, a["id"]) for a in arts]
        rtxt = rn.reform_text(l)
        fps = {"_ley": rn.law_fp(parsed)}
        for i, a in enumerate(arts):
            self.check_time()
            fps[a["id"]] = rn.article_fp(a)
            p = folder / f"{names[i]}.md"
            if p.exists():
                continue
            text = rn.article_note_text(law, acr, de, a, l, names, i, rtxt, None, {}, {})
            self.write(p, text)
            self.remember(p, text)
        if src.exists() and src != idx:
            self.move(src, idx)
            self.ledger["bloques"].pop(info["nota"], None)
        t = self.read(idx if idx.exists() else src)
        inf = {"parsed": {"articles": arts}, "names": names}
        inner = inner_of(["> [!info] Ley con nota por artículo", f"> Desde el {self.fecha}, cada artículo de esta ley tiene su nota en esta carpeta, "
                          "con el texto oficial y las secciones para tu comentario.", "", "## Estructura", ""] + rn.structure_md(law, inf))
        t = put_block(t, inner)
        t = set_fm(t, "texto", "artículos")
        self.write(idx, t)
        self.remember(idx, t)
        info.update(modo="artículos", prefijo=acr, carpeta=self.rel(folder), nota=None, de=de, materia=None)
        self.ledger["textos"][law] = fps
        if not any(x.startswith(f"{law} (") for x in self.r["promovidas"]):
            self.r["promovidas"].append(f"{law} ({len(arts)} artículos)")

    def abrogate(self, law, info):
        dest = self.V / "14 Legislación" / REPEALED_GROUP
        if info["modo"] == "texto completo":
            src = self.V / info["nota"]
            dst = dest / src.name
            self.move(src, dst)
            if self.apply:
                self.write(dst, set_fm(self.read(dst), "abrogada", True))
            self.ledger["bloques"][self.rel(dst)] = self.ledger["bloques"].pop(info["nota"], None)
            info.update(grupo=REPEALED_GROUP, nota=self.rel(dst))
        else:
            src = self.V / info["carpeta"]
            dst = dest / src.name
            self.move(src, dst)
            idx = dst / f"{law}.md"
            if self.apply and idx.exists():
                self.write(idx, set_fm(self.read(idx), "abrogada", True))
            old = info["carpeta"] + "/"
            for k in [k for k in self.ledger["bloques"] if k.startswith(old)]:
                self.ledger["bloques"][self.rel(dst) + "/" + k[len(old):]] = self.ledger["bloques"].pop(k)
            info.update(grupo=REPEALED_GROUP, carpeta=self.rel(dst))
        self.r["abrogadas"].append(law)

    def new_year(self, l, year):
        """LIF 2027 arrives while LIF 2026 has one note per article: the new year gets its own folder next to it."""
        base = next(((k, v) for k, v in self.ledger["leyes"].items() if v.get("abbr") == l["abbr"] and v.get("modo") == "artículos"
                     and ANNUAL_RX.search(v.get("slug") or "") and not v.get("instrumento")), None)
        if base is None:
            return False
        name, old = base
        old_year = ANNUAL_RX.search(old["slug"]).group(1)
        key = f"{name} {year}"
        if key in self.ledger["leyes"]:
            return True
        acr = (old.get("prefijo") or name).replace(old_year, year) if old_year in (old.get("prefijo") or "") else f"{name} {year}"
        folder = (self.V / old["carpeta"]).parent / year if (self.V / old["carpeta"]).name == old_year else self.V / old["carpeta"] / year
        parsed = rn.parse_repo(l["slug"], l["name"])
        arts = parsed["articles"]
        names = [rn.note_name(acr, a["id"]) for a in arts]
        rtxt = rn.reform_text(l)
        fps = {"_ley": rn.law_fp(parsed)}
        for i, a in enumerate(arts):
            self.check_time()
            fps[a["id"]] = rn.article_fp(a)
            p = folder / f"{names[i]}.md"
            if p.exists():
                continue
            text = rn.article_note_text(name, acr, old.get("de") or "de la", a, l, names, i, rtxt, old.get("materia"), {}, {})
            self.write(p, text)
            self.remember(p, text)
        idx = folder.parent / f"{name}.md"
        if idx.exists():
            t = self.read(idx)
            lines = [f"{len(names)} notas, una por artículo, en la carpeta `{year}`. Texto: [PDF oficial]({l['url']}), {rtxt}.", ""] \
                + rn.structure_md(name, {"parsed": {"articles": arts}, "names": names})
            self.write(idx, rn.set_section(t, f"Ejercicio {year}", lines, after="Texto oficial"))
        self.ledger["leyes"][key] = dict(old, slug=l["slug"], prefijo=acr, carpeta=self.rel(folder), nota=None, instrumento=name)
        self.ledger["leyes"][key]["última_reforma"] = l["reform"]
        self.ledger["textos"][key] = fps
        self.r["leyes_nuevas"].append(f"{name} {year}: {len(names)} artículos en la carpeta `{year}` de [[{name}]]")
        return True

    def new_law(self, l):
        m = ANNUAL_RX.search(l["slug"])
        if m and self.new_year(l, m.group(1)):
            return
        used = {Path(x["nota"]).stem.casefold() for x in self.ledger["leyes"].values() if x.get("nota")}
        used |= {k.casefold() for k in self.ledger["leyes"]}
        title = rn.winsafe(l["abbr"])
        n = 2
        while title.casefold() in used:
            title = rn.winsafe(f"{rn.nice_name(l['name'])[:80]} ({l['abbr']}{'' if n == 2 else ' ' + str(n)})")
            n += 1
        p = self.V / "14 Legislación" / OTHER_GROUP / f"{title}.md"
        if self.apply and not p.exists():
            parsed = rn.write_full_text(p, title, l, l["abbr"])
            self.remember(p, self.read(p))
        else:
            parsed = rn.parse_repo(l["slug"], l["name"])
        self.ledger["leyes"][title] = {"slug": l["slug"], "abbr": l["abbr"], "modo": "texto completo", "origen": "repositorio", "prefijo": None,
                                       "grupo": OTHER_GROUP, "carpeta": self.rel(p.parent), "nota": self.rel(p), "última_reforma": l["reform"]}
        self.ledger["textos"][title] = {"_ley": rn.law_fp(parsed)}
        self.r["leyes_nuevas"].append(title)

    # ------------------------------------------------------------ run
    def run(self):
        control = control_list(self.V)
        known = set()
        for law, info in list(self.ledger["leyes"].items()):
            slug = info.get("slug")
            if not slug:
                continue
            known.add(slug)
            if slug in self.done:
                continue
            l = self.cat.get(slug)
            try:
                self.check_time()
                annual = ANNUAL_RX.search(slug)
                if annual and (l is None or l["archived"]):      # the year ended: its notes stay where they are
                    if not info.get("ejercicio_concluido"):
                        info["ejercicio_concluido"] = True
                        self.r["anuales"].append(f"[[{info.get('instrumento') or law}]] {annual.group(1)}: el índice de la Cámara de Diputados "
                                                 "ya no la lista como vigente; sus notas se conservan como texto de ese ejercicio")
                    self.done.add(slug)
                    self.save_state(False)
                    continue
                if l is None:
                    self.r["errores"].append(f"{law}: no aparece en el corpus ({slug}).")
                    continue
                if l["archived"]:
                    if info.get("grupo") != REPEALED_GROUP:
                        self.abrogate(law, info)
                    self.done.add(slug)
                    self.save_state(False)
                    continue
                parsed = rn.parse_repo(slug, l["name"])
                if info["modo"] == "texto completo" and law in control:
                    self.promote(law, info, l, parsed)
                elif rn.law_fp(parsed) == self.ledger["textos"].get(law, {}).get("_ley"):
                    self.r["sin_cambio"] += 1
                    self.done.add(slug)
                    continue
                elif info["modo"] == "artículos":
                    self.update_articles(law, info, l, parsed)
                else:
                    self.update_full(law, info, l, parsed)
                self.done.add(slug)
                self.save_state(False)
            except Pausa:
                self.r["completo"] = False
                break
            except Exception as e:  # one law must not stop the rest
                self.r["errores"].append(f"{law}: {type(e).__name__}: {e}")
        for slug, l in sorted(self.cat.items()):
            if not self.r["completo"]:
                break
            if slug not in known and not l["archived"]:
                try:
                    self.check_time()
                    self.new_law(l)
                    self.save_state(False)
                except Pausa:
                    self.r["completo"] = False
                except Exception as e:
                    self.r["errores"].append(f"{l['abbr']}: {type(e).__name__}: {e}")
        if not self.r["completo"]:
            self.save_state(False)
            return self.r
        h, d = self.version or corpus_commit(self.C)
        self.ledger["fuente"].update(commit=h or self.ledger["fuente"].get("commit"), fecha=d or self.ledger["fuente"].get("fecha"))
        self.ledger["generado"] = self.fecha
        self.ledger["fuente"]["corpus"] = self.corpus_key
        self.ledger.setdefault("formato", FORMATO)
        if self.something():
            self.write_log(h, d)
            self.update_corpus_note(h, d)
        if self.something() or self.refresh:
            self.refresh_indexes()
        self.save_state(True)
        return self.r

    def migrate(self, force=False):
        """After render.py changes: write again the blocks that came from the corpus and recompute every fingerprint,
        without reporting reforms. Only valid when the vault already holds this same version of the corpus."""
        if not force and self.ledger.get("fuente", {}).get("corpus") != self.corpus_key:
            return "La bóveda no tiene aplicada esta versión del corpus: corre primero la actualización normal."
        n = 0
        for law, info in self.ledger["leyes"].items():
            slug = info.get("slug")
            l = self.cat.get(slug) if slug else None
            if not l:
                continue
            parsed = rn.parse_repo(slug, l["name"])
            if info["modo"] == "artículos":
                acr = info.get("prefijo") or law
                folder = self.V / info["carpeta"]
                arts = parsed["articles"]
                names = [rn.note_name(acr, a["id"]) for a in arts]
                rtxt = rn.reform_text(l)
                fp = {"_ley": rn.law_fp(parsed)}
                for i, a in enumerate(arts):
                    fp[a["id"]] = rn.article_fp(a)
                    p = folder / f"{names[i]}.md"
                    if not p.exists():
                        continue
                    t = self.read(p)
                    cur = get_block(t)
                    if cur is None:
                        continue
                    from_corpus = info.get("origen") == "repositorio" or re.search(r"(?m)^texto_actualizado:", t[:2000])
                    if not from_corpus or self.ledger["bloques"].get(self.rel(p)) not in (None, sha(cur)):
                        continue
                    new_inner = inner_of(rn.article_block(acr, a, l, names, i, rtxt))
                    if cur != new_inner:
                        t = put_block(t, new_inner)
                        self.write(p, t)
                        n += 1
                    self.remember(p, t)
                self.ledger["textos"][law] = fp
            elif info.get("nota"):
                p = self.V / info["nota"]
                if p.exists():
                    t = self.read(p)
                    cur = get_block(t)
                    if cur is not None and self.ledger["bloques"].get(self.rel(p)) in (None, sha(cur)):
                        block, _ = rn.full_block(l)
                        if cur != inner_of(block):
                            t = put_block(t, inner_of(block))
                            self.write(p, t)
                            n += 1
                        self.remember(p, t)
                self.ledger["textos"][law] = {"_ley": rn.law_fp(parsed)}
        self.ledger["formato"] = FORMATO
        self.ledger.setdefault("fuente", {})["corpus"] = self.corpus_key
        self.save_state(True)
        return f"Formato {FORMATO}: {n} notas reescritas y huellas recalculadas."

    def refresh_indexes(self):
        """The lists of 14 Legislación and the figures of the corpus note, rebuilt from what the vault holds now."""
        leyes = self.ledger["leyes"]
        p = self.V / "14 Legislación/14 Legislación.md"
        if p.exists():
            t = self.read(p)
            for grp, head, note in ((OTHER_GROUP, "Otras leyes federales", "Una nota por ley, con su texto completo."),
                                    (REPEALED_GROUP, "Abrogadas", "Leyes que ya no están vigentes; se conservan con su último texto.")):
                rows = []
                for k, v in leyes.items():
                    if v.get("grupo") != grp or v.get("instrumento"):
                        continue
                    name = Path(v["nota"]).stem if v.get("nota") else k
                    full = rn.nice_name(self.cat[v["slug"]]["name"]) if v.get("slug") in self.cat else ""
                    rows.append(f"- [[{name}]]" + (f" · {full}" if full else "") + ("" if v.get("nota") else " · por artículo"))
                t2 = re.sub(rf"(?m)^## {head}: \d+$", f"## {head}", t)
                t = rn.set_section(t2, head, [note] + sorted(rows, key=str.lower))
            self.write(p, t)
        p = self.V / "14 Legislación/Corpus de leyes federales.md"
        if p.exists():
            t = self.read(p)
            full_paths = {v["nota"] for v in leyes.values() if v.get("nota")}
            n_art = sum(1 for v in leyes.values() if v.get("modo") == "artículos")
            n_notes = sum(1 for k in self.ledger["bloques"] if k not in full_paths)
            t = re.sub(r"(?m)^\| Leyes con nota por artículo \|.*$",
                       f"| Leyes con nota por artículo | {n_art}, contando los reglamentos y cada ejercicio de las leyes anuales |", t)
            t = re.sub(r"(?m)^\| Notas de artículo \|.*$", f"| Notas de artículo | {n_notes:,} |", t)
            t = re.sub(r"(?m)^\| Leyes con nota de texto completo \|.*$", f"| Leyes con nota de texto completo | {len(full_paths)} |", t)
            self.write(p, t)

    def something(self):
        r = self.r
        return any([r["cambiados"], r["nuevos"], r["editados"], r["sin_marcas"], r["ya_no_aparecen"], r["leyes_nuevas"], r["abrogadas"],
                    r["promovidas"], r["texto_completo"], r["anuales"], r["errores"]])

    def write_log(self, h, d):
        r = self.r
        version = f" del {rn.fecha_larga(d)} (commit `{h[:7]}`)" if h and d else ""
        lines = [f"# {self.fecha} · Actualización de leyes", "",
                 f"Se aplicó a la bóveda la versión más reciente de tu copia del repositorio leyes-mexicanas-markdown{version}. "
                 "Lo de abajo es lo que cambió; cómo funciona está en [[Corpus de leyes federales]].", ""]
        rev = self.C / "revision.json"
        if rev.exists():
            try:
                x = json.loads(rev.read_text(encoding="utf-8"))
                lines += [f"Última revisión semanal contra la Cámara de Diputados: {x.get('fecha')} · {x.get('resultado')}.", ""]
            except Exception:
                pass
        if r["cambiados"]:
            lines += ["## Artículos con texto nuevo", "Revisa tus comentarios de estos artículos: el texto anterior quedó al final de cada nota."]
            for law, ns in r["cambiados"].items():
                lines.append(f"- [[{law}]]: " + ", ".join(f"[[{n}]]" for n in ns))
            lines.append("")
        if r["nuevos"]:
            lines += ["## Artículos nuevos"] + [f"- [[{law}]]: " + ", ".join(f"[[{n}]]" for n in ns) for law, ns in r["nuevos"].items()] + [""]
        if r["texto_completo"]:
            lines += ["## Leyes de texto completo actualizadas"] + [f"- [[{x}]]" for x in r["texto_completo"]] + [""]
        if r["leyes_nuevas"]:
            lines += ["## Leyes nuevas", "Las que no son de un ejercicio quedaron con su texto completo en `09 Otras leyes federales`."]
            lines += [f"- {x}" if ":" in x else f"- [[{x}]]" for x in r["leyes_nuevas"]] + [""]
        if r["anuales"]:
            lines += ["## Leyes anuales"] + [f"- {x}" for x in r["anuales"]] + [""]
        if r["abrogadas"]:
            lines += ["## Leyes abrogadas", "Pasaron a `10 Abrogadas` con su último texto."] + [f"- [[{x}]]" for x in r["abrogadas"]] + [""]
        if r["promovidas"]:
            lines += ["## Leyes que pasaron a nota por artículo"] + [f"- {x}" for x in r["promovidas"]] + [""]
        if r["editados"]:
            lines += ["## Notas que no se tocaron", "Tienen el texto oficial editado a mano. Compara tu versión con el PDF oficial y, si quieres que la "
                      "actualización vuelva a escribirlas, deja el texto entre las marcas como estaba."] + [f"- [[{x}]]" for x in r["editados"]] + [""]
        if r["ya_no_aparecen"]:
            lines += ["## Artículos que ya no aparecen", "Sus notas se conservan; revisa si la reforma los derogó o los reubicó."]
            lines += [f"- [[{law}]]: " + ", ".join(f"[[{n}]]" for n in ns) for law, ns in r["ya_no_aparecen"].items()] + [""]
        if r["sin_marcas"]:
            lines += ["## Notas sin marcas de texto oficial"] + [f"- [[{x}]]" for x in r["sin_marcas"]] + [""]
        if r["errores"]:
            lines += ["## Errores"] + [f"- {x}" for x in r["errores"]] + [""]
        p = self.V / "10 Calendario/04 Bitácora" / f"{self.fecha} · Actualización de leyes.md"
        if p.exists():
            p = p.with_name(f"{self.fecha} · Actualización de leyes ({datetime.datetime.now().strftime('%H%M')}).md")
        self.write(p, rn.dump_fm({"tipo": "bitácora", "revisada": self.fecha, "estado": "borrador"}) + "\n".join(lines))

    def update_corpus_note(self, h, d):
        p = self.V / "14 Legislación/Corpus de leyes federales.md"
        if not p.exists() or not h:
            return
        t = self.read(p)
        t = re.sub(r"(?m)^\| Versión del repositorio \|.*$", f"| Versión del repositorio | commit `{h[:7]}`, del {rn.fecha_larga(d)} |", t)
        if f"- {self.fecha}:" not in t:
            t = t.rstrip("\n") + f"\n- {rn.fecha_larga(self.fecha)}: actualización aplicada, versión del {rn.fecha_larga(d)}. " \
                                f"Ver [[{self.fecha} · Actualización de leyes]].\n"
        self.write(p, t)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--boveda", required=True, help="carpeta de la bóveda Arcane Atlas")
    ap.add_argument("--corpus", default=str(Path(__file__).resolve().parent.parent), help="carpeta de este repositorio (por omisión, la actual)")
    ap.add_argument("--aplicar", action="store_true", help="escribe los cambios; sin esta opción solo simula")
    ap.add_argument("--fecha", default=datetime.date.today().isoformat())
    ap.add_argument("--version", default="", help="commit y fecha del corpus, como «abc1234|2026-12-07», cuando la copia no trae .git")
    ap.add_argument("--migrar-formato", action="store_true",
                    help="tras un cambio de render.py: reescribe los bloques que vienen del corpus y recalcula las huellas, sin reportar reformas")
    ap.add_argument("--forzar", action="store_true", help="con --migrar-formato: no exige que la bóveda tenga registrada esta versión del corpus")
    ap.add_argument("--refrescar", action="store_true", help="rehace las listas de 14 Legislación y las cifras del corpus aunque nada haya cambiado")
    ap.add_argument("--max-segundos", type=int, default=0,
                    help="detente limpiamente al pasar este tiempo; vuelve a correr el mismo comando hasta que diga completo")
    a = ap.parse_args()
    V, C = Path(a.boveda), Path(a.corpus)
    if not (V / ".atlas/leyes.json").exists():
        sys.exit(f"No encontré {V / '.atlas/leyes.json'}: ¿es la bóveda correcta?")
    version = a.version.split("|")[:2] if a.version and "|" in a.version else None
    u = Updater(V, C, a.aplicar, a.fecha, a.max_segundos, version, a.refrescar)
    if a.migrar_formato:
        print(u.migrate(a.forzar))
        return
    if u.ledger.get("formato", 1) != FORMATO:
        sys.exit(f"La bóveda tiene el formato {u.ledger.get('formato', 1)} y este actualizador escribe el {FORMATO}. "
                 "Corre antes: actualizar_boveda.py --boveda … --aplicar --migrar-formato (con el corpus que la bóveda ya tiene aplicado).")
    r = u.run()
    resumen = {k: (sum(len(x) for x in v.values()) if isinstance(v, dict) else (len(v) if isinstance(v, list) else v)) for k, v in r.items()}
    print(json.dumps({"modo": "aplicado" if a.aplicar else "simulación", "completo": r["completo"], "resumen": resumen, "detalle": r},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
