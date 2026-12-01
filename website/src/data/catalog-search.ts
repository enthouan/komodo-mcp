import registry from "../../../docs/tool-catalog.json";
import { type Catalog, type CatalogTool, standaloneSchema, toolPageId } from "./tool-catalog.js";

// Match whole resource names. Cross-resource tools have explicit assignments.
const categoryRules = [
  { id: "stack", label: "Stacks", match: /(?:^|_)stacks?(?:_|$)/ },
  { id: "deployment", label: "Deployments", match: /(?:^|_)deployments?(?:_|$)/ },
  { id: "server", label: "Servers", match: /(?:^|_)servers?(?:_|$)/ },
  { id: "build", label: "Builds and Builders", match: /(?:^|_)(?:builds?|builders?)(?:_|$)/ },
  { id: "resource_sync", label: "ResourceSyncs", match: /(?:^|_)resource_syncs?(?:_|$)/ },
  { id: "action", label: "Actions", match: /(?:^|_)actions?(?:_|$)/ },
  { id: "alert", label: "Alerts and Alerters", match: /(?:^|_)(?:alerts?|alerters?)(?:_|$)/ },
  { id: "docker", label: "Docker objects and pruning", match: /(?:^|_)(?:containers?|images?|networks?|volumes?|docker_prune)(?:_|$)/ },
  { id: "fleet", label: "Fleet health and updates", match: /^(?:fleet_health|get_update|list_updates|wait_for_update|reconcile_operation)$/ },
  { id: "procedure", label: "Procedures", match: /(?:^|_)procedures?(?:_|$)/ },
  { id: "repo", label: "Repositories", match: /(?:^|_)repos?(?:_|$)/ },
  { id: "resource", label: "Resource export and deletion", match: /^(?:export_resources_toml|preview_resource_delete|apply_resource_delete)$/ },
  { id: "schedule", label: "Schedules", match: /(?:^|_)schedules?(?:_|$)/ },
  { id: "swarm", label: "Swarms", match: /(?:^|_)swarms?(?:_|$)/ },
  { id: "tag", label: "Tags", match: /(?:^|_)tags?(?:_|$)/ },
  { id: "terminal", label: "Terminal", match: /^execute_terminal$/ },
  { id: "access", label: "Users, groups and permissions", match: /(?:^|_)(?:access|users?|permissions?)(?:_|$)/ },
  { id: "variable", label: "Variables and secrets", match: /(?:^|_)(?:variables?|core_secret_names)(?:_|$)/ },
] as const;

export const CATALOG_CATEGORIES = categoryRules.map(({ id, label }) => ({ id, label }));
export const CATALOG_BEHAVIORS = [
  { id: "read", label: "Read only" },
  { id: "write", label: "Writes data" },
  { id: "destructive", label: "Potentially destructive" },
] as const;

function categoryFor(name: string) {
  const matches = categoryRules.filter(({ match }) => match.test(name));
  if (matches.length !== 1) {
    throw new Error(`Expected one catalog category for ${name}, found ${matches.length}`);
  }
  return matches[0]!.id;
}

function behaviorFor(name: string, { annotations }: CatalogTool) {
  const { readOnlyHint, destructiveHint } = annotations;
  if (typeof readOnlyHint !== "boolean" || typeof destructiveHint !== "boolean") {
    throw new Error(`Missing catalog behavior annotations for ${name}`);
  }
  // A deletion preview can carry both hints. The preview itself performs no write.
  if (readOnlyHint) return "read";
  return destructiveHint ? "destructive" : "write";
}

interface InputSchema {
  $ref?: string;
  $defs?: Record<string, InputSchema>;
  properties?: Record<string, InputSchema>;
  description?: string;
  enum?: unknown[];
  const?: unknown;
  items?: InputSchema;
  additionalProperties?: InputSchema | boolean;
  oneOf?: InputSchema[];
  anyOf?: InputSchema[];
  allOf?: InputSchema[];
}

function indexInputs(root: InputSchema) {
  const terms = new Set<string>();
  const nestedInputs = new Set<string>();
  const ancestors = new Set<InputSchema>();

  function visit(node: InputSchema, path: string) {
    // The same definition can appear under several inputs. Stop only cycles on this path.
    if (ancestors.has(node)) return;
    ancestors.add(node);
    if (node.$ref) {
      const name = node.$ref.slice("#/$defs/".length);
      const definition = root.$defs?.[name];
      if (!node.$ref.startsWith("#/$defs/") || !definition) {
        throw new Error(`Unresolved catalog input reference ${node.$ref}`);
      }
      visit(definition, path);
    }
    if (node.description) terms.add(node.description);
    if (typeof node.const === "string") terms.add(node.const);
    for (const value of node.enum ?? []) {
      if (typeof value === "string") terms.add(value);
    }
    for (const [name, field] of Object.entries(node.properties ?? {})) {
      terms.add(name);
      const fieldPath = path ? `${path}.${name}` : name;
      if (path) nestedInputs.add(fieldPath);
      visit(field, fieldPath);
    }
    if (node.items) visit(node.items, `${path}[]`);
    if (typeof node.additionalProperties === "object") visit(node.additionalProperties, `${path}.*`);
    for (const branch of [...(node.oneOf ?? []), ...(node.anyOf ?? []), ...(node.allOf ?? [])]) {
      visit(branch, path);
    }
    ancestors.delete(node);
  }

  visit(root, "");
  return { inputs: Object.keys(root.properties ?? {}), inputSearch: [...terms].join(" "), nestedInputs: [...nestedInputs] };
}

const catalog = registry as Catalog;
export const CATALOG_ENTRIES = Object.entries(catalog.tools).map(([name, tool]) => ({
  name,
  href: `/${toolPageId(name)}/`,
  description: tool.description,
  category: categoryFor(name),
  behavior: behaviorFor(name, tool),
  ...indexInputs(standaloneSchema(catalog, tool.inputSchema)),
}));
