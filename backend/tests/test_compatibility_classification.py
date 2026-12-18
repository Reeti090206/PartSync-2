import uuid

from app.modules.compatibility import (
    CompatibilityClassification,
    CompatibilityConfidence,
    CompatibilityConfig,
    ConflictSeverity,
    classify_compatibility,
    compare_parts,
)
from app.modules.normalization.attributes import (
    AttributeConfidence,
    AttributeSource,
    ExtractedTechnicalSpecs,
    NormalizedAttribute,
    extract_technical_attributes,
)
from app.modules.normalization.models import Part, PartAlias


def test_identical_canonical_identity_is_exact() -> None:
    part_id = uuid.uuid4()
    part = Part(
        id=part_id,
        canonical_part_number="6205-2RS",
        name="SKF Deep Groove Ball Bearing 6205-2RS",
        category="Bearings",
        manufacturer="SKF",
        description="Single row deep groove ball bearing 25x52x15 mm",
        specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS"},
    )
    result = compare_parts(part, part)

    assert result.classification == CompatibilityClassification.EXACT
    assert result.confidence == CompatibilityConfidence.HIGH
    assert result.requires_engineering_validation is False
    assert result.same_canonical_identity is True
    assert result.conflicting_attributes == []
    assert result.missing_attributes == []


def test_identical_verified_specifications_across_distinct_parts_is_exact() -> None:
    target = Part(
        id=uuid.uuid4(),
        canonical_part_number="6205-2RS-SKF",
        name="SKF Bearing",
        category="Bearings",
        manufacturer="SKF",
        specs={
            "bore_mm": 25,
            "od_mm": 52,
            "width_mm": 15,
            "bearing_type": "DEEP_GROOVE_BALL",
            "seal_type": "2RS",
        },
    )
    candidate = Part(
        id=uuid.uuid4(),
        canonical_part_number="6205-2RS-FAG",
        name="FAG Bearing",
        category="Bearings",
        manufacturer="FAG",
        specs={
            "bore_mm": "2.5 cm",
            "od_mm": "5.2 cm",
            "width_mm": "1.5 cm",
            "bearing_type": "DEEP_GROOVE_BALL",
            "seal_type": "2RS",
        },
    )
    result = compare_parts(target, candidate)

    assert result.classification == CompatibilityClassification.EXACT
    assert result.requires_engineering_validation is False
    assert result.conflicting_attributes == []
    assert len(result.matching_attributes) == 5
    assert any("Manufacturer differs" in d for d in result.informational_differences)


def test_registered_alias_canonical_identity_match() -> None:
    part_a = Part(
        id=uuid.uuid4(),
        canonical_part_number="6205-2RS",
        name="Ball Bearing 6205-2RS",
        category="Bearings",
        specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS"},
    )
    part_a.aliases = [PartAlias(part_id=part_a.id, alias_part_number="6205-2RS1")]
    part_b = Part(
        id=uuid.uuid4(),
        canonical_part_number="6205-2RS1",
        name="Ball Bearing 6205-2RS1",
        category="Bearings",
        specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS"},
    )

    result = compare_parts(part_a, part_b)
    assert result.classification == CompatibilityClassification.EXACT
    assert result.same_canonical_identity is True
    assert result.requires_engineering_validation is False


def test_potential_alternative_bearing_seal_difference_requires_validation() -> None:
    bearing_2rs = Part(
        id=uuid.uuid4(),
        canonical_part_number="6205-2RS",
        name="Deep Groove Ball Bearing 6205-2RS",
        category="Bearings",
        description="25x52x15 mm rubber sealed",
        specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "bearing_type": "DEEP_GROOVE_BALL", "seal_type": "2RS"},
    )
    bearing_zz = Part(
        id=uuid.uuid4(),
        canonical_part_number="6205-ZZ",
        name="Deep Groove Ball Bearing 6205-ZZ",
        category="Bearings",
        description="25x52x15 mm metal shielded",
        specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "bearing_type": "DEEP_GROOVE_BALL", "seal_type": "ZZ"},
    )

    result = compare_parts(bearing_2rs, bearing_zz)
    assert result.classification == CompatibilityClassification.POTENTIAL_ALTERNATIVE
    assert result.requires_engineering_validation is True
    assert len(result.conflicting_attributes) == 1
    assert result.conflicting_attributes[0].attribute == "seal_type"
    assert result.conflicting_attributes[0].severity == ConflictSeverity.WARNING
    assert len(result.matching_attributes) >= 4
    assert "engineering validation" in result.summary.lower()


