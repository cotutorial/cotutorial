// Answers one JSON request per line with the incident claim of subactor/observability.
// Usage: node --experimental-permission --allow-fs-read=DIR incident_identity.mjs OPS_OBSERVER_SRC
import {createInterface} from "node:readline";
import {pathToFileURL} from "node:url";

const load = (name) => import(`${pathToFileURL(process.argv[2])}/${name}.mjs`);
const {claimCorrelatedIncident, settleIncidentClaim, incidentFingerprint} = await load("incident-claim");
const {diagnosticFindingIdentity} = await load("incident-evidence").catch(() => ({}));
const stores = new Map();

function storeOf(run) {
  if (!stores.has(run)) {
    let state = {incidents: []};
    let tail = Promise.resolve();
    stores.clear();
    stores.set(run, {
      read: () => state,
      update: (change) => (tail = tail.then(() => { state = change(structuredClone(state)); })),
    });
  }
  return stores.get(run);
}

async function claim(store, event, now) {
  const identity = event.schema ? diagnosticFindingIdentity(event) : {id: event.operation_id, fingerprint: incidentFingerprint(event)};
  return {...identity, claimed: await claimCorrelatedIncident(store, {...identity, event, now: () => now})};
}

for await (const line of createInterface({input: process.stdin})) {
  const {run, events = [], now, settle} = JSON.parse(line);
  let reply;
  try {
    const store = storeOf(run);
    if (settle) await settleIncidentClaim(store, settle);
    reply = {claims: await Promise.all(events.map((event) => claim(store, event, now))), incidents: store.read().incidents};
  } catch (error) {
    reply = {error: error.message};
  }
  process.stdout.write(`${JSON.stringify(reply)}\n`);
}
