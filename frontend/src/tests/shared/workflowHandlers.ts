import { HttpResponse, http } from "msw";

export const workflowHandlers = [
  http.get("*/api/v1/telemetry/notifications", () => HttpResponse.json({ items: [], total: 0 })),
  http.get("*/api/v1/service-requests", ({ request }) => {
    const params = new URL(request.url).searchParams;
    return HttpResponse.json({ items: [], total: 0, limit: Number(params.get("limit") ?? 30), offset: Number(params.get("offset") ?? 0) });
  }),
];
