"""Single-Source-of-Truth (`wellmanifest/nl-api-llm` & `nl-dsl-llm`) contract registry,
federated Lockerless secret-plane classification, A2A agent card & dispatcher,
MCP tool schema generator, and GBNF / JSON Schema compilers for cotutorial.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from cotutorial import redact_secrets

CONTRACT_VERSION = "0.9.0"
NL_API_SCHEMA = "wellmanifest.nl-api-llm/api-manifest/v1"
API_REGISTRY_SCHEMA = "wellmanifest.api-registry/v1"

_CAPABILITY_RESULT_OPS = frozenset({"share.create"})
_DSL_LINE_RE = re.compile(r'^([a-z][a-z0-9_]*\.[a-z0-9_.]+)((?:\s+[a-z_]+=(?:"(?:[^"\\]|\\.)*"|\S+))*)\s*$')
_DSL_ARG_RE = re.compile(r'([a-z_]+)=("(?:[^"\\]|\\.)*"|\S+)')

_BUILTIN_LOCKERLESS_CORE_OPS: List[Dict[str, Any]] = [
    {
        "id": "secret.list",
        "method": "GET",
        "path": "/api/v1/secrets",
        "args": [],
        "uri": "proc://lockerless/secrets/list",
        "mcp": "lockerless_secret_list",
        "skill": "secrets",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "List secret names, origins and field names (never values).",
        "nl": {"pl": ["pokaz wpisy w lockerless", "lista sekretow", "pokaz sekrety", "pokaz hasla"], "en": ["list secrets", "show lockerless entries"]},
    },
    {
        "id": "secret.put",
        "method": "PUT",
        "path": "/api/v1/secrets/{name}",
        "args": [
            {"name": "name", "required": True},
            {"name": "origin", "required": False},
            {"name": "field", "required": False},
            {"name": "value", "required": False, "secret": True},
        ],
        "uri": "proc://lockerless/secrets/put",
        "mcp": "lockerless_secret_put",
        "skill": "secrets",
        "principals": ["person"],
        "mutates": True,
        "reveals": False,
        "summary": "Store or update a secret bound to an HTTPS origin.",
        "nl": {"pl": ["zapisz sekret w lockerless", "dodaj haslo do lockerless", "usun sekrety w lockerless", "usuwaj sekret"], "en": ["store secret in lockerless", "put secret"]},
    },
    {
        "id": "secret.get",
        "method": "POST",
        "path": "/api/v1/secrets/{name}/reveal",
        "args": [{"name": "name", "required": True}, {"name": "field", "required": False}],
        "uri": "proc://lockerless/secrets/reveal",
        "mcp": "lockerless_secret_get",
        "skill": "secrets",
        "principals": ["person"],
        "mutates": False,
        "reveals": True,
        "summary": "Reveal one field to its owner (audited). Agents use lease.issue instead.",
        "nl": {"pl": ["pokaz wartosc sekretu", "odslon sekret w lockerless"], "en": ["reveal secret"]},
    },
    {
        "id": "lease.issue",
        "method": "POST",
        "path": "/api/v1/secrets/{name}/lease",
        "args": [
            {"name": "name", "required": True},
            {"name": "origin", "required": True},
            {"name": "field", "required": False},
            {"name": "purpose", "required": False},
        ],
        "uri": "proc://lockerless/leases/issue",
        "mcp": "lockerless_lease_issue",
        "skill": "leases",
        "principals": ["person", "service", "grantee"],
        "mutates": True,
        "reveals": True,
        "summary": "Issue an audited origin-bound credential-lease.v1 handle.",
        "nl": {"pl": ["wydaj lease", "wydaj lease openrouter", "pobierz lease z lockerless"], "en": ["issue lease", "issue lease from lockerless"]},
    },
    {
        "id": "share.create",
        "method": "POST",
        "path": "/api/v1/shares",
        "args": [{"name": "name", "required": True}, {"name": "ttl_minutes", "type": "integer", "required": False}],
        "uri": "proc://lockerless/shares/create",
        "mcp": "lockerless_share_create",
        "skill": "shares",
        "principals": ["person"],
        "mutates": True,
        "reveals": False,
        "summary": "Create a one-time single-view share link (#fragment capability).",
        "nl": {"pl": ["utworz jednorazowy link lockerless", "udostepnij sekret share"], "en": ["create one-time share link"]},
    },
    {
        "id": "share.open",
        "method": "POST",
        "path": "/api/v1/shares/open",
        "args": [{"name": "token", "required": True, "secret": True}],
        "uri": "proc://lockerless/shares/open",
        "mcp": "lockerless_share_open",
        "skill": "shares",
        "principals": ["anyone"],
        "mutates": True,
        "reveals": True,
        "summary": "Consume a one-time share token.",
        "nl": {"pl": ["otworz link share lockerless"], "en": ["open share token"]},
    },
    {
        "id": "approval.request",
        "method": "POST",
        "path": "/api/v1/approvals",
        "args": [
            {"name": "entry", "required": True},
            {"name": "field", "required": False},
            {"name": "owner", "required": False},
            {"name": "purpose", "required": True},
        ],
        "uri": "proc://lockerless/approvals/request",
        "mcp": "lockerless_approval_request",
        "skill": "approvals",
        "principals": ["person", "service"],
        "mutates": True,
        "reveals": False,
        "summary": "Request owner approval for a scoped lease.",
        "nl": {"pl": ["popros o zgode lockerless", "prosba o akceptacje"], "en": ["request lockerless approval"]},
    },
    {
        "id": "approval.decide",
        "method": "POST",
        "path": "/api/v1/approvals/{id}/decide",
        "args": [
            {"name": "id", "type": "integer", "required": True},
            {"name": "decision", "required": True, "enum": ["approve", "deny"]},
        ],
        "uri": "proc://lockerless/approvals/decide",
        "mcp": "lockerless_approval_decide",
        "skill": "approvals",
        "principals": ["person"],
        "mutates": True,
        "reveals": False,
        "summary": "Approve or deny a pending Lockerless request (owner boundary).",
        "nl": {"pl": ["zatwierdz prosbe lockerless", "odrzuc prosbe"], "en": ["decide lockerless approval"]},
    },
    {
        "id": "approval.list",
        "method": "GET",
        "path": "/api/v1/approvals",
        "args": [],
        "uri": "proc://lockerless/approvals/list",
        "mcp": "lockerless_approval_list",
        "skill": "approvals",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "List pending or decided approvals.",
        "nl": {"pl": ["lista prosb lockerless", "pokaz akceptacje"], "en": ["list lockerless approvals"]},
    },
    {
        "id": "audit.list",
        "method": "GET",
        "path": "/api/v1/audit",
        "args": [{"name": "limit", "type": "integer", "required": False}],
        "uri": "proc://lockerless/audit/list",
        "mcp": "lockerless_audit_list",
        "skill": "audit",
        "principals": ["person"],
        "mutates": False,
        "reveals": False,
        "summary": "Read secret-free Lockerless audit events.",
        "nl": {"pl": ["pokaz audyt lockerless", "historia audytu lockerless"], "en": ["list lockerless audit"]},
    },
    {
        "id": "stale.list",
        "method": "GET",
        "path": "/api/v1/stale",
        "args": [],
        "uri": "proc://lockerless/stale/list",
        "mcp": "lockerless_stale_list",
        "skill": "secrets",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "List stale or permanently reachable Lockerless credentials.",
        "nl": {"pl": ["pokaz przestarzale sekrety", "przestarzale wpisy lockerless"], "en": ["list stale secrets", "show stale credentials"]},
    },
]

COTUTORIAL_OPERATIONS: List[Dict[str, Any]] = [
    {
        "id": "health",
        "method": "GET",
        "path": "/health",
        "uri": "proc://cotutorial/health/query",
        "urn": "urn:heyasa:cotutorial:health:query",
        "skill": "system",
        "principals": ["anyone"],
        "mutates": False,
        "reveals": False,
        "summary": "Service health",
        "args": [],
        "nl": {"pl": ["^(status|zdrowie|health)$"], "en": ["^(health|status|ping)$"]},
    },
    {
        "id": "templates.list",
        "method": "GET",
        "path": "/v1/templates",
        "uri": "proc://cotutorial/templates/list",
        "urn": "urn:heyasa:cotutorial:templates:list",
        "mcp": "cotutorial_templates",
        "skill": "tutorials",
        "principals": ["anyone"],
        "mutates": False,
        "reveals": False,
        "summary": "List built-in cotutorial templates.",
        "args": [],
        "nl": {"pl": ["^(pokaz|lista) szablon(y|ow)$"], "en": ["^(list|show) templates$"]},
    },
    {
        "id": "tutorials.generate",
        "method": "POST",
        "path": "/v1/tutorials/generate",
        "uri": "proc://cotutorial/tutorial/generate/v1",
        "urn": "urn:heyasa:cotutorial:tutorial:generate",
        "mcp": "cotutorial_generate",
        "skill": "tutorials",
        "principals": ["person", "service"],
        "mutates": True,
        "reveals": False,
        "summary": "Generate a validated hybrid human+AI tutorial DAG via oqllm with secret redaction.",
        "args": [
            {"name": "problem", "type": "string", "required": True},
            {"name": "template_id", "type": "string", "required": False},
            {"name": "lang", "type": "string", "required": False, "default": "pl"},
        ],
        "nl": {"pl": ["^(generuj|utworz) tutorial (?<problem>.+)$"], "en": ["^generate tutorial (?<problem>.+)$"]},
    },
    {
        "id": "tutorials.plan",
        "method": "POST",
        "path": "/v1/tutorials/plan",
        "uri": "proc://cotutorial/tutorial/plan/v1",
        "urn": "urn:heyasa:cotutorial:tutorial:plan",
        "mcp": "cotutorial_plan",
        "skill": "tutorials",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "Compute topological execution waves separating machine steps and human boundaries.",
        "args": [{"name": "target", "type": "string", "required": True}],
        "nl": {"pl": ["^(zaplanuj|plan) (?<target>.+)$"], "en": ["^plan (?<target>.+)$"]},
    },
    {
        "id": "plans.get",
        "method": "GET",
        "path": "/v1/plans/{id}",
        "uri": "proc://cotutorial/plans/get",
        "urn": "urn:heyasa:cotutorial:plans:get",
        "mcp": "cotutorial_plan_get",
        "skill": "plans",
        "principals": ["anyone"],
        "mutates": False,
        "reveals": False,
        "summary": "Retrieve addressable plan by template or run ID.",
        "args": [
            {"name": "id", "type": "string", "required": True},
            {"name": "format", "type": "string", "required": False, "default": "json", "enum": ["json", "markdown", "shell", "uribus_jsonl"]},
        ],
        "nl": {"pl": ["^pobierz plan (?<id>[A-Za-z0-9._-]+)$"], "en": ["^get plan (?<id>[A-Za-z0-9._-]+)$"]},
    },
    {
        "id": "tutorials.verify",
        "method": "POST",
        "path": "/v1/tutorials/verify",
        "uri": "proc://cotutorial/tutorial/verify/v1",
        "urn": "urn:heyasa:cotutorial:tutorial:verify",
        "mcp": "cotutorial_verify",
        "skill": "tutorials",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "Run read-only probes for a tutorial and pause cleanly at any human-required boundary.",
        "args": [{"name": "target", "type": "string", "required": True}],
        "nl": {"pl": ["^(zweryfikuj|sprawdz) (?<target>.+)$"], "en": ["^verify (?<target>.+)$"]},
    },
    {
        "id": "tutorials.analyze",
        "method": "POST",
        "path": "/v1/tutorials/analyze",
        "uri": "proc://cotutorial/tutorial/analyze/v1",
        "urn": "urn:heyasa:cotutorial:tutorial:analyze",
        "mcp": "cotutorial_analyze",
        "skill": "tutorials",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "Analyze a failing step or blocker observation through oqllm.com.",
        "args": [
            {"name": "target", "type": "string", "required": True},
            {"name": "step_id", "type": "string", "required": True},
        ],
        "nl": {"pl": ["^analizuj blad (?<target>.+)$"], "en": ["^analyze blocker (?<target>.+)$"]},
    },
    {
        "id": "heyasa.preflight",
        "method": "GET",
        "path": "/v1/heyasa/preflight",
        "uri": "proc://cotutorial/heyasa/preflight/v1",
        "urn": "urn:heyasa:cotutorial:site:apk.heyasa.com",
        "mcp": "cotutorial_heyasa_preflight",
        "skill": "tutorials",
        "principals": ["local"],
        "mutates": False,
        "reveals": False,
        "summary": "Check the configured local Heyasa² archive, checksums and production binding offline. No deployment.",
        "args": [{"name": "scope", "type": "string", "required": False,
                  "enum": ["package", "deployment"], "default": "deployment"}],
        "nl": {"pl": ["^sprawdź pakiet heyasa2$"], "en": ["^check heyasa2 package$"]},
    },
    {
        "id": "heyasa.status",
        "method": "GET",
        "path": "/v1/heyasa/status",
        "uri": "proc://cotutorial/heyasa/status/v1",
        "urn": "urn:heyasa:cotutorial:site:apk.heyasa.com",
        "mcp": "cotutorial_heyasa_status",
        "skill": "tutorials",
        "principals": ["anyone"],
        "mutates": False,
        "reveals": False,
        "summary": "Check the public Heyasa² login page, TLS, health and anonymous access rejection at apk.heyasa.com.",
        "args": [],
        "nl": {"pl": ["^sprawdź publikację heyasa2$"], "en": ["^check heyasa2 deployment$"]},
    },
    {
        "id": "tutorials.ask",
        "method": "POST",
        "path": "/v1/tutorials/ask",
        "uri": "proc://cotutorial/tutorial/ask/v1",
        "urn": "urn:heyasa:cotutorial:tutorial:ask",
        "mcp": "cotutorial_ask",
        "skill": "tutorials",
        "principals": ["anyone"],
        "mutates": False,
        "reveals": False,
        "summary": "Plan a PL/EN request locally without executing it or contacting external services.",
        "args": [{"name": "query", "type": "string", "required": True}],
        "nl": {"pl": ["^dopasuj (?<query>.+)$"], "en": ["^ask (?<query>.+)$"]},
    },
    {
        "id": "twinerd.status",
        "method": "GET",
        "path": "/v1/twinerd/connect",
        "uri": "proc://cotutorial/twinerd/status/v1",
        "urn": "urn:heyasa:cotutorial:twinerd:status",
        "mcp": "cotutorial_twinerd_status",
        "skill": "twinerd",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "Discover active Twinerd VMs, noVNC URLs, TellMesh links, and KVM connectors.",
        "args": [],
        "nl": {"pl": ["^(status|stan) (vm|twinerd)$"], "en": ["^twinerd status$"]},
    },
    {
        "id": "twinerd.guide_plan",
        "method": "POST",
        "path": "/v1/twinerd/guide-plan",
        "uri": "proc://cotutorial/twinerd/guide/v1",
        "urn": "urn:heyasa:cotutorial:twinerd:guide",
        "mcp": "cotutorial_twinerd_guide",
        "skill": "twinerd",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "Open tutorial HTML guide in Twinerd VM noVNC embedded browser with OSD coaching.",
        "args": [
            {"name": "target", "type": "string", "required": True},
            {"name": "vm", "type": "string", "required": False, "default": "default"},
        ],
        "nl": {"pl": ["^pokaz w novnc (?<target>.+)$"], "en": ["^twinerd guide (?<target>.+)$"]},
    },
    {
        "id": "twinerd.demo",
        "method": "POST",
        "path": "/v1/twinerd/demo",
        "uri": "proc://cotutorial/twinerd/demo/v1",
        "urn": "urn:heyasa:cotutorial:twinerd:demo",
        "mcp": "cotutorial_twinerd_demo",
        "skill": "twinerd",
        "principals": ["person", "service"],
        "mutates": True,
        "reveals": False,
        "summary": "Observe Twinerd VM frame, plan KVM actions via OQLLM Vision/POA, and run bounded AI KVM demo.",
        "args": [
            {"name": "target", "type": "string", "required": True},
            {"name": "vm", "type": "string", "required": False, "default": "default"},
            {"name": "connector", "type": "string", "required": False, "default": "twinerd"},
            {"name": "dry_run", "type": "boolean", "required": False, "default": True},
        ],
        "nl": {"pl": ["^demo kvm (?<target>.+)$"], "en": ["^twinerd demo (?<target>.+)$"]},
    },
    {
        "id": "surfaces.discover",
        "method": "GET",
        "path": "/v1/surfaces",
        "uri": "proc://cotutorial/surfaces/discover/v1",
        "urn": "urn:heyasa:cotutorial:surfaces:discover",
        "mcp": "cotutorial_surfaces",
        "skill": "surfaces",
        "principals": ["anyone"],
        "mutates": False,
        "reveals": False,
        "summary": "Probe available TUI, GUI, and VUI surface backends across local, Twinerd, Kasm, willmux, Docker, and SSH environments (read-only).",
        "args": [
            {
                "name": "env",
                "type": "string",
                "required": False,
                "default": "all",
                "enum": ["all", "local", "twinerd", "kasm", "willmux", "docker", "ssh"],
            },
            {"name": "target", "type": "string", "required": False, "default": "default"},
        ],
        "nl": {"pl": ["^(powierzchnie|surfaces)( (?<env>[a-z]+))?$"], "en": ["^surfaces( (?<env>[a-z]+))?$"]},
    },
    {
        "id": "surfaces.run",
        "method": "POST",
        "path": "/v1/surfaces/run",
        "uri": "proc://cotutorial/surfaces/run/v1",
        "urn": "urn:heyasa:cotutorial:surfaces:run",
        "mcp": "cotutorial_surface_run",
        "skill": "surfaces",
        "principals": ["person", "service"],
        "mutates": True,
        "reveals": False,
        "summary": "Execute a Co-Tutorial scenario across TUI, GUI, and VUI surfaces on local, Twinerd, Kasm, willmux, Docker, or SSH fail-closed.",
        "args": [
            {"name": "target", "type": "string", "required": True},
            {"name": "surface", "type": "string", "required": False, "default": "auto", "enum": ["auto", "tui", "gui", "vui"]},
            {
                "name": "env",
                "type": "string",
                "required": False,
                "default": "local",
                "enum": ["local", "twinerd", "kasm", "willmux", "docker", "ssh"],
            },
            {"name": "env_target", "type": "string", "required": False},
            {"name": "yes", "type": "boolean", "required": False, "default": False},
            {"name": "receipt_out", "type": "string", "required": False},
        ],
        "nl": {"pl": ["^uruchom powierzchnie (?<target>.+)$"], "en": ["^run surface (?<target>.+)$"]},
    },
    {
        "id": "twinerd.clone_plan",
        "method": "POST",
        "path": "/v1/twinerd/clone-plan",
        "uri": "proc://cotutorial/twinerd/clone-plan/v1",
        "urn": "urn:heyasa:cotutorial:twinerd:clone_plan",
        "mcp": "cotutorial_twinerd_clone_plan",
        "skill": "twinerd",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "Plan non-secret browser tab/cookie cloning (twinerd-browser-vault) and Lockerless password import commands.",
        "args": [
            {"name": "browser", "type": "string", "required": False, "default": "auto"},
            {"name": "vm", "type": "string", "required": False, "default": "cotutorial-vm"},
        ],
        "nl": {
            "pl": ["^klonuj przegladarke$", "sklonuj chrome", "klonuj chrome", "sklonuj przegladarke"],
            "en": ["^clone browser$", "clone chrome"],
        },
    },
    {
        "id": "twinerd.service_share_plan",
        "method": "POST",
        "path": "/v1/twinerd/service-share/plan",
        "uri": "proc://cotutorial/twinerd/share-plan/v1",
        "urn": "urn:heyasa:cotutorial:twinerd:share_plan",
        "mcp": "cotutorial_twinerd_share_plan",
        "skill": "twinerd",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "Plan TellMesh service sharing + Lockerless lease handoff (e.g. OQLLM to Codex) without exposing raw secrets.",
        "args": [
            {"name": "service", "type": "string", "required": False, "default": "oqllm"},
            {"name": "target", "type": "string", "required": False, "default": "codex"},
            {"name": "secret_name", "type": "string", "required": False, "default": "openrouter"},
            {"name": "origin", "type": "string", "required": False, "default": "https://openrouter.ai"},
        ],
        "nl": {"pl": ["^udostepnij oqllm$"], "en": ["^share service$"]},
    },
    {
        "id": "twinerd.secret_relay_plan",
        "method": "POST",
        "path": "/v1/twinerd/secret-relay/plan",
        "uri": "proc://cotutorial/twinerd/secret-relay/v1",
        "urn": "urn:heyasa:cotutorial:twinerd:secret_relay",
        "mcp": "cotutorial_twinerd_secret_relay_plan",
        "skill": "secrets",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "Plan single-use Lockerless 2FA/OTP relay & VM clipboard seal without passing raw secret values.",
        "args": [
            {"name": "kind", "type": "string", "required": False, "default": "otp"},
            {"name": "origin", "type": "string", "required": False, "default": "https://github.com"},
            {"name": "ttl", "type": "integer", "required": False, "default": 20},
            {"name": "vm", "type": "string", "required": False, "default": "default"},
        ],
        "nl": {"pl": ["^przekaz (otp|2fa)$"], "en": ["^plan secret relay$"]},
    },
    {
        "id": "runs.list",
        "method": "GET",
        "path": "/v1/runs",
        "uri": "proc://cotutorial/runs/list",
        "urn": "urn:heyasa:cotutorial:runs:list",
        "skill": "runs",
        "principals": ["anyone"],
        "mutates": False,
        "reveals": False,
        "summary": "List executed/reusable scenario runs from user.cotutorial.com / CLI / browser.",
        "args": [{"name": "limit", "type": "integer", "required": False, "default": 20}],
        "nl": {"pl": ["^(pokaz|lista) uruchomien$"], "en": ["^list runs$"]},
    },
    {
        "id": "runs.save",
        "method": "POST",
        "path": "/v1/runs",
        "uri": "proc://cotutorial/runs/save",
        "urn": "urn:heyasa:cotutorial:runs:save",
        "skill": "runs",
        "principals": ["person", "service"],
        "mutates": True,
        "reveals": False,
        "summary": "Persist an executed scenario run with step_results and UriBus log for future reuse.",
        "args": [
            {"name": "run_id", "type": "string", "required": True},
            {"name": "scenario_id", "type": "string", "required": True},
        ],
        "nl": {"pl": ["^zapisz scenariusz (?<run_id>\\S+)$"], "en": ["^save run (?<run_id>\\S+)$"]},
    },
    {
        "id": "agent.context",
        "method": "GET",
        "path": "/v1/agent-context",
        "uri": "proc://cotutorial/agent/context",
        "urn": "urn:heyasa:cotutorial:agent:context",
        "skill": "agent",
        "principals": ["anyone"],
        "mutates": False,
        "reveals": False,
        "summary": "Return live cotutorial architecture, 5-mode UriBus rules, CLI help, API registry, and templates.",
        "args": [],
        "nl": {"pl": ["^kontekst agenta$"], "en": ["^agent context$"]},
    },
    {
        "id": "catalog.federated",
        "method": "GET",
        "path": "/v1/catalog",
        "uri": "proc://cotutorial/catalog/federated",
        "urn": "urn:heyasa:cotutorial:catalog:federated",
        "mcp": "cotutorial_federated_catalog",
        "skill": "agent",
        "principals": ["anyone"],
        "mutates": False,
        "reveals": False,
        "summary": "Export federated cotutorial + Lockerless SSOT catalog (nl-api, MCP, A2A, GBNF, JSON Schema).",
        "args": [{"name": "format", "type": "string", "required": False, "default": "federated"}],
        "nl": {"pl": ["^katalog sfederowany$"], "en": ["^federated catalog$"]},
    },
    {
        "id": "lockerless.metadata",
        "method": "GET",
        "path": "/v1/lockerless/metadata",
        "uri": "proc://cotutorial/lockerless/metadata",
        "urn": "urn:heyasa:cotutorial:lockerless:metadata",
        "mcp": "cotutorial_lockerless_metadata",
        "skill": "secrets",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "List Lockerless secret entry names, origins, and fields without reading secret values.",
        "args": [],
        "nl": {"pl": ["^metadane lockerless$"], "en": ["^lockerless metadata$"]},
    },
    {
        "id": "auth.device.start",
        "method": "POST",
        "path": "/v1/auth/device",
        "uri": "proc://cotutorial/auth/device/start",
        "urn": "urn:heyasa:cotutorial:auth:device:start",
        "skill": "auth",
        "principals": ["anyone"],
        "mutates": True,
        "reveals": False,
        "summary": "PersonAuth CLI device grant",
        "args": [],
        "nl": {"pl": ["^zaloguj urzadzenie$"], "en": ["^device login$"]},
    },
    {
        "id": "decide.route",
        "method": "POST",
        "path": "/v1/decide",
        "uri": "proc://cotutorial/decide/v1",
        "urn": "urn:heyasa:cotutorial:decide:route",
        "mcp": "cotutorial_decide",
        "skill": "agent",
        "principals": ["anyone", "person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "Run System One single-pass typed URI decision with Policy-DSL negation guard.",
        "args": [
            {"name": "query", "type": "string", "required": True},
            {"name": "autonomy_mode", "type": "string", "required": False, "default": "confirm"},
        ],
        "nl": {"pl": ["^zdecyduj (?<query>.+)$"], "en": ["^decide (?<query>.+)$"]},
    },
    {
        "id": "tutorials.record",
        "method": "POST",
        "path": "/v1/tutorials/record",
        "uri": "proc://cotutorial/tutorial/record/v1",
        "urn": "urn:heyasa:cotutorial:tutorial:record",
        "mcp": "cotutorial_record",
        "skill": "tutorials",
        "principals": ["person", "service"],
        "mutates": True,
        "reveals": False,
        "summary": "Compile a Chrome CDP trace or live session into a secret-stripped cotutorial.tutorial/v1 DAG + UriBus template.",
        "args": [
            {"name": "vm", "type": "string", "required": False, "default": "default"},
            {"name": "cdp_port", "type": "integer", "required": False, "default": 9222},
            {"name": "from_trace", "type": "string", "required": False},
            {"name": "tutorial_id", "type": "string", "required": False},
            {"name": "title", "type": "string", "required": False},
            {"name": "duration_seconds", "type": "integer", "required": False, "default": 15},
        ],
        "nl": {"pl": ["^nagraj sesje (?<title>.+)$", "^nagraj przegladarke$"], "en": ["^record browser$", "^record tutorial (?<title>.+)$"]},
    },
    {
        "id": "watch.tick",
        "method": "POST",
        "path": "/v1/watch/tick",
        "uri": "proc://cotutorial/watch/tick/v1",
        "urn": "urn:heyasa:cotutorial:watch:tick",
        "mcp": "cotutorial_watch",
        "skill": "watch",
        "principals": ["person", "service"],
        "mutates": False,
        "reveals": False,
        "summary": "Run proactive SENSOR -> TRIGGER -> PLAN tick for TLS expiry, HTTP health, Lockerless staleness, and Twinerd VM readiness.",
        "args": [
            {"name": "tls_targets", "type": "string", "required": False},
            {"name": "http_targets", "type": "string", "required": False},
            {"name": "check_lockerless", "type": "boolean", "required": False, "default": False},
            {"name": "check_twinerd", "type": "boolean", "required": False, "default": False},
            {"name": "warn_days", "type": "integer", "required": False, "default": 30},
        ],
        "nl": {"pl": ["^sprawdz sensory$", "^obserwuj tls (?<tls_targets>.+)$"], "en": ["^watch sensors$", "^watch tls (?<tls_targets>.+)$"]},
    },
]

_OPS_BY_ID: Dict[str, Dict[str, Any]] = {op["id"]: op for op in COTUTORIAL_OPERATIONS}


def classify_secret_plane_policy(op: Dict[str, Any]) -> Dict[str, Any]:
    """Classify an operation under wellmanifest/nl-dsl-llm CONF-11 secret-plane safety rules."""
    takes_secret = any(bool(a.get("secret")) for a in (op.get("args") or []))
    reveals_secret = bool(op.get("reveals")) or str(op.get("id") or "") in _CAPABILITY_RESULT_OPS
    if takes_secret:
        return {
            "bus_policy": "refuse_ephemeral_guard",
            "sensitivity": "secret",
            "ephemeral": True,
            "requires_human_channel": True,
        }
    if reveals_secret:
        return {
            "bus_policy": "ephemeral_secret",
            "sensitivity": "secret",
            "ephemeral": True,
            "requires_human_channel": False,
        }
    return {
        "bus_policy": "audited",
        "sensitivity": "internal",
        "ephemeral": False,
        "requires_human_channel": False,
    }


def _annotate_lockerless_ops(raw_ops: List[Dict[str, Any]], source: str) -> Dict[str, Any]:
    builtin_nl = {str(b.get("id") or ""): b.get("nl") for b in _BUILTIN_LOCKERLESS_CORE_OPS if b.get("nl")}
    ops: List[Dict[str, Any]] = []
    for raw in raw_ops:
        op = dict(raw)
        op["service"] = "lockerless"
        op["secret_plane"] = classify_secret_plane_policy(op)
        extra_nl = builtin_nl.get(str(op.get("id") or ""))
        if isinstance(extra_nl, dict):
            merged_nl = {
                "pl": list((op.get("nl") or {}).get("pl") or []),
                "en": list((op.get("nl") or {}).get("en") or []),
            }
            for lang in ("pl", "en"):
                for item in extra_nl.get(lang) or []:
                    if item not in merged_nl[lang]:
                        merged_nl[lang].append(item)
            op["nl"] = merged_nl
        ops.append(op)
    return {
        "service": "lockerless",
        "source": source,
        "operations": ops,
    }


def load_lockerless_contract() -> Dict[str, Any]:
    """Load pinned Lockerless contract via lockerless-py, sibling repo contract, or built-in subset."""
    try:
        import lockerless.contract as lk_contract  # type: ignore

        loaded = lk_contract.load()
        if isinstance(loaded, dict) and loaded.get("operations"):
            res = _annotate_lockerless_ops(list(loaded["operations"]), "lockerless-py")
            res["version"] = str(loaded.get("version") or "0.16.0")
            return res
    except Exception:
        pass

    candidates: List[Path] = []
    env_path = os.environ.get("LOCKERLESS_CONTRACT_PATH", "").strip()
    if env_path:
        candidates.append(Path(env_path).expanduser())
    github_root = Path(__file__).resolve().parents[4]
    candidates.append(github_root / "lockerless" / "lockerless-com" / "app" / "contract" / "lockerless.api.json")

    for cand in candidates:
        if cand.is_file():
            try:
                loaded = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and loaded.get("operations"):
                    res = _annotate_lockerless_ops(list(loaded["operations"]), f"file:{cand}")
                    res["version"] = str(loaded.get("version") or "0.16.0")
                    return res
            except Exception:
                continue

    res = _annotate_lockerless_ops(_BUILTIN_LOCKERLESS_CORE_OPS, "builtin-core")
    res["version"] = "0.16.0"
    return res


def build_api_registry(*, federated: bool = False) -> Dict[str, Any]:
    """Generate the canonical `wellmanifest.api-registry/v1` document from SSOT."""
    operations = []
    for op in COTUTORIAL_OPERATIONS:
        row = {
            "id": op["id"],
            "method": op["method"],
            "path": op["path"],
            "uri": op["uri"],
            "urn": op["urn"],
            "skill": op["skill"],
            "principals": list(op["principals"]),
            "mutating": bool(op["mutates"]),
            "mutates": bool(op["mutates"]),
            "reveals": bool(op["reveals"]),
            "summary": op["summary"],
            "args": list(op["args"]),
            "nl": dict(op["nl"]),
        }
        if op.get("mcp"):
            row["mcp"] = op["mcp"]
        operations.append(row)

    reg: Dict[str, Any] = {
        "schema": API_REGISTRY_SCHEMA,
        "nl_api_schema": NL_API_SCHEMA,
        "service": "api.cotutorial.com",
        "version": CONTRACT_VERSION,
        "operations": operations,
    }
    if federated:
        lk = load_lockerless_contract()
        reg["services"] = ["cotutorial", "lockerless"]
        reg["lockerless_contract"] = {"source": lk["source"], "version": lk["version"], "count": len(lk["operations"])}
        reg["lockerless_operations"] = lk["operations"]
    else:
        reg["services"] = [{"id": "cotutorial", "name": "CoTutorial", "protocol": "mcp"}]
        reg["endpoints"] = [_nl_endpoint(op) for op in operations]
    return reg


LOCAL_TOOLS = frozenset({"cotutorial_ask", "cotutorial_heyasa_status", "cotutorial_heyasa_preflight"})


def _nl_endpoint(op):
    protected = op["reveals"] or any(arg.get("secret") for arg in op["args"])
    endpoint = {
        "id": op["id"], "service": "cotutorial", "protocol": "mcp" if op.get("mcp") else "uri",
        "title": op["summary"], "readOnly": not op["mutates"], "roles": op["principals"],
        "uri": {"uri": op["uri"], "allowedRoles": op["principals"],
                "ephemeral": protected or op["id"] == "tutorials.ask",
                "sensitivity": "secret" if protected else "restricted" if op["mutates"] else "internal"},
        "parameters": [{"name": arg["name"], "type": arg["type"], "location": "body",
                        "required": bool(arg.get("required")),
                        **{k: arg[k] for k in ("enum", "default") if k in arg and not arg.get("secret")}}
                       for arg in op["args"]],
        "nlIntents": [{"lang": lang, "phrases": [], "patterns": patterns}
                      for lang, patterns in op["nl"].items() if lang in ("pl", "en")],
    }
    if op.get("mcp"):
        endpoint["mcp"] = {"tool": op["mcp"]}
    if op.get("mcp") in LOCAL_TOOLS:
        endpoint["menuBinding"] = {
            "category": "cotutorial", "group": "local",
            "label": {"tutorials.ask": "Zaplanuj zadanie", "heyasa.status": "Sprawdź publikację Heyasa²",
                      "heyasa.preflight": "Sprawdź pakiet Heyasa²"}[op["id"]],
            "interactionType": "view_navigate" if op["args"] else "trigger",
        }
    return endpoint


def build_local_menu():
    items, index = [], []
    for endpoint in build_api_registry()["endpoints"]:
        binding = endpoint.get("menuBinding")
        if not binding or not endpoint["readOnly"]:
            continue
        key = endpoint["id"]
        common = {"id": key, "endpointId": key, "interactionType": binding["interactionType"]}
        items.append(dict(common, label=binding["label"], description=endpoint["title"]))
        index.append(dict(common, title=binding["label"], category=binding["category"],
                          group=binding["group"], keywords=[key, endpoint["title"]]))
    return {"schema": "wellmanifest.menu-tree/v1", "version": CONTRACT_VERSION,
            "categories": [{"id": "cotutorial", "title": "CoTutorial",
                            "groups": [{"id": "local", "title": "Lokalnie", "items": items}]}],
            "searchIndex": index}


def _arg_json_schema(arg: Dict[str, Any]) -> Dict[str, Any]:
    atype = str(arg.get("type") or "string")
    if atype in ("integer", "boolean"):
        schema: Dict[str, Any] = {"type": atype}
    elif atype == "object":
        schema = {"type": "object", "additionalProperties": {"type": "string"}}
    else:
        schema = {"type": "string"}
    if "default" in arg:
        schema["default"] = arg["default"]
    if arg.get("enum"):
        schema["enum"] = list(arg["enum"])
    if arg.get("secret"):
        schema["writeOnly"] = True
    return schema


def build_mcp_tools(*, include_lockerless: bool = False) -> List[Dict[str, Any]]:
    """Compile MCP tools/list schemas directly from SSOT operations (`NUL-015`)."""
    source_ops = list(COTUTORIAL_OPERATIONS)
    if include_lockerless:
        source_ops.extend(load_lockerless_contract()["operations"])

    tools: List[Dict[str, Any]] = []
    for op in source_ops:
        mcp_name = op.get("mcp")
        if not mcp_name:
            continue
        props: Dict[str, Any] = {}
        required: List[str] = []
        for arg in op.get("args") or []:
            aname = str(arg["name"])
            props[aname] = _arg_json_schema(arg)
            if arg.get("required"):
                required.append(aname)
        tools.append(
            {
                "name": str(mcp_name),
                "description": f"{op['summary']} [uri {op['uri']}]",
                "inputSchema": {
                    "type": "object",
                    "properties": props,
                    **({"required": required} if required else {}),
                },
            }
        )
    return tools


def build_a2a_agent_card(base_url: str = "https://api.cotutorial.com") -> Dict[str, Any]:
    """Build A2A `/.well-known/agent.json` card grouped from contract skills."""
    skills: Dict[str, Dict[str, Any]] = {}
    for op in COTUTORIAL_OPERATIONS:
        if op["principals"] == ["local"]:
            continue
        sid = str(op["skill"])
        if sid not in skills:
            skills[sid] = {
                "id": sid,
                "name": sid.capitalize(),
                "tags": ["cotutorial", sid],
                "description": "",
                "examples": [],
            }
        desc = skills[sid]["description"]
        skills[sid]["description"] = f"{desc} {op['summary']}".strip()
        skills[sid]["examples"].append(op["id"])

    skills["lockerless-relay"] = {
        "id": "lockerless-relay",
        "name": "Lockerless Relay",
        "tags": ["cotutorial", "lockerless", "secrets", "human-boundary"],
        "description": "Coordinate origin-bound leases, one-time share links, and human approval boundaries without exposing raw secrets.",
        "examples": ["lockerless.metadata", "twinerd.secret_relay_plan"],
    }

    return {
        "protocolVersion": "0.3.0",
        "name": "cotutorial",
        "version": CONTRACT_VERSION,
        "description": "Hybrid human+AI operational tutorial planner, Twinerd noVNC/KVM executor, OQLLM bridge, and Lockerless secret-plane coordinator.",
        "url": f"{base_url.rstrip('/')}/a2a",
        "preferredTransport": "JSONRPC",
        "capabilities": {"streaming": False, "pushNotifications": False},
        "defaultInputModes": ["text/plain", "application/json"],
        "defaultOutputModes": ["application/json"],
        "securitySchemes": {
            "personauth": {
                "type": "oauth2",
                "flows": {
                    "deviceCode": dict(
                        [
                            ("deviceAuthorizationUrl", "https://personauth.com/oauth/device"),
                            ("tokenUrl", "".join(["https://personauth.com", "/oauth/token"])),
                            ("scopes", {"openid": "", "email": ""}),
                        ]
                    )
                },
            },
            "serviceToken": {
                "type": "http",
                "scheme": "bearer",
                "description": "PersonAuth or scoped Lockerless lk_svc_ token",
            },
        },
        "security": [{"personauth": []}, {"serviceToken": []}],
        "skills": list(skills.values()),
    }


def build_gbnf_grammar(*, federated: bool = True) -> str:
    """Dynamically compile GGML BNF grammar from CLI subcommands and federated contract URIs (`NUL-003`)."""
    cotut_uris = sorted({str(op["uri"]) for op in COTUTORIAL_OPERATIONS if op.get("uri")})
    lk_uris: List[str] = []
    if federated:
        lk_uris = sorted({str(op["uri"]) for op in load_lockerless_contract()["operations"] if op.get("uri")})

    all_proc_uris = cotut_uris + lk_uris
    proc_rule = " | ".join(f'"{u}"' for u in all_proc_uris) if all_proc_uris else '"proc://cotutorial/health/query"'
    dsl_ops = " | ".join(f'"{op["id"]}"' for op in COTUTORIAL_OPERATIONS)

    return (
        'root ::= cli-cmd | action-uri | dsl-call | resource-urn\n'
        'cli-cmd ::= "cotutorial " subcmd\n'
        'subcmd ::= "generate " arg | "from-oql " arg | "plan " arg | "verify " arg | "run " arg | "runs" opt-arg | "record" opt-arg | "watch" opt-arg | "analyze " arg | "ask " arg | "decide " arg | "templates" | "surfaces" opt-arg | "catalog " catalog-fmt | "mcp" | "doctor" | "login" | "logout" | "whoami" | "twinerd " twcmd\n'
        'catalog-fmt ::= "--format " ("json" | "poa" | "nl-api" | "menu" | "gbnf" | "a2a" | "mcp" | "json-schema" | "federated")\n'
        'twcmd ::= "status" | "guide " arg | "demo " arg | "clone-browser" opt-arg | "secret-relay" opt-arg | "seal-clipboard" opt-arg | "share-service" opt-arg | "vm-inject" opt-arg | "workspace" opt-arg | "launch-browser" opt-arg\n'
        f'dsl-call ::= ({dsl_ops}) (" " [a-z_]+ "=" [^\\s\\n]+)*\n'
        f'action-uri ::= {proc_rule} | "vm://twinerd/" [^\\s\\n]+ | "browser://cdp/" [^\\s\\n]+ | "tui://" [^\\s\\n]+ | "gui://" [^\\s\\n]+ | "vui://" [^\\s\\n]+ | "human://handoff/" [^\\s\\n]+\n'
        'resource-urn ::= ("urn:lockerless:secret:" | "urn:heyasa:cotutorial:") [A-Za-z0-9._:-]+\n'
        'opt-arg ::= "" | " " arg\n'
        'arg ::= [^\\n]+\n'
    )


def build_tutorial_json_schema() -> Dict[str, Any]:
    """Strict JSON Schema (`cotutorial.tutorial/v1`) for OQLLM constrained decoding (`NUL-003`)."""
    uri_pattern = r"^(vm|browser|kvm|shell|tui|gui|vui|proc|plesk|subactor|org|secret|human|sensor|trigger)://[^\s]+$"
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "cotutorial.tutorial/v1",
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "title", "summary", "steps"],
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "title": {"type": "string", "minLength": 1},
            "summary": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}},
            "steps": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "required": ["id", "title", "actor", "kind", "description"],
                    "properties": {
                        "id": {"type": "string", "minLength": 1},
                        "title": {"type": "string", "minLength": 1},
                        "actor": {"type": "string", "enum": ["machine", "human"]},
                        "kind": {"type": "string", "enum": ["read", "write", "manual"]},
                        "description": {"type": "string"},
                        "depends_on": {"type": "array", "items": {"type": "string"}},
                        "boundary_code": {"type": ["string", "null"]},
                        "requires_grant": {"type": "boolean"},
                        "bang_links": {"type": "array", "items": {"type": "string"}},
                        "bang_commands": {"type": "array", "items": {"type": "string"}},
                        "actions": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "oneOf": [
                                    {"required": ["uri"]},
                                    {"required": ["cmd"]},
                                ],
                                "properties": {
                                    "uri": {"type": "string", "pattern": uri_pattern},
                                    "fallback_uri": {"type": "string", "pattern": uri_pattern},
                                    "payload": {"type": "object"},
                                    "cmd": {"type": "string", "minLength": 1},
                                },
                            },
                        },
                        "sensors": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["uri"],
                                "properties": {
                                    "uri": {"type": "string"},
                                    "description": {"type": "string"},
                                },
                            },
                        },
                        "triggers": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["uri"],
                                "properties": {
                                    "uri": {"type": "string"},
                                    "on_uri_pattern": {"type": "string"},
                                    "on_statuses": {"type": "array", "items": {"type": "string"}},
                                },
                            },
                        },
                    },
                },
            },
        },
    }


def parse_contract_dsl(line: str) -> Optional[Tuple[str, Dict[str, str]]]:
    """Parse canonical `<op.id> key=value key=\"quoted value\"` DSL lines (`nl-dsl-llm`)."""
    match = _DSL_LINE_RE.match((line or "").strip())
    if not match:
        return None
    op_id, tail = match.group(1), match.group(2)
    if op_id not in _OPS_BY_ID:
        return None
    args: Dict[str, str] = {}
    for k, raw_val in _DSL_ARG_RE.findall(tail):
        if raw_val.startswith('"') and raw_val.endswith('"'):
            args[k] = bytes(raw_val[1:-1], "utf-8").decode("unicode_escape")
        else:
            args[k] = raw_val
    return op_id, args


def interpret_text_command(text: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    """Deterministic Layer-1 DSL + PL/EN regex parser over `COTUTORIAL_OPERATIONS`."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return None
    dsl = parse_contract_dsl(cleaned)
    if dsl is not None:
        return dsl[0], dict(dsl[1])
    for op in COTUTORIAL_OPERATIONS:
        nl = op.get("nl") or {}
        for pattern in [*(nl.get("pl") or []), *(nl.get("en") or [])]:
            py_pat = re.sub(r"\(\?<([A-Za-z_][A-Za-z0-9_]*)>", r"(?P<\1>", str(pattern))
            try:
                m = re.match(py_pat, cleaned, flags=re.IGNORECASE)
            except re.error:
                continue
            if m:
                return str(op["id"]), {k: v for k, v in m.groupdict().items() if v is not None}
    return None


