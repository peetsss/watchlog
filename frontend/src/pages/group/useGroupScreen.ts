import { useMemo, useState } from "react";
import { useGroup, useGroupStats, useGroupWatchlist } from "../../lib/api-groups";
import {
  type GroupFilter,
  type GroupSort,
  groupStats,
  selectVisibleFilms,
} from "../../lib/group-view";

export function useGroupScreen(groupId: string | undefined) {
  const groupQuery = useGroup(groupId);
  const watchlistQuery = useGroupWatchlist(groupId);
  const statsQuery = useGroupStats(groupId);
  const [filter, setFilter] = useState<GroupFilter>("all");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<GroupSort>("recent");

  const films = watchlistQuery.data ?? [];
  const stats = useMemo(() => groupStats(films, statsQuery.data), [films, statsQuery.data]);
  const visibleFilms = useMemo(
    () => selectVisibleFilms(films, { filter, query, sort }),
    [films, filter, query, sort],
  );

  return {
    group: groupQuery.data ?? null,
    films,
    visibleFilms,
    stats,
    loading: groupQuery.isPending || watchlistQuery.isPending,
    error: groupQuery.error ?? watchlistQuery.error,
    retry: () => Promise.all([groupQuery.refetch(), watchlistQuery.refetch()]),
    filter,
    setFilter,
    query,
    setQuery,
    sort,
    setSort,
  };
}
