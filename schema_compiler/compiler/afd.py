
from __future__ import annotations
import re
import json
import argparse
import ast
import sys
from pathlib import Path
import warnings
from .conversor_afd import latex_table_to_afd

_EXPECT_RE = re.compile(r'\|(?:\s*)(ACEPTA|RECHAZA|1|0)\s*$', re.IGNORECASE)
WS_DECODE = {
    '␠': ' ',      # U+2420 -> space
    '␉': '\t',     # U+2409 -> tab
    '␊': '\n',     # U+240A -> LF
    '␍': '\r',     # U+240D -> CR
}
EPSILON_TOKENS = {'ε', '<ε>', '<EPSILON>', '<EMPTY>', '∅'}

class AFD:
    def __init__(self, Q, sigma, delta, q0, F, alfabetos=None,finales_a_token=None):
        """
        Inicializa un AFD con sus componentes formales.

        Parámetros:
            - Q: conjunto de estados (list o set)
            - sigma: alfabeto de entrada (list o set)
            - delta: función de transición (diccionario: (estado, símbolo) -> estado)
            - q0: estado inicial
            - F: conjunto de estados finales (list o set)
            - alfabetos: dict {nombre_simbolo: set(caracteres)} que define
                qué caracteres concretos representa cada símbolo abstracto.
                Ej: {"q": {'"'}, "H": set("0123456789ABCDEFabcdef"), ...}
        """
        self.Q = set(Q)
        self.sigma = set(sigma)
        self.delta = delta
        self.q0 = q0
        self.F = set(F)
        self.alfabetos = {k: set(v) for k, v in (alfabetos or {}).items()}

        assert q0 in self.Q, "El estado inicial debe pertenecer a Q"
        assert self.F.issubset(self.Q), "Los estados finales deben pertenecer a Q"

        # Validar solo transiciones definidas (AFD parcial permitido)
        for (estado, simbolo), destino in self.delta.items():
            assert estado in self.Q, f"Estado origen inválido: {estado}"
            assert simbolo in self.sigma, f"Símbolo inválido: {simbolo}"
            assert destino in self.Q, f"Transición inválida: ({estado}, {simbolo}) -> {destino}"

        # Si hay alfabetos, validar que cada símbolo abstracto tenga definición o sea literal
        # y que no haya solapamientos (un carácter concreto debe pertenecer a un único símbolo)
        if self.alfabetos:
            for s in self.sigma:
                if s not in self.alfabetos:
                    warnings.warn(
                        f"WARNING: El símbolo abstracto '{s}' no tiene alfabeto "
                        f"definido. Se tomará como literal.",
                        UserWarning,
                        stacklevel=2,
                    )
            vistos = {}
            for nombre, chars in self.alfabetos.items():
                for c in chars:
                    if c in vistos:
                        raise ValueError(
                            f"El carácter '{c}' aparece en '{vistos[c]}' y en '{nombre}'. "
                            f"Los alfabetos simbólicos deben ser disjuntos."
                        )
                    vistos[c] = nombre
        self.finales_a_token = dict(finales_a_token or {})

    def to_dict(self):
        d = {
            "Q":     sorted(self.Q),
            "F":     sorted(self.F),
            "q0":    self.q0,
            "sigma": sorted(self.sigma),
            "delta": [[q, s, dst] for (q, s), dst in self.delta.items()],
            "alfabetos": (
                {k: sorted(v) for k, v in self.alfabetos.items()}
                if self.alfabetos else None
            ),
        }
        if self.finales_a_token:                      # ← nuevo
            d["finales_a_token"] = dict(self.finales_a_token)
        return d

    @classmethod
    def from_dict(cls, data):
        Q     = set(data["Q"])
        F     = set(data["F"])
        q0    = data["q0"]
        sigma = set(data["sigma"])
        delta = {(q, s): d for q, s, d in data["delta"]}
        alf_raw = data.get("alfabetos")
        alfabetos = ({k: set(v) for k, v in alf_raw.items()} if alf_raw else None)
        fat = data.get("finales_a_token")             # ← nuevo
        return cls(Q, sigma, delta, q0, F, alfabetos, finales_a_token=fat)

    def guardar_json(self, path) -> None:
        Path(path).write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @staticmethod
    def _estados_muertos(afd):
        """Estados desde los que NO se puede alcanzar ningún F."""
        reverse = {}
        for (q, s), dst in afd.delta.items():
            reverse.setdefault(dst, set()).add(q)
        vivos = set(afd.F)
        stack = list(afd.F)
        while stack:
            x = stack.pop()
            for p in reverse.get(x, ()):
                if p not in vivos:
                    vivos.add(p)
                    stack.append(p)
        return afd.Q - vivos


    @staticmethod
    def _subset_construction(nfa_delta, epsilon, new_q0, finales, sigma,
                             naming=None, finales_nfa_a_token=None):
        """
        finales_nfa_a_token: dict {nfa_final_state: token_name}.
            Si se provee, se construye self.finales_a_token en el resultado.
        """
        def e_closure(states):
            stack, seen = list(states), set(states)
            while stack:
                s = stack.pop()
                for n in epsilon.get(s, ()):
                    if n not in seen:
                        seen.add(n); stack.append(n)
            return frozenset(seen)

        inicio = e_closure({new_q0})
        visitados = {inicio}
        delta_dfa = {}
        F_dfa = {inicio} if inicio & finales else set()
        cola = [inicio]
        while cola:
            sub = cola.pop()
            for sym in sigma:
                nxt = {nfa_delta[(st, sym)] for st in sub if (st, sym) in nfa_delta}
                if not nxt:
                    continue
                cerr = e_closure(nxt)
                if cerr not in visitados:
                    visitados.add(cerr)
                    cola.append(cerr)
                    if cerr & finales:
                        F_dfa.add(cerr)
                delta_dfa[(sub, sym)] = cerr

        # ── Nombres ──
        if naming is not None:
            nombres = {s: naming(s, s == inicio) for s in visitados}
        else:
            nombres = {s: f"q{i}" for i, s in enumerate(
                sorted(visitados, key=lambda s: (len(s), sorted(s))))}

        # Desambiguar colisiones
        from collections import Counter
        seen = Counter()
        nombres_final = {}
        for s in [inicio] + [x for x in visitados if x != inicio]:
            b = nombres[s]
            nombres_final[s] = f"{b}_{seen[b]}" if seen[b] else b
            seen[b] += 1

        delta_final = {(nombres_final[s], sym): nombres_final[d]
                       for (s, sym), d in delta_dfa.items()}
        resultado = AFD(
            set(nombres_final.values()), sigma, delta_final,
            nombres_final[inicio],
            {nombres_final[s] for s in F_dfa},
        )

        # ── Construir finales_a_token ──
        if finales_nfa_a_token:
            mapa = {}
            for sub, nombre in nombres_final.items():
                if sub not in F_dfa:
                    continue
                tokens = {finales_nfa_a_token[s] for s in sub
                          if s in finales_nfa_a_token}
                if not tokens:
                    continue
                if len(tokens) > 1:
                    warnings.warn(
                        f"Estado final '{nombre}' representa varios tokens "
                        f"{sorted(tokens)}; se elige '{min(tokens)}'.",
                        UserWarning, stacklevel=3,
                    )
                mapa[nombre] = min(tokens)
            resultado.finales_a_token = mapa

        return resultado

    @staticmethod
    def _make_namer(afds_prefijados, prefijo="A"):
        """
        Devuelve naming(subset, es_inicio) -> str.
        - inicio -> 'q0'
        - solo muertos -> 'q_e'
        - 1 solo vivo -> nombre sin prefijo (si no colisiona)
        - varios vivos -> 's_<a>_<b>'
        """
        muertos = set()
        for a in afds_prefijados:
            muertos |= AFD._estados_muertos(a)
        from collections import Counter
        base_count = Counter()
        for a in afds_prefijados:
            for q in a.Q:
                base_count[q] += 1

        def naming(subset, es_inicio):
            if es_inicio:
                return "q0"
            if subset and all(s in muertos for s in subset):
                return "q_e"
            vivos = [s for s in subset if s not in muertos]
            if len(vivos) == 1:
                s = vivos[0]
                # s = "A<i>_<base>"
                if s.startswith(prefijo) and "_" in s:
                    base = s.split("_", 1)[1]
                    if base_count[base] == 1:
                        return base
                return s
            return "s_" + "_".join(sorted(vivos)[:2])[:40]

        return naming

    @classmethod
    def cargar_json(cls, path) -> AFD:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)

    def clasificar(self, estado: str):
            """Token que representa 'estado', o None si no es final."""
            return self.finales_a_token.get(estado)
    @staticmethod
    def concatenacion(*afds,nombres_inteligentes=True, renombrar=True, expandir=True):
        """
        Concatena AFDs: L(res) = L(A1)·L(A2)·…·L(An).
        - Requiere que los estados sean disjuntos (auto-renombra con WARNING por defecto).
        - Devuelve un AFD parcial válido (subset construction con ε-closure).
        """
        if not afds:
            raise ValueError("Se requiere al menos un AFD para concatenar.")
        if len(afds) == 1:
            return afds[0]

        # ── 1) Disjunción de estados ──
        hay_colision = False
        for i in range(len(afds)):
            for j in range(i):
                if afds[i].Q & afds[j].Q:
                    hay_colision = True
                    break
            if hay_colision:
                break

        if hay_colision:
            if not renombrar:
                raise ValueError(
                    "Los AFDs comparten estados y renombrar=False. "
                    f"Colisiones: {[(i, j) for i in range(len(afds))
                                     for j in range(i)
                                     if afds[i].Q & afds[j].Q]}"
                )
            warnings.warn(
                "Los AFDs comparten estados; se renombrarán con prefijo A{i}_.",
                UserWarning, stacklevel=2,
            )
            prefijos = [f"A{i}_" for i in range(len(afds))]
        else:
            prefijos = ["" for _ in afds]

        # ── 2) Renombrar AFDs ──
        renombrados = []
        for i, afd in enumerate(afds):
            p = prefijos[i]
            if p:
                new_Q     = {f"{p}{q}" for q in afd.Q}
                new_delta = {(f"{p}{q}", s): f"{p}{d}" for (q, s), d in afd.delta.items()}
                new_q0    = f"{p}{afd.q0}"
                new_F     = {f"{p}{f}" for f in afd.F}
                renombrados.append(AFD(new_Q, afd.sigma, new_delta, new_q0, new_F, afd.alfabetos))
            else:
                renombrados.append(afd)

        # ── 3) Construir NFA concatenado ──
        if expandir:
            renombrados = [AFD._expandir_a_concreto(a) for a in renombrados]
        new_sigma = set()
        for afd in renombrados:
            new_sigma |= afd.sigma

        nfa_delta = {}
        for afd in renombrados:
            nfa_delta.update(afd.delta)

        # ε-transiciones: finales de Ai -> inicio de Ai+1
        epsilon = {}
        for i in range(len(renombrados) - 1):
            for f in renombrados[i].F:
                epsilon.setdefault(f, set()).add(renombrados[i + 1].q0)

        new_q0 = renombrados[0].q0
        finales_reales = set(renombrados[-1].F)   # solo finales del último

        if any(not afd.F for afd in renombrados):
            warnings.warn(
                "Algún AFD tiene F=∅; el lenguaje concatenado será vacío.",
                UserWarning, stacklevel=2,
            )

        # ── 4-6) Subset construction con nombres semánticos ──
        naming = AFD._make_namer(renombrados) if nombres_inteligentes else None
        resultado = AFD._subset_construction(
            nfa_delta,
            epsilon,
            new_q0,
            finales_reales,
            new_sigma,
            naming=naming,
        )

        if expandir:
            return resultado

        # ── FALLBACK (expandir=False): unir alfabetos ──
        alfabetos_res = {}
        for afd in renombrados:
            for k, v in (afd.alfabetos or {}).items():
                if k in alfabetos_res and alfabetos_res[k] != v:
                    warnings.warn(
                        f"Alfabeto '{k}' definido de forma distinta en varios AFDs; "
                        f"se unen los conjuntos.",
                        UserWarning, stacklevel=2,
                    )
                    alfabetos_res[k] |= v
                else:
                    alfabetos_res.setdefault(k, set()).update(v)

        return AFD(
            resultado.Q, resultado.sigma, resultado.delta,
            resultado.q0, resultado.F, alfabetos_res or None,
        )

    @staticmethod
    def _renombrar_afds(afds, renombrar):
        """Disjunción de estados con prefijo A{i}_ (o ValueError si renombrar=False)."""
        hay_colision = any(
            afds[i].Q & afds[j].Q
            for i in range(len(afds)) for j in range(i)
        )
        if not hay_colision:
            return list(afds)
        if not renombrar:
            raise ValueError(
                "Los AFDs comparten estados y renombrar=False. "
                f"Colisiones: {[(i, j) for i in range(len(afds))
                                 for j in range(i) if afds[i].Q & afds[j].Q]}"
            )
        warnings.warn("Los AFDs comparten estados; se renombran con A{i}_.",
                      UserWarning, stacklevel=3)
        out = []
        for i, a in enumerate(afds):
            p = f"A{i}_"
            out.append(AFD(
                {f"{p}{q}" for q in a.Q},
                a.sigma,
                {(f"{p}{q}", s): f"{p}{d}" for (q, s), d in a.delta.items()},
                f"{p}{a.q0}",
                {f"{p}{f}" for f in a.F},
                a.alfabetos,
            ))
        return out

    @staticmethod
    def union(*afds, renombrar=True, expandir=True,
              nombres_inteligentes=True, nombres=None):
        """L(res) = L(A0) ∪ L(A1) ∪ … ∪ L(An)."""
        if not afds:
            raise ValueError("Se requiere al menos un AFD.")
        if len(afds) == 1:
            return afds[0]
        if nombres is not None and len(nombres) != len(afds):
            raise ValueError("'nombres' debe tener la misma longitud que 'afds'")

        ren = AFD._renombrar_afds(afds, renombrar)
        if expandir:
            ren = [AFD._expandir_a_concreto(a) for a in ren]

        new_q0 = "__UNION_START__"
        epsilon = {new_q0: {a.q0 for a in ren}}
        nfa_delta, sigma, finales = {}, set(), set()
        finales_nfa_a_token = {}

        for i, a in enumerate(ren):
            nfa_delta.update(a.delta)
            sigma |= a.sigma
            for f in a.F:
                finales.add(f)
                if nombres is not None:
                    finales_nfa_a_token.setdefault(f, nombres[i])

        naming = AFD._make_namer(ren) if nombres_inteligentes else None
        return AFD._subset_construction(
            nfa_delta, epsilon, new_q0, finales, sigma,
            naming=naming,
            finales_nfa_a_token=finales_nfa_a_token if nombres else None,
        )

    @staticmethod
    def clausura_kleene(afd, cero=True, nombres_inteligentes=True):
        if afd.alfabetos:
            afd = AFD._expandir_a_concreto(afd)

        new_q0 = "__KLEENE_START__"
        epsilon = {new_q0: {afd.q0}}
        for f in afd.F:
            epsilon.setdefault(f, set()).add(afd.q0)
        finales = set(afd.F) | ({new_q0} if cero else set())

        naming = (AFD._make_namer([afd]) if nombres_inteligentes else None)
        return AFD._subset_construction(
            afd.delta, epsilon, new_q0, finales, afd.sigma, naming=naming
        )


    @staticmethod
    def lexer(*afds, nombres=None, renombrar=True, nombres_inteligentes=True):
        """
        AFD que reconoce (L(A0) ∪ L(A1) ∪ …)* y anota qué token emite cada
        estado final (via self.finales_a_token).

        nombres: list[str] | None — nombre del token para cada AFD.
                 Default: ["T0", "T1", …].
        """
        if not afds:
            raise ValueError("Se requiere al menos un AFD.")
        if nombres is None:
            nombres = [f"T{i}" for i in range(len(afds))]
        if len(nombres) != len(afds):
            raise ValueError("'nombres' debe tener la misma longitud que 'afds'")

        # ── Renombrar + expandir ──
        ren = AFD._renombrar_afds(afds, renombrar)
        ren = [AFD._expandir_a_concreto(a) for a in ren]

        # ── NFA: start global S + Kleene ──
        S = "__LEX_START__"
        epsilon = {S: {a.q0 for a in ren}}
        nfa_delta, sigma, finales_nfa = {}, set(), set()
        finales_nfa_a_token = {}
        for i, a in enumerate(ren):
            nfa_delta.update(a.delta)
            sigma |= a.sigma
            for f in a.F:
                finales_nfa.add(f)
                epsilon.setdefault(f, set()).add(S)         # kleene
                finales_nfa_a_token.setdefault(f, nombres[i])

        # ── Subset construction + mapa de tokens ──
        naming = AFD._make_namer(ren) if nombres_inteligentes else None
        return AFD._subset_construction(
            nfa_delta, epsilon, S, finales_nfa, sigma,
            naming=naming,
            finales_nfa_a_token=finales_nfa_a_token,
        )

    def procesar(self, palabra):
        estado_actual = self.q0
        print(f"\n{'='*50}")
        print(f"Procesando palabra: '{palabra}'")
        print(f"Estado inicial: {estado_actual}")
        print("-" * 50)

        for i, simbolo in enumerate(palabra):
            if simbolo not in self.sigma:
                print(f"Símbolo '{simbolo}' no pertenece al alfabeto {self.sigma}")
                return False

            # Verificar si existe transición definida
            if (estado_actual, simbolo) not in self.delta:
                print(f"No hay transición definida δ({estado_actual}, {simbolo})")
                print("-" * 50)
                print(f"Palabra rechazada: transición indefinida en el paso {i+1}")
                return False

            estado_siguiente = self.delta[(estado_actual, simbolo)]
            print(f"Paso {i+1}: δ({estado_actual}, {simbolo}) = {estado_siguiente}")
            estado_actual = estado_siguiente

        print("-" * 50)
        aceptada = estado_actual in self.F
        if aceptada:
            print(f"Palabra aceptada: terminó en estado final {estado_actual}")
        else:
            print(f"Palabra rechazada: terminó en estado {estado_actual} (no es final)")

        return aceptada

    def acepta(self, palabra):
        estado_actual = self.q0
        for simbolo in palabra:
            if simbolo not in self.sigma:
                return False
            if (estado_actual, simbolo) not in self.delta:
                return False
            estado_actual = self.delta[(estado_actual, simbolo)]
        return estado_actual in self.F

    @staticmethod
    def _expandir_a_concreto(afd):
        """DFA sobre alfabetos abstractos -> DFA sobre caracteres concretos."""
        new_delta, new_sigma = {}, set()
        for (q, sym), dst in afd.delta.items():
            if sym in afd.alfabetos:
                for c in afd.alfabetos[sym]:
                    new_delta[(q, c)] = dst
                    new_sigma.add(c)
            else:
                new_delta[(q, sym)] = dst     # símbolo literal (sin alfabeto)
                new_sigma.add(sym)
        return AFD(afd.Q, new_sigma, new_delta, afd.q0, afd.F, alfabetos=None)

    def simbolo_para_caracter(self, caracter):
        """
        Devuelve el símbolo abstracto al que pertenece 'caracter', o el
        propio carácter (como literal) si no pertenece a ningún alfabeto.
        """
        for nombre, chars in self.alfabetos.items():
            if caracter in chars:
                return nombre
        return caracter

    def procesar_con_alfabetos(self, palabra):
        estado_actual = self.q0
        print(f"\n{'='*50}")
        print(f"Procesando palabra con alfabetos: '{palabra}'")
        print(f"Estado inicial: {estado_actual}")
        print("-" * 50)

        for i, caracter in enumerate(palabra):
            simbolo = self.simbolo_para_caracter(caracter)
            abstracto = simbolo in self.alfabetos and caracter in self.alfabetos[simbolo]
            etiqueta = (f"símbolo abstracto '{simbolo}'" if abstracto
                        else f"literal '{simbolo}'")
            print(f"Paso {i+1}: carácter '{caracter}' -> {etiqueta}")

            if (estado_actual, simbolo) not in self.delta:
                print(f"   No hay transición δ({estado_actual}, {simbolo})")
                print("-" * 50)
                print("Palabra rechazada: transición indefinida")
                return False

            estado_siguiente = self.delta[(estado_actual, simbolo)]
            print(f"   δ({estado_actual}, {simbolo}) = {estado_siguiente}")
            estado_actual = estado_siguiente

        print("-" * 50)
        aceptada = estado_actual in self.F
        print(f"Palabra {'aceptada' if aceptada else 'rechazada'} "
              f"(estado final: {estado_actual})")
        return aceptada


    def acepta_con_alfabetos(self, palabra):
        estado_actual = self.q0
        for caracter in palabra:
            simbolo = self.simbolo_para_caracter(caracter)
            if (estado_actual, simbolo) not in self.delta:
                return False
            estado_actual = self.delta[(estado_actual, simbolo)]
        return estado_actual in self.F

    def lenguaje_ejemplos(self, longitud_maxima=5, usar_alfabetos=False, mostrar=20):
        import itertools

        aceptadas, rechazadas = [], []

        if usar_alfabetos and self.alfabetos:
            # Σ_efectivo = unión de caracteres + símbolos literales (los que no tienen alfabeto)
            sigma_efectivo = set()
            for chars in self.alfabetos.values():
                sigma_efectivo |= set(chars)
            for s in self.sigma:
                if s not in self.alfabetos and len(s) == 1:
                    sigma_efectivo.add(s)

            total = sum(len(sigma_efectivo) ** n
                        for n in range(1, longitud_maxima + 1))
            if total > 100_000:
                warnings.warn(
                    f"Se generarán {total} combinaciones; puede tardar. "
                    f"Considera reducir longitud_maxima.",
                    UserWarning, stacklevel=2,
                )

            for n in range(1, longitud_maxima + 1):
                for tup in itertools.product(sigma_efectivo, repeat=n):
                    palabra = ''.join(tup)
                    (aceptadas if self.acepta_con_alfabetos(palabra)
                                else rechazadas).append(palabra)
        else:
            # Modo clásico: iterar sobre símbolos (NO concatenar y volver a parsear)
            hay_multi = any(len(s) != 1 for s in self.sigma)
            sep = '·' if hay_multi else ''
            for n in range(1, longitud_maxima + 1):
                for simbolos in itertools.product(self.sigma, repeat=n):
                    estado = self.q0
                    ok = True
                    for s in simbolos:
                        if (estado, s) not in self.delta:
                            ok = False
                            break
                        estado = self.delta[(estado, s)]
                    aceptada = ok and estado in self.F
                    palabra = sep.join(simbolos)
                    (aceptadas if aceptada else rechazadas).append(palabra)

        print("\n" + "=" * 50)
        print(f"EJEMPLOS DE PALABRAS (longitud ≤ {longitud_maxima})")
        print(f"Modo: {'alfabetos' if usar_alfabetos and self.alfabetos else 'símbolos'}")
        print("=" * 50)
        print(f"Aceptadas ({len(aceptadas)}): {aceptadas[:mostrar]}")
        print(f"Rechazadas ({len(rechazadas)}): {rechazadas[:mostrar]}")
        if len(aceptadas) > mostrar or len(rechazadas) > mostrar:
            print(f"(Mostrando solo {mostrar} ejemplos por categoría)")

