"""Generate documentation from the checked-in manifest, without catalog discovery."""
from __future__ import annotations

import argparse
import json
import tomllib
from importlib import metadata as importlib_metadata
from pathlib import Path

from cotutorial.contracts import API_REGISTRY_SCHEMA, build_api_registry
from cotutorial.repo_registry import endpoint_schemas


def build_help() -> dict:
    root = Path(__file__).resolve().parents[2]
    source = "contracts/api-registry.json"
    if (root / source).is_file() and (root / "pyproject.toml").is_file():
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        manifest = json.loads((root / source).read_text(encoding="utf-8"))
        if project["name"] != "cotutorial" or manifest["schema"] != API_REGISTRY_SCHEMA:
            raise ValueError("unexpected project or registry schema")
        package_version = project["version"]
    else:
        packaged = Path(__file__).resolve().parent / "data" / "api-registry.json"
        if not packaged.is_file():
            raise ValueError("catalog help requires the CoTutorial source checkout or packaged api-registry.json")
        manifest = json.loads(packaged.read_text(encoding="utf-8"))
        if manifest.get("schema") != API_REGISTRY_SCHEMA:
            raise ValueError("unexpected project or registry schema")
        try:
            package_version = importlib_metadata.version("cotutorial")
        except importlib_metadata.PackageNotFoundError as exc:
            raise ValueError("catalog help requires the CoTutorial source checkout or installed cotutorial metadata") from exc
    registry = build_api_registry(federated=False)
    operations = registry["operations"]
    by_uri = {op["uri"]: op["id"] for op in operations}
    if len(by_uri) != len(operations):
        raise ValueError("ambiguous operation URI")
    rows = []
    for endpoint in manifest["endpoints"]:
        inputs, outputs = endpoint_schemas(endpoint)
        uri = endpoint.get("uri")
        if isinstance(uri, dict):
            uri = uri.get("uri")
        rows.append({
            "id": endpoint["id"], "title": endpoint["title"], "protocol": endpoint["protocol"],
            "readOnly": endpoint.get("readOnly"), "pythonId": by_uri.get(uri),
            "inputSchema": inputs, "outputSchema": outputs,
            "inputStatus": "UNKNOWN" if inputs is None else "DECLARED",
            "outputStatus": "UNKNOWN" if outputs is None else "DECLARED",
        })
    return {
        "source": source, "schema": manifest["schema"], "packageVersion": package_version,
        "manifestVersion": manifest["version"], "contractVersion": registry["version"],
        "pythonOperations": len(operations), "endpoints": rows,
        "example": {"id": "tutorials.ask", "input": {"query": "Opis fikcyjnego dokumentu"}},
        "notes": [
            "To dokumentacja statycznego manifestu. Wspólny URI wskazuje powiązanie z kodem, bez automatycznego aliasowania.",
            "UNKNOWN oznacza brak deklaracji. Pusta lista parametrów oznacza jawny brak argumentów.",
            "Importer zachowuje deklaracje lokalne. Nie pobiera odwołań do innych schematów.",
            "Flaga readOnly nie nadaje uprawnień. Przykład to dane do walidacji offline.",
            "observedAt i observationTtlSeconds dotyczą lokalnego skanu repozytorium. Bez nich świeżość pozostaje UNKNOWN.",
            "generatedAt opisuje utworzenie migawki. Ponowna publikacja zmienia expiresAt bez nowej obserwacji źródła.",
            "Porównanie zapisanych wyników URI Bus i URTLog oraz ocenę świeżości opisuje docs/registry-evidence.md.",
        ],
    }


def render_help(fmt: str) -> str:
    doc = build_help()
    if fmt == "help-json":
        return json.dumps(doc, ensure_ascii=False, indent=2)
    if fmt != "help-md":
        raise ValueError("unknown documentation format")
    rows = doc["endpoints"]
    lines = [
        f"# CoTutorial {doc['packageVersion']} • katalog kontraktów", "",
        f"Źródło `{doc['source']}` • `{doc['schema']}` • manifest {doc['manifestVersion']}.",
        f"Kontrakt Python {doc['contractVersion']} • {doc['pythonOperations']} operacji. "
        f"Manifest obejmuje {len(rows)} wpisów, w tym {sum(bool(r['pythonId']) for r in rows)} ze wspólnym URI.",
        "", *["- " + note for note in doc["notes"]], "",
        "## Przykład danych", "", "```json", json.dumps(doc["example"], ensure_ascii=False), "```",
        "", "## Wpisy manifestu", "",
        "| ID | ID Python wg URI | Profil | readOnly | Wejście | Wyjście |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        schema = row["inputSchema"]
        inputs = "UNKNOWN"
        if schema is not None:
            args = []
            for name, spec in schema.get("properties", {}).items():
                suffix = " (wymagany)" if name in schema.get("required", []) else ""
                location = spec.get("x-wellmanifest-location", "—")
                if "enum" in spec:
                    suffix += " ∈ " + ", ".join(str(x) for x in spec["enum"])
                if "default" in spec:
                    suffix += " (domyślnie " + json.dumps(spec["default"], ensure_ascii=False) + ")"
                args.append(f"`{name}` {spec.get('type', 'UNKNOWN')} / {location}{suffix}")
            inputs = "<br>".join(args) or ("bez argumentów" if schema.get("additionalProperties") is False else "patrz HELP.json")
        lines.append(f"| `{row['id']}` | {row['pythonId'] or '—'} | {row['protocol']} | "
                     f"{row['readOnly']} | {inputs} | {row['outputStatus']} |")
    lines.extend(["", "Pełne schematy, wartości domyślne i zbiory dopuszczalnych wartości zawiera HELP.json."])
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("help-md", "help-json"), required=True)
    print(render_help(parser.parse_args().format))
