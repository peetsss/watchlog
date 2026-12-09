export function requiredValue<T>(value: T | null | undefined): T {
  if (value === null || value === undefined) {
    throw new Error("A required identifier is missing.");
  }
  return value;
}
