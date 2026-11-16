
from __future__ import annotations
import re
import json
from pathlib import Path
import warnings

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

    @classmethod
    def cargar_json(cls, path) -> AFD:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)

    def clasificar(self, estado: str):
            """Token que representa 'estado', o None si no es final."""
            return self.finales_a_token.get(estado)