def _decode_caso(cadena: str, eof_char: str = '\x04') -> str:
    """Traduce marcadores visibles y tokens especiales a caracteres reales."""
    if cadena in EPSILON_TOKENS:
        return ''
    for vis, real in WS_DECODE.items():
        cadena = cadena.replace(vis, real)
    cadena = cadena.replace('<EOF>', eof_char).replace('␄', eof_char)
    return cadena

def _parse_linea(linea: str, raw: bool = True, eof_char: str = '\x04'):
    linea = linea.rstrip('\n')
    if not linea.strip() or linea.lstrip().startswith('#'):
        return None

    esperado = None
    m = _EXPECT_RE.search(linea)
    if m:
        tok = m.group(1).upper()
        esperado = True if tok in ('ACEPTA', '1') else False
        raw_txt = linea[:m.start()]
    else:
        raw_txt = linea

    # strip() quita SOLO whitespace real (no los marcadores ␠␉␊␍)
    raw_txt = raw_txt.strip()

    if not raw:
        try:
            cadena = ast.literal_eval(raw_txt)
            if not isinstance(cadena, str):
                cadena = raw_txt
        except Exception:
            cadena = raw_txt
    else:
        cadena = raw_txt

    cadena = _decode_caso(cadena, eof_char=eof_char)
    return cadena, esperado

