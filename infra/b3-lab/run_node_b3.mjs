// Isolated offline Node.js arm for the Atlas r6.39 O01 Gate B3 Compose laboratory.
import crypto from "node:crypto";
import fs from "node:fs";

function isNetworkIsolated() {
  const routes = fs.readFileSync("/proc/net/route", "utf8").trim().split("\n");
  return routes.length <= 1;
}

function reject(code) {
  const err = new Error(code);
  err.code = code;
  throw err;
}

function parseStrictJson(src) {
  let i = 0;
  const ws = () => {
    while (i < src.length && " \t\r\n".includes(src[i])) i++;
  };
  function readStr() {
    const start = i++;
    while (i < src.length) {
      if (src[i] === "\\") {
        i += 2;
        continue;
      }
      if (src[i] === '"') {
        try {
          return JSON.parse(src.slice(start, ++i));
        } catch {
          reject("invalid_json");
        }
      }
      i++;
    }
    reject("invalid_json");
  }
  function readVal() {
    ws();
    const ch = src[i];
    if (ch === "{") {
      i++;
      ws();
      const obj = {};
      if (src[i] === "}") {
        i++;
        return obj;
      }
      for (;;) {
        ws();
        if (src[i] !== '"') reject("invalid_json");
        const k = readStr();
        if (Object.prototype.hasOwnProperty.call(obj, k)) reject("duplicate_key");
        ws();
        if (src[i++] !== ":") reject("invalid_json");
        obj[k] = readVal();
        ws();
        if (src[i] === "}") {
          i++;
          return obj;
        }
        if (src[i++] !== ",") reject("invalid_json");
      }
    }
    if (ch === "[") {
      i++;
      ws();
      const arr = [];
      if (src[i] === "]") {
        i++;
        return arr;
      }
      for (;;) {
        arr.push(readVal());
        ws();
        if (src[i] === "]") {
          i++;
          return arr;
        }
        if (src[i++] !== ",") reject("invalid_json");
      }
    }
    if (ch === '"') return readStr();
    if (src.startsWith("true", i)) {
      i += 4;
      return true;
    }
    if (src.startsWith("false", i)) {
      i += 5;
      return false;
    }
    if (src.startsWith("null", i)) {
      i += 4;
      return null;
    }
    const m = /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/.exec(src.slice(i));
    if (!m) reject("invalid_json");
    const tok = m[0];
    i += tok.length;
    return /^-?(?:0|[1-9][0-9]*)$/.test(tok) ? BigInt(tok) : Number(tok);
  }
  const out = readVal();
  ws();
  if (i !== src.length) reject("invalid_json");
  return out;
}

function canonical(value) {
  if (typeof value === "bigint") return value.toString();
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value !== null && typeof value === "object") {
    const keys = Object.keys(value).sort();
    return "{" + keys.map((k) => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  }
  return JSON.stringify(value);
}

const REQUIRED = ["sku", "quantity", "unitPriceGrosze", "unit", "currency"];
const ALLOWED = new Set([...REQUIRED, "active"]);
const SKU_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

