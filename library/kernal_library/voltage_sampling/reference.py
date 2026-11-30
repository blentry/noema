"""Independent checks against measurements, reference values and numerical bounds."""



def check(outputs, parameters):
    ref, inputs = parameters["reference"], parameters["inputs"]
    stage = ref["stage"]
    if stage == "measurement":
        signal, adc = inputs["signal"], outputs["measurement"]
        if adc["time_s"] != signal["time_s"] or adc["input_v"] != signal["voltage_v"]:
            return False
        # Mid-tread ADC quantization puts the sampled voltage within half a code.
        lsb = ref["full_scale_v"] / (2 ** ref["adc_bits"] - 1)
        return adc["unit"] == signal["unit"] and all(
            0 <= code < 2 ** ref["adc_bits"] and abs(filt - code * lsb) <= lsb / 2 + 1e-6
            for filt, code in zip(adc["filtered_v"], adc["adc_code"], strict=True)
        )
    raise ValueError(f"Unknown reference check: {stage}")