def test_related_part_with_insufficient_technical_evidence() -> None:
    target = extract_technical_attributes(
        canonical_part_number="6205-2RS",
        name="SKF Deep Groove Ball Bearing 6205-2RS",
        description="25x52x15 mm",
        category="Bearings",
    )
    candidate = extract_technical_attributes(
        name="Heavy Duty Deep Groove Ball Bearing",
        description="Industrial replacement ball bearing series",
        category="Bearings",
    )

    result = classify_compatibility(
        target,
        candidate,
        target_category="Bearings",
        candidate_category="Bearings",
        text_similarity=0.78,
    )
    assert result.classification == CompatibilityClassification.RELATED
    assert result.requires_engineering_validation is True
    assert result.confidence == CompatibilityConfidence.LOW
    assert any(m.attribute == "bore_mm" and m.missing_on == "CANDIDATE" for m in result.missing_attributes)


def test_incompatible_voltage_and_ac_dc_mismatch() -> None:
    target_dc = extract_technical_attributes(
        name="Solenoid Coil",
        description="24VDC, 12W, IP65",
    )
    candidate_ac_diff_v = extract_technical_attributes(
        name="Solenoid Coil",
        description="230VAC, 12W, IP65",
    )
    res_v = classify_compatibility(target_dc, candidate_ac_diff_v)
    assert res_v.classification == CompatibilityClassification.INCOMPATIBLE
    assert any(c.attribute == "voltage_v" and c.severity == ConflictSeverity.CRITICAL for c in res_v.conflicting_attributes)
    assert any(c.attribute == "voltage_type" and c.severity == ConflictSeverity.CRITICAL for c in res_v.conflicting_attributes)

    # Same magnitude 24V, but DC vs AC -> STILL INCOMPATIBLE
    candidate_24vac = extract_technical_attributes(
        name="Solenoid Coil",
        description="24VAC, 12W, IP65",
    )
    res_ac_dc = classify_compatibility(target_dc, candidate_24vac)
    assert res_ac_dc.classification == CompatibilityClassification.INCOMPATIBLE
    assert any(c.attribute == "voltage_type" and c.severity == ConflictSeverity.CRITICAL for c in res_ac_dc.conflicting_attributes)


def test_incompatible_dimensions_without_invented_tolerance() -> None:
    # 25.0 mm vs 1 inch (25.4 mm) MUST be INCOMPATIBLE by default (no invented tolerance)
    t_metric = extract_technical_attributes(
        name="Ball Bearing",
        description="bore 25mm, OD 52mm, width 15mm",
        category="Bearings",
    )
    c_imperial = extract_technical_attributes(
        name="Ball Bearing",
        description="bore 1 inch, OD 52mm, width 15mm",
        category="Bearings",
    )
    strict_result = classify_compatibility(t_metric, c_imperial)
    assert strict_result.classification == CompatibilityClassification.INCOMPATIBLE
    assert any(c.attribute == "bore_mm" and c.severity == ConflictSeverity.CRITICAL for c in strict_result.conflicting_attributes)

    # Configurable tolerance applies ONLY when explicitly configured by caller
    relaxed = classify_compatibility(
        t_metric,
        c_imperial,
        config=CompatibilityConfig(dimension_tolerance_mm=0.5),
    )
    assert relaxed.classification != CompatibilityClassification.INCOMPATIBLE
    bore_match = next(m for m in relaxed.matching_attributes if m.attribute == "bore_mm")
    assert bore_match.tolerance_applied == 0.5


