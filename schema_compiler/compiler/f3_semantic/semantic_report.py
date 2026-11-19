from typing import Any

from compiler.f2_syntactic.ast_builder import AstNode
from compiler.f3_semantic.semantic import (
    SchemaIR,
    SemanticError,
    SymbolTable,
    compile_schema_ast,
    detect_unproductive_cycles,
)


def _infer_pointer_role(pointer: str) -> str:
    if pointer == "#":
        return "Esquema Raíz"
    parts = pointer.split("/")
    if len(parts) >= 3 and parts[-2] == "$defs":
        return "Definición ($defs)"
    if pointer.endswith("/items"):
        return "Ítem de arreglo"
    if pointer.endswith("/additionalProperties"):
        return "Propiedades adicionales"
    if pointer.endswith("/not"):
        return "Negación (not)"
    for comb in ("/allOf/", "/anyOf/", "/oneOf/"):
        if comb in pointer:
            return f"Rama ({comb.strip('/')})"
    if len(parts) >= 3 and parts[-2] == "properties":
        return "Propiedad"
    return "Sub-esquema"


def _build_report_payload(
    root_ir: SchemaIR,
    symtab: SymbolTable,
    productive_cycles: list[dict[str, str]],
) -> dict[str, Any]:
    ref_targets = {r["target"] for r in symtab.resolved_refs}
    prod_pairs = {(c["from"], c["to"]) for c in productive_cycles}

    symbol_rows: list[dict[str, Any]] = []
    tier_a_items: list[dict[str, str]] = []
    tier_b_items: list[dict[str, str]] = []
    tier_c_items: list[dict[str, str]] = []
    register_maps: list[dict[str, Any]] = []
    audited_keywords: set[str] = set()

    for ptr, ir in symtab.schemas_by_pointer.items():
        audited_keywords.update(ir.keywords_used)
        types_list = (
            [f"boolean({ir.boolean_schema})"]
            if ir.boolean_schema is not None
            else sorted(ir.tier_a.allowed_types) if ir.tier_a.allowed_types else ["any"]
        )
        symbol_rows.append({
            "pointer": ptr,
            "role": _infer_pointer_role(ptr),
            "types": types_list,
            "is_ref_target": ptr in ref_targets,
            "ref_to": ir.ref_raw,
            "fila": ir.fila,
            "col": ir.col,
        })

        # Clasificación Tier A
        if ir.tier_a.allowed_types:
            tier_a_items.append({
                "pointer": ptr,
                "keyword": "type",
                "detail": ", ".join(sorted(ir.tier_a.allowed_types)),
            })
        if ir.tier_a.const_value[0]:
            tier_a_items.append({
                "pointer": ptr,
                "keyword": "const",
                "detail": repr(ir.tier_a.const_value[1]),
            })
        if ir.tier_a.enum_values is not None:
            tier_a_items.append({
                "pointer": ptr,
                "keyword": "enum",
                "detail": f"{len(ir.tier_a.enum_values)} valores",
            })
        if ir.tier_a.properties:
            tier_a_items.append({
                "pointer": ptr,
                "keyword": "properties",
                "detail": ", ".join(ir.tier_a.properties.keys()),
            })
        if "additionalProperties" in ir.keywords_used:
            ap = ir.tier_a.additional_properties
            ap_detail = (
                ap.pointer
                if isinstance(ap, SchemaIR)
                else ("false (objeto cerrado)" if ap is False else "true (objeto abierto)")
            )
            tier_a_items.append({
                "pointer": ptr,
                "keyword": "additionalProperties",
                "detail": ap_detail,
            })
        if ir.tier_a.items is not None:
            tier_a_items.append({
                "pointer": ptr,
                "keyword": "items",
                "detail": ir.tier_a.items.pointer,
            })
        for kw, val in [
            ("minimum", ir.tier_a.minimum), ("maximum", ir.tier_a.maximum),
            ("exclusiveMinimum", ir.tier_a.exclusive_minimum), ("exclusiveMaximum", ir.tier_a.exclusive_maximum),
            ("multipleOf", ir.tier_a.multiple_of), ("minLength", ir.tier_a.min_length), ("maxLength", ir.tier_a.max_length),
        ]:
            if val is not None:
                tier_a_items.append({"pointer": ptr, "keyword": kw, "detail": str(val)})

        # Clasificación Tier B + Mapa de Registros
        has_registers = bool(
            ir.tier_b.required_mask_map
            or ir.tier_b.min_items is not None
            or ir.tier_b.max_items is not None
            or ir.tier_b.min_properties is not None
            or ir.tier_b.max_properties is not None
        )
        if ir.tier_b.required_mask_map:
            n_bits = len(ir.tier_b.required_mask_map)
            tier_b_items.append({
                "pointer": ptr,
                "keyword": "required",
                "detail": f"Máscara {bin(ir.tier_b.required_target_mask)} ({n_bits} bits)",
            })
        for kw, op_sym, val in [
            ("minItems", ">=", ir.tier_b.min_items),
            ("maxItems", "<=", ir.tier_b.max_items),
            ("minProperties", ">=", ir.tier_b.min_properties),
            ("maxProperties", "<=", ir.tier_b.max_properties),
        ]:
            if val is not None:
                tier_b_items.append({
                    "pointer": ptr,
                    "keyword": kw,
                    "detail": f"Contador {op_sym} {val}",
                })

        if has_registers:
            n_bits = max(len(ir.tier_b.required_mask_map), 1)
            bits_detail = [
                {
                    "property": prop_name,
                    "bit_index": idx,
                    "mask_bin": f"0b{bit:0{n_bits}b}",
                    "mask_int": bit,
                }
                for idx, (prop_name, bit) in enumerate(ir.tier_b.required_mask_map.items())
            ]
            register_maps.append({
                "pointer": ptr,
                "required_bits": bits_detail,
                "target_mask_bin": f"0b{ir.tier_b.required_target_mask:0{n_bits}b}",
                "target_mask_int": ir.tier_b.required_target_mask,
                "counters": {
                    "min_items": ir.tier_b.min_items,
                    "max_items": ir.tier_b.max_items,
                    "min_properties": ir.tier_b.min_properties,
                    "max_properties": ir.tier_b.max_properties,
                },
            })

        # Clasificación Tier C + Estrategia
        for kw, branches in [("allOf", ir.tier_c.all_of), ("anyOf", ir.tier_c.any_of), ("oneOf", ir.tier_c.one_of)]:
            if branches:
                tier_c_items.append({
                    "pointer": ptr,
                    "keyword": kw,
                    "detail": f"{len(branches)} ramas",
                    "strategy": "Producto síncrono de autómatas",
                })
        if ir.tier_c.not_schema is not None:
            tier_c_items.append({
                "pointer": ptr,
                "keyword": "not",
                "detail": ir.tier_c.not_schema.pointer,
                "strategy": "Producto con negación de aceptación",
            })
        if ir.tier_c.pattern is not None:
            tier_c_items.append({
                "pointer": ptr,
                "keyword": "pattern",
                "detail": ir.tier_c.pattern,
                "strategy": "AFD estático (tabla comprimida)",
            })
        if ir.tier_c.unique_items:
            tier_c_items.append({
                "pointer": ptr,
                "keyword": "uniqueItems",
                "detail": "true",
                "strategy": "Verificación diferida (registro auxiliar)",
            })
        if ir.tier_c.dependent_required:
            tier_c_items.append({
                "pointer": ptr,
                "keyword": "dependentRequired",
                "detail": ", ".join(ir.tier_c.dependent_required.keys()),
                "strategy": "Máscara de bits + verificación diferida",
            })

    refs_report = [
        {
            "source": r["source"],
            "target": r["target"],
            "productive": True,
            "recursive": (r["source"], r["target"]) in prod_pairs,
        }
        for r in symtab.resolved_refs
    ]

    return {
        "valid": True,
        "error": None,
        "meta_schema": {
            "dialect": root_ir.annotations.get("$schema", "JSON Schema Draft 2020-12 (inferido)"),
            "annotations": root_ir.annotations,
            "keywords_audited": sorted(audited_keywords),
        },
        "symbol_table": symbol_rows,
        "references_and_cycles": {
            "resolved_refs": refs_report,
            "productive_cycles": productive_cycles,
            "has_unproductive_cycles": False,
        },
        "tier_classification": {
            "tier_a": tier_a_items,
            "tier_b": tier_b_items,
            "tier_c": tier_c_items,
        },
        "register_map": register_maps,
        "_root_ir": root_ir,
    }


def analyze_semantic_phase(ast_root: AstNode) -> dict[str, Any]:
    """Ejecuta la Fase 3 completa y devuelve el reporte listo para FastAPI y Fase 4."""
    try:
        symtab = SymbolTable()
        root_ir = compile_schema_ast(ast_root, "#", symtab)
        symtab.resolve_all_refs()
        productive_cycles = detect_unproductive_cycles(root_ir, symtab)
        return _build_report_payload(root_ir, symtab, productive_cycles)
    except SemanticError as exc:
        return {
            "valid": False,
            "error": {
                "message": str(exc),
                "fila": exc.fila,
                "col": exc.col,
                "pointer": exc.pointer,
            },
            "meta_schema": None,
            "symbol_table": [],
            "references_and_cycles": None,
            "tier_classification": None,
            "register_map": [],
            "_root_ir": None,
        }
