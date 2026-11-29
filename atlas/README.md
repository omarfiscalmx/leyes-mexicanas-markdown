# Arcane Atlas: actualización de las leyes

Esta copia del repositorio alimenta la carpeta `14 Legislación` de la bóveda de Obsidian **Arcane Atlas**.

## Cómo funciona
1. **Cada lunes**, el flujo `.github/workflows/actualizar.yml` revisa la compilación de leyes federales vigentes de la Cámara de Diputados, baja solo las leyes reformadas, las convierte con los scripts de este repositorio y guarda el resultado. También deja `revision.json` con el resultado de la revisión.
2. **Cada mes**, una tarea programada de Claude descarga esta copia y corre:

   ```bash
   python3 atlas/actualizar_boveda.py --boveda "/ruta/a/Arcane Atlas" --aplicar
   ```

   Sin `--aplicar` solo simula y muestra lo que cambiaría. Con `--max-segundos 140` se detiene limpiamente antes de ese tiempo y, al correr otra vez el mismo comando, sigue donde se quedó hasta decir `"completo": true`.

## Qué cambia en la bóveda
- En cada nota de artículo solo se reescribe el texto que está entre las marcas `%% inicio del texto oficial … %%` y `%% fin del texto oficial %%`. Los comentarios de Omar, fuera de las marcas, no se tocan.
- Si el texto entre las marcas se editó a mano, la nota no se sobrescribe y queda en la bitácora.
- El texto anterior se guarda al final de la nota, plegado y con su fecha del DOF, y la propiedad `texto_actualizado` lleva la fecha del cambio.
- Se crean las notas de los artículos y las leyes nuevas; las leyes abrogadas pasan a `14 Legislación/10 Abrogadas`.
- Las leyes que Omar agrega a la nota «Leyes con nota por artículo» pasan de texto completo a una nota por artículo.
- Las leyes anuales (LIF, PEF) no se mueven a abrogadas cuando termina su ejercicio: sus notas se conservan y la del nuevo ejercicio entra en su propia carpeta (por ejemplo, `LIF/2027`).
- Cada actualización con cambios deja una bitácora en `10 Calendario/04 Bitácora`.

La bóveda guarda en `.atlas/leyes.json` qué versión de cada ley tiene aplicada.

## Si cambia render.py
`render.py` decide cómo se escribe cada bloque y cómo se detecta un cambio. Si se modifica, sube `FORMATO` en `actualizar_boveda.py` y corre una vez, con el mismo corpus que la bóveda ya tiene aplicado:

```bash
python3 atlas/actualizar_boveda.py --boveda "/ruta/a/Arcane Atlas" --aplicar --migrar-formato
```

Reescribe los bloques que vienen del corpus y recalcula las huellas sin reportar reformas. Mientras la bóveda tenga otro formato, la actualización normal se detiene y lo avisa.

## Archivos
- `atlas/render.py`: genera el texto de las notas igual que el armado original de la bóveda. Se genera desde los scripts de la bóveda; no se edita a mano.
- `atlas/actualizar_boveda.py`: aplica los cambios a la bóveda. Solo usa la biblioteca estándar de Python.
- `.github/scripts/revision.py`: escribe `revision.json`.

## Notas
- Los runners de GitHub pueden quedar bloqueados por la Cámara de Diputados. Si pasa, `revision.json` lo dice y la tarea mensual lo avisa; mientras tanto, la ley reformada se puede procesar desde su PDF.
- El texto de las leyes es de dominio público. El código original es de Joshua Pozos, con licencia MIT.