def parsear_palabras_cli(raw_list):
    casos = []
    for raw in raw_list:
        try:
            item = _parse_linea(raw)
            if item is not None:
                casos.append(item)
        except ValueError as e:
            print(f"[AVISO] {raw!r}: {e}", file=sys.stderr)
    return casos

def parsear_alfabetos(raw_list):
    """
    raw_list: list[str] de la forma "simbolo:caracteres".
    Devuelve dict {simbolo_normalizado: set(caracteres)}.
    Los símbolos repetidos se unen (con aviso por stderr).
    """
    if not raw_list:
        return {}

    alfabetos: dict[str, set[str]] = {}
    for raw in raw_list:
        if ":" not in raw:
            raise ValueError(
                f"--alphabet {raw!r}: se esperaba 'simbolo:caracteres'"
            )
        simbolo_raw, chars_raw = raw.split(":", 1)
        simbolo = simbolo_raw          # misma normalización del AFD
        chars = set(chars_raw)

        if not simbolo:
            raise ValueError(f"--alphabet {raw!r}: símbolo vacío")
        if not chars:
            print(f"[AVISO] --alphabet {simbolo!r}: conjunto vacío",
                  file=sys.stderr)

        if simbolo in alfabetos:
            print(
                f"[AVISO] --alphabet {simbolo!r} repetido; uniendo conjuntos",
                file=sys.stderr,
            )
            alfabetos[simbolo] |= chars
        else:
            alfabetos[simbolo] = chars

    return alfabetos

