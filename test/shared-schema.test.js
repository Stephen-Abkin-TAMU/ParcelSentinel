// The Worker side of the shared-schema contract. tests/test_shared_schema.py runs the same samples in Python.
import { describe, expect, it } from "vitest";
import { validateEventRecord } from "../src/lib/validate.js";

const valid = import.meta.glob("../shared/samples/valid/*.json", { eager: true, import: "default" });
const invalid = import.meta.glob("../shared/samples/invalid/*.json", { eager: true, import: "default" });

describe("shared event schema", () => {
  it("has samples", () => {
    expect(Object.keys(valid).length).toBeGreaterThan(0);
    expect(Object.keys(invalid).length).toBeGreaterThan(0);
  });

  for (const [path, rec] of Object.entries(valid)) {
    it(`accepts ${path.split("/").pop()}`, () => {
      expect(validateEventRecord(rec)).toEqual({ valid: true, errors: [] });
    });
  }

  for (const [path, rec] of Object.entries(invalid)) {
    it(`rejects ${path.split("/").pop()}`, () => {
      expect(validateEventRecord(rec).valid).toBe(false);
    });
  }
});
