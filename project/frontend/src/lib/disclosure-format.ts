export function formatDisclosureStatusLabel(status: "pending" | "granted" | "declined"): string {
  if (status === "granted") return "Access granted";
  if (status === "declined") return "Declined";
  return "Pending seller review";
}
