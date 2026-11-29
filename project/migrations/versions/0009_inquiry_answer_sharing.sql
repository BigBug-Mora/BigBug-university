-- Property owns listing authorization, row locking, revision copying, typed field
-- mapping, and buyer-visible pointer updates. Engagement invokes these inside
-- its single Share answer / Decline PostgreSQL transaction.

CREATE FUNCTION property.lock_owned_listing_for_inquiry(target_listing uuid, seller uuid)
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    PERFORM 1 FROM property.listings
    WHERE id = target_listing AND seller_account_id = seller
    FOR UPDATE;
    RETURN FOUND;
END;
$$;

CREATE FUNCTION property.apply_inquiry_answer(
    target_listing uuid,
    seller uuid,
    reviewed_revision uuid,
    target_key text,
    proposed_version uuid,
    proposed_evidence jsonb
)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    current_revision uuid;
    def property.fact_definitions%ROWTYPE;
    latest property.listing_revisions%ROWTYPE;
    reviewed property.listing_revisions%ROWTYPE;
    reviewed_version uuid;
    latest_version uuid;
    new_revision_id uuid;
    applied_revision uuid;
    value_text text := proposed_evidence ->> 'value';
    answer_unit text := proposed_evidence ->> 'unit';
    n numeric;
    proposed_int smallint;
    reviewed_val smallint;
    latest_val smallint;
    reviewed_ev jsonb;
    latest_ev jsonb;
    target_ev jsonb;
    fact_row property.fact_versions%ROWTYPE;
