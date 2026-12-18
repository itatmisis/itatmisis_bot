import { QueryClient } from "@tanstack/react-query";

export const queryKeys = {
  broadcasts: ["broadcasts"] as const,
  broadcastTestGroups: ["broadcast-test-groups"] as const,
  broadcastTargets: ["broadcast-targets"] as const,
} as const;

export const appQueryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      gcTime: 5 * 60_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});
