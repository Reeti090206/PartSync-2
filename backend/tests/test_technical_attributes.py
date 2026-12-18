from app.modules.normalization.attributes import (
    AttributeConfidence,
    AttributeSource,
    extract_technical_attributes,
    normalize_unit_value,
)


def test_unit_conversions_metric_imperial_and_decimals() -> None:
    assert normalize_unit_value("25.4", "mm", "length")[:2] == (25.4, "mm")
    assert normalize_unit_value("2.5 cm", None, "length") == (25.0, "mm", "2.5 cm", "cm")
    assert normalize_unit_value(1.2, "m", "length") == (1200.0, "mm", 1.2, "m")
    assert normalize_unit_value("1 inch", None, "length") == (25.4, "mm", "1 inch", "inch")
    assert normalize_unit_value('1/2"', None, "length") == (12.7, "mm", '1/2"', "inch")

    assert normalize_unit_value("1.5 kV", None, "voltage") == (1500.0, "V", "1.5 kV", "kV")
    assert normalize_unit_value("24VDC", None, "voltage") == (24.0, "V", "24VDC", "VDC")
    assert normalize_unit_value("2.2kW", None, "power") == (2200.0, "W", "2.2kW", "kW")
    assert normalize_unit_value("150mW", None, "power") == (0.15, "W", "150mW", "mW")
    assert normalize_unit_value("2MW", None, "power") == (2_000_000.0, "W", "2MW", "MW")
    assert normalize_unit_value("1 HP", None, "power") == (745.7, "W", "1 HP", "HP")
    assert normalize_unit_value("500 mA", None, "current") == (0.5, "A", "500 mA", "mA")
    assert normalize_unit_value("1.5 kHz", None, "frequency") == (1500.0, "Hz", "1.5 kHz", "kHz")

    # Invalid / negative values handled safely
    assert normalize_unit_value(None, "mm", "length") is None
    assert normalize_unit_value(-5, "mm", "length") is None
    assert normalize_unit_value(True, "mm", "length") is None
    assert normalize_unit_value("abc", "mm", "length") is None


def test_bearing_and_seal_extraction_with_original_preservation() -> None:
    specs = extract_technical_attributes(
        canonical_part_number="6205-2RS",
        name="SKF Deep Groove Ball Bearing 6205-2RS",
        description="Single row deep groove ball bearing 25x52x15 mm",
        category="Bearings",
    )
    # 25x52x15 mm extracted cleanly as bore / OD / width
    assert specs.bore_mm == 25.0
    assert specs.od_mm == 52.0
    assert specs.width_mm == 15.0
    assert specs.bearing_type == "DEEP_GROOVE_BALL"
    assert specs.seal_type == "2RS"
    assert specs.manufacturer == "SKF"
    assert specs.model_number == "6205-2RS"
    assert specs.attributes["bore_mm"].original_value == "25"
    assert specs.attributes["bore_mm"].original_unit == "mm"
    assert specs.source_texts["canonical_part_number"] == "6205-2RS"

    zz_specs = extract_technical_attributes(
        canonical_part_number="6205-ZZ",
        name="Tapered Roller Bearing",
        description="Chrome steel double metal shielded bearing, bore 25mm, OD 52mm, width 15mm",
        category="Bearings",
    )
    assert zz_specs.bearing_type == "TAPERED_ROLLER"
    assert zz_specs.seal_type == "ZZ"
    assert zz_specs.material == "CHROME_STEEL"
    assert zz_specs.bore_mm == 25.0
    assert zz_specs.od_mm == 52.0
    assert zz_specs.width_mm == 15.0

    phrase_seal = extract_technical_attributes(
        name="Industrial Ball Bearing",
        description="25x52x15 double rubber sealed chrome steel",
        category="Bearings",
    )
    assert phrase_seal.seal_type == "2RS"
    assert phrase_seal.attributes["seal_type"].original_value == "double rubber sealed"
    assert phrase_seal.attributes["seal_type"].confidence == AttributeConfidence.MEDIUM


