#!/usr/bin/env python3
"""LuckyDevil · actualiza datos.json (versión 4: sin API de pago).

  python actualizar_datos.py --auto     # lo que ejecuta GitHub Actions

Fuentes, en orden, todas gratuitas:
  1. SELAE oficial: servicio JSON de loteriasyapuestas.es (buscadorSorteos).
     Ojo: SELAE bloquea algunas IP de centros de datos con 403; si pasa,
     se cae automáticamente a la fuente siguiente.
  2. Conjuntos de datos públicos actualizados a diario:
       primitiva    -> github.com/lottopredictions/lottery-results (CSV, CC BY 4.0)
       bonoloto     -> página pública de loteriasapi.com (últimos sorteos) y
                  github.com/danielMigales/BonolotoGPT (draws.json, año en curso)
       euromillones -> github.com/daowa89/lottery-archive (CSV)
       eurodreams   -> juhuj.com (JSON, último sorteo)
  3. loteriasapi.com solo si existe LOTERIAS_API_KEY y aún falta el sorteo.

Importa también los CSV que subas a la raíz del repositorio con el nombre
del juego al principio (por ejemplo «Primitiva - 2013 a 202X.csv»).
"""
import argparse, datetime as dt, json, os, re, urllib.request
from zoneinfo import ZoneInfo
CFG = {'primitiva': (6, 49), 'bonoloto': (6, 49), 'euromillones': (5, 50), 'eurodreams': (6, 40)}
PRIM = ('primitiva', 'bonoloto')  # mismo formato: [fecha, números, complementario, reintegro]
DRAW = {'primitiva': ([0, 3, 5], 22 * 60 + 15), 'bonoloto': ([0, 1, 2, 3, 4, 5, 6], 22 * 60 + 15),  # lunes=0 ... domingo=6
        'euromillones': ([1, 4], 22 * 60 + 30), 'eurodreams': ([0, 3], 21 * 60 + 15)}
SELAE_ID = {'primitiva': 'LAPR', 'bonoloto': 'BONO', 'euromillones': 'EMIL', 'eurodreams': 'EDMS'}
DATE = re.compile(r'(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4})')

def http(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; LuckyDevilBot/1.0)', **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r: return r.read().decode('utf-8', 'ignore')

def valid(g, e):
    n, m = CFG[g]
    if not (isinstance(e, list) and len(e) >= 3 and re.match(r'\d{4}-\d{2}-\d{2}$', str(e[0]))): return False
    a = e[1]
    if not (isinstance(a, list) and len(a) == n and all(isinstance(x, int) and 1 <= x <= m for x in a) and len(set(a)) == n): return False
    if g == 'euromillones': return isinstance(e[2], list) and len(e[2]) == 2 and all(isinstance(x, int) and 1 <= x <= 12 for x in e[2]) and e[2][0] != e[2][1]
    if g == 'eurodreams': return isinstance(e[2], int) and 1 <= e[2] <= 5
    return True

def parse_csv(g, text):
    n, m = CFG[g]; out = {}
    for line in text.lstrip('\ufeff').splitlines():
        mt = DATE.search(line)
        if not mt: continue
        d = mt.group(1)
        if not re.match(r'\d{4}', d):
            a, b, y = re.split(r'[/-]', d); d = f'{y}-{int(b):02d}-{int(a):02d}'
        v = [int(x) for x in re.findall(r'\d+', line[mt.end():])]; nums, e = v[:n], v[n:]
        if g in PRIM: ent = [d, sorted(nums), e[0] if e and 1 <= e[0] <= 49 else None, e[1] if len(e) > 1 and 0 <= e[1] <= 9 else None]
        elif g == 'euromillones': ent = [d, sorted(nums), sorted(e[:2])]
        else: ent = [d, sorted(nums), e[0] if e else 0]
        if valid(g, ent): out[d] = ent
    return list(out.values())