BEGIN
    SELECT current_draft_revision_id INTO current_revision
    FROM property.listings
    WHERE id = target_listing AND seller_account_id = seller
    FOR UPDATE;
    IF NOT FOUND OR current_revision IS NULL THEN
        RAISE no_data_found;
    END IF;

    SELECT * INTO def FROM property.fact_definitions WHERE fact_key = target_key;
    IF NOT FOUND THEN
        RAISE invalid_parameter_value;
    END IF;

    SELECT * INTO latest FROM property.listing_revisions
    WHERE listing_id = target_listing AND id = current_revision;
    IF NOT FOUND THEN
        RAISE no_data_found;
    END IF;

    SELECT * INTO reviewed FROM property.listing_revisions
    WHERE listing_id = target_listing AND id = reviewed_revision;
    IF NOT FOUND THEN
        RAISE no_data_found;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM property.fact_applicability
        WHERE fact_key = target_key AND property_type = latest.property_type
    ) THEN
        RAISE invalid_parameter_value;
    END IF;

    IF def.storage_kind = 'versioned' THEN
        IF proposed_version IS NULL THEN
            RAISE invalid_parameter_value;
        END IF;
        SELECT * INTO fact_row FROM property.fact_versions
        WHERE listing_id = target_listing AND fact_key = target_key AND id = proposed_version;
        IF NOT FOUND OR fact_row.evidence_state <> 'known' THEN
            RAISE invalid_parameter_value;
        END IF;

        SELECT fact_version_id INTO reviewed_version
        FROM property.revision_facts
        WHERE revision_id = reviewed_revision AND fact_key = target_key;

        SELECT fact_version_id INTO latest_version
        FROM property.revision_facts
        WHERE revision_id = current_revision AND fact_key = target_key;

        IF latest_version = proposed_version THEN
            applied_revision := current_revision;
        ELSIF latest_version IS DISTINCT FROM reviewed_version THEN
            RAISE serialization_failure;
        ELSE
            new_revision_id := gen_random_uuid();
            latest.id := new_revision_id;
            latest.revision_no := latest.revision_no + 1;
            latest.parent_revision_id := current_revision;
            latest.edit_action_id := gen_random_uuid();
            latest.created_by_account_id := seller;
            latest.created_at := now();
            latest.seller_proposal_id := NULL;
            INSERT INTO property.listing_revisions VALUES (latest.*);

            INSERT INTO property.revision_photos (listing_id, revision_id, photo_id, display_order)
            SELECT listing_id, new_revision_id, photo_id, display_order
            FROM property.revision_photos
            WHERE revision_id = current_revision;

            INSERT INTO property.revision_facts
                (listing_id, revision_id, fact_key, fact_version_id, approved_for_public, approved_by, approved_at)
            SELECT listing_id, new_revision_id, fact_key, fact_version_id, approved_for_public, approved_by, approved_at
            FROM property.revision_facts
            WHERE revision_id = current_revision AND fact_key <> target_key;

            INSERT INTO property.revision_facts
                (listing_id, revision_id, fact_key, fact_version_id, approved_for_public, approved_by, approved_at)
            VALUES (target_listing, new_revision_id, target_key, proposed_version, false, NULL, NULL);

            UPDATE property.listings SET current_draft_revision_id = new_revision_id
            WHERE id = target_listing;
            applied_revision := new_revision_id;
        END IF;

        INSERT INTO property.buyer_visible_facts (listing_id, fact_key, fact_version_id, field_revision_id)
        VALUES (target_listing, target_key, proposed_version, NULL)
        ON CONFLICT (listing_id, fact_key)
        DO UPDATE SET fact_version_id = EXCLUDED.fact_version_id, field_revision_id = NULL;

        RETURN applied_revision;
    END IF;

    IF proposed_version IS NOT NULL OR target_key NOT IN ('covered_parking_spaces', 'bedroom_count') THEN
        RAISE invalid_parameter_value;
    END IF;
    IF proposed_evidence IS NULL
        OR jsonb_typeof(proposed_evidence) <> 'object'
        OR value_text IS NULL OR btrim(value_text) = '' OR length(value_text) > 500
        OR proposed_evidence ->> 'source_kind' IS DISTINCT FROM 'seller'
        OR coalesce(jsonb_typeof(proposed_evidence -> 'approximate'), 'null') NOT IN ('null', 'boolean')
        OR coalesce(length(proposed_evidence ->> 'qualifier'), 0) > 500
        OR coalesce(length(proposed_evidence ->> 'certainty'), 0) > 500
        OR jsonb_typeof(proposed_evidence -> 'value') <> 'number'
        OR answer_unit IS NOT NULL
        OR value_text !~ '^-?[0-9]{1,18}(\.[0-9]{1,6})?$' THEN
        RAISE invalid_parameter_value;
    END IF;
    n := value_text::numeric;
    IF n <> trunc(n) OR n NOT BETWEEN 0 AND 32767 THEN
        RAISE invalid_parameter_value;
    END IF;
    proposed_int := n::smallint;

    target_ev := jsonb_strip_nulls(jsonb_build_object(
        'source_kind', proposed_evidence -> 'source_kind',
        'approximate', proposed_evidence -> 'approximate',
        'qualifier', proposed_evidence -> 'qualifier',
        'certainty', proposed_evidence -> 'certainty'
    ));
    reviewed_ev := jsonb_strip_nulls(coalesce(reviewed.standard_fact_evidence -> target_key, '{}'::jsonb));
    latest_ev := jsonb_strip_nulls(coalesce(latest.standard_fact_evidence -> target_key, '{}'::jsonb));

    IF target_key = 'covered_parking_spaces' THEN
        reviewed_val := reviewed.covered_parking_spaces;
        latest_val := latest.covered_parking_spaces;
    ELSE
        reviewed_val := reviewed.bedroom_count;
        latest_val := latest.bedroom_count;
    END IF;

    IF latest_val IS NOT DISTINCT FROM proposed_int AND latest_ev IS NOT DISTINCT FROM target_ev THEN
        applied_revision := current_revision;
    ELSIF latest_val IS DISTINCT FROM reviewed_val OR latest_ev IS DISTINCT FROM reviewed_ev THEN
        RAISE serialization_failure;
    ELSE
        IF (target_key = 'covered_parking_spaces' AND proposed_int > latest.parking_spaces)
            OR (target_key = 'bedroom_count' AND proposed_int < latest.ground_floor_bedrooms) THEN
            RAISE invalid_parameter_value;
        END IF;

        new_revision_id := gen_random_uuid();
        latest.id := new_revision_id;
        latest.revision_no := latest.revision_no + 1;
        latest.parent_revision_id := current_revision;
        latest.edit_action_id := gen_random_uuid();
        latest.created_by_account_id := seller;
        latest.created_at := now();
        latest.seller_proposal_id := NULL;
        IF target_key = 'covered_parking_spaces' THEN
            latest.covered_parking_spaces := proposed_int;
        ELSE
            latest.bedroom_count := proposed_int;
        END IF;
        latest.standard_fact_evidence := jsonb_set(
            latest.standard_fact_evidence, ARRAY[target_key], target_ev, true
        );
        INSERT INTO property.listing_revisions VALUES (latest.*);

        INSERT INTO property.revision_photos (listing_id, revision_id, photo_id, display_order)
        SELECT listing_id, new_revision_id, photo_id, display_order
        FROM property.revision_photos
        WHERE revision_id = current_revision;

        INSERT INTO property.revision_facts
            (listing_id, revision_id, fact_key, fact_version_id, approved_for_public, approved_by, approved_at)
        SELECT listing_id, new_revision_id, fact_key, fact_version_id, approved_for_public, approved_by, approved_at
        FROM property.revision_facts
        WHERE revision_id = current_revision;

        UPDATE property.listings SET current_draft_revision_id = new_revision_id
        WHERE id = target_listing;
        applied_revision := new_revision_id;
    END IF;

    INSERT INTO property.buyer_visible_facts (listing_id, fact_key, fact_version_id, field_revision_id)
    VALUES (target_listing, target_key, NULL, applied_revision)
    ON CONFLICT (listing_id, fact_key)
    DO UPDATE SET fact_version_id = NULL, field_revision_id = EXCLUDED.field_revision_id;

    RETURN applied_revision;
END;
$$;

REVOKE ALL ON FUNCTION property.lock_owned_listing_for_inquiry(uuid, uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION property.apply_inquiry_answer(uuid, uuid, uuid, text, uuid, jsonb) FROM PUBLIC;
