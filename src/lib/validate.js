// Validates event records against the shared JSON Schema (shared/event.schema.json).
// @cfworker/json-schema works in Workers (no eval / code generation).
import { Validator } from "@cfworker/json-schema";
import schema from "../../shared/event.schema.json";

const validator = new Validator(schema, "2020-12", false);

export function validateEventRecord(record) {
  const result = validator.validate(record);
  const errors = result.valid ? [] : result.errors.slice(0, 5).map((e) => `${e.instanceLocation}: ${e.error}`);
  if (result.valid) {
    if (record.t_end < record.t_start) errors.push("#/t_end: before t_start");
    const prefix = `events/${record.event_id}/`;
    for (const key of record.media_keys) {
      if (!key.startsWith(prefix)) errors.push(`#/media_keys: ${key} does not belong to this event`);
    }
  }
  return { valid: errors.length === 0, errors };
}

export { schema };
