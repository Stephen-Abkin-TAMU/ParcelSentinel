import { cloudflareTest, readD1Migrations } from "@cloudflare/vitest-pool-workers";
import { defineConfig } from "vitest/config";

export default defineConfig(async () => {
  const migrations = await readD1Migrations("./migrations");
  return {
    plugins: [
      cloudflareTest({
        wrangler: { configPath: "./wrangler.jsonc", environment: "local" },
        miniflare: {
          // The test pool bundles an older workerd than wrangler, so tests pin an older compatibility
          // date. The Worker uses no features newer than this; production keeps wrangler.jsonc's date.
          compatibilityDate: "2026-08-15",
          bindings: {
            TEST_MIGRATIONS: migrations,
            DEVICE_TOKEN: "test-device-token",
            MEDIA_SIGNING_KEY: "test-media-signing-key",
            NOTIFIER: "console",
          },
        },
      }),
    ],
    test: {
      include: ["test/**/*.test.js"],
      setupFiles: ["./test/apply-migrations.js"],
    },
  };
});
