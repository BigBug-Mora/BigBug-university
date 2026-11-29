ALTER TABLE engagement.answer_proposals
    ADD COLUMN action_id uuid,
    ADD COLUMN conversation_id uuid REFERENCES engagement.conversations(id),
    ADD COLUMN reviewed_evidence jsonb,
    ADD UNIQUE (seller_account_id, listing_id, action_id),
    ADD FOREIGN KEY (conversation_id, seller_source_message_id) REFERENCES engagement.messages(conversation_id, id),
    ADD FOREIGN KEY (conversation_id, share_card_message_id) REFERENCES engagement.messages(conversation_id, id),
    ADD CHECK (action_id IS NULL OR
        (jsonb_typeof(reviewed_evidence) IS NOT DISTINCT FROM 'object' AND (
            (conversation_id IS NULL AND seller_source_message_id IS NULL AND share_card_message_id IS NULL) OR
            (conversation_id IS NOT NULL AND seller_source_message_id IS NOT NULL AND share_card_message_id IS NOT NULL)
        )));

CREATE FUNCTION property.inquiry_answer_context(target_listing uuid, seller uuid, target_key text)
RETURNS jsonb
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
    SELECT jsonb_build_object(
        'revision_id', r.id, 'property_type', r.property_type, 'fact_key', d.fact_key,
        'display_name', d.display_name, 'value_kind', d.value_kind,
        'storage_kind', d.storage_kind, 'canonical_unit', d.canonical_unit
    )
    FROM property.listings l
    JOIN property.listing_revisions r ON r.listing_id = l.id AND r.id = l.current_draft_revision_id
    JOIN property.fact_applicability a ON a.property_type = r.property_type
    JOIN property.fact_definitions d ON d.fact_key = a.fact_key
    WHERE l.id = target_listing AND l.seller_account_id = seller AND d.fact_key = target_key
$$;

CREATE FUNCTION property.stage_inquiry_answer(
    target_listing uuid, seller uuid, reviewed_revision uuid, target_key text, evidence jsonb, version_id uuid
)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    current_revision uuid;
    draft property.listing_revisions%ROWTYPE;
    context jsonb;
    kind text;
    value_text text := evidence ->> 'value';
    answer_unit text := evidence ->> 'unit';
    n numeric;
BEGIN
    SELECT current_draft_revision_id INTO current_revision FROM property.listings
    WHERE id = target_listing AND seller_account_id = seller FOR UPDATE;
    IF NOT FOUND THEN
        RAISE no_data_found;
    END IF;
    IF current_revision IS DISTINCT FROM reviewed_revision THEN
        RAISE serialization_failure;
    END IF;
    context := property.inquiry_answer_context(target_listing, seller, target_key);
    IF context IS NULL OR value_text IS NULL OR btrim(value_text) = '' OR length(value_text) > 500
        OR evidence ->> 'source_kind' IS DISTINCT FROM 'seller'
        OR coalesce(jsonb_typeof(evidence -> 'approximate'), 'null') NOT IN ('null', 'boolean')
        OR coalesce(length(evidence ->> 'qualifier'), 0) > 500
        OR coalesce(length(evidence ->> 'certainty'), 0) > 500 THEN
        RAISE invalid_parameter_value;
    END IF;
    kind := context ->> 'value_kind';
    IF kind = 'number' THEN
        IF value_text !~ '^-?[0-9]{1,18}(\.[0-9]{1,6})?$' THEN
            RAISE invalid_parameter_value;
        END IF;
        n := value_text::numeric;
    ELSIF jsonb_typeof(evidence -> 'value') IS DISTINCT FROM
        (CASE kind WHEN 'boolean' THEN 'boolean' ELSE 'string' END)
        OR answer_unit IS NOT NULL OR evidence ->> 'approximate' IS NOT NULL THEN
        RAISE invalid_parameter_value;
    END IF;
    IF context ->> 'storage_kind' = 'dedicated' THEN
        SELECT * INTO draft FROM property.listing_revisions WHERE id = current_revision;
        IF target_key NOT IN ('covered_parking_spaces', 'bedroom_count')
            OR jsonb_typeof(evidence -> 'value') <> 'number' OR n <> trunc(n) OR n NOT BETWEEN 0 AND 32767
            OR answer_unit IS NOT NULL
            OR (target_key = 'covered_parking_spaces' AND n > draft.parking_spaces)
            OR (target_key = 'bedroom_count' AND n < draft.ground_floor_bedrooms) THEN
            RAISE invalid_parameter_value;
        END IF;
        RETURN NULL;
    END IF;
    IF target_key = 'access_road_width' THEN
        IF answer_unit IS NULL OR answer_unit NOT IN ('ft', 'm') OR n <= 0 OR n >= 10000000 OR n <> round(n, 3) THEN
            RAISE invalid_parameter_value;
        END IF;
    ELSIF answer_unit IS DISTINCT FROM context ->> 'canonical_unit' THEN
        RAISE invalid_parameter_value;
    END IF;
    INSERT INTO property.fact_versions (id, listing_id, fact_key, version_no, value_kind, evidence_state,
        number_value, boolean_value, text_value, source_kind, source_account_id, unit, approximate, qualifier, certainty)
    SELECT version_id, target_listing, target_key, coalesce(max(version_no), 0) + 1, kind, 'known',
        n, CASE WHEN kind = 'boolean' THEN value_text::boolean END,
        CASE WHEN kind = 'text' THEN value_text END, 'seller', seller, answer_unit,
        (evidence ->> 'approximate')::boolean, evidence ->> 'qualifier', evidence ->> 'certainty'
    FROM property.fact_versions WHERE listing_id = target_listing AND fact_key = target_key;
    RETURN version_id;
END;
$$;

REVOKE ALL ON FUNCTION property.inquiry_answer_context(uuid, uuid, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION property.stage_inquiry_answer(uuid, uuid, uuid, text, jsonb, uuid) FROM PUBLIC;