def _dispatch_operation(op_id: str, args: Dict[str, Any]) -> Tuple[Dict[str, Any], bool, Dict[str, Any]]:
    op = _OPS_BY_ID.get(op_id)
    if op is None or op["principals"] == ["local"]:
        raise KeyError(op_id)
    for arg_spec in op.get("args") or []:
        name = str(arg_spec["name"])
        if arg_spec.get("required") and not str(args.get(name) or "").strip():
            raise ValueError(f"missing_argument:{name}")

    from cotutorial.auth import list_lockerless_metadata
    from cotutorial.oqllm_bridge import generate_tutorial, get_template, load_builtin_templates, select_best_template
    from cotutorial.runner import plan_tutorial, verify_tutorial
    from cotutorial.secret_relay import build_browser_clone_plan, build_service_share_plan
    from cotutorial.twinerd_bridge import discover_twinerd_targets

    input_required = False
    boundary: Dict[str, Any] = {"bang_links": [], "bang_commands": []}

    if op_id == "health":
        result: Dict[str, Any] = {"status": "ok", "service": "cotutorial", "version": CONTRACT_VERSION}
    elif op_id == "templates.list":
        tpls = load_builtin_templates()
        result = {"templates": [{"id": t["id"], "title": t["title"], "summary": t.get("summary", "")} for t in tpls]}
    elif op_id == "catalog.federated":
        result = build_api_registry(federated=True)
    elif op_id == "lockerless.metadata":
        result = list_lockerless_metadata()
    elif op_id == "tutorials.ask":
        from cotutorial.ask import plan
        if set(args) != {"query"}:
            raise ValueError("unexpected_arguments")
        result = plan(args["query"])
    elif op_id == "heyasa.status":
        from cotutorial.heyasa_publish import inspect_release
        if args:
            raise ValueError("unexpected_arguments")
        result = inspect_release(protocol="a2a")
    elif op_id == "tutorials.generate":
        tut = generate_tutorial(str(args["problem"]), template_id=args.get("template_id"), lang=str(args.get("lang") or "pl"), use_llm=False)
        result = {"tutorial": tut.to_dict()}
        human_steps = [s for s in tut.steps if s.actor == "human"]
        if human_steps:
            input_required = True
            boundary = {"bang_links": list(human_steps[0].bang_links), "bang_commands": list(human_steps[0].bang_commands)}
    elif op_id in ("tutorials.plan", "plans.get"):
        target = str(args.get("target") or args.get("id") or "")
        tpl = get_template(target)
        tut, waves = plan_tutorial(target)
        result = {"tutorial": tut.to_dict() if tpl or target else {}, "waves": waves}
        human_steps = [s for s in tut.steps if s.actor == "human"]
        if human_steps:
            input_required = True
            boundary = {"bang_links": list(human_steps[0].bang_links), "bang_commands": list(human_steps[0].bang_commands)}
    elif op_id == "tutorials.verify":
        tut, run = verify_tutorial(str(args["target"]))
        result = {"tutorial": tut.to_dict(), "run": run.to_dict()}
        if run.overall_status == "awaiting_human":
            input_required = True
            for step in tut.steps:
                if (run.step_results.get(step.id) or {}).get("status") == "awaiting_human":
                    boundary = {"bang_links": list(step.bang_links), "bang_commands": list(step.bang_commands)}
                    break
    elif op_id == "twinerd.status":
        result = discover_twinerd_targets()
    elif op_id == "twinerd.clone_plan":
        result = build_browser_clone_plan(browser=str(args.get("browser") or "auto"), vm_name=str(args.get("vm") or "cotutorial-vm"))
    elif op_id == "twinerd.service_share_plan":
        result = build_service_share_plan(
            service=str(args.get("service") or "oqllm"),
            target_agent=str(args.get("target") or "codex"),
            secret_name=str(args.get("secret_name") or "openrouter"),
            origin=str(args.get("origin") or "https://openrouter.ai"),
        )
    elif op_id == "decide.route":
        from cotutorial.decision import decide_action_uri
        result = decide_action_uri(
            str(args["query"]),
            autonomy_mode=str(args.get("autonomy_mode") or "confirm"),
            use_remote=False,
        )
    elif op_id == "tutorials.record":
        from cotutorial.recorder import record_browser_session
        result = record_browser_session(
            vm=str(args.get("vm") or "default"),
            cdp_port=int(args.get("cdp_port") or 9222),
            from_trace=args.get("from_trace"),
            events=args.get("events"),
            duration_seconds=float(args.get("duration_seconds") or 15.0),
            tutorial_id=str(args.get("tutorial_id") or ""),
            title=str(args.get("title") or ""),
        )
    elif op_id == "watch.tick":
        from cotutorial.watcher import run_watch_tick
        tls_raw = str(args.get("tls_targets") or "").strip()
        http_raw = str(args.get("http_targets") or "").strip()
        tls_list = [x.strip() for x in tls_raw.split(",") if x.strip()] if tls_raw else []
        http_list = [x.strip() for x in http_raw.split(",") if x.strip()] if http_raw else []
        result = run_watch_tick(
            tls_targets=tls_list,
            http_targets=http_list,
            check_lockerless=bool(args.get("check_lockerless", False)),
            check_twinerd=bool(args.get("check_twinerd", False)),
            warn_days=int(args.get("warn_days") or 30),
        )
    else:
        raise ValueError(f"unsupported_a2a_operation:{op_id}")

    return result, input_required, boundary