def cargar_casos_desde_archivo(path: Path):
    casos = []
    for n, linea in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            item = _parse_linea(linea)
            if item is not None:
                casos.append(item)
        except ValueError as e:
            print(f"[AVISO] Línea {n}: {e}", file=sys.stderr)
    return casos

def _usa_alfabetos(afd) -> bool:
    return bool(getattr(afd, "alfabetos", None))


def _acepta(afd, palabra: str) -> bool:
    """Acepta/Rechaza usando el método que corresponda del AFD."""
    if _usa_alfabetos(afd):
        return afd.acepta_con_alfabetos(palabra)
    return afd.acepta(palabra)


def _procesar(afd, palabra: str) -> bool:
    """Igual pero con traza (imprime el recorrido por consola)."""
    if _usa_alfabetos(afd):
        return afd.procesar_con_alfabetos(palabra)
    return afd.procesar(palabra)

def ejecutar_pruebas(afd, casos, con_traza: bool = False) -> None:
    """
    casos: iterable de (cadena, esperado|None).
           esperado None -> solo muestra resultado (no cuenta como OK/FALLO).
    """
    print("=" * 60)
    print("PRUEBAS DEL AFD STRING")
    print("=" * 60)

    errores = comparadas = 0

    for cadena, esperado in casos:
        aceptada = _acepta(afd, cadena)

        if esperado is None:
            etiqueta = "----"
        else:
            comparadas += 1
            ok = (aceptada == esperado)
            errores += 0 if ok else 1
            etiqueta = "OK" if ok else "FALLO"

        esperado_str = "-" if esperado is None else ("ACEPTADA" if esperado else "RECHAZADA")
        print(
            f"[{etiqueta}] {cadena!r} | "
            f"Esperado: {esperado_str:<8} | "
            f"Obtenido: {'ACEPTADA' if aceptada else 'RECHAZADA'}"
        )
        if con_traza:
            _procesar(afd, cadena)   # imprime la traza completa

    print("-" * 60)
    print(f"Total de pruebas: {len(casos)}")
    if comparadas:
        print(f"Con esperado:     {comparadas}")
        print(f"Correctas:        {comparadas - errores}")
        print(f"Fallidas:         {errores}")

