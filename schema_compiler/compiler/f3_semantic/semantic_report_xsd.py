"""Fase 3 (XSD): reporte semántico con la misma forma que el de JSON Schema."""
from typing import Any

from compiler.f2_syntactic.ast_builder_xsd import XmlElement
from compiler.f3_semantic.semantic_xsd import (  # (importa f4 antes que f3.semantic: evita el ciclo histórico)
    SemanticError,
    XsdAttributeDecl,
    XsdComplexType,
    XsdElementDecl,
    XsdParticle,
    XsdSchemaIR,
    XsdSimpleType,
    XsdSymbolTable,
    compile_schema_xsd,
    detect_unproductive_cycles_xsd,
)


def _occurs_text(min_o: int, max_o) -> str:
    return f"{min_o}..{'∞' if max_o is None else max_o}"


def _type_label(t) -> str:
    if isinstance(t, (XsdSimpleType, XsdComplexType)):
        return t.display_name
    return "?"


def _particle_elements(p: XsdParticle) -> list[XsdElementDecl]:
    if p.kind == "element":
        return [p.element]
    out: list[XsdElementDecl] = []
    for c in p.children:
        out.extend(_particle_elements(c))
    return out


def _mask_bits(names: list[str]) -> list[dict[str, Any]]:
    n_bits = max(len(names), 1)
    return [
        {"property": nm, "bit_index": i, "mask_bin": f"0b{(1 << i):0{n_bits}b}", "mask_int": 1 << i}
        for i, nm in enumerate(names)
    ]


