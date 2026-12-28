"""Offline regression tests for the documentation projections. No runner required."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cotutorial import contracts, models, repo_registry as rr
from cotutorial.catalog_help import build_help, render_help

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "contracts/api-registry.json"
PROJECTION = ROOT / "src/registry/generated/dockuri.projection.json"
START = "2026-01-01T10:00:00+00:00"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fixture(*endpoints, now=START):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "fiction"
        root.mkdir()
        (root / ".git").mkdir()
        (root / "api-registry.json").write_text(json.dumps({
            "schema": contracts.API_REGISTRY_SCHEMA, "endpoints": list(endpoints),
        }), encoding="utf-8")
        with patch.object(rr, "_git_revision", return_value=None):
            return rr.build_repo_registry([root], now=now, ttl_seconds=60)


def sample(**changes):
    return {"id": "sample.note", "uri": "proc://fiction/note", "readOnly": True,
            "effects": ["read"], **changes}


class CatalogParity(unittest.TestCase):
    def test_components_and_declared_exceptions(self):
        manifest = read(STATIC)
        generated = contracts.build_api_registry(federated=False)
        self.assertEqual(manifest["schema"], generated["schema"])
        self.assertEqual(read(ROOT / "contracts/nl-dsl-llm.json")["dsl"]["registry"], "contracts/api-registry.json")
        api = {r["id"]: r for r in manifest["endpoints"]}
        code = {r["id"]: r for r in generated["endpoints"]}
        self.assertEqual(len(api), len(manifest["endpoints"]))
        self.assertEqual(len(code), len(generated["endpoints"]))
        self.assertEqual(api.keys() - code.keys(), {"health.query", "dns.plan", "dns.inspect", "dns.cutover"})
        self.assertEqual(api["health.query"]["uri"]["uri"], code["health"]["uri"]["uri"])
        locations, transports = set(), set()
        for key in api.keys() & code.keys():
            a, b = api[key], code[key]
            self.assertEqual(a["uri"]["uri"], b["uri"]["uri"])
            self.assertEqual(a["readOnly"], b["readOnly"])
            if (a["protocol"], a.get("mcp")) != (b["protocol"], b.get("mcp")):
                transports.add(key)
            for x, y in zip(a["parameters"], b["parameters"], strict=True):
                if x["location"] != y["location"]:
                    locations.add((key, x["name"], x["location"]))
                self.assertEqual({**x, "location": y["location"]}, y)
        self.assertEqual(transports, {"heyasa.status"})
        self.assertEqual(locations, {("plans.get", "id", "path"), ("plans.get", "format", "query"),
                                     ("surfaces.discover", "env", "query"), ("surfaces.discover", "target", "query")})

    def test_resource_urn_is_not_an_operation_key(self):
        ops = contracts.COTUTORIAL_OPERATIONS
        uris = {r["uri"] for r in ops}
        self.assertEqual(len(uris), len(ops))
        self.assertTrue({op["uri"] for op in models.get_poa_operations()} <= uris)
        resources = {}
        for op in ops:
            resources.setdefault(op["urn"], set()).add(op["id"])
        self.assertEqual([v for v in resources.values() if len(v) > 1], [{"heyasa.status", "heyasa.preflight"}])

    def test_dockuri_projection_only(self):
        projection = read(PROJECTION)
        meta = read(Path(str(PROJECTION) + ".meta.json"))
        for path, digest in [(PROJECTION, meta["artifactSha256"]),
                             (ROOT / "src/registry/dockuri.registry.policy", meta["specSha256"]),
                             (PROJECTION.with_name("dockuri.toon"), meta["extraArtifacts"][0]["artifactSha256"])]:
            self.assertEqual("sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(), digest)
        self.assertIs(projection["grants_execution_authority"], False)
        ids = {e["uri"] for e in projection["entries"]}
        self.assertEqual(len(ids), meta["entryCount"])
        code = {op["uri"] for op in contracts.COTUTORIAL_OPERATIONS}
        self.assertEqual(len(ids & code), 8)
        self.assertEqual({i.rsplit("/", 2)[-2] for i in ids - code if i.replace("_", "-") in code},
                         {"clone_plan", "share_plan"})

    def test_generated_help(self):
        doc = build_help()
        self.assertEqual(json.loads(render_help("help-json")), doc)
        self.assertEqual(len(doc["endpoints"]), 11)
        self.assertEqual(sum(bool(x["pythonId"]) for x in doc["endpoints"]), 8)
        for row in doc["endpoints"]:
            self.assertEqual(row["outputStatus"], "UNKNOWN")
            self.assertIsNone(row["outputSchema"])
        md = render_help("help-md")
        self.assertIn("HELP.json", md)
        for row in doc["endpoints"]:
            self.assertIn(row["id"], md)
        for ext in ("json", "md"):
            target = ROOT / "docs" / ("HELP." + ext)
            if target.exists():
                self.assertEqual(target.read_text(encoding="utf-8"), render_help("help-" + ext) + "\n")


class Metadata(unittest.TestCase):
    def test_source_manifest(self):
        rows = rr._discover_json_operations(STATIC.parent, "fiction")
        ops = {op["uri"]: op for op, _ in rows}
        self.assertEqual(len(ops), 9)
        expected = {"tutorials.ask": ["query"], "dns.inspect": ["domain", "panel"], "plans.get": ["id"]}
        for endpoint in read(STATIC)["endpoints"]:
            uri = endpoint.get("uri", {}).get("uri")
            if not uri or not endpoint["readOnly"]:
                self.assertNotIn(uri, ops)
                continue
            op = ops[uri]
            self.assertEqual(op["inputSchema"].get("required", []), expected.get(endpoint["id"], []))
            self.assertEqual(op["outputSchema"], {})
            for p in endpoint["parameters"]:
                spec = op["inputSchema"]["properties"][p["name"]]
                self.assertEqual(spec["x-wellmanifest-location"], p["location"])
                for key in ("type", "enum", "default"):
                    self.assertEqual(spec.get(key), p.get(key))

    def test_explicit_and_nested_declarations(self):
        inputs = {"type": "object", "properties": {"n": {"type": "integer", "minimum": 1}},
                  "required": ["n"], "additionalProperties": False}
        for output in ({"type": "object", "properties": {"ok": {"type": "boolean"}}}, {"type": "number"}):
            fields = {"inputSchema": inputs, "outputSchema": output}
            for kwargs in (fields, {"mcp": fields}):
                cat = fixture(sample(**kwargs))["apiFitCatalog"]
                self.assertIs(cat["executionAllowed"], False)
                op, = cat["operations"]
                self.assertEqual((op["inputSchema"], op["outputSchema"]), (inputs, output))
                self.assertEqual(cat["catalogDigest"], rr._seal_catalog(cat))
                self.assertEqual(cat["revision"], rr._catalog_revision([op]))

    def test_absence_vs_empty(self):
        self.assertEqual(rr.endpoint_schemas(sample()), (None, None))
        self.assertEqual(rr.endpoint_schemas(sample(parameters=[], outputSchema={})),
                         ({"type": "object", "properties": {}, "additionalProperties": False}, {}))

    def test_preserve_constraints(self):
        params = [{"name": "count", "type": "integer", "minimum": 1, "required": True},
                  {"name": "ok", "type": "boolean", "default": False},
                  {"name": "tags", "schema": {"type": "array", "items": {"type": "string"}}}]
        op, = fixture(sample(parameters=params))["apiFitCatalog"]["operations"]
        self.assertEqual(op["inputSchema"], {
            "type": "object", "required": ["count"], "additionalProperties": False,
            "properties": {"count": {"type": "integer", "minimum": 1},
                           "ok": {"type": "boolean", "default": False}, "tags": params[2]["schema"]}})

    def test_reject_invalid_or_ineligible_entries(self):
        arg = {"name": "n", "type": "integer"}
        cases = [{"readOnly": False}, {"requiresConfirmation": True}, {"effects": ["unknown"]},
                 {"inputSchema": {"type": "string"}}, {"outputSchema": None},
                 {"inputSchema": {"type": "object", "required": True}},
                 {"outputSchema": {"type": "unknown"}}, {"outputSchema": {"type": "string", "writeOnly": True}},
                 {"parameters": [dict(arg, default=float("nan"))]},
                 {"parameters": [dict(arg, enum=[1], default=2)]},
                 {"parameters": [dict(arg, **{"$ref": "urn:example:unsupported"})]},
                 {"parameters": [arg, arg]}, {"parameters": [dict(arg, type="unknown")]},
                 {"parameters": [dict(arg, required="false")]}, {"parameters": [dict(arg, secret=True)]},
                 {"outputSchema": {"type": "object", "properties": {"n": {"$ref": "urn:example:missing"}}}},
                 {"outputSchema": {"type": "string"}, "mcp": {"outputSchema": {"type": "integer"}}}]
        for changes in cases:
            with self.subTest(changes=changes):
                self.assertEqual(fixture(sample(**changes))["apiFitCatalog"]["operations"], [])

    def test_republication_is_not_a_new_observation(self):
        original = fixture(sample(parameters=[]))
        renewed = rr.refresh_repo_registry(original, now="2026-01-01T11:00:00Z")
        a, b = original["apiFitCatalog"], renewed["apiFitCatalog"]
        self.assertEqual(original["generatedAt"], START)
        self.assertEqual(renewed["generatedAt"], START)
        self.assertEqual(a["revision"], b["revision"])
        self.assertNotEqual(a["expiresAt"], b["expiresAt"])
        self.assertNotEqual(a["catalogDigest"], b["catalogDigest"])
        self.assertNotIn("observedAt", renewed)

    def test_explicit_and_flat_must_agree(self):
        params = [{"name": "count", "type": "integer", "required": True, "location": "query"}]
        inputs = {"type": "object", "properties": {"count": {"type": "integer", "minimum": 1}},
                  "required": ["count"]}
        result, _ = rr.endpoint_schemas(sample(parameters=params, inputSchema=inputs))
        self.assertEqual(result["properties"]["count"],
                         {"type": "integer", "minimum": 1, "x-wellmanifest-location": "query"})
        self.assertNotIn("x-wellmanifest-location", inputs["properties"]["count"])
        for bad in (dict(inputs, required=[]), dict(inputs, properties={"count": {"type": "string"}})):
            with self.assertRaises(ValueError):
                rr.endpoint_schemas(sample(parameters=params, inputSchema=bad))

    def test_schema_sensitive_revision(self):
        first = fixture(sample(outputSchema={"type": "number"}))["apiFitCatalog"]
        second = fixture(sample(outputSchema={"type": "string"}))["apiFitCatalog"]
        self.assertNotEqual(first["catalogDigest"], second["catalogDigest"])
        self.assertNotEqual(first["revision"], second["revision"])

    def test_existing_generation_profile(self):
        try:
            from jsonschema import Draft202012Validator
        except ModuleNotFoundError as e:
            if e.name != "jsonschema":
                raise
            self.skipTest("jsonschema unavailable")
        schema = contracts.build_tutorial_json_schema()
        Draft202012Validator.check_schema(schema)
        check = Draft202012Validator(schema)
        failures = {}
        counts = {}
        for file in ("builtin-templates", "uribus-scenarios"):
            items = read(ROOT / "src/cotutorial/data" / (file + ".json"))["templates"]
            counts[file] = len(items)
            for item in items:
                for err in check.iter_errors(item):
                    failures.setdefault(item["id"], []).append(err.validator)
        self.assertEqual(counts, {"builtin-templates": 13, "uribus-scenarios": 19})
        self.assertEqual(failures, {})

        def _tutorial_with_action(action):
            return {
                "id": "schema-check",
                "title": "Schema negative check",
                "summary": "Ensures invalid actions stay rejected.",
                "steps": [{
                    "id": "s1",
                    "title": "Single step",
                    "actor": "machine",
                    "kind": "write",
                    "description": "Negative action test",
                    "actions": [action],
                }],
            }

        for invalid_action in (
            {"uri": "http://example.com/run"},
            {},
            {"cmd": ""},
            {"uri": "proc://cotutorial/health/query", "cmd": "echo hi"},
            {"cmd": "echo hi", "unexpected": True},
        ):
            self.assertFalse(check.is_valid(_tutorial_with_action(invalid_action)), invalid_action)

    def test_apifit_preview_only(self):
        try:
            from apifit.uribus import catalog_snapshot
        except ModuleNotFoundError as e:
            if e.name != "apifit":
                raise
            self.skipTest("optional ApiFit unavailable")
        from cotutorial.catalog_preview import plan_catalog_operation, CatalogPreviewError
        data = fixture(sample(parameters=[{"name": "query", "type": "string", "required": True}]), now=None)
        cat = catalog_snapshot(data["apiFitCatalog"])
        name = cat["operations"][0]["id"]
        def preview(args):
            return plan_catalog_operation(read=rr.LocalCatalogReader(data), choose=lambda _: name,
                                          allowed_ids={name}, arguments=args)
        plan = preview({"query": "note"})
        self.assertIs(plan["executed"], False)
        self.assertIs(plan["executionAllowed"], False)
        for bad in ({}, {"query": 3}, {"query": "note", "extra": 1}):
            with self.assertRaises(CatalogPreviewError):
                preview(bad)


if __name__ == "__main__":
    unittest.main()
