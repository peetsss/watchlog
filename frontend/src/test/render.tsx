import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { type RenderOptions, render } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { OverlayProvider } from "../state/Overlay";

export function createTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        gcTime: Infinity,
      },
      mutations: {
        retry: false,
      },
    },
  });
}

type ProviderOptions = Omit<RenderOptions, "wrapper"> & {
  route?: string;
  queryClient?: QueryClient;
};

export function renderWithProviders(ui: ReactElement, options: ProviderOptions = {}) {
  const { route = "/", queryClient = createTestQueryClient(), ...renderOptions } = options;

  return {
    queryClient,
    ...render(ui, {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={queryClient}>
          <OverlayProvider>
            <MemoryRouter initialEntries={[route]}>{children}</MemoryRouter>
          </OverlayProvider>
        </QueryClientProvider>
      ),
      ...renderOptions,
    }),
  };
}
