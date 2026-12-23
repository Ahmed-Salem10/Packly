import "./cspNonce";
import "./zodConfig";
import { DirectionProvider } from "@radix-ui/react-direction";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router/dom";
import { ApiError, SessionError } from "./api/http";
import { router } from "./app/router";
import { AuthProvider } from "./auth/AuthProvider";
import { startTheme } from "./lib/theme";
import "./styles.css";

startTheme();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Session and client errors are final; one retry for a dropped connection or 5xx.
      retry: (failures, error) =>
        failures < 1 &&
        !(error instanceof SessionError) &&
        !(error instanceof ApiError && error.status < 500),
      refetchOnWindowFocus: true,
      staleTime: 30_000,
    },
    mutations: { retry: false },
  },
});

const root = document.getElementById("root");
if (!root) throw new Error("missing #root");

createRoot(root).render(
  <StrictMode>
    <DirectionProvider dir="rtl">
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </QueryClientProvider>
    </DirectionProvider>
  </StrictMode>,
);