def _build_report_payload_xsd(
    schema: XsdSchemaIR, symtab: XsdSymbolTable, productive_cycles: list[dict[str, str]]
) -> dict[str, Any]:
    ref_targets = {r["target"] for r in symtab.resolved_refs}
    prod_pairs = {(c["from"], c["to"]) for c in productive_cycles}
    cycle_ptrs = {c["from"] for c in productive_cycles} | {c["to"] for c in productive_cycles}

    symbol_rows: list[dict[str, Any]] = []
    tier_a: list[dict[str, str]] = []
    tier_b: list[dict[str, str]] = []
    tier_c: list[dict[str, str]] = []
    register_maps: list[dict[str, Any]] = []

    for ptr, node in symtab.nodes_by_pointer.items():
        role = symtab.roles_by_pointer[ptr]
        fila, col = getattr(node, "fila", 0), getattr(node, "col", 0)
        if isinstance(node, XsdElementDecl):
            types = [_type_label(node.type)]
        elif isinstance(node, XsdAttributeDecl):
            types = [node.type.display_name]
        elif isinstance(node, XsdSimpleType):
            types = [f"restriction({node.base})"]
        elif isinstance(node, XsdComplexType):
            types = ["complexType"]
        elif isinstance(node, XsdParticle):
            types = [node.kind]
        else:
            types = ["schema"]
        symbol_rows.append({
            "pointer": ptr, "role": role, "types": types,
            "is_ref_target": ptr in ref_targets,
            "ref_to": symtab.ref_raw_by_pointer.get(ptr),
            "fila": fila, "col": col,
        })

        # ---- Tier A: reconocible directamente por estados y pila ----
        if isinstance(node, XsdElementDecl):
            tier_a.append({"pointer": ptr, "keyword": "element", "detail": f"{node.name} : {_type_label(node.type)}"})
            if node.fixed is not None:
                tier_a.append({"pointer": ptr, "keyword": "fixed", "detail": node.fixed})
            if node.min_occurs != 1 or node.max_occurs != 1:
                tier_b.append({
                    "pointer": ptr, "keyword": "minOccurs/maxOccurs",
                    "detail": f"Contador {_occurs_text(node.min_occurs, node.max_occurs)}",
                })
                register_maps.append({
                    "pointer": ptr, "required_bits": [], "target_mask_bin": "0b0", "target_mask_int": 0,
                    "counters": {
                        "minOccurs": node.min_occurs,
                        "maxOccurs": "unbounded" if node.max_occurs is None else node.max_occurs,
                    },
                })
        elif isinstance(node, XsdAttributeDecl):
            tier_a.append({
                "pointer": ptr, "keyword": "attribute",
                "detail": f"{node.name} : {node.type.display_name} ({node.use})",
            })
        elif isinstance(node, XsdSimpleType):
            tier_a.append({"pointer": ptr, "keyword": "restriction", "detail": f"base xs:{node.base}"})
            if node.enumeration is not None:
                tier_a.append({"pointer": ptr, "keyword": "enumeration", "detail": f"{len(node.enumeration)} valores"})
            for kw, val in (
                ("length", node.length), ("minLength", node.min_length), ("maxLength", node.max_length),
                ("minInclusive", node.min_inclusive), ("maxInclusive", node.max_inclusive),
                ("minExclusive", node.min_exclusive), ("maxExclusive", node.max_exclusive),
                ("totalDigits", node.total_digits), ("fractionDigits", node.fraction_digits),
            ):
                if val is not None:
                    tier_a.append({"pointer": ptr, "keyword": kw, "detail": str(val)})
            for group in node.pattern_groups:
                for pat in group:
                    tier_c.append({
                        "pointer": ptr, "keyword": "pattern", "detail": pat,
                        "strategy": "AFD estático (tabla comprimida)",
                    })
            if len(node.pattern_groups) > 1:
                tier_c.append({
                    "pointer": ptr, "keyword": "restriction",
                    "detail": f"{len(node.pattern_groups)} niveles de pattern",
                    "strategy": "Producto síncrono de AFDs (cadena de restricciones)",
                })
        elif isinstance(node, XsdParticle) and node.kind in ("sequence", "choice", "all"):
            names = [e.name for e in _particle_elements(node)]
            if node.kind == "sequence":
                tier_a.append({"pointer": ptr, "keyword": "sequence", "detail": "orden: " + ", ".join(names)})
            elif node.kind == "choice":
                tier_c.append({
                    "pointer": ptr, "keyword": "choice", "detail": f"{len(node.children)} ramas",
                    "strategy": "Alternativas del modelo de contenido (autómata de posiciones)",
                })
            else:
                req_names = [c.element.name for c in node.children if c.element and c.min_occurs >= 1]
                req_mask = sum(1 << i for i, nm in enumerate(names) if nm in req_names)
                n_bits = max(len(names), 1)
                tier_b.append({
                    "pointer": ptr, "keyword": "all",
                    "detail": f"Máscara 0b{req_mask:0{n_bits}b} ({len(names)} bits, {len(req_names)} obligatorios)",
                })
                register_maps.append({
                    "pointer": ptr, "required_bits": _mask_bits(names),
                    "target_mask_bin": f"0b{req_mask:0{n_bits}b}", "target_mask_int": req_mask, "counters": {},
                })
            if node.min_occurs != 1 or node.max_occurs != 1:
                tier_b.append({
                    "pointer": ptr, "keyword": "minOccurs/maxOccurs",
                    "detail": f"Contador {_occurs_text(node.min_occurs, node.max_occurs)}",
                })
        elif isinstance(node, XsdComplexType):
            req_attrs = [a.name for a in node.attributes if a.use == "required"]
            if req_attrs:
                n_bits = len(req_attrs)
                target = (1 << n_bits) - 1
                tier_b.append({
                    "pointer": ptr, "keyword": "attribute use=required",
                    "detail": f"Máscara {bin(target)} ({n_bits} bits)",
                })
                register_maps.append({
                    "pointer": ptr, "required_bits": _mask_bits(req_attrs),
                    "target_mask_bin": f"0b{target:0{n_bits}b}", "target_mask_int": target, "counters": {},
                })
            if ptr in cycle_ptrs:
                tier_c.append({
                    "pointer": ptr, "keyword": "type", "detail": "recursión por referencia a tipo",
                    "strategy": "Marco de pila con estado de retorno",
                })

    refs_report = [
        {
            "source": r["source"], "target": r["target"], "productive": True,
            "recursive": (r["source"], r["target"]) in prod_pairs,
        }
        for r in symtab.resolved_refs
    ]

    return {
        "valid": True,
        "error": None,
        "meta_schema": {
            "dialect": "XML Schema 1.0 (XSD, subconjunto)",
            "annotations": schema.annotations,
            "keywords_audited": schema.keywords_used,
        },
        "symbol_table": symbol_rows,
        "references_and_cycles": {
            "resolved_refs": refs_report,
            "productive_cycles": productive_cycles,
            "has_unproductive_cycles": False,
        },
        "tier_classification": {"tier_a": tier_a, "tier_b": tier_b, "tier_c": tier_c},
        "register_map": register_maps,
        "_root_ir": schema,
    }


def analyze_semantic_phase_xsd(ast_root: XmlElement) -> dict[str, Any]:
    """Ejecuta la Fase 3 (XSD) completa y devuelve el reporte listo para FastAPI y Fase 4."""
    try:
        symtab = XsdSymbolTable()
        schema = compile_schema_xsd(ast_root, symtab)
        productive_cycles = detect_unproductive_cycles_xsd(schema)
        return _build_report_payload_xsd(schema, symtab, productive_cycles)
    except SemanticError as exc:
        return {
            "valid": False,
            "error": {"message": str(exc), "fila": exc.fila, "col": exc.col, "pointer": exc.pointer},
            "meta_schema": None,
            "symbol_table": [],
            "references_and_cycles": None,
            "tier_classification": None,
            "register_map": [],
            "_root_ir": None,
        }
