export function resolveTargetGroupId({
  manualGroupId,
  requestedGroupId,
  groupIds,
}: {
  manualGroupId: string;
  requestedGroupId: string | null;
  groupIds: string[];
}): string {
  if (manualGroupId && groupIds.includes(manualGroupId)) return manualGroupId;
  if (requestedGroupId && groupIds.includes(requestedGroupId)) return requestedGroupId;
  return groupIds[0] ?? "";
}
