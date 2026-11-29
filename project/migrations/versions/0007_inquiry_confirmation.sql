-- Property owns the listing lock and the catalog mutation. The caller holds
-- the same transaction open while recording the Engagement inquiry.
CREATE FUNCTION property.lock_published_listing_for_inquiry(target_listing uuid)
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    PERFORM 1 FROM property.listings WHERE id = target_listing FOR UPDATE;
    RETURN EXISTS (SELECT 1 FROM property.current_publications WHERE listing_id = target_listing);
END;
$$;

CREATE FUNCTION property.resolve_inquiry_fact(
    target_listing uuid, target_key text, candidate jsonb, catalog_keys text[]
)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    published_revision property.listing_revisions%ROWTYPE;
    definition property.fact_definitions%ROWTYPE;
    candidate_types text[];
    matched_existing boolean := coalesce(candidate -> 'matched_existing' = 'true'::jsonb, false);
    visible_field_revision uuid;
    visible_version uuid;
BEGIN
    IF NOT property.lock_published_listing_for_inquiry(target_listing) THEN
        RETURN 'unavailable';
    END IF;
    SELECT r.* INTO published_revision FROM property.current_publications cp
    JOIN property.publications p ON p.id = cp.publication_id
    JOIN property.listing_revisions r ON r.id = p.listing_revision_id
    WHERE cp.listing_id = target_listing;

    IF target_key IS NULL OR target_key !~ '^[a-z][a-z0-9_]{1,63}$' THEN
        RETURN 'invalid';
    END IF;
    IF catalog_keys IS NOT NULL THEN
        -- Serialize new definitions across listings. A new applicable key since
        -- the Agent's read may be equivalent, so have the Agent resolve again.
        PERFORM pg_advisory_xact_lock(182731, 1);
        IF catalog_keys IS DISTINCT FROM ARRAY(
            SELECT fact_key FROM property.fact_applicability
            WHERE property_type = published_revision.property_type ORDER BY fact_key COLLATE "C"
        ) THEN
            RETURN 'catalog_changed';
        END IF;
    END IF;

    SELECT * INTO definition FROM property.fact_definitions WHERE fact_key = target_key;
    IF candidate IS NOT NULL THEN
        IF catalog_keys IS NULL OR target_key ~ '(^|_)(phone|mobile|address|gps|coordinates|latitude|longitude|pin)($|_)'
           OR target_key IN ('contact_number', 'exact_location', 'asking_price', 'total_asking_price')
           OR EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = 'property.listing_revisions'::regclass
                      AND attname = target_key AND attnum > 0 AND NOT attisdropped) THEN
            RETURN 'invalid';
        END IF;
        IF jsonb_typeof(candidate -> 'applicable_property_types') IS DISTINCT FROM 'array' THEN
            RETURN 'invalid';
        END IF;
        candidate_types := ARRAY(SELECT DISTINCT jsonb_array_elements_text(candidate -> 'applicable_property_types'));
        IF (candidate_types <@ ARRAY['house', 'apartment', 'land']) IS NOT TRUE
           OR (published_revision.property_type = ANY(candidate_types)) IS NOT TRUE
           OR (candidate ->> 'value_kind' IN ('number', 'boolean', 'text')) IS NOT TRUE
           OR (length(btrim(candidate ->> 'display_name')) BETWEEN 2 AND 100) IS NOT TRUE
           OR (candidate ->> 'canonical_unit' IS NOT NULL AND (
               candidate ->> 'value_kind' <> 'number' OR
               length(btrim(candidate ->> 'canonical_unit')) NOT BETWEEN 1 AND 24)) THEN
            RETURN 'invalid';
        END IF;
        IF definition.fact_key IS NULL THEN
            IF matched_existing THEN
                RETURN 'invalid';
            END IF;
            INSERT INTO property.fact_definitions (fact_key, display_name, value_kind, canonical_unit)
            VALUES (target_key, candidate ->> 'display_name', candidate ->> 'value_kind', candidate ->> 'canonical_unit');
            INSERT INTO property.fact_applicability (fact_key, property_type)
            SELECT target_key, unnest(candidate_types);
            RETURN 'missing';
        END IF;
        IF definition.storage_kind <> 'versioned'
           OR (NOT matched_existing AND lower(definition.display_name) <> lower(candidate ->> 'display_name'))
           OR definition.value_kind <> candidate ->> 'value_kind'
           OR definition.canonical_unit IS DISTINCT FROM candidate ->> 'canonical_unit'
           OR NOT candidate_types <@ ARRAY(SELECT property_type::text FROM property.fact_applicability
                                          WHERE fact_key = target_key) THEN
            RETURN 'invalid';
        END IF;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM property.fact_applicability
                   WHERE fact_key = target_key AND property_type = published_revision.property_type) THEN
        RETURN 'invalid';
    END IF;
    SELECT field_revision_id, fact_version_id INTO visible_field_revision, visible_version
    FROM property.buyer_visible_facts WHERE listing_id = target_listing AND fact_key = target_key;

    IF definition.storage_kind = 'dedicated' THEN
        IF target_key NOT IN ('bedroom_count', 'covered_parking_spaces') THEN
            RETURN 'invalid';
        END IF;
        IF visible_field_revision IS NOT NULL THEN
            SELECT * INTO published_revision FROM property.listing_revisions WHERE id = visible_field_revision;
        END IF;
        IF (CASE target_key WHEN 'bedroom_count' THEN published_revision.bedroom_count
                            ELSE published_revision.covered_parking_spaces END) IS NOT NULL THEN
            RETURN 'available';
        END IF;
    ELSIF EXISTS (SELECT 1 FROM property.fact_versions WHERE id = visible_version AND evidence_state = 'known') THEN
        RETURN 'available';
    END IF;
    RETURN 'missing';
END;
$$;

REVOKE ALL ON FUNCTION property.lock_published_listing_for_inquiry(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION property.resolve_inquiry_fact(uuid, text, jsonb, text[]) FROM PUBLIC;