# ---------- 1. SELAE oficial ----------
def src_selae(g, desde):
    """Sorteos celebrados desde el día siguiente al último guardado hasta hoy.
    Formatos de 'combinacion': primitiva/bonoloto '03 - 23 - ... C(25) R(6)',
    euromillones '11 - 19 - 25 - 43 - 50 - 02 - 06' (5 + 2 estrellas),
    eurodreams '06 - 12 - ... C(1)'."""
    ini = (dt.date.fromisoformat(desde) + dt.timedelta(days=1)).strftime('%Y%m%d') if desde else '20200101'
    fin = dt.date.today().strftime('%Y%m%d')
    url = (f'https://www.loteriasyapuestas.es/servicios/buscadorSorteos?game_id={SELAE_ID[g]}'
           f'&celebrados=true&fechaInicioInclusiva={ini}&fechaFinInclusiva={fin}')
    out = []
    for s in json.loads(http(url)):
        fecha, comb = str(s.get('fecha_sorteo', ''))[:10], str(s.get('combinacion', ''))
        if g in PRIM:
            mt = re.match(r'([\d\s-]+)C\((\d+)\)\s*R\((\d+)\)', comb)
            if not mt: continue
            ent = [fecha, sorted(int(x) for x in mt.group(1).split('-')), int(mt.group(2)), int(mt.group(3))]
        elif g == 'euromillones':
            v = [int(x) for x in comb.split('-')]
            if len(v) != 7: continue
            ent = [fecha, sorted(v[:5]), sorted(v[5:])]
        else:
            mt = re.match(r'([\d\s-]+)C\((\d+)\)', comb)
            if not mt: continue
            ent = [fecha, sorted(int(x) for x in mt.group(1).split('-')), int(mt.group(2))]
        if valid(g, ent): out.append(ent)
    return out

# ---------- 2. conjuntos de datos públicos ----------
def src_primitiva():
    # CSV diario de lotto-predictions.com (CC BY 4.0): draw_number,draw_date,n1..n6,complementario,reintegro,...
    # parse_csv no sirve aquí porque el primer número de la línea es draw_number; se parsea por columnas.
    out = []
    for line in http('https://raw.githubusercontent.com/lottopredictions/lottery-results/main/data/la-primitiva-results.csv').splitlines()[1:]:
        c = line.split(',')
        if len(c) < 10: continue
        ent = [c[1], sorted(int(x) for x in c[2:8]), int(c[8]), int(float(c[9])) if c[9] else None]
        if valid('primitiva', ent): out.append(ent)
    return out

def src_bonoloto():
    d = json.loads(http('https://raw.githubusercontent.com/danielMigales/BonolotoGPT/main/data/draws.json'))
    return [[x['date'], sorted(x['numbers']), x.get('complementario'), x.get('reintegro')] for x in d.get('draws', [])]

def src_bonoloto_web():
    # Página pública gratuita de loteriasapi.com: lleva incrustados en JSON los
    # últimos sorteos (fecha, combinación, complementario y reintegro) y se
    # actualiza minutos después del sorteo, antes que el dataset de GitHub.
    html = http('https://loteriasapi.com/resultados/bonoloto')
    out = []
    for fecha, nums, comp, reint in re.findall(
            r'"drawDate":"(\d{4}-\d{2}-\d{2})"[^}]*?"combination":\[([\d,]+)\],"complementario":(\d+),"reintegro":(\d+)', html):
        ent = [fecha, sorted(int(x) for x in nums.split(',')), int(comp), int(reint)]
        if valid('bonoloto', ent) and ent not in out: out.append(ent)
    return out

def src_eurodreams():
    d = json.loads(http('https://juhuj.com/api/derniers-tirages.json'))['games']['eurodreams']
    return [[d['date'], sorted(int(x) for x in d['balls']), int(d['extras'][0])]]

def src_euromillones():
    return parse_csv('euromillones', http('https://raw.githubusercontent.com/daowa89/lottery-archive/main/eu/euromillions/results.csv'))

SRC = {'primitiva': [src_primitiva], 'bonoloto': [src_bonoloto_web, src_bonoloto],
       'euromillones': [src_euromillones], 'eurodreams': [src_eurodreams]}

