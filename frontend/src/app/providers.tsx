import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import "../styles.css";
import "../modern.css";
import "../final.css";
import { AuthProvider } from "../features/auth/AuthProvider";
import { createApiClient, type ApiClient } from "../shared/api/client";
import { createAppQueryClient } from "../shared/api/queries";
import { ApiClientContext } from "../shared/lib/apiContext";

interface AppProvidersProps {
  children: ReactNode;
  apiClient?: ApiClient;
  queryClient?: QueryClient;
}

export function AppProviders({
  children,
  apiClient,
  queryClient,
}: AppProvidersProps) {
  const [resolvedClient] = useState<ApiClient>(() => apiClient ?? createApiClient());
  const [resolvedQueryClient] = useState<QueryClient>(
    () => queryClient ?? createAppQueryClient(),
  );

  return (
    <ApiClientContext.Provider value={resolvedClient}>
      <QueryClientProvider client={resolvedQueryClient}>
        <AuthProvider>{children}</AuthProvider>
      </QueryClientProvider>
    </ApiClientContext.Provider>
  );
}
