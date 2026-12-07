import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./api";
import type { components } from "./api-types";
import { type HomeView, homeToView } from "./model/home";
import { homeKeys } from "./query-keys";
import { retryUnlessDenied } from "./query-policy";

async function fetchHome(): Promise<HomeView> {
  const payload = await unwrap<components["schemas"]["HomeResponse"]>(api.GET("/api/home"));
  return homeToView(payload);
}

export function useHome() {
  return useQuery({
    queryKey: homeKeys.all,
    queryFn: fetchHome,
    staleTime: 15_000,
    retry: retryUnlessDenied,
  });
}
