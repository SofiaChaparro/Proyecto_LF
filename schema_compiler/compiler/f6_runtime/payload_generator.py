"""Generador reproducible de payloads a partir de JSON Schema.

Soporta objetos, arreglos, strings, números, booleanos, null, enum, const,
required, properties, additionalProperties, type, allOf/anyOf/oneOf, $ref y
$defs. Los patrones se sintetizan con un subconjunto de regex; si no es
posible, el payload se marca como ``pattern_unsupported`` y se valida con
jsonschema para no presentar un falso positivo.
"""

from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field
from typing import Any, Optional

try:  # Python 3.12
    from re import _parser as _sre_parse
    from re import _constants as _sre_constants
except ImportError:  # pragma: no cover
    import sre_parse as _sre_parse  # type: ignore
    import sre_constants as _sre_constants  # type: ignore


@dataclass
class GeneratedPayload:
    payload: Any
    payload_text: str
    expected_valid: bool
    seed: int
    index: int
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "payload": self.payload,
            "payload_text": self.payload_text,
            "expected_valid": self.expected_valid,
            "seed": self.seed,
            "index": self.index,
            "notes": self.notes,
        }


def _resolve_ref(root: dict[str, Any], ref: str) -> dict[str, Any]:
    if not ref.startswith("#/"):
        raise ValueError(f"Solo se soportan $ref locales: {ref}")
    node: Any = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        node = node[part]
    if not isinstance(node, dict):
        raise ValueError(f"$ref no apunta a un objeto: {ref}")
    return node


