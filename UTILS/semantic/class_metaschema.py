from dataclasses import dataclass, field
from typing import Any, Optional

class SemanticError(Exception):
    def __init__(self, message: str, fila: int, col: int):
        super().__init__(f"[Error Semántico {fila}:{col}] {message}")
        self.fila = fila
        self.col = col

@dataclass
class TierADirect:
    """(a) Reconocibles directamente por estados y pila del DPDA."""
    allowed_types: Optional[set[str]] = None   # {'object', 'array', 'string', 'number', 'integer', 'boolean', 'null'}
    const_value: tuple[bool, Any] = (False, None) # (tiene_const, valor)
    enum_values: Optional[list[Any]] = None
    properties: dict[str, 'SchemaIR'] = field(default_factory=dict)
    additional_properties: bool | 'SchemaIR' = True
    items: Optional['SchemaIR'] = None
    # Límites numéricos y de longitud (se evalúan al leer el token NUMBER o STRING)
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    exclusive_minimum: Optional[float] = None
    exclusive_maximum: Optional[float] = None
    multiple_of: Optional[float] = None
    min_length: Optional[int] = None
    max_length: Optional[int] = None

@dataclass
class TierBRegisters:
    """(b) Requieren registros o contadores acotados en el marco de pila."""
    required_mask_map: dict[str, int] = field(default_factory=dict) # campo -> bit (1 << i)
    required_target_mask: int = 0                                   # máscara esperada al cerrar '}'
    min_items: Optional[int] = None
    max_items: Optional[int] = None
    min_properties: Optional[int] = None
    max_properties: Optional[int] = None

@dataclass
class TierCComplex:
    """(c) No deterministas o no libres de contexto (requieren determinización o diferimiento)."""
    all_of: list['SchemaIR'] = field(default_factory=list)
    any_of: list['SchemaIR'] = field(default_factory=list)
    one_of: list['SchemaIR'] = field(default_factory=list)
    not_schema: Optional['SchemaIR'] = None
    pattern: Optional[str] = None          # Compilar a AFD embebido
    unique_items: bool = False             # Verificación diferida (hashing de elementos)
    dependent_required: dict[str, list[str]] = field(default_factory=dict)

@dataclass
class SchemaIR:
    pointer: str                           # Ej. "#", "#/$defs/Usuario", "#/properties/edad"
    boolean_schema: Optional[bool] = None  # Para esquemas triviales `true` o `false`
    ref_target: Optional['SchemaIR'] = None
    tier_a: TierADirect = field(default_factory=TierADirect)
    tier_b: TierBRegisters = field(default_factory=TierBRegisters)
    tier_c: TierCComplex = field(default_factory=TierCComplex)