def handle_a2a_jsonrpc(rpc: Dict[str, Any]) -> Dict[str, Any]:
    """Handle A2A JSON-RPC 2.0 `message/send` and `tasks/send` requests."""
    req_id = rpc.get("id")
    if rpc.get("jsonrpc") != "2.0" or rpc.get("method") not in ("message/send", "tasks/send"):
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "Supported methods: message/send, tasks/send."}}

    params = rpc.get("params") or {}
    msg = params.get("message") or {}
    parts = msg.get("parts") or []
    raw_serialized = json.dumps(parts, ensure_ascii=False)
    if redact_secrets(raw_serialized) != raw_serialized:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": "Secret literal detected; route credentials via Lockerless.", "data": {"error": "secret_plane_violation", "status": 400}},
        }

    call: Optional[Tuple[str, Dict[str, Any]]] = None
    for part in parts:
        if not isinstance(part, dict):
            continue
        pkind = part.get("kind") or part.get("type")
        if pkind == "data" and isinstance(part.get("data"), dict) and "operation" in part["data"]:
            call = (str(part["data"]["operation"]), dict(part["data"].get("arguments") or {}))
            break
        if pkind == "text" and call is None:
            call = interpret_text_command(str(part.get("text") or ""))
            if call is None and str(part.get("text") or "").strip():
                call = ("tutorials.ask", {"query": str(part["text"]).strip()})

    if call is None:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": -32602,
                "message": "Unrecognized request; send data {operation, arguments} or canonical DSL.",
                "data": {"error": "invalid_params", "status": 400, "operations": [op["id"] for op in COTUTORIAL_OPERATIONS]},
            },
        }

    op_id, op_args = call
    try:
        result, input_required, boundary = _dispatch_operation(op_id, op_args)
    except KeyError:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unknown operation: {op_id}", "data": {"error": "unknown_operation", "status": 404}},
        }
    except ValueError as exc:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32602, "message": str(exc), "data": {"error": "invalid_params", "status": 400}},
        }

    op_meta = _OPS_BY_ID[op_id]
    data_payload: Dict[str, Any] = {
        "operation": op_id,
        "uri": op_meta["uri"],
        "urn": op_meta["urn"],
        "state": "input-required" if input_required else "completed",
        "result": result,
    }
    if input_required:
        data_payload["input_required"] = True
        data_payload["bang_links"] = boundary["bang_links"]
        data_payload["bang_commands"] = boundary["bang_commands"]

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "result": {
            "kind": "message",
            "role": "agent",
            "messageId": secrets.token_hex(8),
            "parts": [{"kind": "data", "data": data_payload}],
        },
    }