def _merge_all_of(root: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for branch in schema.get("allOf", []) or []:
        b = _resolve_ref(root, branch["$ref"]) if "$ref" in branch else branch
        b = _merge_all_of(root, b)
        for k, v in b.items():
            if k == "properties":
                merged.setdefault("properties", {}).update(v)
            elif k == "required":
                merged.setdefault("required", [])
                merged["required"] = list(dict.fromkeys(merged["required"] + v))
            elif k not in merged:
                merged[k] = v
    for k, v in schema.items():
        if k != "allOf":
            if k == "properties":
                merged.setdefault("properties", {}).update(v)
            elif k == "required":
                merged.setdefault("required", [])
                merged["required"] = list(dict.fromkeys(merged["required"] + v))
            else:
                merged[k] = v
    return merged


def _choose_type(schema: dict[str, Any]) -> str:
    typ = schema.get("type")
    if isinstance(typ, list):
        for candidate in ("object", "array", "string", "number", "integer", "boolean", "null"):
            if candidate in typ:
                return candidate
        return "null"
    if isinstance(typ, str):
        return typ
    if "properties" in schema or "required" in schema:
        return "object"
    if "items" in schema:
        return "array"
    if "enum" in schema and schema["enum"]:
        value = schema["enum"][0]
        if isinstance(value, bool):
            return "boolean"
        if isinstance(value, int):
            return "integer"
        if isinstance(value, float):
            return "number"
        if value is None:
            return "null"
        if isinstance(value, list):
            return "array"
        if isinstance(value, dict):
            return "object"
        return "string"
    return "string"


def _regex_sample(pattern: str, rng: random.Random) -> Optional[str]:
    """Sintetiza una cadena para un subconjunto de regex compatible con AFD."""
    try:
        parsed = _sre_parse.parse(pattern)
    except Exception:
        return None
    constants = _sre_constants

    def emit(tokens: Any) -> Optional[str]:
        out: list[str] = []
        for op, av in tokens:
            if op is constants.LITERAL:
                out.append(chr(av))
            elif op is constants.NOT_LITERAL:
                out.append("a" if av != ord("a") else "b")
            elif op is constants.ANY:
                out.append("a")
            elif op is constants.IN:
                negate = False
                choices: list[str] = []
                for iop, iav in av:
                    if iop is constants.NEGATE:
                        negate = True
                    elif iop is constants.LITERAL:
                        choices.append(chr(iav))
                    elif iop is constants.RANGE:
                        lo, hi = iav
                        choices.append(chr(lo))
                    elif iop is constants.CATEGORY:
                        choices.extend(["0", "A", "a", "_", " "])
                if negate:
                    for c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
                        if c not in choices:
                            out.append(c)
                            break
                    else:
                        out.append("x")
                elif choices:
                    out.append(rng.choice(choices))
                else:
                    out.append("a")
            elif op is constants.CATEGORY:
                category = str(av)
                if "DIGIT" in category:
                    out.append(rng.choice("0123456789"))
                elif "SPACE" in category:
                    out.append(" ")
                else:
                    out.append(rng.choice("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"))
            elif op is constants.BRANCH:
                branches = av[1]
                if not branches:
                    return None
                sub = emit(branches[0])
                if sub is None:
                    return None
                out.append(sub)
            elif op is constants.SUBPATTERN:
                sub = emit(av[3])
                if sub is None:
                    return None
                out.append(sub)
            elif op in (constants.MAX_REPEAT, constants.MIN_REPEAT):
                lo, hi, sub_tokens = av
                if hi == constants.MAXREPEAT:
                    hi = max(lo, lo + 2)
                count = rng.randint(lo, max(lo, min(hi, lo + 4)))
                sub = emit(sub_tokens)
                if sub is None:
                    return None
                out.append(sub * count)
            elif op is constants.AT:
                continue
            elif op is constants.ASSERT:
                continue
            elif op is constants.GROUPREF:
                continue
            else:
                return None
        return "".join(out)

    for _ in range(64):
        candidate = emit(parsed)
        if candidate is None:
            return None
        try:
            if re.search(pattern, candidate):
                return candidate
        except re.error:
            return None
    return None


class PayloadGenerator:
    def __init__(
        self,
        schema: dict[str, Any],
        *,
        seed: int = 42,
        max_depth: int = 6,
    ):
        self.schema = schema
        self.seed = seed
        self.rng = random.Random(seed)
        self.max_depth = max_depth
        self.notes: list[str] = []

    def _resolve(self, schema: dict[str, Any], depth: int) -> dict[str, Any]:
        if "$ref" in schema:
            target = _resolve_ref(self.schema, schema["$ref"])
            if depth <= 0:
                return {"type": "null"}
            return self._resolve(target, depth - 1)
        return _merge_all_of(self.schema, schema)

    def _number(self, schema: dict[str, Any]) -> int | float:
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        ex_min = schema.get("exclusiveMinimum")
        ex_max = schema.get("exclusiveMaximum")
        multiple = schema.get("multipleOf")
        if isinstance(ex_min, (int, float)):
            minimum = ex_min + (1 if isinstance(ex_min, int) else 0.01)
        if isinstance(ex_max, (int, float)):
            maximum = ex_max - (1 if isinstance(ex_max, int) else 0.01)
        if minimum is None:
            minimum = 0
        if maximum is None:
            maximum = minimum + 100
        if multiple:
            steps = int((maximum - minimum) / multiple)
            value = minimum + multiple * self.rng.randint(0, max(steps, 1))
        else:
            value = self.rng.uniform(float(minimum), float(maximum))
        if schema.get("type") == "integer":
            return int(round(value))
        return round(value, 6)

    def _string(self, schema: dict[str, Any]) -> str:
        pattern = schema.get("pattern")
        if pattern:
            sample = _regex_sample(pattern, self.rng)
            if sample is not None:
                return sample
            self.notes.append(f"pattern_unsupported:{pattern}")
        min_len = int(schema.get("minLength", 1))
        max_len = int(schema.get("maxLength", max(min_len, 12)))
        length = self.rng.randint(min_len, max(min_len, min(max_len, min_len + 8)))
        alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        return "".join(self.rng.choice(alphabet) for _ in range(max(0, length)))

    def _array(self, schema: dict[str, Any], depth: int) -> list[Any]:
        item_schema = schema.get("items", {})
        min_items = int(schema.get("minItems", 1))
        max_items = int(schema.get("maxItems", max(min_items, min_items + 2)))
        count = self.rng.randint(min_items, max(min_items, min(max_items, min_items + 3)))
        values = [self.value(item_schema, depth - 1) for _ in range(max(0, count))]
        if schema.get("uniqueItems"):
            unique: list[Any] = []
            seen: set[str] = set()
            for value in values:
                key = json.dumps(value, sort_keys=True, ensure_ascii=False)
                if key in seen:
                    value = self.value(item_schema, depth - 1)
                    key = json.dumps(value, sort_keys=True, ensure_ascii=False)
                if key not in seen:
                    seen.add(key)
                    unique.append(value)
            values = unique
        return values

    def _object(self, schema: dict[str, Any], depth: int) -> dict[str, Any]:
        props = schema.get("properties", {})
        required = list(schema.get("required", []))
        result: dict[str, Any] = {}
        for name in required:
            result[name] = self.value(props.get(name, {}), depth - 1)
        optional = [name for name in props if name not in result]
        self.rng.shuffle(optional)
        include_count = self.rng.randint(0, len(optional))
        for name in optional[:include_count]:
            result[name] = self.value(props[name], depth - 1)
        if schema.get("additionalProperties") not in (False, None):
            if self.rng.random() < 0.25:
                result["extra_generado"] = self.value(
                    schema.get("additionalProperties")
                    if isinstance(schema.get("additionalProperties"), dict)
                    else {},
                    depth - 1,
                )
        return result

    def value(self, schema: Any, depth: Optional[int] = None) -> Any:
        if depth is None:
            depth = self.max_depth
        if schema is True:
            return self.rng.choice([None, True, 0, "x"])
        if schema is False:
            return None
        if not isinstance(schema, dict):
            return None
        schema = self._resolve(schema, depth)
        if depth <= 0:
            typ = _choose_type(schema)
            return None if typ == "null" else (0 if typ in ("number", "integer") else "" if typ == "string" else [] if typ == "array" else {})
        if "const" in schema:
            return schema["const"]
        if "enum" in schema and schema["enum"]:
            return self.rng.choice(schema["enum"])
        for comb in ("oneOf", "anyOf"):
            if schema.get(comb):
                branch = self.rng.choice(schema[comb])
                return self.value(branch, depth - 1)
        typ = _choose_type(schema)
        if typ == "object":
            return self._object(schema, depth)
        if typ == "array":
            return self._array(schema, depth)
        if typ == "string":
            return self._string(schema)
        if typ in ("number", "integer"):
            return self._number(schema)
        if typ == "boolean":
            return self.rng.choice([True, False])
        if typ == "null":
            return None
        return None


def _invalid_mutation(value: Any, schema: dict[str, Any], rng: random.Random) -> Any:
    """Genera una mutación que normalmente viola el esquema."""
    if not isinstance(schema, dict):
        return "tipo_incorrecto"
    if "required" in schema and isinstance(value, dict) and schema["required"]:
        clone = dict(value)
        clone.pop(rng.choice(schema["required"]), None)
        return clone
    if schema.get("additionalProperties") is False and isinstance(value, dict):
        clone = dict(value)
        clone["__extra_invalida__"] = 1
        return clone
    if "enum" in schema and schema["enum"]:
        return "__fuera_de_enum__"
    if "type" in schema:
        typ = _choose_type(schema)
        if typ == "object":
            return []
        if typ == "array":
            return {}
        if typ == "string":
            return 12345
        if typ in ("number", "integer"):
            return "no_es_numero"
        if typ == "boolean":
            return "no_es_booleano"
        if typ == "null":
            return 0
    return "__mutacion_invalida__"


def generate_payloads(
    schema: dict[str, Any],
    *,
    count: int = 10,
    seed: int = 42,
    mode: str = "mixed",
    max_depth: int = 6,
) -> list[GeneratedPayload]:
    if count <= 0:
        raise ValueError("count debe ser > 0")
    if mode not in ("valid", "invalid", "mixed"):
        raise ValueError("mode debe ser valid|invalid|mixed")
    generator = PayloadGenerator(schema, seed=seed, max_depth=max_depth)
    results: list[GeneratedPayload] = []
    validator = None
    try:
        from jsonschema import Draft202012Validator

        validator = Draft202012Validator(schema)
    except Exception:
        validator = None
    for index in range(count):
        want_valid = mode == "valid" or (mode == "mixed" and index % 2 == 0)
        if want_valid:
            payload = generator.value(schema)
            notes = list(dict.fromkeys(generator.notes))
            expected_valid = True
            if validator is not None and not validator.is_valid(payload):
                notes.append("generated_valid_rejected_by_jsonschema")
                expected_valid = False
        else:
            base = generator.value(schema)
            payload = _invalid_mutation(base, schema, generator.rng)
            notes = ["mutacion_invalida"]
            expected_valid = False
            if validator is not None and validator.is_valid(payload):
                notes.append("mutation_still_valid")
                expected_valid = True
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        results.append(
            GeneratedPayload(
                payload=payload,
                payload_text=text,
                expected_valid=expected_valid,
                seed=seed,
                index=index,
                notes=notes,
            )
        )
    return results


__all__ = ["GeneratedPayload", "PayloadGenerator", "generate_payloads"]
