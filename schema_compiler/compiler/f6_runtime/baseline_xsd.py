"""Baseline DOM para XSD: parseo completo del XML + validador genérico ``xmlschema``.

Es el equivalente de ``baseline.validate_with_jsonschema``. Si ``xmlschema`` no está instalado, el
resultado se marca ``unavailable`` y no se inventa ninguna medida (``pip install xmlschema``).
"""

from __future__ import annotations

import time
import tracemalloc
import xml.etree.ElementTree as ET
from functools import lru_cache
from typing import Any

from compiler.f6_runtime.baseline import BaselineResult

try:
    import xmlschema
except Exception:  # pragma: no cover
    xmlschema = None  # type: ignore


class XsdBaselineResult(BaselineResult):
    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data["validator"] = {
            "name": "xmlschema.XMLSchema + ElementTree",
            "version": getattr(xmlschema, "__version__", "desconocida") if xmlschema else "no instalado",
        }
        return data


@lru_cache(maxsize=16)
def _compiled_schema(schema_text: str):
    """Compila el esquema una sola vez. La carga de los meta-esquemas de xmlschema y la compilación
    del XSD no forman parte de lo que se mide: la línea base es "parsear el XML + validarlo"."""
    return xmlschema.XMLSchema(schema_text)


def _align_namespaces(root: ET.Element, schema: Any) -> None:
    """Hace que ``xmlschema`` compare nombres como lo hace el DPDA (por nombre local).

    Un validador estricto exige que el elemento raíz esté en el ``targetNamespace`` del esquema y rechaza
    un payload sin ``xmlns``. El DPDA no distingue espacios de nombres, así que, para que la línea base mida
    lo mismo, se califica el payload con el ``targetNamespace``: solo la raíz (``elementFormDefault``
    «unqualified», el valor por defecto) o todos los elementos («qualified»). Si el payload ya declara su
    espacio de nombres, no se toca.
    """
    namespace = getattr(schema, "target_namespace", "") or ""
    if not namespace:
        return
    deep = getattr(schema, "element_form_default", "unqualified") == "qualified"

    def qualify(element: ET.Element, recurse: bool) -> None:
        if isinstance(element.tag, str) and not element.tag.startswith("{"):
            element.tag = f"{{{namespace}}}{element.tag}"
        if recurse:
            for child in element:
                qualify(child, True)

    qualify(root, deep)


def validate_with_xmlschema(schema_text: str, payload_text: str) -> BaselineResult:
    if xmlschema is None:
        return XsdBaselineResult(
            accepted=False,
            stage="unavailable",
            message="xmlschema no está instalado; baseline DOM para XSD no disponible",
            measurement_kind="unavailable",
        )
    raw = payload_text.encode("utf-8")
    errors: list[Any] = []
    stage = "dpda"
    message_override = ""
    try:
        schema = _compiled_schema(schema_text)  # fuera de la ventana de medición
    except Exception as exc:
        return XsdBaselineResult(
            accepted=False,
            stage="schema",
            message=f"xmlschema no pudo compilar el esquema: {exc}",
            bytes=len(raw),
            measurement_kind="unavailable",
        )
    tracemalloc.start()
    start = time.perf_counter_ns()
    try:
        try:
            # Parseo DOM completo + normalización de espacios de nombres + validación.
            root = ET.fromstring(raw)
            _align_namespaces(root, schema)
            errors = list(schema.iter_errors(root))
        except ET.ParseError as exc:
            stage, message_override = "lexical", f"XML malformado: {exc}"
            errors = [exc]
        except xmlschema.XMLSchemaException as exc:
            stage, message_override = "lexical", f"XML o esquema no procesable: {exc}"
            errors = [exc]
        except Exception as exc:  # XML mal formado (ParseError, etc.)
            stage, message_override = "lexical", f"XML malformado: {exc}"
            errors = [exc]
    finally:
        elapsed = time.perf_counter_ns() - start
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    error_dicts = [{"message": str(e).splitlines()[0] if str(e) else type(e).__name__, "path": getattr(e, "path", "")} for e in errors]
    return XsdBaselineResult(
        accepted=len(errors) == 0,
        stage=stage,
        message=message_override or ("Payload conforme (baseline DOM)" if not errors else f"{len(errors)} violación(es) en baseline DOM"),
        errors=error_dicts,
        elapsed_ns=elapsed,
        bytes=len(raw),
        peak_memory_bytes=peak,
        ns_per_byte=(elapsed / len(raw)) if raw else None,
        mb_per_s=((len(raw) / 1_000_000.0) / (elapsed / 1_000_000_000.0)) if elapsed and raw else None,
        validator_version=getattr(xmlschema, "__version__", "desconocida"),
    )


__all__ = ["XsdBaselineResult", "validate_with_xmlschema"]
