export interface InputSchema {
  $ref?: string;
  $defs?: Record<string, InputSchema>;
  properties?: Record<string, InputSchema>;
  required?: string[];
  description?: string;
  type?: string | string[];
  enum?: unknown[];
  const?: unknown;
  items?: InputSchema;
  additionalProperties?: InputSchema | boolean;
  oneOf?: InputSchema[];
  anyOf?: InputSchema[];
  allOf?: InputSchema[];
  [keyword: string]: unknown;
}

export function resolveInputReference(root: InputSchema, ref: string): InputSchema {
  const definition = root.$defs?.[ref.slice("#/$defs/".length)];
  if (!ref.startsWith("#/$defs/") || !definition) throw new Error(`Unresolved catalog input reference ${ref}`);
  return definition;
}

export function escapeHtml(text: string) {
  return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
}

const code = (text: string) => `<code>${escapeHtml(text)}</code>`;

// Constraints on a field, its reference and all of its allOf branches apply together.
// A oneOf or anyOf branch may be conditional, so never promote its required fields here.
function constraints(root: InputSchema, field: InputSchema) {
  const parts = new Set<InputSchema>();
  function collect(schema: InputSchema) {
    if (parts.has(schema)) return;
    parts.add(schema);
    if (schema.$ref) collect(resolveInputReference(root, schema.$ref));
    for (const branch of schema.allOf ?? []) collect(branch);
  }
  collect(field);
  return [...parts];
}

// The registry expresses resource selectors as oneOf single-field required assertions.
function exclusiveFields(schema: InputSchema) {
  const branches = schema.oneOf;
  if (!branches?.length || !branches.every((branch) =>
    Object.keys(branch).length === 1 && branch.required?.length === 1,
  )) return [];
  return branches.map((branch) => branch.required![0]!);
}

const limits = ["minimum", "exclusiveMinimum", "maximum", "exclusiveMaximum", "minLength", "maxLength", "minItems", "maxItems", "pattern", "default"];

function fieldNotes(root: InputSchema, name: string, field: InputSchema) {
  const parts = constraints(root, field);
  const facts = new Set<string>();
  for (const part of parts) {
    if (part.type) facts.add(escapeHtml([part.type].flat().join(" or ")));
    for (const key of limits) {
      if (key in part) facts.add(`${key} ${code(JSON.stringify(part[key]))}`);
    }
    if (part.enum) facts.add(`allowed ${part.enum.map((v) => code(JSON.stringify(v))).join(", ")}`);
    if (part.$ref) facts.add(`schema ${code(part.$ref.slice("#/$defs/".length))}`);
  }

  const notes: string[] = [];
  if (field.description) notes.push(escapeHtml(field.description));
  const children = new Set(parts.flatMap((part) => part.required ?? []));
  if (children.size) notes.push(`Requires ${[...children].map((child) => code(`${name}.${child}`)).join(", ")}.`);
  for (const part of parts) {
    const choices = exclusiveFields(part);
    if (choices.length) notes.push(`Supply exactly one of ${choices.map((child) => code(`${name}.${child}`)).join(" or ")}.`);
    else if (part.oneOf) notes.push(`Choose one of the ${part.oneOf.length} alternatives in the full schema.`);
    if (part.anyOf) {
      const types = part.anyOf.map((branch) => branch.$ref?.slice("#/$defs/".length) ?? branch.type).flat();
      if (types.every((type) => typeof type === "string")) notes.push(`Accepts ${types.map(code).join(" or ")}.`);
    }
  }
  return { facts, notes };
}

/** The catalog and each tool page render the same escaped, server-generated input list. */
export function summarizeInputs(root: InputSchema) {
  const fields = Object.entries(root.properties ?? {});
  if (!fields.length) return { label: "No inputs", html: "" };

  const required = new Set(root.required);
  const choices = exclusiveFields(root);
  const optionalCount = fields.filter(([name]) => !required.has(name) && !choices.includes(name)).length;
  const counts = [
    required.size && `${required.size} required`,
    choices.length && `choose 1 of ${choices.length}`,
    optionalCount && `${optionalCount} optional`,
  ].filter(Boolean).join(", ");
  const choiceNote = choices.length
    ? `<p>Supply exactly one of ${choices.map(code).join(" or ")}.</p>`
    : "";
  const entries = fields.map(([name, field]) => {
    const { facts, notes } = fieldNotes(root, name, field);
    const status = required.has(name) ? "Required" : choices.includes(name) ? "Alternative" : "Optional";
    return `<dt>${code(name)}</dt><dd>${[[status, ...facts].join(" · "), ...notes].join("<br>")}</dd>`;
  });
  return { label: `Inputs (${counts})`, html: `${choiceNote}<dl>${entries.join("")}</dl>` };
}
