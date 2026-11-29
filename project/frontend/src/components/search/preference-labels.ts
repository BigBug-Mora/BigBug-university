import { label, measurement, money } from "@/components/listing-format";

type Criteria = Record<string, string | number | undefined>;

function describe(criteria: Criteria) {
  const parts = [
    criteria.property_type && label(String(criteria.property_type)),
    criteria.district && `District: ${criteria.district}`,
    criteria.town && `Town: ${criteria.town}`,
    criteria.min_price && `At least ${money(criteria.min_price, criteria.currency)}`,
    criteria.max_price && `Up to ${money(criteria.max_price, criteria.currency)}`,
    criteria.currency && !criteria.min_price && !criteria.max_price && `Priced in ${criteria.currency}`,
    criteria.min_bedrooms !== undefined && `At least ${criteria.min_bedrooms} bedrooms`,
    criteria.min_bathrooms !== undefined && `At least ${criteria.min_bathrooms} bathrooms`,
    criteria.min_land_area && `At least ${measurement(criteria.min_land_area, criteria.land_area_unit, false)} of land`,
    criteria.min_floor_area && `At least ${measurement(criteria.min_floor_area, criteria.floor_area_unit, false)} of floor area`,
    criteria.vehicle_access && (criteria.vehicle_access === "none" ? "No vehicle access" : "Vehicle access"),
  ];
  return parts.filter(Boolean).join(" · ");
}

export function preferenceLabels(query: string): string[] {
  const value = new URLSearchParams(query).get("preferences");
  if (!value) return [];
  try {
    const criteria = JSON.parse(value) as Criteria[];
    return criteria.map(describe);
  } catch {
    return [];
  }
}
