"""Typed criteria exchanged by Agent and the Property search operation."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator, model_validator

AreaUnit = Literal["sq_ft", "sq_m", "perch", "acre", "hectare"]


class SearchCriteria(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    property_type: Literal["house", "apartment", "land"] | None = None
    district: Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[^\x00-\x1f\x7f]+$")] | None = None
    town: Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[^\x00-\x1f\x7f]+$")] | None = None
    currency: Annotated[str, Field(pattern="^[A-Z]{3}$")] | None = None
    min_price: Annotated[Decimal, Field(gt=0)] | None = None
    max_price: Annotated[Decimal, Field(gt=0)] | None = None
    min_bedrooms: Annotated[int, Field(ge=0, le=9223372036854775807)] | None = None
    min_bathrooms: Annotated[int, Field(ge=0, le=9223372036854775807)] | None = None
    min_land_area: Annotated[Decimal, Field(gt=0)] | None = None
    land_area_unit: AreaUnit | None = None
    min_floor_area: Annotated[Decimal, Field(gt=0)] | None = None
    floor_area_unit: Literal["sq_ft", "sq_m"] | None = None
    vehicle_access: Literal["any", "required", "confirmed", "none"] = "any"

    @field_validator("min_price", "max_price", "min_land_area", "min_floor_area",
                     "min_bedrooms", "min_bathrooms", mode="before")
    @classmethod
    def reject_boolean_numbers(cls, value):
        if isinstance(value, bool):
            raise ValueError("Expected a numeric criterion")
        return value

    @field_validator("min_price", "max_price", "min_land_area", "min_floor_area")
    @classmethod
    def bounded_decimal(cls, value):
        if value is not None and (value.adjusted() < -100 or value.adjusted() > 100
                                  or len(value.as_tuple().digits) > 100):
            raise ValueError("Number exceeds supported precision")
        return value

    @model_validator(mode="after")
    def compatible_filters(self):
        if (self.min_price is not None or self.max_price is not None) and self.currency is None:
            raise ValueError("Price bounds require a currency")
        if self.min_price is not None and self.max_price is not None and self.min_price > self.max_price:
            raise ValueError("Minimum price must not exceed maximum price")
        for minimum, unit in ((self.min_land_area, self.land_area_unit),
                              (self.min_floor_area, self.floor_area_unit)):
            if (minimum is None) != (unit is None):
                raise ValueError("Minimum area and its unit must be supplied together")
        return self

    def parameters(self):
        return self.model_dump(mode="json", exclude_none=True, exclude_defaults=True)


class SearchPreference(SearchCriteria):
    @model_validator(mode="after")
    def nonempty(self):
        if not self.parameters():
            raise ValueError("Preference requires at least one criterion")
        return self


PreferenceList = Annotated[list[SearchPreference], Field(max_length=4)]
preferences_adapter = TypeAdapter(PreferenceList)


def encode_preferences(preferences: PreferenceList) -> str:
    return preferences_adapter.dump_json(preferences, exclude_none=True, exclude_defaults=True).decode()


class SearchQuery(SearchCriteria):
    preferences: Annotated[str, Field(max_length=1536)] | None = None
    limit: Annotated[int, Field(ge=1, le=50)] = 20
    offset: Annotated[int, Field(ge=0, le=9223372036854775807)] = 0

    @field_validator("preferences")
    @classmethod
    def validate_preferences(cls, value):
        if value is None:
            return None
        try:
            parsed = preferences_adapter.validate_json(value)
        except ValidationError:
            raise ValueError("Invalid search preferences") from None
        serialized = encode_preferences(parsed)
        if len({encode_preferences([preference]) for preference in parsed}) != len(parsed):
            raise ValueError("Search preferences must be distinct")
        return serialized

    def preference_criteria(self) -> PreferenceList:
        return preferences_adapter.validate_json(self.preferences) if self.preferences else []