# ───────────────────────── Interactivo ─────────────────────────
def modo_interactivo(afd) -> None:
    print("\nEvaluador interactivo del AFD STRING")
    print("Introduce una cadena (literal Python: '\\n', \"\\u00AF\", ...).")
    print("Comandos: 'traza' (alterna), 'salir'.")

    con_traza = True
    while True:
        try:
            entrada = input("\nCadena: ")
        except (EOFError, KeyboardInterrupt):
            print(); break

        cmd = entrada.strip().lower()
        if cmd in ("salir", "exit", "quit"):
            break
        if cmd == "traza":
            con_traza = not con_traza
            print(f"Traza: {'ON' if con_traza else 'OFF'}")
            continue

        try:
            cadena = ast.literal_eval(entrada)
            if not isinstance(cadena, str):
                cadena = entrada
        except Exception:
            cadena = entrada

        if con_traza:
            _procesar(afd, cadena)          # imprime recorrido + resultado
        else:
            print(f"=> {'ACEPTADA' if _acepta(afd, cadena) else 'RECHAZADA'}")

# ───────────────────────── Construcción del AFD ─────────────────────────
def construir_afd(ALFABETOS=None):
    """Conecta aquí tu tabla LaTeX + ALFABETOS."""
    if sys.stdin.isatty():
        raise SystemExit(
            "stdin es una TTY (no hay pipe). Uso:\n"
            "  cat tabla.tex | python afd.py [flags]\n"
            "o pasa --load-json afd.json para cargar sin leer stdin."
        )

    table = sys.stdin.read()
    if not table.strip():
        raise SystemExit(
            "La tabla llegó vacía por stdin. Posibles causas:\n"
            "  - olvidaste el pipe:  cat tabla.tex | python afd.py ...\n"
            "  - usas el botón Run del IDE (no conecta stdin)\n"
            "  - pasaste solo -tw/-f pero el AFD aún no estaba cargado\n"
            "  - necesitas -j afd.json para saltar la lectura de stdin"
        )
    table = table.replace("\n", " ")
    Q, F, q0, sigma, delta = latex_table_to_afd(table)
    return AFD(Q, sigma, delta, q0, F, ALFABETOS)