def test_thread_sizes_pitch_material_and_imperial_pipe_safety() -> None:
    metric = extract_technical_attributes(
        name="Hex Socket Cap Screw M12x1.5",
        description="SS304 stainless steel, length 40mm",
    )
    assert metric.thread_size == "M12"
    assert metric.thread_pitch_mm == 1.5
    assert metric.thread_spec == "M12x1.5"
    assert metric.material == "STAINLESS_STEEL_304"
    assert metric.attributes["material"].original_value == "SS304"
    assert metric.length_mm == 40.0

    bsp = extract_technical_attributes(
        name="1/2 inch BSP Brass Ball Valve",
        description="Viton seal, rated 16 bar",
    )
    assert bsp.thread_size == "1/2"
    assert bsp.thread_spec == "1/2 BSP"
    assert bsp.material == "BRASS"
    assert bsp.additional_specs["pressure_bar"] == 16.0
    # Nominal 1/2 BSP pipe designation must NOT be misread as 12.7 mm length
    assert bsp.bore_mm is None
    assert bsp.length_mm is None

    unc = extract_technical_attributes(name="Stud 3/8-16 UNC", description="Carbon steel")
    assert unc.thread_spec == "3/8-16 UNC"
    assert unc.material == "CARBON_STEEL"


def test_electrical_voltage_power_current_frequency_and_model_extraction() -> None:
    motor = extract_technical_attributes(
        name="Siemens Conveyor Induction Motor",
        description="Model: 1LE1001-1AB4, 2.2kW, 415VAC, 4.6A, 50Hz, 1440 rpm, IP55, 4-pole",
    )
    assert motor.manufacturer == "SIEMENS"
    assert motor.model_number == "1LE1001-1AB4"
    assert motor.power_w == 2200.0
    assert motor.attributes["power_w"].original_value == "2.2"
    assert motor.attributes["power_w"].original_unit == "kW"
    assert motor.voltage_v == 415.0
    assert motor.additional_specs["voltage_type"] == "AC"
    assert motor.current_a == 4.6
    assert motor.frequency_hz == 50.0
    assert motor.additional_specs["speed_rpm"] == 1440.0
    assert motor.additional_specs["ip_rating"] == "IP55"
    assert motor.additional_specs["poles"] == 4


def test_missing_incomplete_and_ambiguous_values_are_never_invented() -> None:
    empty = extract_technical_attributes(name="", description=None)
    assert empty.bore_mm is None
    assert empty.voltage_v is None
    assert empty.power_w is None
    assert empty.material is None
    assert empty.ambiguous_values == []

    incomplete = extract_technical_attributes(name="Spare part", description="General bracket")
    assert incomplete.bore_mm is None
    assert incomplete.od_mm is None
    assert incomplete.manufacturer is None
    assert incomplete.seal_type is None

    # Unitless 2D dimensions without bearing/unit context -> flagged ambiguous, not guessed
    unitless = extract_technical_attributes(name="Mounting Plate 100x50", description="Steel plate")
    assert unitless.length_mm is None
    assert unitless.width_mm is None
    assert len(unitless.ambiguous_values) == 1
    assert "100x50" in unitless.ambiguous_values[0].raw_text

    # Conflicting voltages + voltage range + dual frequency -> flagged ambiguous, never collapsed
    ambiguous_elec = extract_technical_attributes(
        name="Relay Module",
        description="24V coil, 230V contact rating, 50/60Hz",
    )
    assert ambiguous_elec.voltage_v is None
    assert ambiguous_elec.frequency_hz is None
    assert ambiguous_elec.additional_specs["frequencies_hz"] == [50.0, 60.0]
    assert len(ambiguous_elec.ambiguous_values) >= 2

    range_psu = extract_technical_attributes(
        name="DIN Rail Power Supply",
        description="Input 110-240VAC, output 500mA",
    )
    assert range_psu.voltage_v is None
    assert range_psu.additional_specs["voltage_range_v"] == [110.0, 240.0]
    assert range_psu.current_a == 0.5


def test_structured_specs_precedence_and_no_overwrite() -> None:
    extracted = extract_technical_attributes(
        canonical_part_number="6205-ZZ",
        name="Ball Bearing 6205-ZZ",
        description="Misleading text says bore 30mm and 2RS rubber seal",
        manufacturer="SKF",
        specs={
            "bore_mm": 25,
            "od": "52 mm",
            "width": "1.5 cm",
            "seal_type": "ZZ",
            "power_kw": 0.75,
        },
    )
    # Verified structured specs MUST NEVER be overwritten by text extraction
    assert extracted.bore_mm == 25.0
    assert extracted.od_mm == 52.0
    assert extracted.width_mm == 15.0
    assert extracted.seal_type == "ZZ"
    assert extracted.power_w == 750.0
    assert extracted.attributes["bore_mm"].source == AttributeSource.STRUCTURED_SPECS
    assert extracted.attributes["width_mm"].original_value == "1.5 cm"
    assert extracted.attributes["width_mm"].original_unit == "cm"
    # Conflict with structured bore_mm=25 vs text 30mm is logged in ambiguous_values
    assert any("bore_mm" in item.candidate_attributes for item in extracted.ambiguous_values)
