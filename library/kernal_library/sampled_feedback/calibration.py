def run(inputs, parameters):
    sign = inputs["calibration"]["sign"]
    if type(sign) is not int or sign not in (-1, 1):
        raise ValueError("calibration must set sign to +1 or -1")
    return {"sensor": {"sign": sign}}
