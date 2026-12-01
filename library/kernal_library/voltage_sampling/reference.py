"""Independent checks against measurements, reference values and numerical bounds."""

from fractions import Fraction


def calibrated_samples(adc, zero_uv, gain_milli_per_v, full_scale_v, bits):
    """Independently decode signed engineering readings from the integer ADC stream."""
    codes, readings = adc["adc_code"], adc["milli_units"]
    if len(codes) != len(readings) or not codes:
        return False
    maximum = (1 << bits) - 1
    for code, reading in zip(codes, readings, strict=True):
        if type(code) is not int or not 0 <= code <= maximum or type(reading) is not int:
            return False
        voltage = Fraction(code, maximum) * Fraction(str(full_scale_v))
        value = (voltage - Fraction(zero_uv, 1_000_000)) * gain_milli_per_v
        # The signed fixed-point conversion rounds halves away from zero.
        magnitude = int(abs(value) + Fraction(1, 2))
        if reading != (magnitude if value >= 0 else -magnitude):
            return False
    return True


def check(outputs, parameters):
    ref, inputs = parameters["reference"], parameters["inputs"]
    stage = ref["stage"]
    if stage == "measurement":
        signal, adc = inputs["signal"], outputs["measurement"]
        if adc["time_s"] != signal["time_s"] or adc["input_v"] != signal["voltage_v"]:
            return False
        # Mid-tread ADC quantization puts the sampled voltage within half a code.
        lsb = ref["full_scale_v"] / (2 ** ref["adc_bits"] - 1)
        return adc["unit"] == signal["unit"] and calibrated_samples(
            adc, signal["zero_uv"], signal["gain_milli_per_v"], ref["full_scale_v"], ref["adc_bits"]
        ) and all(
            0 <= code < 2 ** ref["adc_bits"] and abs(filt - code * lsb) <= lsb / 2 + 1e-6
            for filt, code in zip(adc["filtered_v"], adc["adc_code"], strict=True)
        )
    raise ValueError(f"Unknown reference check: {stage}")