def test_incompatible_bearing_types_despite_same_dimensions() -> None:
    t = extract_technical_attributes(
        name="Deep Groove Ball Bearing",
        description="25x52x15 mm",
        category="Bearings",
    )
    c = extract_technical_attributes(
        name="Tapered Roller Bearing",
        description="25x52x15 mm",
        category="Bearings",
    )
    res = classify_compatibility(t, c, target_category="Bearings", candidate_category="Bearings")
    assert res.classification == CompatibilityClassification.INCOMPATIBLE
    assert any(c.attribute == "bearing_type" and c.severity == ConflictSeverity.CRITICAL for c in res.conflicting_attributes)


def test_thread_size_pitch_and_series_conflicts() -> None:
    m12_fine = extract_technical_attributes(name="Bolt M12x1.5 SS304", description="length 40mm")
    m12_coarse = extract_technical_attributes(name="Bolt M12x1.75 SS304", description="length 40mm")
    res_pitch = classify_compatibility(m12_fine, m12_coarse)
    assert res_pitch.classification == CompatibilityClassification.INCOMPATIBLE
    assert any(c.attribute == "thread_pitch_mm" and c.severity == ConflictSeverity.CRITICAL for c in res_pitch.conflicting_attributes)

    bsp = extract_technical_attributes(name="1/2 inch BSP Brass Valve", description="rated 16 bar")
    npt = extract_technical_attributes(name="1/2 inch NPT Brass Valve", description="rated 16 bar")
    res_series = classify_compatibility(bsp, npt)
    assert res_series.classification == CompatibilityClassification.INCOMPATIBLE
    assert any(c.attribute == "thread_spec" and c.severity == ConflictSeverity.CRITICAL for c in res_series.conflicting_attributes)

    # Missing pitch ("M12" vs "M12x1.5") is disclosed as missing_attributes, NOT treated as EXACT
    m12_no_pitch = extract_technical_attributes(name="Bolt M12 SS304", description="length 40mm")
    res_missing_pitch = classify_compatibility(m12_fine, m12_no_pitch)
    assert res_missing_pitch.classification != CompatibilityClassification.EXACT
    assert res_missing_pitch.requires_engineering_validation is True
    assert any(m.attribute == "thread_pitch_mm" and m.missing_on == "CANDIDATE" for m in res_missing_pitch.missing_attributes)


def test_missing_specs_are_never_compared_equal_and_block_exact() -> None:
    sparse_a = ExtractedTechnicalSpecs()
    sparse_b = ExtractedTechnicalSpecs()
    res = classify_compatibility(sparse_a, sparse_b)
    assert res.classification == CompatibilityClassification.RELATED
    assert res.matching_attributes == []
    assert res.requires_engineering_validation is True


def test_ambiguous_specs_and_ranges_require_validation_and_catch_out_of_range() -> None:
    psu_range = extract_technical_attributes(
        name="Power Supply",
        description="Input 110-240VAC, output 500mA, 50/60Hz",
    )
    target_230 = extract_technical_attributes(
        name="Power Supply",
        description="230VAC, 0.5A, 50Hz",
    )
    in_range = classify_compatibility(target_230, psu_range)
    assert in_range.classification != CompatibilityClassification.EXACT
    assert in_range.classification != CompatibilityClassification.INCOMPATIBLE
    assert in_range.requires_engineering_validation is True
    assert any("110-240V" in a.raw_text or "50/60Hz" in a.raw_text for a in in_range.ambiguous_attributes)

    target_415 = extract_technical_attributes(
        name="Power Supply",
        description="415VAC, 0.5A, 50Hz",
    )
    out_of_range = classify_compatibility(target_415, psu_range)
    assert out_of_range.classification == CompatibilityClassification.INCOMPATIBLE
    assert any(c.attribute == "voltage_v" and c.severity == ConflictSeverity.CRITICAL for c in out_of_range.conflicting_attributes)

    # Multi-voltage ambiguous coil blocks EXACT
    ambig_relay = extract_technical_attributes(
        name="Relay Module",
        description="24V coil, 230V contact rating, 50Hz",
    )
    target_relay = extract_technical_attributes(
        name="Relay Module",
        description="24V, 50Hz",
    )
    res_ambig = classify_compatibility(target_relay, ambig_relay)
    assert res_ambig.classification != CompatibilityClassification.EXACT
    assert res_ambig.requires_engineering_validation is True
    assert len(res_ambig.ambiguous_attributes) >= 1


