import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./api";
import type { components } from "./api-types";
import { accountKeys } from "./query-keys";

type AccountEnvelope = components["schemas"]["AccountEnvelope"];
type AccountExport = components["schemas"]["AccountExport"];

async function fetchAccount(): Promise<AccountEnvelope> {
  return unwrap<AccountEnvelope>(api.GET("/api/account"));
}

export function accountQueryOptions() {
  return {
    queryKey: accountKeys.all,
    queryFn: fetchAccount,
    staleTime: 30_000,
  };
}

export function useAccount() {
  return useQuery(accountQueryOptions());
}

export async function resendVerification(email: string): Promise<void> {
  await unwrap(
    api.POST("/api/auth/resend-verification", {
      body: { email },
    }),
  );
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  await unwrap(
    api.POST("/api/auth/change-password", {
      body: { current_password: currentPassword, new_password: newPassword },
    }),
  );
}

export async function downloadAccountExport(): Promise<void> {
  const payload = await unwrap<AccountExport>(api.GET("/api/account/export"));
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "watchlog-export.json";
  link.click();
  URL.revokeObjectURL(url);
}

export async function changeEmail(newEmail: string, password: string): Promise<void> {
  await unwrap(
    api.POST("/api/auth/change-email", {
      body: { new_email: newEmail, password },
    }),
  );
}
