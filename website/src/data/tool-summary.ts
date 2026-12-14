import type { CatalogTool } from "./tool-catalog.js";
import summaries from "./tool-results.json";

export const CATALOG_BEHAVIORS = [
  { id: "read", label: "Read only" },
  { id: "write", label: "Writes data" },
  { id: "destructive", label: "Potentially destructive" },
] as const;

export function effectsFor(name: string, { annotations }: CatalogTool) {
  const { readOnlyHint, destructiveHint, idempotentHint } = annotations;
  if ([readOnlyHint, destructiveHint, idempotentHint].some((hint) => typeof hint !== "boolean")) {
    throw new Error(`Missing catalog effect annotations for ${name}`);
  }
  // A deletion preview describes destructive work, but only the separate apply can do it.
  const behavior = readOnlyHint ? "read" : destructiveHint ? "destructive" : "write";
  let repeat: string;
  if (readOnlyHint) {
    repeat = idempotentHint
      ? "Repeating the read can return newer data without changing Core."
      : "Repeating can create a new private review. Only a separate call can apply the change.";
  } else if (idempotentHint) {
    repeat = "Repeating the same request should have no additional effect.";
  } else if (name.startsWith("apply_") || name === "deploy_scaled_deployment") {
    repeat = "Use a review once. Applying a new one can repeat the change, so check the first outcome.";
  } else if (name === "execute_terminal") {
    repeat = "A retry can run the command again in a fresh session. Check the first outcome before retrying.";
  } else if (name === "test_alerter") {
    repeat = "Another test can send a second notification. Check the first receipt before retrying.";
  } else {
    repeat = "Repeating can trigger another operation. Check the first outcome before retrying.";
  }
  return { behavior, repeat };
}

// Each sentence names the useful parts of a successful result. Check its supporting
// fields against the local definition, since distinct schemas can share a type name.
type Summary = { text: string; fields: string[] };
const results: Record<string, Summary> = summaries.results;
const previews: Record<string, Summary> = summaries.previews;

type Field = { $ref?: string; items?: Field };
type OutputSchema = {
  anyOf?: Field[];
  $defs?: Record<string, { properties?: Record<string, Field> }>;
};

export function resultFor(name: string, tool: CatalogTool, schema: OutputSchema) {
  function definition(ref?: string) {
    if (!ref?.startsWith("#/$defs/")) throw new Error(`Unknown output shape for ${name}`);
    const type = ref.slice("#/$defs/".length);
    const fields = schema.$defs?.[type]?.properties;
    if (!fields) throw new Error(`Missing output definition for ${name} (${type})`);
    return { type, fields };
  }

  const success = schema.anyOf?.filter(({ $ref }) => $ref !== "#/$defs/AppError");
  if (success?.length !== 1) throw new Error(`Unknown output alternatives for ${name}`);
  let { type, fields } = definition(success[0]?.$ref);
  // Docker and Swarm wrap the useful result in an observation. For pages,
  // describe the actual item rather than repeating the pagination envelope.
  if (type === "Observation") ({ type, fields } = definition(fields.data?.$ref));
  const paged = type === "Page" || type === "HistoryPage" || type === "ObjectPage";
  if (paged) {
    if (!fields.next_page) throw new Error(`Missing pagination for ${name}`);
    ({ type, fields } = definition(fields.items?.items?.$ref));
  }

  let summary = results[type];
  if (type === "Output") {
    summary = tool.outputSource === "resultType" ? results.Terminal : results.Export;
  } else if (type === "Detail" && fields.saved) {
    summary = results.Schedule;
  } else if (tool.annotations.readOnlyHint && previews[type]) {
    summary = previews[type];
  }
  if (!summary || !summary.fields.every((key) => Object.hasOwn(fields, key))) {
    throw new Error(`Missing or stale result summary for ${name} (${type})`);
  }
  return paged ? `${summary.text} Follow next_page when available.` : summary.text;
}
