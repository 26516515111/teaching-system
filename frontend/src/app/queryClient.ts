import { QueryClient } from "@tanstack/react-query";

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        staleTime: 30_000,
      },
      mutations: { retry: false },
    },
  });
}

export function clearUserScopedQueries(client: QueryClient): void {
  client.removeQueries();
}

export const queryClient = createQueryClient();