# ---------- 3. API de pago (solo último recurso, si hay clave) ----------
def find(obj, rx, kind):
    """Busca en cualquier nivel una clave que case con rx. kind='num' devuelve un entero; kind='list' una lista de enteros."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if re.search(rx, str(k), re.I):
                if kind == 'num' and not isinstance(v, (dict, list)) and str(v).strip().isdigit(): return int(v)
                if kind == 'list' and isinstance(v, list) and v and all(str(x).strip().isdigit() for x in v): return [int(x) for x in v]
        for v in obj.values():
            r = find(v, rx, kind)
            if r is not None: return r
    elif isinstance(obj, list):
        for v in obj:
            r = find(v, rx, kind)
            if r is not None: return r

def api_latest(g, key):
    d = (json.loads(http(f'https://api.loteriasapi.com/api/v1/results/{g}/latest', {'X-API-Key': key})).get('data')) or {}
    if d.get('status') not in (None, 'COMPLETED'): print('  API: el último sorteo aún no está cerrado'); return []
    nums = sorted(int(x) for x in d.get('combination', [])); rd = d.get('resultData') or {}; date = str(d.get('drawDate', ''))[:10]
    if g in PRIM: ent = [date, nums, find(rd, 'compl', 'num'), find(rd, 'reint|refund', 'num')]
    elif g == 'euromillones': ent = [date, nums, sorted(find(d, 'estrella|star', 'list') or [])]
    else: ent = [date, nums, find(d, 'dream|sue', 'num') or 0]
    if not valid(g, ent): print('  API devolvió datos que no encajan:', json.dumps({k: v for k, v in d.items() if k not in ('prizes', 'prizeBreakdown')}, ensure_ascii=False)[:700])
    return [ent]

def csv_de(g):
    import glob
    return sorted(f for f in glob.glob('*.csv') + glob.glob('csv/*.csv') if os.path.basename(f).lower().startswith(g))

def expected(g, now):
    days, mins = DRAW[g]; d = now
    if not (d.weekday() in days and d.hour * 60 + d.minute >= mins): d -= dt.timedelta(days=1)
    while d.weekday() not in days: d -= dt.timedelta(days=1)
    return d.date().isoformat()

def add(cur, nuevos, g):
    k = 0
    for e in nuevos:
        if valid(g, e) and e[0] not in cur: cur[e[0]] = e; k += 1
    return k

def auto(feed, key, now=None):
    now = now or dt.datetime.now(ZoneInfo('Europe/Madrid'))
    for g in CFG:
        cur = {e[0]: e for e in feed.get(g, [])}
        for ruta in csv_de(g):  # cualquier CSV cuyo nombre empiece por el juego, p. ej. «Primitiva - 1985 a 2012.csv»
            try: print(f'{g}: CSV «{ruta}»: {add(cur, parse_csv(g, open(ruta, encoding="utf-8", errors="ignore").read()), g)} nuevos')
            except Exception as ex: print(f'{g}: CSV «{ruta}» falló ({ex})')
        feed[g] = sorted(cur.values(), key=lambda e: e[0])
        exp = expected(g, now); last = max(cur) if cur else ''
        if last >= exp: print(f'{g}: al día ({last}, {len(cur)} sorteos)'); continue
        print(f'{g}: falta el sorteo del {exp} (último guardado: {last or "ninguno"})')
        fuentes = [('SELAE oficial', lambda g=g, last=last: src_selae(g, last))]
        fuentes += [(f'datos públicos {i + 1}', fn) for i, fn in enumerate(SRC[g])]
        if key: fuentes.append(('API', lambda g=g: api_latest(g, key)))
        for nombre, fn in fuentes:
            try:
                n = add(cur, fn(), g); print(f'  {nombre}: {n} nuevos')
                if cur and max(cur) >= exp: break
            except Exception as ex: print(f'  {nombre}: falló ({type(ex).__name__}: {ex})')
        feed[g] = sorted(cur.values(), key=lambda e: e[0])
        if not cur or max(cur) < exp:
            print(f'  AVISO: {g} sigue sin el sorteo del {exp}; se reintentará en la próxima ejecución')

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--auto', action='store_true'); ap.add_argument('--salida', default='datos.json'); a = ap.parse_args()
    key = os.environ.get('LOTERIAS_API_KEY', '')
    old = json.load(open(a.salida, encoding='utf-8')) if os.path.exists(a.salida) else {'v': 1}
    feed = json.loads(json.dumps(old)); auto(feed, key)
    if any(feed.get(g) != old.get(g) for g in CFG): feed['actualizado'] = dt.date.today().isoformat()
    json.dump(feed, open(a.salida, 'w', encoding='utf-8'), separators=(',', ':'))
    print('Guardado', a.salida, '|', ', '.join(f'{g}={len(feed.get(g, []))}' for g in CFG))

if __name__ == '__main__': main()
