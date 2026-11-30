import { HttpResponse, http } from "msw";

export const workflowHandlers = [
  http.get("*/api/v1/service-requests/summary", () => HttpResponse.json({ branch_count: 2, pending_requests: 0, active_works: 0, awaiting_cost: 0, next_work: null })),
  http.get("*/api/v1/service-requests", ({ request }) => {
    const params = new URL(request.url).searchParams;
    return HttpResponse.json({ items: [], total: 0, limit: Number(params.get("limit") ?? 30), offset: Number(params.get("offset") ?? 0) });
  }),
];
