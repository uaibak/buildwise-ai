import type { Page } from "@playwright/test";

export function envelope<T>(data: T, request_id = "e2e-req") {
  return { data, meta: { request_id }, error: null };
}

export function apiError(code: string, message: string, status: number, details: Record<string, unknown> = {}) {
  return {
    data: null,
    meta: { request_id: "e2e-req" },
    error: { code, message, recovery_action: "NONE", details },
  };
}

export async function mockAuthenticatedSession(page: Page) {
  await page.addInitScript(() => {
    window.sessionStorage.setItem("buildwise.access_token", "e2e-test-token");
  });
  await page.route("**/api/v1/auth/token", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(
        envelope({ access_token: "e2e-test-token", token_type: "bearer", expires_in: 3600, organization_id: "org-1" }),
      ),
    });
  });
}