# ───────────────────────── CLI ─────────────────────────
def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="afd-cli",
        description="Probador del AFD STRING (con alfabetos simbólicos).",
    )
    p.add_argument(
        "--alphabet", "-a", dest="alphabet", action="append", default=None,
        metavar="SIMBOLO:CARACTERES",
        help="Define el alfabeto del símbolo SIMBOLO como el conjunto de "
                "caracteres de CARACTERES. Repetible. Ej: -a cf:bf -a H:0123456789ABCDEF"
    )
    p.add_argument(
        "--t-file", "-f", dest="t_file", type=Path, default=None,
        help="Archivo .txt con una cadena por línea. "
             "Opcionalmente: \"cadena\" | ACEPTA  ó  \"cadena\" | 0.",
    )
    p.add_argument(
        "--interactive", "-i", action="store_true",
        help="Modo interactivo.",
    )
    p.add_argument(
        "--traza", action="store_true",
        help="Con --t-file, imprime traza de cada cadena.",
    )
    p.add_argument(
        "--t-word", "-tw", dest="t_line", action="append", default=None,
        metavar='"CADENA" [| ACEPTA|RECHAZA]',
        help="Agrega una cadena específica (repetible). "
             "Opcionalmente indica el resultado: '\"hola\" | ACEPTA' o '\"hola\" | 0'.",
    )
    p.add_argument("--load-json", "-j", dest="load_json", type=Path, default=None,
        help="Carga el AFD desde un JSON. Ignora la entrada por stdin si la hay.")
    p.add_argument("--export-json", "-e", dest="export_json", type=Path, default=None,
        help="Guarda el AFD construido/cargado como JSON y termina.")
    args = p.parse_args(argv)

    try:
        alfabetos_cli = parsear_alfabetos(args.alphabet)
    except ValueError as e:
        print(f"Error en --alphabet: {e}", file=sys.stderr)
        return 2

    # 2) Construcción: JSON tiene prioridad y NO lee stdin
    try:
        if args.load_json:
            if not args.load_json.is_file():
                print(f"No existe el archivo: {args.load_json}", file=sys.stderr)
                return 2
            afd = AFD.cargar_json(args.load_json)
            if alfabetos_cli:
                print(
                    "[AVISO] --load-json tiene prioridad; se ignoran --alphabet",
                    file=sys.stderr,
                )
        else:
            afd = construir_afd(alfabetos_cli or None)   # lee stdin
    except Exception as e:
        print(f"Error al construir el AFD: {e}", file=sys.stderr)
        return 2

    if args.export_json:
        try:
            afd.guardar_json(args.export_json)
        except OSError as e:
            print(f"No se pudo escribir {args.export_json}: {e}", file=sys.stderr)
            return 2
        print(f"AFD exportado a {args.export_json}")
        return 0

    hizo_algo = False
    casos = []

    if args.t_file:
        hizo_algo = True
        if not args.t_file.is_file():
            print(f"No existe el archivo: {args.t_file}", file=sys.stderr)
            return 2
        casos.extend(cargar_casos_desde_archivo(args.t_file))

    if args.t_line:
        hizo_algo = True
        casos.extend(parsear_palabras_cli(args.t_line))

    if casos:
        ejecutar_pruebas(afd, casos, con_traza=args.traza)

    if args.interactive:
        hizo_algo = True
        modo_interactivo(afd)

    if not hizo_algo:
        p.print_help()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
