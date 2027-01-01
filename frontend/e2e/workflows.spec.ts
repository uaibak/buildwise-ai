import { expect, test } from "@playwright/test";
import { apiError, envelope, mockAuthenticatedSession } from "./helpers";

test.beforeEach(async ({ page }) => {
  await mockAuthenticatedSession(page);
  await page.route("**/api/v1/ai/preferences", async (route) => {
    if (route.request().method() === "PATCH") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(envelope({ scope: "USER", mode: "MANAGED", allowed_modes: ["BYOAI", "MANAGED"] })),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(
        envelope({
          scope: "USER",
          mode: "BYOAI",
          allowed_modes: ["BYOAI", "MANAGED"],
          provider_type: "openai",
          provider_connection_id: null,
          model_id: null,
          require_mode_switch_confirmation: true,
          third_party_disclosure_ack: false,
        }),
      ),
    });
  });
  let savedConnections: Record<string, unknown>[] = [];
  await page.route("**/api/v1/ai/providers", async (route) => {
    if (route.request().method() === "POST") {
      savedConnections = [
        {
          id: "conn-1",
          provider_type: "openai",
          display_name: "My OpenAI",
          masked_credential_hint: "••••••••1234",
          status: "UNTESTED",
          is_custom_endpoint: false,
          is_managed: false,
          is_revoked: false,
        },
      ];
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify(
          envelope({
            id: "conn-1",
            provider_type: "openai",
            display_name: "My OpenAI",
            masked_credential_hint: "••••••••1234",
            status: "UNTESTED",
            is_custom_endpoint: false,
            is_managed: false,
            is_revoked: false,
          }),
        ),
      });
      return;
    }
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(envelope(savedConnections)) });
  });
});

test("onboarding explains billing modes and consumer subscription limitation", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Choose how you access AI" })).toBeVisible();
  await expect(page.getByText("BuildWise-Managed AI")).toBeVisible();
  await expect(page.getByText("Bring Your Own AI (BYOAI)")).toBeVisible();
  await expect(page.getByText(/consumer chat plans/i)).toBeVisible();
  await expect(page.getByRole("link", { name: "Choose Managed AI" })).toBeVisible();
});

test("provider configuration saves key without exposing it and shows masked hint", async ({ page }) => {
  await page.goto("/providers");
  await page.getByLabel("Display name").fill("My OpenAI");
  await page.getByLabel("API key", { exact: true }).fill("sk-secret-e2e-only");
  await page.getByRole("button", { name: "Save connection" }).click();
  await expect(page.getByText("Connection saved with an encrypted credential.")).toBeVisible();
  await expect(page.getByText("••••••••1234")).toBeVisible();
  await expect(page.getByText("sk-secret-e2e-only")).toHaveCount(0);
});

test("settings require explicit confirmation before changing billing mode", async ({ page }) => {
  await page.goto("/settings");
  await expect(page.getByText("Current configuration")).toBeVisible();
  await page.getByLabel("AI mode").selectOption("MANAGED");
  await expect(page.getByRole("region", { name: "Confirmation required" })).toBeVisible();
  await expect(page.getByText(/Switch billing mode to MANAGED/)).toBeVisible();
  await page.getByRole("button", { name: "Confirm & apply" }).click();
  await expect(page.getByText("Switched to MANAGED.")).toBeVisible();
});

test("assistant streams responses with classification and deterministic tools work", async ({ page }) => {
  await page.route("**/api/v1/ai/requests/stream", async (route) => {
    const body = [
      'data: {"type":"text_delta","text_delta":"Use approved Pakistani suppliers. "}',
      "",
      'data: {"type":"text_delta","text_delta":"Totals come from deterministic services."}',
      "",
      'data: {"type":"done"}',
      "",
      "",
    ].join("\n");
    await route.fulfill({ status: 200, contentType: "text/event-stream", body });
  });
  await page.route("**/api/v1/construction/tools", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(envelope([])) });
  });
  await page.route("**/api/v1/construction/tools/calculate_construction_quantities", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(envelope({ total_covered_area_sq_ft: "3539.2500", classification: "PRELIMINARY" })),
    });
  });

  await page.goto("/assistant");
  await page.getByLabel("Message").fill("Plan a 10 marla house");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText(/Use approved Pakistani suppliers/)).toBeVisible();
  await expect(page.getByText(/not certified engineering assessments/i)).toBeVisible();

  await page.getByRole("button", { name: "Calculate quantities" }).click();
  await expect(page.getByText(/3539.2500/)).toBeVisible();
});

test("error recovery shows quota exhaustion without automatic billing-mode switch", async ({ page }) => {
  await page.route("**/api/v1/ai/requests/stream", async (route) => {
    await route.fulfill({
      status: 402,
      contentType: "application/json",
      body: JSON.stringify(
        apiError("MANAGED_QUOTA_EXHAUSTED", "Managed credits exhausted", 402),
      ),
    });
  });
  await page.goto("/assistant");
  await page.getByLabel("Message").fill("Estimate a house");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "MANAGED QUOTA EXHAUSTED" })).toBeVisible();
  await expect(page.getByText(/never used automatically/i)).toBeVisible();
});

test("admin dashboard renders health, usage, and quota monitoring", async ({ page }) => {
  await page.route("**/api/v1/admin/ai/health", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(
        envelope({
          cache_backend: "redis",
          rate_limit_requests_per_minute: 30,
          health_failure_threshold: 3,
          health_cooldown_seconds: 300,
          models: [{ model_id: "gpt-4o-mini", health_status: "HEALTHY", circuit_state: "CLOSED", consecutive_failures: 0 }],
          recent_events: [],
        }),
      ),
    });
  });
  await page.route("**/api/v1/admin/ai/usage/summary", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(envelope({ total_requests: 3, total_tokens: 500, total_estimated_cost_usd: "0.0012", by_task: [] })),
    });
  });
  await page.route("**/api/v1/admin/ai/quotas", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(envelope([])) });
  });
  await page.route("**/api/v1/admin/ai/usage", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(envelope([])) });
  });
  await page.route("**/api/v1/admin/ai/models/*/health-check", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(envelope({ model_id: "gpt-4o-mini", health_status: "HEALTHY", circuit_state: "CLOSED" })),
    });
  });

  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "Administration Dashboard" })).toBeVisible();
  await expect(page.getByText("gpt-4o-mini")).toBeVisible();
  await expect(page.getByText("redis")).toBeVisible();
  await expect(page.getByText("$0.0012")).toBeVisible();
  await page.getByRole("button", { name: "Health check" }).click();
  await expect(page.getByText(/Action completed:/)).toBeVisible();
});