function evalProducts(rawJson) {
  const input = parseStrictJson(rawJson);
  if (!input || typeof input !== "object" || Array.isArray(input)) reject("object_required");
  if (input.schema !== "cotutorial.multi-dsl.product-list/v1") reject("version_conflict");
  for (const k of Object.keys(input)) {
    if (k !== "schema" && k !== "items") reject("unknown_field");
  }
  if (!Array.isArray(input.items) || input.items.length === 0) reject("missing_items");
  const seen = new Set();
  const normalized = [];
  for (const item of input.items) {
    if (!item || typeof item !== "object" || Array.isArray(item)) reject("object_required");
    for (const k of Object.keys(item)) {
      if (!ALLOWED.has(k)) reject("unknown_field");
    }
    for (const req of REQUIRED) {
      if (!Object.prototype.hasOwnProperty.call(item, req)) reject("missing_required_field");
      if (item[req] === null) reject("null_not_allowed");
    }
    if (typeof item.sku !== "string" || !SKU_RE.test(item.sku)) reject("invalid_sku");
    if (seen.has(item.sku)) reject("duplicate_sku");
    seen.add(item.sku);
    if (typeof item.quantity === "boolean") reject("boolean_vs_number");
    if (typeof item.quantity !== "bigint") reject("integer_required");
    if (item.quantity <= 0n) reject("invalid_integer_range");
    if (typeof item.unitPriceGrosze === "boolean") reject("boolean_vs_number");
    if (typeof item.unitPriceGrosze !== "bigint") reject("integer_required");
    if (item.unitPriceGrosze < 0n) reject("invalid_integer_range");
    if (item.unit !== "grosze") reject("unit_mismatch");
    if (item.currency !== "PLN") reject("currency_mismatch");
    let active = true;
    if (Object.prototype.hasOwnProperty.call(item, "active")) {
      if (item.active === null) reject("null_not_allowed");
      if (typeof item.active !== "boolean") reject("boolean_required");
      active = item.active;
    }
    normalized.push({ sku: item.sku, quantity: item.quantity, unitPriceGrosze: item.unitPriceGrosze, unit: "grosze", currency: "PLN", active });
  }
  const matched = normalized
    .filter((it) => it.active === true && it.unitPriceGrosze >= 2500n)
    .sort((a, b) => (a.sku < b.sku ? -1 : a.sku > b.sku ? 1 : 0));
  const core = {
    schema: "cotutorial.multi-dsl.product-totals/v1",
    unit: "grosze",
    currency: "PLN",
    itemCount: BigInt(matched.length),
    totalQuantity: matched.reduce((s, r) => s + r.quantity, 0n),
    totalGrosze: matched.reduce((s, r) => s + r.quantity * r.unitPriceGrosze, 0n),
    matchedSkus: matched.map((r) => r.sku),
    items: matched,
    executionAuthority: false,
  };
  const outputDigest = "sha256:" + crypto.createHash("sha256").update(canonical(core), "utf8").digest("hex");
  return { ...core, outputDigest };
}

function captureRejection(rawJson) {
  try {
    evalProducts(rawJson);
  } catch (err) {
    return err && err.code ? err.code : "error";
  }
  throw new Error("expected rejection");
}

const fixtures = parseStrictJson(fs.readFileSync("/lab/fixtures.json", "utf8"));
const primary = evalProducts(canonical(fixtures.products));
const unsafeBigInt = evalProducts(canonical(fixtures.unsafeBigInt));
const unsafeInputBigInt = Object.prototype.hasOwnProperty.call(fixtures, "unsafeInputBigInt")
  ? evalProducts(canonical(fixtures.unsafeInputBigInt))
  : null;
const caseOrder = evalProducts(canonical(fixtures.caseOrder));
const negs = fixtures.negatives;

const report = {
  schema: "cotutorial.b3.lab-arm/v1",
  arm: "node",
  runtimeVersion: process.version,
  networkIsolated: isNetworkIsolated(),
  primary: {
    totalGrosze: primary.totalGrosze.toString(),
    matchedSkus: primary.matchedSkus,
    unit: primary.unit,
    currency: primary.currency,
    outputDigest: primary.outputDigest,
  },
  unsafeBigInt: {
    totalGrosze: unsafeBigInt.totalGrosze.toString(),
    outputDigest: unsafeBigInt.outputDigest,
  },
  ...(unsafeInputBigInt
    ? {
        unsafeInputBigInt: {
          totalGrosze: unsafeInputBigInt.totalGrosze.toString(),
          outputDigest: unsafeInputBigInt.outputDigest,
        },
      }
    : {}),
  caseOrder: {
    matchedSkus: caseOrder.matchedSkus,
    outputDigest: caseOrder.outputDigest,
  },
  negatives: {
    boolPrice: captureRejection(negs.boolPrice),
    fractionalPrice: captureRejection(negs.fractionalPrice),
    nullActive: captureRejection(negs.nullActive),
    extraRoot: captureRejection(negs.extraRoot),
  },
  executionAuthority: false,
  acceptanceGranted: false,
  productionGate: "HOLD",
};
process.stdout.write(JSON.stringify(report) + "\n");