def test_unit_normalized_equivalent_values_match_cleanly() -> None:
    motor_a = extract_technical_attributes(
        name="AC Induction Motor",
        specs={"voltage": "1.5 kV", "power": "2.2 kW", "current": "500 mA", "frequency": "50 Hz"},
    )
    motor_b = extract_technical_attributes(
        name="AC Induction Motor",
        specs={"voltage": "1500 V", "power": "2200 W", "current": "0.5 A", "frequency": "0.05 kHz"},
    )
    res = classify_compatibility(motor_a, motor_b)
    assert res.classification == CompatibilityClassification.EXACT
    assert res.requires_engineering_validation is False
    assert {m.attribute for m in res.matching_attributes} == {"voltage_v", "power_w", "current_a", "frequency_hz"}


def test_incompatible_units_prevent_unsafe_comparison() -> None:
    # Manually constructed mismatched normalized units must never silently match
    a = ExtractedTechnicalSpecs(
        bore_mm=25.0,
        attributes={
            "bore_mm": NormalizedAttribute(
                name="bore_mm",
                value=25.0,
                unit="mm",
                source=AttributeSource.STRUCTURED_SPECS,
                confidence=AttributeConfidence.HIGH,
            )
        },
    )
    b = ExtractedTechnicalSpecs(
        bore_mm=25.0,
        attributes={
            "bore_mm": NormalizedAttribute(
                name="bore_mm",
                value=25.0,
                unit="cm",
                source=AttributeSource.STRUCTURED_SPECS,
                confidence=AttributeConfidence.HIGH,
            )
        },
    )
    res = classify_compatibility(a, b)
    assert res.classification == CompatibilityClassification.INCOMPATIBLE
    assert any("units" in c.reason.lower() for c in res.conflicting_attributes)


def test_conflicting_specs_override_high_text_similarity_and_prevent_false_exact() -> None:
    target = Part(
        id=uuid.uuid4(),
        canonical_part_number="MOTOR-A-25",
        name="Siemens High Efficiency Conveyor Induction Motor",
        category="Motors",
        description="Industrial conveyor drive motor 415VAC 50Hz",
        specs={"voltage_v": 415, "power_w": 2200, "frequency_hz": 50, "bore_mm": 25},
    )
    candidate_conflict = Part(
        id=uuid.uuid4(),
        canonical_part_number="MOTOR-A-30",
        name="Siemens High Efficiency Conveyor Induction Motor",
        category="Motors",
        description="Industrial conveyor drive motor 415VAC 50Hz",
        specs={"voltage_v": 415, "power_w": 2200, "frequency_hz": 50, "bore_mm": 30},
    )
    res_conflict = compare_parts(target, candidate_conflict, text_similarity=0.99)
    assert res_conflict.classification == CompatibilityClassification.INCOMPATIBLE
    assert any("text similarity" in r.lower() for r in res_conflict.decision_reasons)

    # Identical vague descriptions without verified technical attributes NEVER yield EXACT
    vague_a = Part(
        id=uuid.uuid4(),
        canonical_part_number="ITEM-001",
        name="Industrial Mounting Bracket Heavy Duty",
        category="Hardware",
        description="Heavy duty industrial mounting bracket assembly",
        specs={},
    )
    vague_b = Part(
        id=uuid.uuid4(),
        canonical_part_number="ITEM-002",
        name="Industrial Mounting Bracket Heavy Duty",
        category="Hardware",
        description="Heavy duty industrial mounting bracket assembly",
        specs={},
    )
    res_vague = compare_parts(vague_a, vague_b, text_similarity=0.98)
    assert res_vague.classification == CompatibilityClassification.RELATED
    assert res_vague.requires_engineering_validation is True
